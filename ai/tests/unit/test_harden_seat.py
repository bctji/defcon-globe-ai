"""The seat when its game client dies, and when it is given up while the match stands still. The clients are small programs that say as much as is needed, and they really die."""

from __future__ import annotations

import contextlib
import os
import signal
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Iterator

import pytest

from defcon_ai import launcher, mcp_server, session
from defcon_ai.client import GameClient
from defcon_ai.cockpit import ClientEnded, Cockpit
from defcon_ai.errors import ConnectionLost, DefconError, NotReachable
from defcon_ai.mcp_server import MatchTools, all_tools
from defcon_ai.models import Seat, Status
from defcon_ai.pace import SLOW, Pace

# The first client that finds the file `match` beside it is in the middle of a match, and takes the file away. The next one is in none
STAND_IN = """
import json, os, socketserver, sys, threading, time
from pathlib import Path
match = Path(__file__).with_name("match")
status = {"phase": "idle"}
if match.exists():
    match.unlink()
    status = {"phase": "playing", "time": 1000, "team": 0, "speed": 5, "speeds_allowed": [0, 1, 5, 10, 20], "teams": [{"id": 0, "kind": "me"}, {"id": 1, "kind": "cpu"}]}
answers = {"hello": {"protocol": 1, "headless": True}, "status": status, "state": {"time": 1000}, "events": {"events": [], "newest": 0}, "find_games": {"games": []}}

class Link(socketserver.StreamRequestHandler):
    dying = False

    def handle(self):
        for line in self.rfile:
            request = json.loads(line)
            if request["method"] == "wait" and request["params"].get("seconds") == 13:      # It dies as a crash does on a busy computer: one connection after the other
                Link.dying = True
                threading.Timer(0.7, os._exit, [1]).start()
                return
            if request["method"] == "wait" or Link.dying:
                time.sleep(20)
            if request["method"] == "set_speed":
                status["speed"] = request["params"]["speed"]
            self.wfile.write(json.dumps({"id": request["id"], "result": answers.get(request["method"], {})}).encode() + b"\\n")
            if request["method"] == "quit":
                os._exit(0)

class Game(socketserver.ThreadingTCPServer):
    allow_reuse_address = daemon_threads = True

Game(("127.0.0.1", int(sys.argv[sys.argv.index("--api-port") + 1])), Link).serve_forever()
"""
SOON = 5.0                              # Seconds. It takes one to be sure, a busy computer some more, and it took a quarter of a minute for everybody, one after the other


