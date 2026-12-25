"""The `defcon` command once more: which game client is meant, what the game hears of what was typed, what a script and a person hear of the game, and an autopilot
that somebody leads from another window."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterator

import pytest

from defcon_ai import cli, launcher, logbook, session
from defcon_ai import client as client_module
from defcon_ai.client import GameClient
from defcon_ai.doctrine import Doctrine
from defcon_ai.models import Event
from defcon_ai.tooling import ToolFailure
from defcon_testkit import defect
from defcon_testkit.record import command
from defcon_testkit.server import TapeServer
from defcon_testkit.world import Clock, RecordedClient, World

Serve = Callable[..., TapeServer]
Shell = Callable[..., "Printed"]


@dataclass
class Printed:
    code: int
    out: str
    err: str


@pytest.fixture
def home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Where the orders, the logbooks and the seats of these tests are kept."""
    monkeypatch.setenv("DEFCON_AI_HOME", str(tmp_path / "home"))
    return tmp_path / "home"


@pytest.fixture
def shell(capsys: pytest.CaptureFixture[str], clock: Clock, monkeypatch: pytest.MonkeyPatch, home: Path) -> Shell:
    """Runs a command in this process. `game`: the client that is named with --api. Without it nobody is named."""
    for module in (cli, client_module):
        monkeypatch.setattr(module, "time", clock)
    monkeypatch.setattr(session, "own_addresses", lambda: [])
    for name in ("DEFCON_API", "DEFCON_API_TOKEN", "DEFCON_PASSWORD"):
        monkeypatch.delenv(name, raising=False)

    def run(*words: str, game: TapeServer | None = None) -> Printed:
        capsys.readouterr()
        try:
            code = command([*words, *(["--api", game.address] if game else [])])
        except KeyboardInterrupt:                           # Or it would end the tests
            pytest.fail("Ctrl+C ended in a traceback")
        printed = capsys.readouterr()
        return Printed(code, printed.out, printed.err)

    return run


@pytest.fixture
def taken(home: Path) -> Iterator[Callable[[int], int]]:
    """Seats another program, which is really there, in the client at a port of this computer. Returns the number of its process."""
    with subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE) as program:

        def sit(port: int) -> int:
            seat = home / "seats" / f"owner-{port}.json"
            seat.parent.mkdir(parents=True, exist_ok=True)
            seat.write_text(json.dumps({"pid": program.pid, "born": 0, "program": "defcon-mcp"}), encoding="utf-8")
            return program.pid

        yield sit
        program.communicate(b"\n")


# ---------------------------------------------------------------------------------------------------------------------
# Which game client is meant


def test_the_client_that_is_named_is_the_one_that_is_meant(server: Serve, shell: Shell, monkeypatch: pytest.MonkeyPatch) -> None:
    usual, named = server("match", "defcon3_scouting"), server("lobby", "idle")
    monkeypatch.setenv("DEFCON_API", usual.address)
    assert shell("status", game=named).out.startswith("Not in a match.") and usual.seen == []
    assert "DEFCON 3" in shell("status").out


@pytest.fixture
def two_clients(server: Serve, taken: Callable[[int], int], monkeypatch: pytest.MonkeyPatch) -> tuple[TapeServer, TapeServer]:
    """Two that were started here. Another program plays in the first one, the second one is free. Nobody is at the usual port."""
    first, second = server("match", "defcon3_scouting"), server("lobby", "idle")
    monkeypatch.setattr(launcher, "running", lambda: [launcher.ClientInfo(os.getpid(), game.port, "", [], "", 0.0) for game in (first, second)])
    taken(first.port)
    return first, second


def test_a_command_does_not_go_to_a_client_in_which_another_program_plays(two_clients: tuple[TapeServer, TapeServer], shell: Shell) -> None:
    shell("speed", "1")
    assert two_clients[0].seen == []


@defect("cli.py:111-117", "with more than one client the usual port is taken, whoever plays there, and nobody looks for the client that is free, as the docstring says. Commands "
                          "without --api end up in the match of another program, or hear that no client answers and that they should start one")
