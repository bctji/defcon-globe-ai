"""What the logbook says to whoever reads it afterwards: the line of the match, by which an album finds its recording, the names and places of what was ordered, and
the times. And what is left of it when something went wrong."""

from __future__ import annotations

import errno
import json
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from defcon_ai import logbook
from defcon_ai.board import Board
from defcon_ai.client import GameClient
from defcon_ai.doctrine import Doctrine
from defcon_ai.logbook import Logbook
from defcon_ai.models import City, Enemy, Seat, State, Status, Team
from defcon_testkit import defect


def board(now: float = 100.0, me: int | None = 0) -> Board:
    """A match between two, with a city and a silo of the other side. It never connects: a logbook asks the game nothing."""
    board = Board(GameClient())
    seats = [Seat(id=0, name="Tester", kind="me" if me == 0 else "human", territories=["europe"]), Seat(id=1, name="Red Star", kind="cpu", territories=["russia", "south_asia"])]
    board.status = Status(phase="playing", team=me, spectator=me is None, time=now, teams=seats)
    board.state = State(time=now, teams=[Team(id=seat.id, name=seat.name) for seat in seats if seat.id != me], cities=[City(id=100031, name="Moscow", team=1, lon=37.6, lat=55.8)],
                        enemies=[Enemy(id=210, type="silo", team=1, lon=48.5, lat=53.2)])
    return board