@pytest.fixture
def program(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """In a home of its own, where no other client is found, and where `match` decides whether the next one is in a match."""
    for name in ("DEFCON_GAME", "DEFCON_DATA", "DEFCON_API", "DEFCON_API_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DEFCON_AI_HOME", str(tmp_path / "home"))
    path = tmp_path / "stand_in.py"
    path.write_text(STAND_IN, encoding="utf-8")
    (tmp_path / "match").touch()
    monkeypatch.setenv("DEFCON_HEADLESS", str(path))
    monkeypatch.setattr(launcher, "DEFAULT_PORT", launcher.free_port(0))
    yield path
    for info in launcher.running():
        launcher.stop(info, force=True)


@pytest.fixture
def seat(program: Path) -> Iterator[Callable[..., Cockpit]]:
    taken: list[Cockpit] = []

    def sit(address: str | None = None, **options: Any) -> Cockpit:
        taken.append(Cockpit(address, interval=0.05, **options))
        taken[-1].tick()                # It has looked at the match, as the watch does all the time
        return taken[-1]

    yield sit
    for cockpit in taken:
        cockpit.close()


def kill(cockpit: Cockpit) -> launcher.ClientInfo:
    """As a crash does: at once and without a word."""
    info = cockpit._process
    assert info is not None
    os.kill(info.pid, getattr(signal, "SIGKILL", signal.SIGTERM))
    while launcher._lives(info.pid, info.born):
        time.sleep(0.005)
    return info


@contextlib.contextmanager
def is_told(info: launcher.ClientInfo, within: float = SOON) -> Iterator[None]:
    began = time.monotonic()
    with pytest.raises(ClientEnded) as told:
        yield
    assert time.monotonic() - began < within
    assert "the match is gone with it" in told.value.message and info.log in told.value.message and "host or join another match" in told.value.message


# ---------------------------------------------------------------------------------------------------------------------
# A client that dies in the middle of a match


def test_who_comes_first_is_told_and_who_comes_next_gets_another_client(seat: Callable[..., Cockpit]) -> None:
    cockpit = seat()
    assert cockpit.client.status().phase == "playing" and cockpit.started is not None
    dead = kill(cockpit)
    with is_told(dead):
        cockpit.client.status()
    assert cockpit.client.status().phase == "idle"
    assert cockpit.started is not None and cockpit.started.pid != dead.pid and [info.pid for info in launcher.running()] == [cockpit.started.pid]
    assert [text for text in cockpit.take_notes() if "has ended" in text] == [ClientEnded(dead).message], "and it is among the notes, once"


def test_what_belongs_to_the_match_is_refused_however_often_it_is_asked_for(seat: Callable[..., Cockpit]) -> None:
    """A model that has called four tools at once must not have the first refused and the others carried out in a client that knows of no match."""
    cockpit = seat()
    dead = kill(cockpit)
    for _ in range(2):
        for part in ("board", "toolbox", "autopilot"):
            with is_told(dead):
                getattr(cockpit, part)
    assert not cockpit.connected and launcher.running() == [], "nobody has asked for another client yet"


@pytest.mark.parametrize("call", [lambda client: client.wait(100, timeout_real=20.0), lambda client: client.request("wait", {"timeout_real": 20}, 30.0)], ids=["wait", "any request"])
def test_a_call_that_is_under_way_hears_it_too(seat: Callable[..., Cockpit], call: Callable[[GameClient], Any]) -> None:
    """Most of the time a model waits, so that is where it learns of it."""
    cockpit = seat(mode="off")
    client, ended = cockpit.client, []

    def wait() -> None:
        try:
            call(client)
        except DefconError as error:
            ended.append((error, time.monotonic()))

    thread = threading.Thread(target=wait, daemon=True)
    thread.start()
    time.sleep(0.3)
    began = time.monotonic()
    dead = kill(cockpit)
    thread.join(15.0)
    assert ended and isinstance(ended[0][0], ClientEnded) and ended[0][0].message == ClientEnded(dead).message and ended[0][1] - began < SOON


@pytest.mark.parametrize("in_match", [True, False])
def test_who_still_waits_when_the_seat_is_closed_starts_no_other_client(seat: Callable[..., Cockpit], program: Path, in_match: bool) -> None:
    """A server that ends while a model waits. The client that was started for it is stopped, and a new one would stay for ever."""
    if not in_match:
        program.with_name("match").unlink()
    cockpit = seat(mode="off")
    client, ended = cockpit.client, []

    def wait() -> None:
        try:
            client.wait(100, timeout_real=20.0)
        except DefconError as error:
            ended.append(error)

    thread = threading.Thread(target=wait, daemon=True)
    thread.start()
    time.sleep(0.3)
    cockpit.close()
    thread.join(15.0)
    assert [type(error) for error in ended] == [ConnectionLost] and not cockpit.connected and launcher.running() == []


def test_the_connection_that_breaks_first_knows_it_before_the_others(seat: Callable[..., Cockpit]) -> None:
    """`wait` has one of its own. That the other one still seems to be there proves nothing, only an answer does."""
    cockpit = seat(mode="off")
    info = cockpit._process
    assert info is not None
    with is_told(info):
        cockpit.client.wait(13, timeout_real=20.0)


def test_the_watch_ends_without_starting_anything_and_the_news_waits_for_somebody(seat: Callable[..., Cockpit]) -> None:
    """The thread that looks at the board twice a second finds out first, and has nobody to tell."""
    cockpit = seat()
    cockpit.watch()
    dead = kill(cockpit)
    watch, give_up = cockpit._watch, time.monotonic() + 15.0
    assert watch is not None
    watch.join(15.0)
    assert not watch.is_alive() and time.monotonic() < give_up and cockpit.trouble is not None and "has ended" in cockpit.trouble
    assert launcher.running() == []
    with is_told(dead):
        cockpit.client.status()


def test_another_match_can_be_opened_at_once(seat: Callable[..., Cockpit], monkeypatch: pytest.MonkeyPatch) -> None:
    """Whoever wants a new match is not held up with the news about the old one."""
    monkeypatch.setattr(session, "host", lambda client, *_: (client.status(), 5010))
    cockpit = seat()
    dead = kill(cockpit)
    status, _ = cockpit.host()
    assert status.phase == "idle" and cockpit.started is not None and cockpit.started.pid != dead.pid
    assert cockpit.toolbox is not None and cockpit.client.status().phase == "idle"


def test_a_client_that_is_in_no_match_is_replaced_without_a_word(seat: Callable[..., Cockpit], program: Path) -> None:
    program.with_name("match").unlink()
    cockpit = seat()
    dead = kill(cockpit)
    assert cockpit.client.status().phase == "idle" and cockpit.started is not None and cockpit.started.pid != dead.pid
    assert cockpit.take_notes() == []


def test_nothing_is_lost_if_a_request_is_under_way_to_a_client_that_is_in_no_match(seat: Callable[..., Cockpit], program: Path) -> None:
    """It dies between two looks at it. Whoever has asked gets his answer from the next one."""
    program.with_name("match").unlink()
    cockpit = seat()
    client = cockpit.client
    dead = kill(cockpit)
    assert client.status().phase == "idle" and cockpit.started is not None and cockpit.started.pid != dead.pid
    with pytest.raises((ConnectionLost, NotReachable)):
        client.quit()
    assert cockpit.client.status().phase == "idle", "nobody wanted the new one to quit"


def test_who_has_named_a_client_wants_that_one_and_no_other(seat: Callable[..., Cockpit]) -> None:
    """It may come back, at the same address. Nothing is started in its place."""
    theirs = launcher.start(eyes=False, timeout=20)
    cockpit = seat(f"127.0.0.1:{theirs.port}")
    assert cockpit.client.status().phase == "playing" and cockpit._process is None
    cockpit.client.reconnect_for = 0.2
    os.kill(theirs.pid, getattr(signal, "SIGKILL", signal.SIGTERM))
    for _ in range(2):
        with pytest.raises((NotReachable, ConnectionLost)):
            cockpit.client.status()
    assert launcher.running() == []


def test_a_client_that_was_left_by_another_program_is_replaced_as_well(seat: Callable[..., Cockpit]) -> None:
    """A server that was killed leaves its client behind, and the next server takes it. It was not started for this seat, and it can die all the same."""
    left = launcher.start(eyes=False, timeout=20)
    launcher.stand_up(left.port)
    cockpit = seat()
    assert cockpit.started is None and cockpit.client.port == left.port and cockpit.client.status().phase == "playing"
    dead = kill(cockpit)
    assert dead.pid == left.pid
    with is_told(dead):
        cockpit.client.status()
    assert cockpit.client.status().phase == "idle" and cockpit.started is not None
    assert launcher.sitter(left.port) is None or cockpit.client.port == left.port, "the seat in the dead one has been given back"


def test_the_logbook_goes_with_the_client(seat: Callable[..., Cockpit], tmp_path: Path) -> None:
    """There is one for each client, with the folder of its recordings. A file that was named stays."""
    cockpit = seat()
    old = cockpit.keep_logbook()
    dead = kill(cockpit)
    with is_told(dead):
        cockpit.client.status()
    client = cockpit.client
    assert cockpit.logbook is not old and cockpit.logbook is not None and cockpit.logbook.path.name == f"logbook-{client.port}.jsonl"
    named = cockpit.keep_logbook(tmp_path / "mine.jsonl").path
    kill(cockpit)
    assert cockpit.client.status().phase == "idle" and cockpit.logbook.path == named


def test_a_model_hears_it_from_the_tool_that_it_has_called(seat: Callable[..., Cockpit]) -> None:
    cockpit = seat()
    tools = {tool.name: tool for tool in all_tools(cockpit)}
    dead = kill(cockpit)
    with is_told(dead):
        tools["wait"].call({})
    with is_told(dead):
        tools["situation"].call({})
    assert tools["leave_match"].call({}).text == "You are not in a match."


def test_a_timer_has_nobody_to_tell(seat: Callable[..., Cockpit]) -> None:
    """The one of the MCP server that lets the match run on when the model falls silent."""
    cockpit = seat()
    dead, heard = kill(cockpit), []

    def run_on() -> None:
        try:
            Pace(cockpit).go()
        except ClientEnded as error:
            heard.append(error)

    timer = threading.Timer(0.0, run_on)
    timer.start()
    timer.join(15.0)
    assert heard
    with is_told(dead):
        cockpit.client.status()


def test_a_connection_that_only_breaks_is_no_death(seat: Callable[..., Cockpit]) -> None:
    """The game answers again at once, and the match goes on in the same client."""
    cockpit = seat()
    pid, link = cockpit.started.pid if cockpit.started else 0, cockpit.client._link
    assert link is not None
    link.close("The network had a hiccup.")
    assert cockpit.client.status().phase == "playing" and cockpit.started is not None and cockpit.started.pid == pid
    assert cockpit.board is not None and cockpit.take_notes() == []


# ---------------------------------------------------------------------------------------------------------------------
# A seat that is given up while the match stands still


class Game:
    """A match against the computer in a client that belongs to somebody else."""

    port = 5000

    def __init__(self, speed: float = 5.0, people: int = 0) -> None:
        self.speed, self.people, self.connected, self.timeout = speed, people, True, 10.0
        self.asked: list[int | str] = []

    def status(self) -> Status:
        assert self.connected
        teams = [Seat(id=0, kind="me"), Seat(id=1, kind="cpu"), *(Seat(id=2 + index, kind="human") for index in range(self.people))]
        return Status(phase="playing", team=0, speed=self.speed, speeds_allowed=[0, 1, 5, 10, 20], teams=teams)

    def set_speed(self, speed: int) -> None:
        self.asked.append(speed)
        self.speed = float(speed)

    def close(self) -> None:
        self.asked.append("closed")
        self.connected = False


def sitting_in(game: Game, **options: Any) -> Cockpit:
    cockpit = Cockpit(may_start=False, **options)
    cockpit._client = game                              # type: ignore[assignment]
    cockpit._renew()
    return cockpit


def test_the_match_goes_on_slowly_when_nobody_sits_there_any_more() -> None:
    """Nobody could know why it stands still. And nobody is at the controls, so it does not race."""
    game = Game()
    cockpit = sitting_in(game)
    assert Pace(cockpit).think() and game.speed == 0
    cockpit.close()
    assert game.asked == [0, SLOW, "closed"]


def test_only_what_we_have_stopped_goes_on() -> None:
    """The person at the window has paused his own match. That is none of our business when we leave."""
    game = Game()
    cockpit = sitting_in(game)
    pace = Pace(cockpit)
    game.speed = 0.0
    cockpit.close()
    assert game.asked == ["closed"] and not pace.still
    game = Game()
    cockpit = sitting_in(game)
    Pace(cockpit).think()
    game.speed = 5.0                                    # He has it running again already
    cockpit.close()
    assert game.asked == [0, "closed"]


def test_nobody_waits_for_a_game_that_is_gone_or_hangs() -> None:
    game = Game()
    cockpit = sitting_in(game)
    Pace(cockpit).think()
    game.connected = False
    cockpit.close()
    assert game.asked == [0, "closed"]
    game = Game()
    cockpit = sitting_in(game)
    Pace(cockpit).think()
    game.status = lambda: (_ for _ in ()).throw(ConnectionLost("It hangs."))        # type: ignore[method-assign]
    cockpit.close()
    assert game.asked == [0, "closed"] and game.timeout <= 3.0


def test_the_next_program_finds_the_match_standing_still_and_lets_it_go_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """The one before it was ended without a word, and could not take its pause back. Whoever lets the rules play is asked what they shall do, and the match goes on when he waits or says nothing."""
    monkeypatch.setattr(mcp_server, "PATIENCE", 0.05)
    game = Game(speed=0.0)
    cockpit = sitting_in(game)
    autopilot = next(tool for tool in all_tools(cockpit) if tool.name == "autopilot")
    assert "Without a call from you the match goes on after two minutes." in autopilot.call({"mode": "full"}).text
    for _ in range(100):
        if game.asked:
            break
        time.sleep(0.02)
    cockpit.close()
    assert game.asked == [20, "closed"]


def test_the_next_program_can_give_orders_at_once_and_the_match_waits_for_it_again() -> None:
    game = Game(speed=0.0)
    pace = Pace(SimpleNamespace(client=game))           # type: ignore[arg-type]
    pace.act()
    assert game.asked == [SLOW] and pace.still
    assert pace.think() and game.asked == [SLOW, 0]
    pace.go()
    assert game.asked == [SLOW, 0, 20]


def test_the_match_goes_on_at_the_usual_speed_whatever_it_runs_at() -> None:
    """The tools promise it, and the last program may have left it at another."""
    game = Game(speed=1.0)
    pace = Pace(SimpleNamespace(client=game))           # type: ignore[arg-type]
    pace.go()
    pace.go()
    assert game.asked == [20]


def test_a_word_that_got_lost_is_said_again() -> None:
    """We have stopped the match, and no time passes in it, so nothing can happen that would ever end the pause."""
    game = Game()
    pace, really, lost = Pace(SimpleNamespace(client=game)), game.set_speed, []          # type: ignore[arg-type]

    def breaks_once(speed: int) -> None:
        if speed and not lost:
            lost.append(speed)
            raise ConnectionLost("The game closed the connection.")
        really(speed)

    assert pace.think()
    game.set_speed = breaks_once                        # type: ignore[method-assign]
    pace.go()
    assert lost == [20] and game.asked == [0, 20] and not pace.still


def test_a_match_with_other_people_is_left_alone() -> None:
    game = Game(speed=0.0, people=1)
    pace = Pace(SimpleNamespace(client=game))           # type: ignore[arg-type]
    pace.act()
    pace.go()
    assert not pace.think() and game.asked == []
