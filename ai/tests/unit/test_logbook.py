"""The logbook of a seat, the moments that a commander is told of, and standing orders typed at a shell."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from defcon_ai import cli, logbook
from defcon_ai.cockpit import Cockpit
from defcon_ai.doctrine import Doctrine
from defcon_ai.models import City, Event, Seat, State, Status
from defcon_ai.tooling import ToolFailure

MOSCOW = 100031


class FakeGame:
    """Just enough of a game client for the board to read: a phase, a clock, two teams and one city."""

    port = 5999

    def __init__(self) -> None:
        self.phase, self.time, self.defcon = "playing", 100.0, 5
        self.said: list[str] = []

    def status(self) -> Status:
        return Status(phase=self.phase, time=self.time, team=0, speed=1.0, defcon=self.defcon, teams=[Seat(id=0, name="Tester", kind="me"), Seat(id=1, name="Red Star", kind="cpu")])

    def state(self, *sections: str) -> State:
        return State(time=self.time, defcon=self.defcon, cities=[City(id=MOSCOW, name="Moscow", team=1, lon=37.6, lat=55.8, population=8_000_000)])

    def events(self, since: int = 0, limit: int = 100) -> tuple[list[Event], int]:
        return [], 0

    def chat(self, text: str, channel: Any = None) -> None:
        self.said.append(text)

    def close(self) -> None:
        pass


def seat(tmp_path: Path) -> tuple[Cockpit, FakeGame, Path]:
    cockpit, game = Cockpit(may_start=False, mode="full"), FakeGame()
    cockpit._client = game                          # type: ignore[assignment]
    cockpit._renew()
    cockpit.board.refresh()
    cockpit.keep_logbook(tmp_path / "book.jsonl")
    return cockpit, game, tmp_path / "book.jsonl"


def kinds(path: Path) -> list[str]:
    return [entry["kind"] for entry in logbook.read(path)]


# ---------------------------------------------------------------------------------------------------------------------
# Names


def test_short_names_are_told_with_what_they_stand_for(tmp_path: Path) -> None:
    cockpit, _, _ = seat(tmp_path)
    board = cockpit.board
    assert logbook.name_of(board, "c31") == "c31 Moscow"
    assert logbook.name_of(board, "t1") == "t1 Red Star"
    assert logbook.place(board, "c31") == {"name": "c31 Moscow", "lon": 37.6, "lat": 55.8}
    assert logbook.name_of(board, "c999") == "c999" and logbook.place(board, "e77") is None and logbook.place(board, "Moscow") is None


# ---------------------------------------------------------------------------------------------------------------------
# What is written down


def test_an_order_is_written_with_what_changed_and_all_that_holds(tmp_path: Path) -> None:
    cockpit, game, path = seat(tmp_path)
    cockpit.command({"release": "hold", "first": ["c31"]}, by="model")
    game.time = 250.0
    cockpit.board.refresh()
    cockpit.command({"release": "at_once"})
    match, first, second = logbook.read(path)
    assert match["kind"] == "match" and match["me"] == "t0" and match["teams"] == {"t0": "Tester", "t1": "Red Star"}
    assert (first["kind"], first["number"], first["by"], first["time"]) == ("order", 1, "model", 100.0)
    assert first["changed"] == {"release": "hold", "first": ["c31"]} and first["orders"]["release"] == "hold"
    assert first["places"] == {"c31": {"name": "c31 Moscow", "lon": 37.6, "lat": 55.8}} and "c31 Moscow" in first["words"]["first"]
    assert (second["number"], second["time"], second["changed"]) == (2, 250.0, {"release": "at_once"})
    assert second["words"] == {"release": "Nuclear weapons: as soon as DEFCON 1 allows it."}       # Said also where it is the usual again
    assert second["orders"]["first"] == ["c31"]                 # What was not named stays


def test_an_order_that_is_refused_is_not_written(tmp_path: Path) -> None:
    cockpit, _, path = seat(tmp_path)
    with pytest.raises(ToolFailure):
        cockpit.command({"release": "tomorrow"})
    with pytest.raises(ToolFailure):
        cockpit.command({"first": ["c999"]})
    assert logbook.read(path) == []


def test_what_is_done_by_hand_and_by_the_rules_is_written(tmp_path: Path) -> None:
    cockpit, _, path = seat(tmp_path)
    cockpit.note_hand("strike", {"targets": ["c31"]}, "Launched 2 missiles at c31 Moscow." + "x" * 2000)
    assert cockpit.logbook is not None
    cockpit.logbook.acts(cockpit.board, ["Silos defend.", "Fleet f1 sails."], cockpit.doctrine)
    match, hand, act, other = logbook.read(path)
    assert hand["tool"] == "strike" and hand["arguments"] == {"targets": ["c31"]} and len(hand["text"]) == logbook.LONGEST_TEXT
    assert (act["kind"], act["text"], other["text"]) == ("act", "Silos defend.", "Fleet f1 sails.")


def test_every_match_begins_with_a_line_of_its_own(tmp_path: Path) -> None:
    cockpit, _, path = seat(tmp_path)
    cockpit.command({"silos": "half"})
    cockpit._renew()
    cockpit.board.refresh()
    cockpit.command({"silos": "all_out"})
    assert kinds(path) == ["match", "order", "match", "order"]
    assert [entry["number"] for entry in logbook.read(path, last_match=True)[1:]] == [1]


def test_a_logbook_that_cannot_be_written_does_not_disturb_the_match(tmp_path: Path) -> None:
    cockpit, _, _ = seat(tmp_path)
    (tmp_path / "file").write_text("")
    book = cockpit.keep_logbook(tmp_path / "file" / "book.jsonl")       # A file where a folder would have to be
    assert "ORDERS IN FORCE" in cockpit.command({"release": "hold"})
    assert book.trouble and "book.jsonl" in book.trouble


def test_a_line_that_was_being_written_is_left_out(tmp_path: Path) -> None:
    path = tmp_path / "book.jsonl"
    path.write_text('{"kind": "match"}\n{"kind": "act", "text": "Sil')
    assert logbook.read(path) == [{"kind": "match"}] and logbook.read(tmp_path / "none.jsonl") == []


def test_a_line_that_ends_in_the_middle_of_a_letter_costs_only_itself(tmp_path: Path) -> None:
    """The computer went down, or the disk was full, while a name such as Zoë was being written: half a letter is no UTF-8."""
    path = tmp_path / "book.jsonl"
    path.write_bytes('{"kind": "match"}\n{"kind": "act", "text": "Zoë'.encode()[:-1])
    assert logbook.read(path) == [{"kind": "match"}]


def test_what_is_written_after_a_line_that_was_cut_off_is_not_its_end(tmp_path: Path) -> None:
    """The computer went down in the middle of a line, and the seat plays on in the same file. Its first line is that of the new match:
    glued to the half line it would be lost, and whoever reads the last match would get the one before."""
    cockpit, _, path = seat(tmp_path)
    cockpit.command({"silos": "half"})
    with path.open("a", encoding="utf-8") as file:
        file.write('{"kind": "act", "text": "Sil')
    after, _, _ = seat(tmp_path)                    # Another program, the same file
    after.command({"silos": "all_out"})
    assert kinds(path) == ["match", "order", "match", "order"]
    assert [entry["orders"]["silos"] for entry in logbook.read(path, last_match=True)[1:]] == ["all_out"]
    assert path.read_text("utf-8").count("\n\n") == 0, "and a file that ends as it should gets no empty line"


def test_a_match_whose_line_could_not_be_written_gets_it_with_the_next_one(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A disk that is full for a moment must not leave the match without its line: its orders would be read as those of the match before."""
    cockpit, _, path = seat(tmp_path)
    cockpit.command({"silos": "half"})
    cockpit._renew()
    cockpit.board.refresh()
    opened = Path.open

    def full(*_: Any, **__: Any) -> Any:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(Path, "open", full)
    cockpit.command({"release": "hold"})
    assert cockpit.logbook is not None and cockpit.logbook.trouble and "No space left" in cockpit.logbook.trouble
    monkeypatch.setattr(Path, "open", opened)
    cockpit.command({"silos": "all_out"})
    assert kinds(path) == ["match", "order", "match", "order"]
    assert [entry["changed"] for entry in logbook.read(path, last_match=True)[1:]] == [{"silos": "all_out"}]


