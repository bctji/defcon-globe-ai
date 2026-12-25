"""Whole matches of the arena without a game: what a match leaves in the file, who is ended with it, what is played when somebody goes on, and what the tables say.

The arena is the real one, from its command line to its tables, and so are the players: programs that really start and end. Only the game clients are none (`House`)."""

from __future__ import annotations

import calendar
import contextlib
import io
import json
import math
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Iterable, Iterator, Sequence

import pytest

from defcon_ai import arena, client, launcher, session
from defcon_ai.arena import DEALS, Arena, Match, Pilot, Setup, describe, read_results, summary, tell
from defcon_ai.client import GameClient
from defcon_ai.errors import RequestTimeout
from defcon_ai.launcher import ClientInfo, InUse
from defcon_ai.models import Hello, Status
from defcon_testkit import defect
from defcon_testkit.world import Clock

from .small_game import SmallGame

NO_PROCESS = 2 ** 30                # No system gives such a number


# ---------------------------------------------------------------------------------------------------------------------
# Matches without a game


class Time(Clock):
    """Nobody waits for real, neither for the second of a deal nor for a limit. Every thread has a time of its own: matches that run at once do not wait for each other."""

    patience = math.inf             # How late it may get before a test says that somebody waits for ever

    def __init__(self) -> None:
        self._own = threading.local()
        super().__init__()

    @property
    def now(self) -> float:
        return float(getattr(self._own, "now", 1000.0))

    @now.setter
    def now(self, value: float) -> None:
        self._own.now = value

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        super().sleep(seconds)
        assert self.now < self.patience, "the arena still waits"


class Stop(threading.Event):
    """What the arena waits for between two looks."""

    def __init__(self, clock: Time) -> None:
        super().__init__()
        self.clock = clock

    def wait(self, timeout: float | None = None) -> bool:
        self.clock.sleep(timeout or 0.0)
        return self.is_set()

    def really_wait(self) -> bool:
        return super().wait(30.0)


@dataclass
class Chair:
    """The place of a team. Without a program the computer plays it."""

    program: Program | None
    name: str = "Player"
    lands: list[str] = field(default_factory=list)
    ready: bool = False


class Table:
    """A match as the arena sees it: a lobby, a time that passes at the speed of the match, and an end with the points that the house gives. Nobody fights."""

    def __init__(self, house: House, name: str, options: dict[str, Any]) -> None:
        self.house, self.number, self.options = house, int(name.removeprefix("Arena ")), options
        self.chairs: list[Chair] = []
        self.began: float | None = None
        self.speed = 0.0

    @property
    def time(self) -> float:
        return 0.0 if self.began is None else min(self.house.length, (self.house.clock.now - self.began) * self.speed)

    @property
    def phase(self) -> str:
        return "lobby" if self.began is None else "playing" if self.time < self.house.length else "finished"

    def events(self) -> list[dict[str, Any]]:
        told = [{"event": kind, "time": 1900.0, "data": data} for kind, data in self.house.happens]
        if self.phase == "finished":
            points = self.house.points[:len(self.chairs)]
            scores = {str(id): score for id, score in enumerate(points)}
            told.append({"event": "finished", "time": self.time, "data": {"winner": points.index(max(points)), "draw": False, "scores": scores}})
        return [{**event, "seq": seq} for seq, event in enumerate(told, 1)]


