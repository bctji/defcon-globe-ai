"""Starting clients, with a small program in place of the game and a server that speaks from a tape."""

from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable

import pytest

from defcon_ai import cinema, launcher
from defcon_ai.client import GameClient
from defcon_ai.cockpit import Cockpit
from defcon_ai.errors import NotReachable
from defcon_ai.launcher import LaunchFailure
from defcon_testkit import TESTS
from defcon_testkit.server import TapeServer

PLAYBACK = """
import sys, threading
sys.path[:0] = {paths!r}
from defcon_testkit.server import TapeServer
from defcon_testkit.world import World
port = int(sys.argv[sys.argv.index("--api-port") + 1])
gone = threading.Event()
game = TapeServer(World.at("lobby", "idle"), port=port)
game.answers["quit"] = lambda params: (gone.set(), {{"result": {{}}}})[1]
print("ready with", sys.argv[1:], flush=True)
gone.wait(20)
threading.Timer(0.1, game.close).start()
"""


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Clients of these tests are nobody else's."""
    monkeypatch.setenv("DEFCON_AI_HOME", str(tmp_path / "home"))
    for name in ("DEFCON_HEADLESS", "DEFCON_GAME", "DEFCON_DATA", "DEFCON_API", "DEFCON_API_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    return tmp_path / "home"


@pytest.fixture
def playback(tmp_path: Path) -> Path:
    """A program that behaves like a game client which is in no match."""
    program = tmp_path / "playback.py"
    program.write_text(PLAYBACK.format(paths=[str(TESTS), str(Path(launcher.__file__).parent.parent)]), encoding="utf-8")
    return program


def test_a_client_is_started_found_and_stopped(playback: Path, home: Path) -> None:
    info = launcher.start(name="Guest", port=launcher.free_port(0), program=str(playback), eyes=False, timeout=20)
    try:
        assert [client.port for client in launcher.running()] == [info.port]
        assert json.loads((home / "clients" / f"{info.port}.json").read_text("utf-8"))["name"] == "Guest"
        with GameClient(port=info.port, timeout=5.0) as client:
            assert client.status().phase == "idle"
        said, give_up = "", time.monotonic() + 20.0
        while "--name" not in said and time.monotonic() < give_up:         # It answers before the first line is in its log, on a busy computer
            time.sleep(0.02)
            said = Path(info.log).read_text("utf-8")
        assert "--name', 'Guest'" in said
        with GameClient(port=info.port, timeout=5.0) as client:
            connected, started = launcher.connect_or_start(f"127.0.0.1:{info.port}")
            assert started is None and connected.status().phase == "idle"
            connected.close()
    finally:
        launcher.stop(info)
    assert launcher.running() == [] and not info.file.exists()


def test_the_album_looks_where_the_launcher_has_matches_recorded(playback: Path, home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DEFCON_REPLAYS", raising=False)
    info = launcher.start(name="Guest", port=launcher.free_port(0), program=str(playback), eyes=True, timeout=20)         # The game itself, without its window
    launcher.stop(info)
    assert info.replays is not None and Path(info.replays).is_dir()
    assert Path(info.replays) in [folder.resolve() for folder in cinema.archives()]


def test_a_program_that_ends_at_once_is_quoted(tmp_path: Path) -> None:
    program = tmp_path / "broken.py"
    program.write_text("import sys\nprint('There is no data folder here')\nsys.exit(3)\n", encoding="utf-8")
    with pytest.raises(LaunchFailure, match="ended at once with code 3. It said: There is no data folder here"):
        launcher.start(port=launcher.free_port(0), program=str(program), eyes=False, timeout=20)
    assert launcher.running() == []


def test_a_port_that_somebody_else_has(server: Callable[..., TapeServer], tmp_path: Path) -> None:
    """`defcon client start --port 5030` while the game itself runs there with its window open."""
    other = server("lobby", "idle")
    program = tmp_path / "late.py"
    program.write_text("import sys\nprint('port 5030 of 127.0.0.1 is not available')\nsys.exit(1)\n", encoding="utf-8")
    with pytest.raises(LaunchFailure, match=f"Port {other.port} is taken by another program"):
        launcher.start(program=str(program), port=other.port, eyes=False, timeout=20)
    assert launcher.running() == [] and not any(method == "quit" for _, method, _ in other.seen)


def test_a_client_of_ours_that_has_died_is_replaced(playback: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Somebody has closed it, or it crashed. The match is lost, and the next one can be played. Only for a client that nobody has named: whoever says --api wants
    that one and no other."""
    monkeypatch.setenv("DEFCON_HEADLESS", str(playback))
    monkeypatch.setattr(launcher, "DEFAULT_PORT", launcher.free_port(0))
    cockpit = Cockpit()
    try:
        try:
            client = cockpit.connect()
            client.reconnect_for = 0.3
            assert cockpit.started is not None and client.status().phase == "idle"
            client.quit()
        except NotReachable as error:
            raise AssertionError("nothing has died yet, and already nobody answers") from error
        give_up = time.monotonic() + 10.0
        while launcher.running() and time.monotonic() < give_up:
            time.sleep(0.02)
        assert launcher.running() == [], "it is gone"
        assert cockpit.client.status().phase == "idle"
    finally:
        cockpit.close()
        for info in launcher.running():
            launcher.stop(info)


def test_the_seat_of_a_program_that_has_ended_is_taken_only_once(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Claude Desktop has ended its servers without a word, and starts two of them anew at the same moment. Both find the old file."""
    alive = {"first": 1001, "second": 1002}
    monkeypatch.setattr(launcher.os, "getpid", lambda: alive.get(threading.current_thread().name, 1))
    monkeypatch.setattr(launcher, "_born", lambda pid: pid if pid in alive.values() else 0)
    file = home / "seats" / "owner-5999.json"
    file.parent.mkdir(parents=True)
    file.write_text(json.dumps({"pid": 999999, "born": 5, "program": "ended long ago"}), encoding="utf-8")
    got: dict[str, bool] = {}

    def program(name: str) -> threading.Thread:
        return threading.Thread(target=lambda: got.update({name: launcher.sit(5999, name)}), name=name, daemon=True)

    first, second, remove = program("first"), program("second"), launcher._remove

    def remove_late(path: Path) -> None:
        """The second one has seen that nobody lives there. Before it can do anything about that, the first one comes, sees the same, and sits down. If the
        first one has to wait until the second is done, that is fine as well."""
        if threading.current_thread() is second and not first.ident:
            first.start()
            first.join(0.5)
        remove(path)

    monkeypatch.setattr(launcher, "_remove", remove_late)
    second.start()
    for thread in (second, first):
        thread.join(5.0)
    assert sorted(got.values()) == [False, True], got
    there = launcher.sitter(5999)
    assert there is not None and got[there.program]


def test_what_is_registered_and_does_not_answer_is_forgotten(home: Path) -> None:
    file = home / "clients" / "1.json"
    file.parent.mkdir(parents=True)
    file.write_text(json.dumps({"pid": 1, "port": 1, "name": "", "command": [], "log": "", "started": 0.0}), encoding="utf-8")
    other = home / "clients" / "2.json"
    other.write_text("not from this version", encoding="utf-8")
    assert launcher.running() == []
    assert not file.exists() and other.exists(), "what cannot be read may belong to another version"


def test_a_program_that_is_not_there(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    with pytest.raises(LaunchFailure, match="is not a program that can be started"):
        launcher.find_program(str(tmp_path / "nothing"))
    monkeypatch.setenv("DEFCON_HEADLESS", str(tmp_path / "nothing either"))
    with pytest.raises(LaunchFailure, match="nothing either is not a program"):
        launcher.find_program()
    script = tmp_path / "game.py"
    script.write_text("", encoding="utf-8")
    assert launcher.find_program(str(script)) == [sys.executable, str(script.resolve())]


def test_a_port_that_is_taken_is_not_given_away(server: Callable[..., Any]) -> None:
    taken = server().port
    free = launcher.free_port(taken)
    assert free != taken and 0 < free < 65536


def test_tests_that_need_no_game_keep_away_from_the_usual_port() -> None:
    """Even if somebody plays there while they run."""
    with pytest.raises(NotReachable), GameClient(timeout=1.0, reconnect_for=0.0) as client:
        client.status()