def test_with_several_clients_a_command_goes_to_the_one_that_is_free(two_clients: tuple[TapeServer, TapeServer], shell: Shell) -> None:
    assert shell("status").out.startswith("Not in a match.") and two_clients[1].asked("status")


@defect("cli.py:432-435", "a seat is known by the port of its client alone. While somebody plays in the client at port 5030 of this computer, an autopilot for port 5030 of another "
                          "one is refused", raises=ToolFailure)
def test_a_client_on_another_computer_is_not_the_one_that_is_taken_here(taken: Callable[[int], int], clock: Clock) -> None:
    """`launcher.connect_or_start` tells them apart: of a client on another computer we know nothing."""
    far = RecordedClient(World.at("match", "finished"))
    far.host, far.port = "100.64.0.7", 5030
    taken(5030)
    commands = cli.Commands(cli.build_parser().parse_args(["autopilot", "--api", "100.64.0.7:5030"]), cli.Printer(False, "never"))
    commands._client = far
    assert commands.autopilot() == 0


# ---------------------------------------------------------------------------------------------------------------------
# What the game hears


TYPED: list[tuple[str, str, str, list[dict[str, Any]]]] = [
    ("lobby", "ready", "ready", [{"on": True}]),
    ("lobby", "ready --off", "ready", [{"on": False}]),
    ("lobby", "lobby --name Guest", "ready", []),
    ("lobby", "lobby --ready", "ready", [{"on": True}]),
    ("lobby", "host --game-name Friday --option SlowestSpeed=0", "host", [{"name": "Friday", "password": "sesame", "options": {"SlowestSpeed": 0}}]),
    ("lobby", "join 10.0.0.7:5011", "join", [{"host": "10.0.0.7", "port": 5011, "password": "sesame"}]),
    ("defcon3_scouting", "chat --to t1 Duck and cover", "chat", [{"text": "Duck and cover", "to": 1}]),
    ("defcon5_empty", "place silo --near -3.7,40.4", "can_place", [{"type": "silo", "lon": -3.7, "lat": 40.4}]),
]


@pytest.mark.parametrize("moment, typed, method, heard", TYPED, ids=[typed for _, typed, *_ in TYPED])
def test_the_game_hears_what_was_typed(server: Serve, shell: Shell, monkeypatch: pytest.MonkeyPatch, moment: str, typed: str, method: str, heard: list[dict[str, Any]]) -> None:
    """A word that is for one player only, a match that is private, somebody who is not ready any more: whatever gets lost on the way is not noticed at the shell."""
    monkeypatch.setenv("DEFCON_PASSWORD", "sesame")
    game = server("match", moment, obliging=True)
    for order in ("ready", "set_name", "host", "join", "chat"):
        game.answers[order] = lambda params: {"result": {}}
    game.answers["suggest_placement"] = lambda params: {"result": {"places": [{"lon": -4.0, "lat": 40.0}]}}
    game.answers["can_place"] = lambda params: {"result": {"ok": True}}
    assert shell(*typed.split(), game=game).code == 0
    assert game.asked(method) == heard


def attacks(game: TapeServer) -> list[tuple[int, int]]:
    """The missiles that were ordered so far: who fires, and at what."""
    orders = [order for params in game.asked("batch") for order in params["orders"] if order["method"] == "attack" and "target" in order["params"]]
    return [(order["params"]["id"], order["params"]["target"]) for order in orders]


def test_only_those_fire_who_were_named(server: Serve, shell: Shell) -> None:
    """At New York, which is city 1."""
    game = server("match", "defcon1_begins", obliging=True)
    assert shell("launch", "New York", "--from", "u26", "--count", "3", game=game).code == 0
    assert attacks(game) == [(26, 100001)] * 3


@defect("cli.py:167-176, session.py:88-97", "the match is opened before anybody looks whether there is such a territory. It is left behind with nobody in it who is ready, and the next "
                                            "try, with the right word, hears that there is a match already")
def test_a_wrong_word_opens_no_match(server: Serve, shell: Shell) -> None:
    game = server("lobby", "lobby")
    game.answers["host"] = lambda params: {"result": {"port": 5010}}
    printed = shell("host", "--territory", "atlantis", game=game)
    assert printed.code == 1 and 'There is no territory "atlantis"' in printed.err
    assert not game.asked("host") or game.asked("leave")