# ---------------------------------------------------------------------------------------------------------------------
# Orders of the last match, and the moments of this one


def test_names_in_orders_do_not_outlive_their_match(tmp_path: Path) -> None:
    """t1 is somebody else in the next match."""
    cockpit, _, _ = seat(tmp_path)
    cockpit.command({"release": "when_attacked", "first": ["t1"], "spare": ["c31"]})
    cockpit._renew()
    assert cockpit.doctrine == Doctrine(release="when_attacked") and cockpit.autopilot.doctrine == cockpit.doctrine


def test_a_moment_is_told_once(tmp_path: Path) -> None:
    cockpit, game, _ = seat(tmp_path)
    first = cockpit.moment()
    assert first is not None and first.name == "start" and "fleets" in first.orders
    assert cockpit.moment() is None
    game.defcon = 3
    cockpit.board.refresh()
    waiting = cockpit.moment(mark=False)
    assert waiting is not None and waiting.name == "defcon_3" and cockpit.moment(mark=False) == waiting      # Comes again until it is told
    cockpit.told("defcon_3")
    assert cockpit.moment() is None
    cockpit._renew()
    cockpit.board.refresh()
    again = cockpit.moment()
    assert again is not None and again.name == "defcon_3"                 # Another match: everything can be said again


# ---------------------------------------------------------------------------------------------------------------------
# Orders typed at a shell


