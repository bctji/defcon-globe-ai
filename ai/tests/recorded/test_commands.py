"""The `defcon` command against the real game: a whole session at a shell, played back over a real connection.

Every command was run once against the game while the tape was made. Here it is run again, and has to send the same orders, print what the
golden file says, and end with the same exit code.
"""

from __future__ import annotations

import json
import os
import re
from collections import Counter
from pathlib import Path
from typing import Any, Callable

import pytest

from defcon_ai import cli, launcher, session
from defcon_ai import client as client_module
from defcon_ai.eyes import image_size
from defcon_ai.toolbox import Toolbox
from defcon_ai.tooling import parameters
from defcon_testkit import defect
from defcon_testkit.golden import check_golden
from defcon_testkit.record import command
from defcon_testkit.server import TapeServer
from defcon_testkit.tape import Call, tape
from defcon_testkit.world import MOST_EVENTS, Clock, World

Shell = Callable[..., "Printed"]


class Printed:
    def __init__(self, code: int, out: str, err: str) -> None:
        self.code, self.out, self.err = code, out, err

    @property
    def json(self) -> Any:
        return json.loads(self.out)


@pytest.fixture
def shell(capsys: pytest.CaptureFixture[str], clock: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Shell:
    """Runs a command in this process, with nothing of this computer in what it prints."""
    for module in (cli, client_module):
        monkeypatch.setattr(module, "time", clock)
    monkeypatch.setattr(cli, "_terminal_width", lambda: 100)
    monkeypatch.setattr(session, "own_addresses", lambda: [("192.168.1.20", "local network")])
    monkeypatch.setattr(launcher, "typed", lambda command="defcon": command)            # On Windows it is `py -3.15 -m defcon_ai`, with whatever Python that is
    for name in ("DEFCON_API", "DEFCON_API_TOKEN", "DEFCON_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DEFCON_AI_HOME", str(tmp_path / "home"))        # Where the orders and the logbook of a seat are kept

    def run(game: TapeServer, *words: str) -> Printed:
        capsys.readouterr()
        code = command([*words, "--api", game.address])
        printed = capsys.readouterr()
        return Printed(code, printed.out, printed.err)

    return run


def line(call: Call) -> str:
    return " ".join(["$ defcon", *(word if re.fullmatch(r"[\w.,:=+-]+", word) else f"'{word}'" for word in call.what["words"])])


def complaint(text: str) -> str:
    """A line of the error output. Versions of Python differ in whether argparse puts the choices in quotes."""
    return "! " + (text.replace("'", "") if "invalid choice" in text else text)


def test_a_session_at_a_shell(server: Callable[..., TapeServer], shell: Shell) -> None:
    calls = tape("commands").calls
    game = server("commands", calls[0])
    story = []
    for call in calls:
        game.show(World.during("commands", call))
        printed = shell(game, *call.what["words"])
        assert not game.world.missing, f"{line(call)}: {game.world.missing}"
        parts = [line(call), printed.out.rstrip("\n"), *map(complaint, printed.err.splitlines()), f"[exit {printed.code}]" if printed.code else ""]
        story.append("\n".join(part for part in parts if part))
    check_golden("commands.txt", "\n\n".join(story).replace(game.address, "127.0.0.1:5030"))


def test_the_command_line_has_every_weapon_that_the_tool_has() -> None:
    strike = parameters(Toolbox.strike)["properties"]["weapons"]["enum"]
    assert {"mirv", "doomsday"} < set(strike)
    assert [cli.build_parser().parse_args(["strike", "t1", "--weapons", weapon]).weapons for weapon in strike] == strike


# ---------------------------------------------------------------------------------------------------------------------
# What programs rely on


@pytest.mark.parametrize("words", [["status"], ["units"], ["units", "silo"], ["enemies"], ["enemies", "radar"], ["cities"], ["cities", "me"], ["map"], ["map", "russia"], ["report"], ["targets", "silo", "--limit", "3"]],
                         ids=" ".join)
@pytest.mark.parametrize("moment", ["defcon5_empty", "defcon3_fighting", "defcon1_incoming", "finished"])
def test_every_look_prints_one_json_value(server: Callable[..., TapeServer], shell: Shell, words: list[str], moment: str) -> None:
    printed = shell(server("match", moment), "--json", *words)
    if words[0] == "targets" and moment in ("defcon5_empty", "finished"):
        assert printed.code == 1 and set(json.loads(printed.err)) == {"error"}
        return
    assert printed.code == 0, printed.err
    assert printed.out.count("\n") == 1 and printed.err == ""
    assert isinstance(printed.json, dict)


def test_json_is_what_the_game_said(server: Callable[..., TapeServer], shell: Shell) -> None:
    """Fields that this version does not know go through all the same."""
    game = server("match", "defcon1_strike")
    state = game.world.result("state")
    assert shell(game, "--json", "units").json["units"] == state["units"]
    assert shell(game, "--json", "enemies").json["enemies"] == state["enemies"]
    assert shell(game, "--json", "status").json == game.world.result("status")
    assert shell(game, "--json", "api", "state", 'sections=["earth"]').json == {name: state.get(name, value) for name, value in game.world.result("state", sections=["earth"]).items()}


@pytest.mark.parametrize("words, code, complaint", [
    (["units"], 1, "There is no match running, the phase is idle."),
    (["cities"], 1, "There is no match running, the phase is idle."),
    (["place", "silo"], 1, "You are not in a match."),
    (["api", "nonsense"], 1, "There is no method 'nonsense'."),
    (["api", "status", "phase"], 1, "phase is not NAME=VALUE."),
    (["map", "atlantis"], 2, "invalid choice"),
    (["speed", "3"], 2, "invalid choice"),
    ([], 2, "the following arguments are required: COMMAND"),
])
def test_exit_codes(server: Callable[..., TapeServer], shell: Shell, words: list[str], code: int, complaint: str) -> None:
    printed = shell(server("lobby", "idle"), *words)
    assert (printed.code, printed.out) == (code, "")
    assert complaint in printed.err


def test_no_game_client_is_exit_code_3(server: Callable[..., TapeServer], shell: Shell) -> None:
    game = server()
    game.refuse()
    printed = shell(game, "status")
    assert printed.code == 3 and "No DEFCON client answers" in printed.err
    assert json.loads(shell(game, "--json", "status").err)["error"]["code"] == "not_reachable"


def test_a_wrong_address_is_wrong_usage(capsys: pytest.CaptureFixture[str]) -> None:
    assert command(["status", "--api", "localhost:http"]) == 2
    assert '"http" is not a port number.' in capsys.readouterr().err


def test_a_token_that_is_missing(server: Callable[..., TapeServer], shell: Shell, monkeypatch: pytest.MonkeyPatch) -> None:
    game = server(token="sesame")
    printed = shell(game, "status")
    assert printed.code == 1 and "Set DEFCON_API_TOKEN to the token of the client." in printed.err
    monkeypatch.setenv("DEFCON_API_TOKEN", "sesame")
    assert shell(game, "status").code == 0


def test_positions_west_of_greenwich_are_no_options(server: Callable[..., TapeServer], shell: Shell) -> None:
    """argparse would take "-40,40" for an option."""
    game = server("match", "defcon4_sailing")
    game.answers["move_fleet"] = lambda params: {"result": {}}
    printed = shell(game, "move", "f0", "-40,40")
    assert game.asked("can_move_fleet") == [{"fleet": 0, "lon": -40.0, "lat": 40.0}], printed.err


# ---------------------------------------------------------------------------------------------------------------------
# Watching


def first_match() -> list[dict[str, Any]]:
    everything = tape("match").events
    return everything[:next(index for index, event in enumerate(everything) if event["event"] == "finished") + 1]


def test_watching_a_match_to_its_end(server: Callable[..., TapeServer], shell: Shell) -> None:
    """Every event of a real match, as `defcon watch` prints it."""
    everything = first_match()[-MOST_EVENTS:]                       # The game remembers no more
    game = server("match", "finished", events=everything)
    game.answers["subscribe"] = lambda params: (game.happen(len(everything)), {"result": {}})[1]        # All of it happens as soon as somebody listens
    printed = shell(game, "watch")
    assert printed.code == 0
    title, *lines = printed.out.splitlines()
    assert title.startswith("Watching. Ctrl+C ends this")
    assert len(lines) == len(everything), "one line for every event"
    seen: Counter[tuple[Any, ...]] = Counter()
    shown = []
    for event, text in zip(everything, lines):                      # Two of each kind are enough to read
        data = event["data"]
        seen[kind := (event["event"], data.get("type"), data.get("reason"), data.get("by"), data.get("team") == 0, "fleet" in data, "landed_on" in data)] += 1
        if seen[kind] <= 2:
            shown.append(text)
    check_golden("watch.txt", "\n".join(shown))


def test_watching_only_some_events_as_json(server: Callable[..., TapeServer], shell: Shell) -> None:
    chosen = [event for index, event in enumerate(first_match()) if index < 500 or event["event"] in ("defcon", "victory_timer", "finished")]
    everything = [{**event, "seq": number} for number, event in enumerate(chosen, 1)]
    game = server("match", "finished", events=everything)
    game.answers["subscribe"] = lambda params: (game.happen(len(everything)), {"result": {}})[1]
    printed = shell(game, "--json", "watch", "--only", "defcon", "victory_timer", "finished")
    lines = [json.loads(text) for text in printed.out.splitlines()]
    assert [entry["event"] for entry in lines] == ["defcon"] * 4 + ["victory_timer", "finished"]
    assert all(entry in everything for entry in lines)


# ---------------------------------------------------------------------------------------------------------------------
# Playing by orders


class Story(Clock):
    """The clock of `defcon autopilot`. It sleeps between two looks at the board, and each time the next thing of the story happens."""

    def __init__(self, *chapters: Callable[[], object]) -> None:
        super().__init__()
        self.chapters = list(chapters)

    def sleep(self, seconds: float) -> None:
        super().sleep(seconds)
        assert self.chapters, "the story is over, and the autopilot plays on"
        self.chapters.pop(0)()


def test_orders_from_another_window_arrive_while_the_autopilot_plays(server: Callable[..., TapeServer], shell: Shell, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """In one window `defcon autopilot` plays and holds its fire. In another one somebody types `defcon orders`, and it strikes at whom he names."""
    game = server("match", "defcon1_begins", obliging=True)
    game.world.put_to_sea()
    windows: list[str] = []

    def type_orders(*words: str) -> None:
        windows.append(capsys.readouterr().out)
        assert command(["orders", *words, "--api", game.address]) == 0
        windows.append(f"(in another window) $ defcon orders {' '.join(words)}\n{capsys.readouterr().out}")

    def go_on(moment: str) -> None:
        assert not game.world.missing, game.world.missing
        game.show(World.at("match", moment, obliging=True).put_to_sea())

    monkeypatch.setattr(cli, "time", Story(
        lambda: go_on("defcon1_strike"),                # Twenty seconds later, and still nothing is fired
        lambda: type_orders("release=at_once", "spare=t2", "mirv=never"),
        lambda: go_on("defcon1_cities_hit"),            # The orders are read at the next look, and carried out as soon as the next strike is due
        lambda: go_on("finished")))
    code = command(["autopilot", "--order", "release=hold", "--order", "fighters=stay", "--order", "bombers=stay", "--api", game.address])
    windows.append(capsys.readouterr().out)
    assert code == 0

    check_golden("autopilot.txt", "\n".join(text.rstrip("\n") for text in windows).replace(game.address, "127.0.0.1:5030"))
    before, typed, after = "".join(windows[:1]), windows[1], windows[2]
    assert "missiles" not in before.replace("Nuclear weapons", ""), "it holds its fire"
    assert "Do not fire at: t2 Player 2." in typed
    assert "New orders. Nuclear weapons: as soon as DEFCON 1 allows it." in after and "missiles (launch) ordered" in after
    shots = [order["params"]["target"] for params in game.asked("batch") for order in params["orders"] if order["method"] == "attack" and "target" in order["params"]]
    owners = {city["id"]: city["team"] for city in World.at("match", "defcon1_cities_hit").result("state")["cities"]}
    assert shots and {owners.get(shot, 1) for shot in shots} == {1}

    home = Path(os.environ["DEFCON_AI_HOME"]) / "seats"
    book = [json.loads(text) for text in (home / f"logbook-{game.port}.jsonl").read_text("utf-8").splitlines()]
    assert [entry["kind"] for entry in book if entry["kind"] != "act"] == ["match", "order", "order"]
    assert [entry["by"] for entry in book if entry["kind"] == "order"] == ["person", "person"]
    assert json.loads((home / f"orders-{game.port}.json").read_text("utf-8"))["spare"] == ["t2"], "what holds now is in the file"


def test_orders_that_were_typed_before_the_autopilot_plays_hold(server: Callable[..., TapeServer], shell: Shell, monkeypatch: pytest.MonkeyPatch) -> None:
    game = server("match", "defcon1_begins", obliging=True)
    game.world.put_to_sea()
    assert "Nuclear weapons: not until this order is changed." in shell(game, "orders", "release=hold").out
    monkeypatch.setattr(cli, "time", Story(lambda: game.show(World.at("match", "finished"))))
    played = shell(game, "autopilot")
    assert not [order for params in game.asked("batch") for order in params["orders"] if order["method"] == "attack" and "target" in order["params"]], played.out
    assert "The orders that were given earlier in this match hold." in played.out


class Evening:
    """Several matches in the same seat, one after the other, and the commands that somebody types meanwhile."""

    def __init__(self, server: Callable[..., TapeServer], shell: Shell, monkeypatch: pytest.MonkeyPatch) -> None:
        self.game = server("match", "defcon3_scouting")
        self._shell, self._monkeypatch = shell, monkeypatch

    def go_on(self, source: str, moment: str, events: list[dict[str, Any]] | None = None) -> None:
        world = World.at(source, moment, obliging=True)
        self.game.show(world.put_to_sea() if world.result("status")["phase"] == "playing" else world, events)

    def orders(self, *words: str) -> str:
        return self._shell(self.game, "orders", *words).out

    def autopilot(self) -> str:
        """What `defcon autopilot` says before its first step: whether it takes over the earlier orders, and which orders hold."""
        now = self.game.world
        self._monkeypatch.setattr(cli, "time", Story(lambda: self.game.show(World.at("match", "finished"))))
        said = self._shell(self.game, "autopilot").out.split("Everything")[0]
        self.game.show(now)
        return said


@pytest.fixture
def evening(server: Callable[..., TapeServer], shell: Shell, monkeypatch: pytest.MonkeyPatch) -> Evening:
    return Evening(server, shell, monkeypatch)


HOLD = "Nuclear weapons: not until this order is changed."


def test_orders_of_this_match_hold_whenever_the_autopilot_begins(evening: Evening) -> None:
    evening.go_on("match", "defcon5_placed")
    evening.orders("release=hold")
    for moment in ("defcon3_scouting", "defcon1_begins"):       # Started, stopped, and started again
        evening.go_on("match", moment)
        assert HOLD in evening.autopilot()


@pytest.mark.parametrize("why", ["other sides", "an earlier clock", "yesterday"])
def test_orders_of_another_match_do_not_come_back(evening: Evening, why: str) -> None:
    evening.go_on("match", "defcon3_scouting")
    evening.orders("release=hold")
    evening.go_on(*{"other sides": ("russia", "defcon3_fighting"), "an earlier clock": ("match", "defcon4_sailing"), "yesterday": ("match", "defcon3_fighting")}[why])
    if why == "yesterday":
        mark = Path(os.environ["DEFCON_AI_HOME"]) / "seats" / f"orders-{evening.game.port}.json.match"
        written = json.loads(mark.read_text("utf-8"))
        mark.write_text(json.dumps({**written, "written": written["written"] - 24 * 3600}), encoding="utf-8")
    said = evening.autopilot()
    assert "ORDERS IN FORCE" in said and HOLD not in said and "earlier in this match" not in said


def test_orders_that_are_typed_in_the_lobby_hold(evening: Evening) -> None:
    evening.go_on("match", "lobby")
    assert "One that is started in this match takes these orders over" in evening.orders("release=hold")
    evening.go_on("match", "defcon5_empty")
    assert HOLD in evening.autopilot()


def test_a_rematch_begins_without_the_orders_of_the_last_match(evening: Evening) -> None:
    """The same people, the same territories, an hour later. The game client goes on counting its events, so it can be known that this is another match."""
    evening.go_on("match", "defcon5_placed")
    evening.orders("release=hold", "first=c1")
    first = tape("match").events
    over = next(index for index, event in enumerate(first) if event["event"] == "finished") + 1
    between = [{"event": "phase", "seq": over + 1, "time": 0.0, "data": {"phase": "idle"}}]
    again = [{**event, "seq": event["seq"] + over + 1} for event in first[:World.at("match", "defcon3_scouting").result("events", limit=1)["newest"]]]
    evening.go_on("match", "defcon3_scouting", first[:over] + between + again)
    evening.game.happen(over + 1 + len(again))
    assert HOLD not in evening.autopilot()


def test_orders_of_another_match_are_not_shown_as_in_force(evening: Evening) -> None:
    """Whoever reads "not until this order is changed" and then starts the autopilot sees his missiles fly."""
    evening.go_on("match", "defcon3_scouting")
    evening.orders("release=hold")
    evening.go_on("russia", "defcon3_fighting")
    assert (HOLD in evening.orders()) == (HOLD in evening.autopilot()), "what is shown is what holds"


# ---------------------------------------------------------------------------------------------------------------------
# Pictures


def test_a_picture_goes_into_a_file(server: Callable[..., TapeServer], shell: Shell, tmp_path: Path) -> None:
    game, file = server("pictures", "seeing"), tmp_path / "war.png"
    printed = shell(game, "--json", "look", "--size", "140x70", "--out", str(file))
    assert printed.code == 0, printed.err
    assert image_size(file.read_bytes()) == (140, 70)
    about = printed.json
    assert about["file"] == str(file) and about["bytes"] == file.stat().st_size and "data" not in about
    assert about["tokens"] == 5 * 3, "one for every patch of 28 by 28 pixels"
    assert {"id", "x", "y"} <= set(about["marks"][0])


@defect("cli.py:266 look", "what cannot be written (no such folder, no permission) ends in a traceback instead of a message", raises=FileNotFoundError, at="shell(server")
def test_a_picture_that_cannot_be_written(server: Callable[..., TapeServer], shell: Shell, tmp_path: Path) -> None:
    printed = shell(server("pictures", "seeing"), "look", "--size", "140x70", "--out", str(tmp_path / "nowhere" / "war.png"))
    assert printed.code == 1 and "war.png" in printed.err