# ---------------------------------------------------------------------------------------------------------------------
# What a script hears


@pytest.mark.parametrize("words, method, answer, code", [
    (["wait", "--until", "defcon"], "wait", {"reason": "event", "time": 1200.0, "events": [], "last": 170}, 0),
    (["wait", "--until", "defcon"], "wait", {"reason": "timeout", "time": 900.0, "events": [], "last": 169}, 1),
    (["order", "all silos", "cancel"], "batch", {"results": [{}] * 6}, 0),
    (["order", "all silos", "cancel"], "batch", {"results": [{}] * 5 + [{"error": {"code": "no_such_unit", "message": "That one is gone."}}]}, 1),
], ids=["it has come", "it has not come", "all of them", "all but one"])
def test_a_script_hears_whether_it_has_worked(server: Serve, shell: Shell, words: list[str], method: str, answer: dict[str, Any], code: int) -> None:
    """`defcon wait --until defcon && defcon launch ...`"""
    game = server("match", "defcon3_scouting")
    game.answers[method] = lambda params: {"result": answer}
    printed = shell("--json", *words, game=game)
    assert printed.code == code, printed.err
    assert json.loads(printed.out).get("trouble", False) is (code == 1 and method == "batch")


@defect("cli.py:952-954", "a wrong address is answered with a bare text, also with --json. The first lines of the module and the README promise {\"error\": {\"code\", \"message\"}} "
                          "for every error", raises=ValueError)
def test_errors_are_json_where_json_was_asked_for(shell: Shell) -> None:
    printed = shell("--json", "status", "--api", "localhost:http")
    assert printed.code == 2 and "is not a port number" in json.loads(printed.err)["error"]["message"]


@defect("cli.py:933-954", "nothing prepares the output for letters that the code page of a file does not have, as defcon-player does it. The first name or chat line with such a "
                          "letter ends `defcon watch` and `defcon autopilot` in the middle of the match, and that as wrong usage")
def test_a_foreign_letter_does_not_end_a_command(server: Serve, home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """`defcon status > file` on a Windows computer in Russia, and one of the players has an accent in his name."""
    game = server("match", "defcon3_fighting")
    status = game.world.result("status")
    status["teams"][1]["name"] = "Guést"
    game.answers["status"] = lambda params: {"result": status}
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(io.BytesIO(), encoding="cp1251"))
    assert command(["status", "--api", game.address]) == 0


# ---------------------------------------------------------------------------------------------------------------------
# What a person reads


def test_a_match_that_is_out_of_sync_is_said_to_be(server: Serve, shell: Shell) -> None:
    game = server("match", "victory_timer")
    status = game.world.result("status")
    game.answers["status"] = lambda params: {"result": status}
    assert "OUT OF SYNC" not in shell("status", game=game).out
    status["connection"]["in_sync"] = False
    assert "OUT OF SYNC with the server" in shell("status", game=game).out


def test_an_enemy_on_the_radar_is_told_from_a_memory(server: Serve, shell: Shell) -> None:
    """Two battleships of one fleet: the first was last seen 42 seconds ago, the second one is on the radar."""
    lines = {line.split()[0]: line for line in shell("enemies", "battleship", game=server("match", "defcon3_scouting")).out.splitlines()}
    assert "42 s ago" in lines["e101"] and "on radar" in lines["e102"]


@defect("cli.py:299-311, 859", "the kind of unit is not checked, as it is for `defcon units`. With a word that is none, such as the plural, every enemy is left out, and the answer is "
                               "that nothing was found yet")
def test_a_kind_of_enemy_that_does_not_exist_is_not_said_to_be_unknown(server: Serve, shell: Shell) -> None:
    """Four enemy silos are known at this moment."""
    assert "Nothing found yet" not in shell("enemies", "silos", game=server("match", "defcon3_fighting")).out


@defect("cli.py:317-319, 861", "our own team is only found as \"me\". Its number and its name are looked for among the others, although the help names both. For the host of a "
                               "match, who is t0, the very example of the help is refused: There is no other team t0")