def test_orders_as_they_are_typed() -> None:
    assert cli._pairs(["release=hold", "First=t1,c31", "spare="]) == {"release": "hold", "first": ["t1", "c31"], "spare": []}
    with pytest.raises(ToolFailure, match="NAME=VALUE"):
        cli._pairs(["release"], "--order ")


def test_the_orders_file_is_read_when_it_has_changed(tmp_path: Path) -> None:
    file = tmp_path / "seats" / "orders-5999.json"
    stamp = cli._save_orders(Doctrine(), file)
    assert cli._orders_if_changed(file, stamp) == (stamp, None)
    later = cli._save_orders(Doctrine(release="hold"), file)
    assert cli._orders_if_changed(file, stamp - 1) == (later, Doctrine(release="hold"))
    assert not list(file.parent.glob("*.new"))                       # Written beside it and moved into place
    file.write_text(json.dumps({"release": "tomorrow"}))
    now, trouble = cli._orders_if_changed(file, 0)
    assert isinstance(trouble, str) and "cannot be read" in trouble and "release" in trouble
    file.unlink()
    assert cli._orders_if_changed(file, now) == (now, None)          # Gone: the earlier orders hold


def run(words: list[str], capsys: Any) -> tuple[int, str]:
    code = cli.main(words)
    return code, capsys.readouterr().out


def test_the_words_are_listed_without_a_game(capsys: Any) -> None:
    code, out = run(["orders", "--words"], capsys)
    assert code == 0 and "after_their_silos" in out and "(as usual)" in out and "first=t2,c31" in out
    code, out = run(["--json", "orders", "--words"], capsys)
    assert code == 0 and set(json.loads(out)["release"]["words"]) == {"at_once", "when_attacked", "after_their_silos", "hold"}


def test_an_order_that_is_taken_back_is_said_too(tmp_path: Path) -> None:
    cockpit, _, _ = seat(tmp_path)
    orders = Doctrine(silos="half")
    said = logbook.sentences(cockpit.board, orders, ["silos", "release", "first", "spare"])
    assert said["silos"].startswith("Silos: half") and said["release"].startswith("Nuclear weapons: as soon as")
    assert said["first"].startswith("First: nobody") and said["spare"] == "Nobody is spared."


# ---------------------------------------------------------------------------------------------------------------------
# The dead hand: the seat says when the commander was heard