class Program:
    """A game client that the arena has started, with those methods of the agent API that it uses."""

    def __init__(self, house: House, port: int, looks_on: bool) -> None:
        self.house, self.port, self.looks_on = house, port, looks_on
        self.table: Any = None

    @property
    def chair(self) -> Chair:
        found: Chair = next(chair for chair in self.table.chairs if chair.program is self)
        return found

    def host(self, name: str, max_teams: int, options: dict[str, Any]) -> dict[str, int]:
        port = self.port + arena.MATCH_PORTS
        self.table = self.house.tables[port] = Table(self.house, name, options)
        if not self.looks_on:
            self.table.chairs.append(Chair(self))
        return {"port": port}

    def join(self, host: str, port: int) -> None:
        self.table = self.house.tables[port]
        self.table.chairs.append(Chair(self))

    def options(self) -> list[dict[str, Any]]:
        return []

    def leave(self) -> None:
        self.chair.program, self.table = None, None

    def add_ai(self, count: int) -> None:
        self.table.chairs += [Chair(None, ready=True) for _ in range(count)]

    def set_name(self, name: str) -> None:
        self.chair.name = name

    def set_territory(self, territory: str, on: bool) -> None:
        self.chair.lands.append(territory)

    def ready(self, on: bool) -> None:
        self.chair.ready = on
        if all(chair.ready for chair in self.table.chairs):
            self.table.began = self.house.clock.now

    def set_speed(self, speed: int) -> None:
        self.table.speed = 0 if self.house.stands_still else speed

    def status(self) -> dict[str, Any]:
        if self.table and self.table.phase == "playing":
            self.house.meanwhile(self.table)
            if self.table.time > self.house.breaks_off:
                self.table = None
        if not self.table:
            return {"phase": "idle", "team": None}
        teams = [{"id": id, "name": chair.name, "kind": "me" if chair.program is self else "human" if chair.program else "cpu", "territories": chair.lands}
                 for id, chair in enumerate(self.table.chairs)]
        ours = next((team["id"] for team in teams if team["kind"] == "me"), None)
        return {"phase": self.table.phase, "team": ours, "spectator": self.looks_on, "teams": teams, "winner": None, "draw": False}

    def state(self) -> dict[str, Any]:
        teams = [{"id": id, "name": chair.name, "territories": chair.lands, "score": 0, "population": 100_000_000} for id, chair in enumerate(self.table.chairs)]
        return {"time": self.table.time, "defcon": 5, "units": [], "nukes": [], "cities": [], "teams": teams}

    def events(self, since: int, limit: int) -> dict[str, Any]:
        return {"events": [event for event in self.table.events() if event["seq"] > since][:limit] if self.table else []}


class Wire:
    """Takes the place of a connection in a `GameClient`. Everything above it is the real thing."""

    alive = True

    def __init__(self, program: Program) -> None:
        self.program = program

    def call(self, method: str, params: dict[str, Any] | None, timeout: float) -> Any:
        return getattr(self.program, method)(**(params or {}))

    def close(self, why: str = "") -> None:
        self.alive = False


class House:
    """The computer that the arena plays on. A test says how its matches go."""

    def __init__(self, folder: Path) -> None:
        self.folder, self.clock = folder, Time()
        self.length = 5800.0                                    # Game seconds until a match is over
        self.points = [100, 80, 60, 40, 20, 10]                 # What the teams have then. While they play, all have nothing
        self.happens: list[tuple[str, dict[str, Any]]] = []     # The events of a match before its end
        self.stands_still, self.breaks_off = False, math.inf    # A match that hangs, and the time after which clients fall out of their matches
        self.meanwhile: Callable[[Table], object] = lambda table: None              # Whenever somebody looks at a match that runs
        self.programs: dict[int, Program] = {}                  # The clients that run, by the ports of their APIs
        self.tables: dict[int, Table] = {}
        self.players: list[subprocess.Popen[bytes]] = []
        self.stops: list[Stop] = []

    def start(self, name: str, port: int, program: str | None, data: str | None, extra: Sequence[str], eyes: bool) -> ClientInfo:
        self.programs[port] = Program(self, port, "--spectate" in extra)
        return ClientInfo(NO_PROCESS, port, name, [], str(self.folder / "none.log"), 0.0)

    def stop(self, info: ClientInfo) -> None:
        del self.programs[info.port]

    def connect(self, port: int, **options: Any) -> GameClient:
        found = GameClient(port=port, **options)
        found.server, found._link = Hello(), Wire(self.programs[port])      # type: ignore[assignment]
        return found

    def event(self) -> Stop:
        self.stops.append(Stop(self.clock))
        return self.stops[-1]

    # For the tests

    def player(self, name: str, code: str) -> Pilot:
        """A program of somebody's own."""
        file = self.folder / f"player{len(list(self.folder.glob('player*.py')))}.py"
        file.write_text(code, encoding="utf-8")
        return Pilot.parse(f'{name}=run:"{sys.executable}" "{file}"')

    def players_leave(self, table: Table) -> None:
        """For `meanwhile`: the match goes on when all players have ended."""
        for process in self.players:
            process.wait(30.0)

    def play(self, *pilots: Pilot, **setup: Any) -> list[dict[str, Any]]:
        """One match between these, from Europe and Russia, and one computer player."""
        matches = [Match(1, 77, [(pilot.name, land) for pilot, land in zip(pilots, ("europe", "russia"))])]
        played = Arena(Setup(**{"ai": 1, **setup}), pilots, self.folder / "results.jsonl")
        played.prepare(matches)
        return sound(played.run(matches))