def test_our_own_cities_are_found_by_our_number_too(server: Serve, shell: Shell) -> None:
    game = server("match", "defcon3_scouting")
    assert shell("cities", "t0", game=game).out == shell("cities", "me", game=game).out


def test_only_who_has_nothing_to_do_is_idle(server: Serve, shell: Shell) -> None:
    """In the middle of the first strike 32 of 50 units wait for orders. Eleven fire, and seven are getting ready without having any yet."""
    game = server("match", "defcon1_strike")
    everybody, idle = (json.loads(shell("--json", "units", *words, game=game).out)["units"] for words in ([], ["--idle"]))
    assert (len(everybody), len(idle)) == (50, 32)
    assert not {37, 39, 49, 50, 375} & {unit["id"] for unit in idle}


def test_matches_that_can_be_joined_are_told_from_those_that_run(server: Serve, shell: Shell) -> None:
    early = {"name": "Early", "host": "10.0.0.7", "port": 5010, "teams": 1, "max_teams": 4, "in_progress": False, "password": False, "version": "1.6"}
    late = {**early, "name": "Late", "host": "10.0.0.8", "teams": 4, "in_progress": True}
    game = server("lobby", "idle")
    game.answers["find_games"] = lambda params: {"result": {"games": [early, late]}}
    rows = [line.split() for line in shell("games", game=game).out.splitlines()[1:]]
    assert rows == [["Early", "10.0.0.7:5010", "1/4", "lobby", "1.6"], ["Late", "10.0.0.8:5010", "4/4", "running", "1.6"]]


# ---------------------------------------------------------------------------------------------------------------------
# Watching