def test_whoever_gives_an_order_or_uses_a_tool_is_heard(tmp_path: Path) -> None:
    cockpit, game, _ = seat(tmp_path)
    assert cockpit.autopilot.heard is None
    cockpit.command({"fleets": "home"})
    assert cockpit.autopilot.heard == 100.0
    game.time = 400.0
    cockpit.board.refresh()
    cockpit.heard()
    assert cockpit.autopilot.heard == 400.0
    cockpit._renew()
    assert cockpit.autopilot.heard is None                  # Another match: nobody has spoken in it yet


def test_the_clock_of_the_dead_hand_is_a_moment_ahead_of_all_others(tmp_path: Path) -> None:
    cockpit, game, _ = seat(tmp_path)
    cockpit.command({"release": "hold", "dead_hand": "armed"})
    assert cockpit.moment() is not None and cockpit.autopilot.dead_hand_at is None      # The start. Nothing has hit our land
    cockpit.autopilot._land_hit = 150.0
    game.time = 200.0
    cockpit.board.refresh()
    counting = cockpit.moment()
    assert counting is not None and counting.name == "dead_hand_counts" and "250 s" in counting.why      # 150 + 300 - 200


def test_orders_that_the_dead_hand_gives_are_written_as_its_own(tmp_path: Path) -> None:
    import dataclasses

    cockpit, game, path = seat(tmp_path)
    cockpit.command({"release": "hold", "dead_hand": "armed"})
    struck = dataclasses.replace(cockpit.autopilot.doctrine, release="at_once", silos="all_out", first=["t1"])
    cockpit.autopilot._doctrine = struck                    # What the autopilot does to its own orders when the hand strikes
    game.time = 700.0
    cockpit.tick()
    written = [entry for entry in logbook.read(path) if entry["kind"] == "order"]
    assert [entry["by"] for entry in written] == ["commander", "dead hand"]
    assert written[1]["changed"] == {"release": "at_once", "first": ["t1"], "silos": "all_out"} and written[1]["places"] == {"t1": {"name": "t1 Red Star"}}
    assert cockpit.doctrine is not None and cockpit.doctrine.release == "hold"      # What the commander ordered is what the next match begins with


def struck(tmp_path: Path) -> tuple[Cockpit, FakeGame, Path]:
    """A seat in whose place the dead hand has struck: the fire was held, the hand armed, our land was hit, and nothing was heard for five minutes."""
    cockpit, game, path = seat(tmp_path)
    cockpit.command({"release": "hold", "dead_hand": "armed"})
    cockpit.autopilot._land_hit = 150.0
    game.time = 451.0
    cockpit.tick()
    assert cockpit.autopilot.dead_hand_fired == 451.0 and cockpit.autopilot.doctrine.release != "hold"
    cockpit.take_notes()
    game.time = 470.0
    cockpit.board.refresh()
    return cockpit, game, path


def test_a_commander_who_is_heard_after_the_strike_has_his_own_orders_again(tmp_path: Path) -> None:
    """The dead hand acts for somebody who is not there. In a real match a model answered "Do not fire yet" 18 seconds after the hand had struck
    and four minutes before the first missile could leave, and nothing took the strike back."""
    cockpit, _, path = struck(tmp_path)
    cockpit.heard()
    orders = cockpit.autopilot.doctrine
    assert (orders.release, orders.dead_hand) == ("hold", "armed") and cockpit.autopilot.dead_hand_fired is None
    told = cockpit.take_notes()
    assert len(told) == 2 and "the dead hand struck in your place" in told[0] and "Your own orders are in force again" in told[1]
    assert [entry["by"] for entry in logbook.read(path) if entry["kind"] == "order"] == ["commander", "dead hand", "commander, back"]
    assert [entry.get("text") for entry in logbook.read(path)][-2:] == told, "and the logbook has what he was told"
    cockpit.heard()
    assert cockpit.take_notes() == [] and len([entry for entry in logbook.read(path) if entry["kind"] == "order"]) == 3, "once"