def sound(results: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """No match here crashes, unless this house has a hole. That is no failure that a test may expect."""
    found = list(results)
    for result in found:
        if result["ended"] == "crashed":
            raise RuntimeError(f"match {result['match']} crashed: {result['trouble']}")
    return found


@pytest.fixture
def house(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[House]:
    found = House(tmp_path)
    for module in (arena, client, session):
        monkeypatch.setattr(module, "time", found.clock)
    monkeypatch.setattr(arena, "threading", SimpleNamespace(**{**vars(threading), "Event": found.event}))
    monkeypatch.setattr(arena, "GameClient", found.connect)
    monkeypatch.setattr(launcher, "start", found.start)
    monkeypatch.setattr(launcher, "stop", found.stop)
    monkeypatch.setattr(launcher, "free_port", lambda port: port)
    monkeypatch.setattr(Arena, "_start_janitor", lambda self: None)
    monkeypatch.setattr(signal, "signal", lambda *_: None)      # The command wants to hear of every wish to end it, and here it runs in the process of the tests
    monkeypatch.setenv("DEFCON_HEADLESS", sys.executable)       # Any program will do, it is not started
    begin = Pilot.start

    def start(pilot: Pilot, *where: Any) -> subprocess.Popen[bytes]:
        found.players.append(begin(pilot, *where))
        return found.players[-1]

    monkeypatch.setattr(Pilot, "start", start)
    yield found
    for process in found.players:                               # Whoever still runs is what a test has complained about
        if process.poll() is None:
            process.kill()
            process.wait(30.0)


# ---------------------------------------------------------------------------------------------------------------------
# One match, and an end for everything that was started


def test_a_player_that_leaves_is_told_of_even_if_nothing_went_wrong(house: House) -> None:
    """Its seat stood empty from then on, so its points are not those of a player. Once is enough, although the arena goes on looking."""
    house.meanwhile = house.players_leave
    [result] = house.play(house.player("guest", "print('I have seen enough.')"))
    assert (result["ended"], result["pilots"][0]["exit"]) == ("finished", 0)
    [told] = result["trouble"]
    assert re.fullmatch(r"The pilot guest ended at 00:00:\d\d with code 0\. It said: I have seen enough\.", told)
    assert "1 with trouble" in describe(summary([result]))


@pytest.mark.parametrize("house_says, limits, ended, trouble", [
    ({}, {}, "finished", "The pilot sleeper did not end with the match."),
    ({}, {"game_limit": 400.0}, "game limit", None),
    ({}, {"real_limit": 40.0}, "real limit", None),
    ({"breaks_off": 400.0}, {}, "broken off", "The match was gone after"),
], ids=["over", "game limit", "real limit", "broken off"])
def test_no_player_outlives_its_match(house: House, monkeypatch: pytest.MonkeyPatch, house_says: dict[str, Any], limits: dict[str, float], ended: str,
                                      trouble: str | None) -> None:
    """However the match ends. Otherwise every match leaves a program behind that thinks, and pays for thinking, for nobody."""
    monkeypatch.setattr(arena, "MANNERS", 0.0)
    for name, value in house_says.items():
        setattr(house, name, value)
    [result] = house.play(house.player("sleeper", "import time\ntime.sleep(600)"), **limits)
    assert result["ended"] == ended
    assert len(result["trouble"]) == (trouble is not None) and all(str(trouble) in line for line in result["trouble"])
    assert [process.poll() is None for process in house.players] == [False] and not house.programs


def test_a_match_that_stands_still_is_given_up(house: House) -> None:
    """No game time passes, so the limit in game seconds never comes."""
    house.stands_still, house.clock.patience = True, 5000.0
    [result] = house.play(Pilot.parse("computer"), real_limit=600.0)
    assert result["ended"] == "real limit", result["trouble"]
    assert result["game_time"] == 0 and result["real_time"] == pytest.approx(600, abs=2)


def test_a_long_plan_does_not_run_out_of_ports(house: House) -> None:
    """The arena has a hundred, and every match here needs two. They are free again when their clients have ended."""
    house.length = 60.0
    matches = [Match(number, number, [("computer", "europe")]) for number in range(1, 121)]
    results = list(Arena(Setup(ai=1), [Pilot.parse("computer")], house.folder / "results.jsonl").run(matches))
    assert Counter(result["ended"] for result in results) == {"finished": 120}, results[-1]["trouble"]
    assert not house.programs


def test_the_games_own_player_in_our_seat_has_its_own_numbers(house: House) -> None:
    """A client that only looks on hosts such a match. We see it with his eyes, and he has no seat."""
    house.happens = [("city_hit", {"id": 1, "team": 1, "by": 0, "deaths": 2_000_000})]
    [result] = house.play(Pilot.parse("computer"))
    [pilot] = result["pilots"]
    assert (pilot["team"], pilot["city_hits"], pilot["city_hits_taken"]) == (0, 1, 0)
    assert tell(result).startswith("computer (europe) 100 won | computer 80 | 01:36:4")
    [group] = summary([result])["groups"]
    assert [(row["territory"], row["matches"], row["won"], row["score"], row["ahead"]) for row in group["rows"]] == [("europe", 1, 1, 100, 20)]


@pytest.mark.skipif(os.name == "nt", reason="Windows ends a process without asking, and only that one")
@defect("arena.py:170-185, 721-728", "nobody is ended any more once the program that was started has ended itself: neither what it leaves behind when it goes, nor what "
                                     "takes longer than it to obey. `_end` promises to end a program with everything that it has started")
def test_nothing_that_a_player_has_started_outlives_its_match(house: House) -> None:
    """A script that starts the real player and goes, and one whose player does not obey at once. Both go on playing, and cost what they cost."""
    with socket.create_server(("127.0.0.1", 0)) as door:
        door.settimeout(30.0)
        child = "\n".join(["import signal, socket", "signal.signal(signal.SIGTERM, signal.{})",
                           f"link = socket.create_connection(('127.0.0.1', {door.getsockname()[1]}))", "link.sendall(b'!')", "link.recv(1)"])
        begin = "import subprocess, sys\nplayer = subprocess.Popen([sys.executable, '-c', {!r}])\n{}"
        links: list[socket.socket] = []

        def all_are_there(table: Table) -> None:
            while len(house.players) == 2 and len(links) < 2:
                links.append(door.accept()[0])
                links[-1].recv(1)
            for process in house.players[:1]:
                process.wait(30.0)

        house.meanwhile = all_are_there
        house.play(house.player("goes", begin.format(child.format("SIG_DFL"), "")), house.player("stays", begin.format(child.format("SIG_IGN"), "player.wait()")),
                   game_limit=400.0)
        [first, second] = links
        try:
            assert _hung_up(first) and _hung_up(second)
        finally:
            for link in links:                                  # Which ends those that are still there
                link.close()


def _hung_up(link: socket.socket) -> bool:
    link.settimeout(1.0)
    try:
        return link.recv(1) == b""
    except TimeoutError:
        return False


@defect("arena.py:705-707", "only the first seat is asked whether it is still in the match. When a guest leaves, the game's own player takes its place, and what that "
                            "one does counts as the guest's, without a word")
def test_a_guest_that_leaves_the_match_is_told_of(house: House) -> None:
    """Its program runs on, so nothing else gives it away."""

    def leave(table: Table) -> None:
        guest = table.chairs[1].program
        if guest and table.time > 1000.0:
            guest.leave()

    house.meanwhile = leave
    [result] = house.play(*(house.player(name, "import time\ntime.sleep(600)") for name in ("host", "guest")), game_limit=4000.0)
    assert any("guest" in told for told in result["trouble"])


@defect("arena.py:766-771", "whatever a program prints is searched for the notes of our own players. A line of JSON with `end` in it breaks the result, outside of what "
                            "`_play` catches: the arena ends with a traceback, and all matches that run are lost", raises=TypeError)
def test_a_player_may_print_what_it_likes(house: House) -> None:
    """Here how long it took to answer."""
    house.meanwhile = house.players_leave
    [result] = house.play(house.player("guest", """print('{"start": 3.5, "end": 4.25}')"""))
    assert (result["ended"], result["winner"], result["pilots"][0]["name"]) == ("finished", 0, "guest")


@defect("arena.py:629", "every letter of a name that is not a Latin one becomes the same underscore, so that two players of a match write into one file, one over the "
                        "other, and both are judged by what is in it")
def test_every_player_has_a_log_of_its_own(house: House) -> None:
    house.meanwhile = house.players_leave
    [result] = house.play(house.player("старый", "print('I am the old one.')"), house.player("новый", "print('I am the new one.')"))
    assert [line.partition("It said: ")[2] for line in result["trouble"]] == ["I am the old one.", "I am the new one."]


# ---------------------------------------------------------------------------------------------------------------------
# From the command to the file, and going on later


def test_what_was_interrupted_is_played_when_somebody_goes_on(house: House, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    out = house.folder / "results.jsonl"
    with monkeypatch.context() as patch:
        wait = arena.concurrent.futures.wait                    # type: ignore[attr-defined]

        def interrupt(running: set[Any], *limits: Any) -> Any:  # Ctrl+C, as soon as only the second match runs
            if len(running) < 2:
                raise KeyboardInterrupt
            return wait(running, *limits)

        patch.setattr(arena.concurrent.futures, "wait", interrupt)              # type: ignore[attr-defined]
        house.meanwhile = lambda table: table.number == 2 and house.stops[-1].really_wait()
        assert arena.main(["play", "--pilot", "computer", "--matches", "2", "--at-once", "2", "--option", "VictoryTimer=10", "--out", str(out)]) == 130
    said = capsys.readouterr()
    assert "Stopping the matches that run." in said.err
    assert f"Go on later with: defcon-arena resume {out}" in said.out and "1 match: 1 finished." in said.out
    assert [result["match"] for result in read_results([out])] == [1] and not house.programs

    house.meanwhile = lambda table: None
    assert arena.main(["resume", str(out)]) == 0
    assert "2 matches: 2 finished." in capsys.readouterr().out
    results = read_results([out])
    assert [(result["match"], result["ended"]) for result in results] == [(1, "finished"), (2, "finished")] and not house.programs
    for result in results:                                      # Everybody was ready in the second that the plan says, or it would have been another deal
        assert calendar.timegm(time.strptime(result["began"], "%Y-%m-%dT%H:%M:%SZ")) % DEALS == result["deal"]
    assert {(table.options["VictoryTimer"], table.options["SlowestSpeed"], len(table.chairs)) for table in house.tables.values()} == {(10, 4, 3)}


def line(match: int, *players: tuple[str, float], others: Sequence[float] = (50.0,), **more: Any) -> dict[str, Any]:
    """What a match leaves in the file. The players sit in Europe and Russia, and the others are computers."""
    points = [*(score for _, score in players), *others]
    teams = [{"team": team, "pilot": None, "score": score, "killed": 0.0, "lost": 0.0, "nukes": 0, "territory": land}
             for team, (score, land) in enumerate(zip(points, ("europe", "russia", "africa", "south_asia")))]
    pilots = [{"name": name, "team": team, "territory": teams[team]["territory"], "code": ""} for team, (name, _) in enumerate(players)]
    return {"match": match, "deal": match, "ai": len(others), "options": {}, "speed": 20, "ended": "finished", "winner": points.index(max(points)), "game_time": 5800.0,
            "real_time": 290.0, "teams": teams, "pilots": pilots, "trouble": [], **more}


def write(file: Path, *lines: dict[str, Any] | str) -> Path:
    """The lines as they are, or as what is left of them."""
    file.write_text("\n".join(entry if isinstance(entry, str) else json.dumps(entry) for entry in lines), encoding="utf-8")
    return file


def planned(file: Path, matches: int) -> Path:
    """The plan that lies next to a results file."""
    Arena(Setup(ai=1), [Pilot.parse("computer")], file).prepare([Match(number, number, [("computer", "europe")]) for number in range(1, matches + 1)])
    return file


def test_a_line_that_was_cut_off_costs_only_its_own_match(tmp_path: Path) -> None:
    """Wherever it is: whoever has gone on after a power failure has one in the middle of the file."""
    out = write(planned(tmp_path / "results.jsonl", 4), line(1, ("a", 1)), json.dumps(line(2, ("a", 2)))[:60], line(3, ("a", 3)), line(4, ("a", 4)), "")
    assert [result["match"] for result in read_results([out])] == [1, 3, 4]
    assert [match.match for match in Arena.resume(out)[1]] == [2]


@defect("arena.py:616-622", "the first result after a line that was cut off is written right behind it, and is lost with it. The table lacks a match that was played, and "
                            "whoever goes on once more plays it again")
def test_nothing_is_lost_behind_a_line_that_was_cut_off(house: House, capsys: pytest.CaptureFixture[str]) -> None:
    out = write(planned(house.folder / "results.jsonl", 3), line(1, ("computer", 1)), json.dumps(line(2, ("computer", 2)))[:60])
    assert arena.main(["resume", str(out)]) == 0
    assert "3 matches: 3 finished." in capsys.readouterr().out


@defect("arena.py:967", "the file is read as a whole, and a letter of two bytes that lost one of them makes all of it unreadable, for the tables and for going on",
        raises=UnicodeDecodeError)
def test_a_line_can_be_cut_off_in_the_middle_of_a_letter(tmp_path: Path) -> None:
    file, broken = tmp_path / "results.jsonl", json.dumps(line(2, ("Gäst", 2)), ensure_ascii=False).encode()
    file.write_bytes(json.dumps(line(1, ("Gäst", 1))).encode() + b"\n" + broken[:broken.index("ä".encode()) + 1])
    assert [result["match"] for result in read_results([file])] == [1]


@defect("arena.py:545", "everything behind the last dot of the file's name is left out of the folder's, so that fierce0.5 and fierce0.7 share one: the second run writes "
                        "its plan over that of the first, and whoever goes on with the first plays the matches of the second")
def test_every_results_file_has_a_plan_of_its_own(tmp_path: Path) -> None:
    for fierceness in ("0.5", "0.7"):
        Arena(Setup(), [Pilot("a", "run", command=f"bot --fierceness {fierceness}")], tmp_path / f"fierce{fierceness}").prepare([Match(1, 0, [("a", "europe")])])
    assert Arena.resume(tmp_path / "fierce0.5")[0].pilots["a"].command == "bot --fierceness 0.5"


@defect("arena.py:1223-1226", "the name has only seconds in it: two arenas that a script starts at once write into one file and into the same logs, and the plan of one "
                              "over that of the other")
def test_arenas_that_begin_in_the_same_second_have_files_of_their_own(house: House, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEFCON_AI_HOME", str(house.folder / "home"))
    monkeypatch.setattr(house.clock, "strftime", lambda *_: "2026-01-01-120000.jsonl", raising=False)
    first, second = (arena._begin(arena.build_parser().parse_args(["play", "--pilot", "computer"]))[0] for _ in range(2))
    assert first.out != second.out and first.folder != second.folder


@defect("arena.py:1227-1229", "the time limit is worked out for the speed on the command line, which is 20 if nobody names one, and the speed of the file comes later. A "
                              "match at speed 5 is ended after 1,080 of the 1,160 seconds that it takes, and counts")
def test_matches_like_those_of_a_slower_file_get_the_time_that_they_need(house: House) -> None:
    before, after = write(house.folder / "before.jsonl", line(1, ("computer", 1), speed=5)), house.folder / "after.jsonl"
    assert arena.main(["play", "--like", str(before), "--pilot", "computer", "--out", str(after)]) == 0
    assert [(result["speed"], result["ended"]) for result in sound(read_results([after]))] == [(5, "finished")]


@defect("arena.py:1248", "matches of one player on the same deal from the same territory are taken for one. There are 256 deals, so that 300 matches come back as 295")
def test_a_deal_that_was_played_twice_is_played_twice_again(house: House) -> None:
    before, after = write(house.folder / "before.jsonl", line(1, ("computer", 1), deal=7), line(257, ("computer", 1), deal=7)), house.folder / "after.jsonl"
    assert arena.main(["play", "--like", str(before), "--pilot", "computer", "--out", str(after)]) == 0
    assert [result["deal"] for result in sound(read_results([after]))] == [7, 7]


@defect("arena.py:1229-1233", "`--like FILE --matches 0` ends in a traceback, because there is no longest of no matches", raises=ValueError)
def test_asking_for_no_matches_breaks_nothing(house: House) -> None:
    before = write(house.folder / "before.jsonl", line(1, ("computer", 1)))
    assert arena.main(["play", "--like", str(before), "--pilot", "computer", "--matches", "0", "--out", str(house.folder / "after.jsonl")]) in (0, 1)


@defect("arena.py:587-593", "waiting for the first of no matches takes no time, so that an arena that somebody has told to pause keeps a processor busy with asking "
                            "whether it may go on")
def test_an_arena_that_was_told_to_pause_leaves_the_computer_alone(house: House, monkeypatch: pytest.MonkeyPatch) -> None:
    """Whoever needs the computer writes 0 into the file `at_once`. Here he needs it until the arena has asked five hundred times whether it may go on."""
    asked, began, house.length = 0, house.clock.now, 1.0

    def places(played: Arena) -> int:
        nonlocal asked
        asked += 1
        return int(asked > 500)

    monkeypatch.setattr(Arena, "_places", places)
    monkeypatch.setattr(arena, "seconds_until", lambda deal, now: 0.0)
    assert [result["ended"] for result in house.play(Pilot.parse("computer"))] == ["finished"]
    assert house.clock.now - began > 50, "it does not even take a breath between two questions"


# ---------------------------------------------------------------------------------------------------------------------
# Built-in players, and the janitor


class ShortGame(SmallGame):
    """A war of five minutes: ten seconds of it pass with every look."""

    slow = False                    # The first volley of orders is not answered in time

    def status(self) -> Status:
        self.time += 10.0
        if self.time > 2200.0:
            self.phase = "finished"
        return super().status()

    def batch(self, orders: Any) -> list[Any]:
        if self.slow:
            self.slow = False
            raise RequestTimeout("The game did not answer batch within 10 seconds.")
        return super().batch(orders)

    def firing(self) -> set[int]:
        """Who was told to fire missiles: silos are 1 to 4, submarines 11 and 12."""
        return {int(order["id"]) for order in self.missiles()}


Fly = Callable[[str, SmallGame], list[dict[str, Any]]]


@pytest.fixture
def fly(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> Fly:
    """Lets a built-in player play a game to its end, with the words that the arena starts it with. Returns its notes."""

    def play(text: str, game: SmallGame) -> list[dict[str, Any]]:
        words: list[str] = []
        with monkeypatch.context() as patch:
            patch.setattr(arena, "time", Time())
            patch.setattr(subprocess, "Popen", lambda command, **_: words.extend(command))
            patch.setattr(GameClient, "from_environment", lambda **_: contextlib.nullcontext(game))
            Pilot.parse(text).start("127.0.0.1:1", "europe", 77, tmp_path, sys.stdout)
            assert arena.main(words[words.index("pilot"):]) == 0, capsys.readouterr().err
        return [json.loads(note) for note in capsys.readouterr().out.splitlines()]

    return play


@pytest.mark.parametrize("text, silos, submarines", [("autopilot:fierceness=0", False, False), ("autopilot", False, True), ("autopilot:fierceness=1", True, True),
                                                     ("autopilot:release=hold", False, False)])
def test_a_built_in_player_plays_as_it_was_asked_to(fly: Fly, text: str, silos: bool, submarines: bool) -> None:
    """DEFCON 1 has begun, and nobody has fired yet. The calm one waits for that, the usual one keeps its silos in defence, the wild one keeps nothing back."""
    game = ShortGame()
    fly(text, game)
    assert ({1, 2, 3, 4} <= game.firing(), {11, 12} <= game.firing()) == (silos, submarines)


@defect("arena.py:119-132", "one standing order is made into a whole set of the usual ones, and fierceness counts for nothing any more. `defcon autopilot --fierceness 0 "
                            "--order spare=t1` waits to be attacked, and the same words in the arena strike at once")
def test_a_calm_player_stays_calm_with_an_order_more(fly: Fly) -> None:
    game = ShortGame()
    fly("autopilot:fierceness=0,spare=t1", game)
    assert not game.firing()


def test_an_order_without_an_answer_does_not_end_a_player(fly: Fly) -> None:
    game = ShortGame()
    game.slow = True
    notes = fly("autopilot:fierceness=1", game)
    assert [note["trouble"] for note in notes if "trouble" in note] == ["The game did not answer batch within 10 seconds."]
    assert game.firing() and "end" in notes[-1]


def test_the_janitor_stops_what_an_arena_has_left_and_nobody_elses_client(monkeypatch: pytest.MonkeyPatch) -> None:
    """The arena was killed when one of its two clients was still running. Somebody plays in a third."""
    stopped: list[int] = []
    monkeypatch.setattr(launcher, "running", lambda: [ClientInfo(NO_PROCESS, port, "", [], "", 0.0) for port in (5031, 5200, 5201)])
    monkeypatch.setattr(launcher, "stop", lambda info: stopped.append(info.port))
    monkeypatch.setattr(sys, "stdin", io.StringIO("+5200\n+5201\n-5200\n"))
    assert arena.main(["janitor"]) == 0
    assert stopped == [5201]


@defect("arena.py:855-856", "`launcher.stop` refuses to end a client under a program that still plays in it (`InUse`), and the janitor does not catch that. The players of an arena that was killed "
                            "run on, so it gives up at the first client of theirs, and all others go on with their matches for ever")
def test_the_janitor_does_not_give_up_at_a_client_in_which_somebody_still_plays(monkeypatch: pytest.MonkeyPatch) -> None:
    stopped: list[int] = []

    def stop(info: ClientInfo) -> None:
        if info.port == 5200:
            raise InUse("The game client on port 5200 is in use: defcon-player (process 77) plays in it.")
        stopped.append(info.port)

    monkeypatch.setattr(launcher, "running", lambda: [ClientInfo(NO_PROCESS, port, "", [], "", 0.0) for port in (5200, 5201, 5202)])
    monkeypatch.setattr(launcher, "stop", stop)
    monkeypatch.setattr(sys, "stdin", io.StringIO("+5200\n+5201\n+5202\n"))
    arena.main(["janitor"])
    assert stopped == [5201, 5202]


# ---------------------------------------------------------------------------------------------------------------------
# What the tables say


@pytest.mark.parametrize("score, others, won, ahead", [(90, (40, 10), 1, 50), (90, (120, 10), 0, -30), (0, (0, 0), 0, 0)])
def test_who_is_ahead_of_everybody_at_the_limit_has_won(score: float, others: Sequence[float], won: int, ahead: float) -> None:
    """The game has not named a winner yet. A tie is no win: before DEFCON 1 all have nothing."""
    [group] = summary([line(1, ("a", score), others=others, ended="game limit", winner=None)])["groups"]
    assert (group["rows"][0]["won"], group["rows"][0]["ahead"]) == (won, ahead)


def test_every_number_stands_under_its_own_name() -> None:
    """The row for two matches, one won with 120 to 100 and one lost with 90 to 96."""
    results = [line(1, ("a", 120), others=(100, 5)), line(2, ("a", 90), others=(96, 5))]
    for result, killed, lost, nukes, more in zip(results, (70.0, 50.0), (20.0, 30.0), (4, 10), (0, 2)):
        result["teams"][0].update(killed=killed, lost=lost, nukes=nukes)
        result["pilots"][0].update(fired={"silo": 100 + more, "sub": 20}, shot_down=12 + more, wrecked={"silo": 3 + more, "sub": 1})
        result["pilots"][0].update(lost_units={"silo": 8 + more, "bomber": 30})
    lines = describe(summary(results)).splitlines()
    header, row = (re.split(r"\s{2,}", text) for text in lines[lines.index("a") + 1:lines.index("a") + 3])
    assert dict(zip(header, row)) == {
        "territory": "europe", "matches": "2", "won": "1 (50%)", "95%": "9 to 91%", "score": "105", "sd": "21", "95% of the mean": "-86 to 296", "ahead by": "+7",
        "killed": "60M", "lost": "25M", "fired": "121", "shot down": "13", "unused": "7", "wrecked": "5", "units lost": "9"}


def test_the_sentence_about_two_players_begins_with_the_second() -> None:
    """All its numbers are about the second one: how much more it has, how often it did better, and how often it won. The first one's follow."""
    results = [line(number, ("old", 100), ("new", 100 + gain)) for number, gain in enumerate((30, 10, -5, 25), 1)]
    assert ("new minus old, 4 times in the same match (2 pilots and 1 computer player): +15, sd 16, 95% -10 to +40. Better 3 times, worse 1 times. Won 3 and 1. "
            "Chance alone does as much in 25% of all cases.") in describe(summary(results)).splitlines()


@defect("arena.py:1014-1016", "the speed is not among the conditions of a table, although `--like` counts it as one. Players act in real time, so that at a quarter of "
                              "the speed they act four times as often, and this is told as progress")
def test_another_speed_is_another_table() -> None:
    results = [line(1, ("a", 100)), line(2, ("a", 110)), line(1, ("a", 200), speed=5), line(2, ("a", 210), speed=5)]
    assert [[row["matches"] for row in group["rows"]] for group in summary(results)["groups"]] == [[2], [2]]


@defect("arena.py:1272-1286", "a Windows code page has no place for every letter, and the first one that is missing ends the command: with `play > report.txt` all "
                              "matches that run are lost. `defcon-player` takes care of this", raises=UnicodeEncodeError)
def test_the_tables_fit_into_any_code_page(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    file = write(tmp_path / "results.jsonl", line(1, ("старый", 100)))
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(io.BytesIO(), encoding="cp1252"))
    assert arena.main(["summary", str(file)]) == 0