def test_the_history_is_what_happened_last(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """The first launch of the war is number 424 of the 449 things that have happened, and came from a submarine at 27 west, 27 north."""
    client = RecordedClient(World.at("match", "defcon1_strike"))
    monkeypatch.setattr(client, "subscribe", lambda: None)
    monkeypatch.setattr(client, "iter_events", lambda: iter([Event(event="finished", time=1854.0)]))

    def told(history: int) -> list[str]:
        commands = cli.Commands(cli.build_parser().parse_args(["watch", "--history", str(history), "--only", "launch"]), cli.Printer(False, "never"))
        commands._client = client
        assert commands.watch() == 0
        return capsys.readouterr().out.splitlines()

    assert told(25) == ["Watching. Ctrl+C ends this, the match goes on."]
    assert told(26) == ["00:30:21 Player 2 launches missiles from Mid-Atlantic", "Watching. Ctrl+C ends this, the match goes on."]


@defect("cli.py:381-393", "the past is asked for after the subscription, so that what happens in between is in both, and is told twice")
def test_an_event_between_the_past_and_the_present_is_told_once(server: Serve, shell: Shell, monkeypatch: pytest.MonkeyPatch) -> None:
    game = server("match", "defcon3_fighting")
    game.answers["subscribe"] = lambda params: (game.happen(1), {"result": {}})[1]
    listen = GameClient.iter_events

    def one_event(client: GameClient) -> Iterator[Event]:
        yield next(listen(client))

    monkeypatch.setattr(GameClient, "iter_events", one_event)
    told = [json.loads(line)["seq"] for line in shell("--json", "watch", "--history", "3", game=game).out.splitlines()]
    assert told[-1] == game.happened()[-1]["seq"] and len(told) == len(set(told)), told


# ---------------------------------------------------------------------------------------------------------------------
# The autopilot at a shell


class Story(Clock):
    """The clock of `defcon autopilot`. It sleeps between two looks at the board, and each time the next thing of the story happens."""

    def __init__(self, *chapters: Callable[[], object]) -> None:
        super().__init__()
        self.chapters = list(chapters)

    def sleep(self, seconds: float) -> None:
        super().sleep(seconds)
        assert self.chapters, "the story is over, and the autopilot plays on"
        self.chapters.pop(0)()


def stop() -> None:
    """Somebody presses Ctrl+C."""
    raise KeyboardInterrupt


class Evening:
    """A match in which every order is accepted, and an autopilot that plays it from a shell. It begins with DEFCON 1."""

    def __init__(self, server: Serve, shell: Shell, monkeypatch: pytest.MonkeyPatch, home: Path) -> None:
        self.game, self._shell, self._monkeypatch, self._home = server("match", "defcon1_begins", obliging=True), shell, monkeypatch, home
        self.at("defcon1_begins")

    def at(self, moment: str) -> None:
        self.game.show(World.at("match", moment, obliging=True).put_to_sea())

    def file(self, name: str) -> Path:
        """Of the seat at this game client: orders-{}.json, logbook-{}.jsonl"""
        return self._home / "seats" / name.format(self.game.port)

    def orders(self, *words: str) -> Printed:
        return self._shell("orders", *words, game=self.game)

    def autopilot(self, *words: str, then: tuple[Callable[[], object], ...] = ()) -> Printed:
        """Plays until the match is over. `then`: what happens meanwhile, each after one more look at the board."""
        self._monkeypatch.setattr(cli, "time", Story(*then, lambda: self.game.show(World.at("match", "finished"))))
        return self._shell("autopilot", *words, game=self.game)


@pytest.fixture
def evening(server: Serve, shell: Shell, monkeypatch: pytest.MonkeyPatch, home: Path) -> Evening:
    return Evening(server, shell, monkeypatch, home)


@pytest.mark.parametrize("words, fires", [([], True), (["--fierceness", "0"], False), (["--fierceness", "0", "--order", "fleets=home"], False)],
                         ids=["as usual", "fierceness 0", "fierceness 0 and an order"])
def test_the_autopilot_is_as_fierce_as_it_was_asked_to_be(evening: Evening, words: list[str], fires: bool) -> None:
    """Nobody has fired yet."""
    printed = evening.autopilot(*words)
    assert bool(attacks(evening.game)) is fires
    assert ("Nuclear weapons: when an enemy has fired one." in printed.out) is not fires
    assert "low on fuel: u340 sent home" in printed.out, "it has the reflexes, too"
    assert printed.code == 0 and printed.out.count("WINNER") == 1


def test_two_do_not_play_in_one_seat(evening: Evening, taken: Callable[[int], int]) -> None:
    process = taken(evening.game.port)
    printed = evening.autopilot()
    assert printed.code == 1 and f"defcon-mcp (process {process}) plays at the game client on port {evening.game.port} already" in printed.err
    assert evening.game.world.orders() == [] and not evening.file("orders-{}.json").exists()


@pytest.mark.parametrize("typed, fires, strikes", [(None, True, True), ([], False, False), (["fleets=home"], False, False), (["--clear"], True, False)],
                         ids=["nobody types", "a look at the orders", "a new order", "all orders taken back"])
def test_the_dead_hand_waits_for_whoever_types(evening: Evening, typed: list[str] | None, fires: bool, strikes: bool) -> None:
    """Somebody holds his fire and has armed the dead hand. Twenty of his cities are hit, and eighteen minutes later it would strike. Whether he only looks at his
    orders in another window or changes them: he is there."""

    def much_later() -> None:
        evening.at("defcon1_late")
        if typed is not None:
            assert command(["orders", *typed, "--api", evening.game.address]) == 0

    printed = evening.autopilot("--order", "release=hold", "--order", "dead_hand=armed", then=(much_later,))
    assert bool(attacks(evening.game)) is fires
    assert ("DEAD HAND: nothing heard from the commander for 18 minutes, and 20 of our cities are hit." in printed.out) is strikes
    book = logbook.read(evening.file("logbook-{}.jsonl"))
    assert [entry["by"] for entry in book if entry["kind"] == "order"] == ["person", *(["dead hand"] if strikes else ["person"] if typed else [])]
    assert sum(entry["kind"] == "dead_hand" for entry in book) == strikes and any(entry["kind"] == "act" for entry in book)


@pytest.mark.parametrize("words", [["watch"], ["autopilot"]], ids=" ".join)
def test_ctrl_c_ends_it_without_a_fuss(evening: Evening, shell: Shell, monkeypatch: pytest.MonkeyPatch, words: list[str]) -> None:
    monkeypatch.setattr(GameClient, "iter_events", lambda self: stop())
    monkeypatch.setattr(cli, "time", Story(stop))
    printed = shell(*words, game=evening.game)
    assert (printed.code, printed.err) == (130, "\n") and launcher.sitter(evening.game.port) is None


@defect("cli.py:463-491", "the mark that an autopilot plays is only taken away when the match is over, not when somebody stops it, which is the usual way. For half a minute `defcon "
                          "orders` does not say that nobody follows the orders any more, and with --json it says that somebody does")
def test_an_autopilot_that_was_stopped_follows_no_orders(evening: Evening) -> None:
    assert evening.autopilot(then=(stop,)).code == 130
    assert "No autopilot plays in this seat now." in evening.orders("release=hold").out


@defect("cli.py:478-484", "the orders of the dead hand are written over whatever is in the file by then. Somebody who types release=hold while the strike is being ordered, which takes "
                          "seconds, reads that his order is in force, and it is never read")
def test_an_order_that_is_typed_while_the_dead_hand_strikes_is_not_lost(evening: Evening) -> None:
    file = evening.file("orders-{}.json")

    def everybody_hears_of_it(params: dict[str, Any]) -> dict[str, Any]:
        """The strike has just begun. That is when he types."""
        cli._save_orders(Doctrine.load(file).changed({"release": "hold"}), file)
        return {"result": {}}

    evening.game.answers["chat"] = everybody_hears_of_it
    printed = evening.autopilot("--order", "release=hold", "--order", "dead_hand=armed", then=(lambda: evening.at("defcon1_late"), lambda: None))
    assert "DEAD HAND: " in printed.out
    assert Doctrine.load(file).release == "hold"


@defect("cli.py:441-462, 494-500", "names in --order and --doctrine are not held against the match, as `defcon orders` does it. Whoever writes spare=t9 for t2 sees t2 burn")
def test_a_name_that_nobody_has_is_refused_at_the_start_too(evening: Evening) -> None:
    printed = evening.autopilot("--order", "spare=t9")
    assert printed.code == 1 and "I know nothing called t9" in printed.err


@defect("cli.py:520-524", "all names that are in force are looked up again with every order, also those that the order does not touch. Once a building that was named has been "
                          "destroyed, which is what it was named for, `defcon orders release=hold` is refused, and the autopilot goes on firing")
def test_a_target_that_is_destroyed_does_not_stand_in_the_way_of_orders_from_a_shell(evening: Evening) -> None:
    """The silo e32 of the recorded match is destroyed after 2569 seconds, by our missiles."""
    evening.at("defcon1_cities_hit")
    assert "First: e32 silo." in evening.orders("first=e32").out
    evening.at("defcon1_late")
    assert "Nuclear weapons: not until this order is changed." in evening.orders("release=hold").out


@defect("cli.py:444-462, logbook.py:82-94", "every start of the autopilot writes the line with which a match begins, also in the middle of one. `read(last_match=True)`, from which the "
                                            "album tells the match, then has nothing of what was ordered and done before")
def test_an_autopilot_that_is_started_again_goes_on_with_its_logbook(evening: Evening) -> None:
    evening.at("defcon4_sailing")
    evening.autopilot("--order", "release=hold", then=(stop,))
    evening.at("defcon1_begins")
    evening.autopilot()
    told = logbook.read(evening.file("logbook-{}.jsonl"), last_match=True)
    assert (told[0]["kind"], told[0]["time"]) == ("match", 385.5)


@defect("cli.py:454-455, 676-690", "orders cannot be written where nothing can be written (a disk that is full, a container that may only read), and that ends the autopilot with a "
                                   "traceback, at the start or when the dead hand strikes. The seat and the logbook do without", raises=OSError)
def test_the_autopilot_plays_also_where_nothing_can_be_written(evening: Evening, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    (tmp_path / "file").write_text("", encoding="utf-8")
    monkeypatch.setenv("DEFCON_AI_HOME", str(tmp_path / "file" / "is no folder"))
    assert evening.autopilot().code == 0 and attacks(evening.game)