def test_an_order_after_the_strike_is_laid_on_his_own_orders_and_not_on_those_of_the_dead_hand(tmp_path: Path) -> None:
    cockpit, _, path = struck(tmp_path)
    answer = cockpit.command({"aim": "cities"})
    orders = cockpit.autopilot.doctrine
    assert (orders.release, orders.aim, orders.dead_hand) == ("hold", "cities", "armed")
    assert "Nuclear weapons: not until this order is changed." in answer
    assert [entry["by"] for entry in logbook.read(path) if entry["kind"] == "order"] == ["commander", "dead hand", "commander, back", "commander"]
    assert any("Your own orders are in force again" in text for text in cockpit.take_notes())


def test_the_strike_goes_on_when_the_commander_comes_back_and_says_so(tmp_path: Path) -> None:
    cockpit, _, _ = struck(tmp_path)
    cockpit.command({"release": "at_once"})
    orders = cockpit.autopilot.doctrine
    assert (orders.release, orders.dead_hand) == ("at_once", "armed") and cockpit.autopilot.dead_hand_fired is None


def test_whoever_looks_through_a_tool_after_the_strike_is_back_as_well(tmp_path: Path) -> None:
    """Any tool call says that the commander is there, also one that only looks."""
    cockpit, _, _ = struck(tmp_path)
    look = next(tool for tool in cockpit.tools() if tool.name == "situation")
    try:
        look.call({})
    except Exception:           # noqa: BLE001 - the stand-in of this file is too small for a whole report, and the report is not what is tested
        pass
    assert cockpit.autopilot.dead_hand_fired is None and cockpit.autopilot.doctrine.release == "hold"


def test_a_seat_that_somebody_leads_says_so_to_the_rules_of_every_match(tmp_path: Path) -> None:
    """So that they wait with building until he has said whom to turn to (the moment `before_placing`)."""
    cockpit, _, _ = seat(tmp_path)
    assert cockpit.led is False and cockpit.autopilot.commanded is False
    cockpit.led = True
    assert cockpit.autopilot.commanded is True
    cockpit._renew()
    cockpit.board.refresh()
    assert cockpit.autopilot.commanded is True, "the next match has an autopilot of its own"


def test_the_strike_of_the_dead_hand_is_a_line_of_its_own_kind(tmp_path: Path) -> None:
    cockpit, _, path = seat(tmp_path)
    assert cockpit.logbook is not None
    cockpit.logbook.acts(cockpit.board, ["DEAD HAND: nothing heard from the commander for 6 minutes, and 2 of our cities are hit.", "1 missile ordered."])
    assert kinds(path) == ["match", "dead_hand", "act"]


def test_a_bare_look_at_the_orders_says_that_somebody_is_there(tmp_path: Path) -> None:
    import os

    file = tmp_path / "orders.json"
    stamp = cli._save_orders(Doctrine(dead_hand="armed"), file)
    os.utime(file, ns=(stamp + 5_000_000_000, stamp + 5_000_000_000))      # What `defcon orders` without a change does, a little later
    now, new = cli._orders_if_changed(file, stamp)
    assert now != stamp and new == Doctrine(dead_hand="armed")              # Read again, the same orders: the autopilot takes it as a sign of life


def test_a_seat_that_is_played_by_hand_is_handed_to_the_rules_when_the_hand_is_due(tmp_path: Path) -> None:
    """In mode `reflexes` nobody steps the autopilot. That is the very case the dead hand is for: a model that thinks, or is gone."""
    cockpit, game, _ = seat(tmp_path)
    cockpit.mode = "reflexes"
    cockpit.command({"release": "hold", "dead_hand": "armed"})
    cockpit.autopilot._land_hit = 150.0
    game.time = 300.0
    cockpit.tick()
    assert cockpit.mode == "reflexes"                       # 150 + 300 has not come
    game.time = 451.0
    cockpit.tick()
    assert cockpit.mode == "full" and cockpit.autopilot.dead_hand_fired == 451.0
    assert any("taken the seat" in text for _, text in cockpit.notes) and any(text.startswith("DEAD HAND") for _, text in cockpit.notes)
    assert len(game.said) == 1 and game.said[0].startswith("Dead hand:")         # Everybody is told, once