def written(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


# ---------------------------------------------------------------------------------------------------------------------
# The line of the match


def test_the_line_of_a_match_has_all_that_its_story_needs(tmp_path: Path) -> None:
    """The recording does not say which lands a computer player has, nor under which orders the match began."""
    path = tmp_path / "home" / "seats" / "logbook-5030.jsonl"               # Neither folder is there
    book = Logbook(path, "/somewhere/replays")
    book.hand(board(12.04), "place", {"what": "silo"}, "Placed 6 silos.", Doctrine(release="when_attacked"))
    match, _ = written(path)
    assert book.trouble is None
    assert {name: match[name] for name in ("kind", "time", "phase", "me", "teams", "lands", "replays")} == {
        "kind": "match", "time": 12.0, "phase": "playing", "me": "t0", "teams": {"t0": "Tester", "t1": "Red Star"}, "lands": {"t0": ["europe"], "t1": ["russia", "south_asia"]},
        "replays": "/somewhere/replays"}
    assert Doctrine.of(match["orders"]) == Doctrine(release="when_attacked")


def test_who_only_watches_has_no_team(tmp_path: Path) -> None:
    path = tmp_path / "book.jsonl"
    Logbook(path).acts(board(me=None), ["Nothing."])
    match = written(path)[0]
    assert match["me"] is None and match["teams"] == {"t0": "Tester", "t1": "Red Star"}


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="Windows has one time zone for all programs")
def test_the_hour_is_that_of_greenwich(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The album looks for the recording that was made at that time. Nine hours off, it takes another match, or none."""
    monkeypatch.setenv("TZ", "Asia/Tokyo")
    time.tzset()
    try:
        Logbook(tmp_path / "book.jsonl").acts(board(), ["Silos defend."])
    finally:
        monkeypatch.undo()
        time.tzset()
    at = written(tmp_path / "book.jsonl")[0]["at"]
    assert at.endswith("Z") and abs(datetime.fromisoformat(at.replace("Z", "+00:00")).timestamp() - time.time()) < 600


# ---------------------------------------------------------------------------------------------------------------------
# Orders and deeds


def test_what_was_named_in_an_order_is_told_with_its_name_and_its_place(tmp_path: Path) -> None:
    path = tmp_path / "book.jsonl"
    Logbook(path).order(board(), {"first": ["e210"], "spare": ["c31"]}, Doctrine(first=["e210"], spare=["c31"]))
    order = written(path)[1]
    assert order["places"] == {"e210": {"name": "e210 silo", "lon": 48.5, "lat": 53.2}, "c31": {"name": "c31 Moscow", "lon": 37.6, "lat": 55.8}}
    assert order["words"] == {"first": "First: e210 silo.", "spare": "Do not fire at: c31 Moscow."}


def test_who_is_not_there_is_told_as_he_was_named(tmp_path: Path) -> None:
    """A silo that was destroyed, a team that is not in this match."""
    assert logbook.place(board(), "t7") is None and logbook.place(board(), "e77") is None
    path = tmp_path / "book.jsonl"
    Logbook(path).order(board(), {"first": ["e77", "t1"]}, Doctrine(first=["e77", "t1"]))
    order = written(path)[1]
    assert order["words"] == {"first": "First: e77, then t1 Red Star."} and order["places"] == {"t1": {"name": "t1 Red Star"}}


def test_a_step_that_took_a_minute_is_written_with_the_time_at_which_it_began(tmp_path: Path) -> None:
    """At 20 times the speed the board is a minute further when all orders are out. In the story the strike would come after the first hits."""
    path, later = tmp_path / "book.jsonl", board(1862.0)
    book = Logbook(path)
    book.order(later, {"release": "at_once"}, Doctrine(), "dead hand", at=1801.26)
    book.acts(later, ["DEAD HAND: nothing heard.", "32 missiles ordered."], at=1801.26)
    book.acts(later, ["Fleet f1 sails."])
    assert [(entry["kind"], entry["time"]) for entry in written(path)[1:]] == [("order", 1801.3), ("dead_hand", 1801.3), ("act", 1801.3), ("act", 1862.0)]


# ---------------------------------------------------------------------------------------------------------------------
# When something goes wrong


def test_a_trouble_that_is_over_is_not_told_any_more(tmp_path: Path) -> None:
    folder = tmp_path / "seats"
    folder.write_text("")                                                   # A file where the folder has to be
    book = Logbook(folder / "book.jsonl")
    book.acts(board(), ["Silos defend."])
    assert book.trouble and "book.jsonl" in book.trouble
    folder.unlink()
    book.acts(board(), ["Fleet f1 sails."])
    assert book.trouble is None and written(folder / "book.jsonl")[-1]["text"] == "Fleet f1 sails."


@defect("logbook.py:86-101", "the line of the match counts as written before it is. If that one time the disk is full or the folder is not there, the match has no line of its own for ever, and "
                             "`read(last_match=True)` gives its orders to the match before it")
def test_a_match_whose_first_line_could_not_be_written_gets_it_later(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "book.jsonl"
    book, opened = Logbook(path), Path.open
    book.acts(board(), ["The match before."])
    book.new_match()

    def full(*_: Any, **__: Any) -> Any:
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(Path, "open", full)
    book.acts(board(5.0), ["Placed 6 silos."])
    assert book.trouble and "No space left" in book.trouble
    monkeypatch.setattr(Path, "open", opened)
    book.acts(board(30.0), ["Fleet f1 sails."])
    assert [entry.get("text") for entry in logbook.read(path, last_match=True)] == [None, "Fleet f1 sails."]


def test_what_is_broken_is_left_out_and_the_rest_is_read(tmp_path: Path) -> None:
    """A computer that went down in the middle of a line, and the match went on afterwards."""
    path = tmp_path / "book.jsonl"
    path.write_text('{"kind": "match", "time": 1}\n{"kind": "act", "text": "Sil\n17\n"text"\n[]\nnull\n\n{"kind": "act", "text": "Fleet f1 sails."}\n', encoding="utf-8")
    assert logbook.read(path) == [{"kind": "match", "time": 1}, {"kind": "act", "text": "Fleet f1 sails."}]


@defect("logbook.py:124-127", "only what cannot be opened is forgiven. A line that was cut off in the middle of a letter that takes two bytes (a disk that was full, a name such as Zoë) is no UTF-8, and "
                              "`read` ends with a UnicodeDecodeError, and the album with it, although all lines before it are whole", raises=UnicodeDecodeError)
def test_a_line_that_ends_in_the_middle_of_a_letter_is_left_out(tmp_path: Path) -> None:
    path = tmp_path / "book.jsonl"
    path.write_bytes('{"kind": "match", "time": 1}\n{"kind": "act", "text": "Zoë'.encode()[:-1])
    assert logbook.read(path) == [{"kind": "match", "time": 1}]
