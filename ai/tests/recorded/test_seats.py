"""Who may play in which game client, when several programs of this package run at once. With programs that are really there and really end."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterator

import pytest

from defcon_ai import launcher
from defcon_ai.errors import NotReachable
from defcon_ai.launcher import ClientInfo, InUse, LaunchFailure, Sitter
from defcon_testkit import TESTS
from defcon_testkit.server import TapeServer

from .test_launching import PLAYBACK

SOURCE = str(Path(launcher.__file__).parent.parent)
Serve = Callable[..., TapeServer]


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Clients and seats of these tests are nobody else's, and the usual port is one that nobody uses."""
    monkeypatch.setenv("DEFCON_AI_HOME", str(tmp_path / "home"))
    for name in ("DEFCON_HEADLESS", "DEFCON_GAME", "DEFCON_DATA", "DEFCON_API", "DEFCON_API_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(launcher, "DEFAULT_PORT", launcher.free_port(0))
    return tmp_path / "home"


@pytest.fixture
def playback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """What is started here instead of the game: a program that behaves like a client which is in no match."""
    program = tmp_path / "playback.py"
    program.write_text(PLAYBACK.format(paths=[str(TESTS), SOURCE]), encoding="utf-8")
    monkeypatch.setenv("DEFCON_HEADLESS", str(program))
    return program


@pytest.fixture
def another() -> Iterator[Callable[..., tuple[int, Callable[[], None]]]]:
    """Another program that takes a seat. Returns the number of its process and what ends it, without giving it a chance to tidy up."""
    programs: list[subprocess.Popen[str]] = []

    def run(port: int, name: str = "defcon-mcp") -> tuple[int, Callable[[], None]]:
        code = f"import os, sys; sys.path.insert(0, {SOURCE!r}); from defcon_ai import launcher; print(os.getpid(), launcher.sit({port}, {name!r}), flush=True); sys.stdin.read(1); os._exit(0)"
        program = subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        programs.append(program)
        assert program.stdout is not None and program.stdin is not None
        pid, taken = program.stdout.readline().split()
        assert taken == "True"

        def end() -> None:
            if program.stdin and not program.stdin.closed:
                program.stdin.close()
            program.wait(20)

        return int(pid), end

    yield run
    for program in programs:
        if program.stdin and not program.stdin.closed:
            program.stdin.close()
        program.wait(20)
        if program.stdout:
            program.stdout.close()


def register(port: int, pid: int = 0, **more: Any) -> ClientInfo:
    """Writes down a client as one that we started. The process is ours, which certainly lives."""
    pid = pid or os.getpid()
    info = ClientInfo(pid, port, "Guest", ["defcon-headless"], "", time.time(), **{"born": launcher._born(pid), **more})
    info.file.parent.mkdir(parents=True, exist_ok=True)
    info.file.write_text(json.dumps(info.__dict__), encoding="utf-8")
    return info


def asked(game: TapeServer, method: str) -> bool:
    return any(name == method for _, name, _ in game.seen)


# ---------------------------------------------------------------------------------------------------------------------
# Processes and seats


def test_a_process_is_known_by_its_number_and_by_when_it_began(another: Callable[..., Any]) -> None:
    pid, end = another(1)
    born = launcher._born(pid)
    assert born > 1 and launcher._born(pid) == born and launcher._lives(pid, born)
    assert not launcher._lives(pid, born + 1), "another process has the number of the one that we knew"
    end()
    assert launcher._born(pid) == 0 and not launcher._lives(pid, born)
    assert launcher._born(0) == launcher._born(-1) == 0


def test_asking_for_a_process_does_nothing_to_it(another: Callable[..., Any]) -> None:
    """os.kill(pid, 0) is a question on Linux, and a Ctrl+C on Windows."""
    pid, _ = another(1)
    for _ in range(5):
        assert launcher._born(pid) > 1
    time.sleep(0.2)
    assert launcher._born(pid) > 1 and launcher._born(os.getpid()) > 1


def test_a_seat_is_taken_and_given_back(home: Path) -> None:
    assert launcher.sitter(5191) is None
    assert launcher.sit(5191, "defcon-player")
    there = launcher.sitter(5191)
    assert there == Sitter(os.getpid(), launcher._born(os.getpid()), "defcon-player") and str(there) == f"defcon-player (process {os.getpid()})"
    assert launcher.sit(5191, "defcon-player"), "it is ours already"
    launcher.stand_up(5191)
    assert launcher.sitter(5191) is None and not list((home / "seats").glob("owner-*"))


def test_a_seat_is_free_again_when_its_program_was_killed(another: Callable[..., Any]) -> None:
    pid, end = another(5191)
    assert str(launcher.sitter(5191)) == f"defcon-mcp (process {pid})"
    assert not launcher.sit(5191, "defcon-player")
    launcher.stand_up(5191)
    assert launcher.sitter(5191) is not None, "only its own program gives a seat back"
    end()
    assert launcher.sitter(5191) is None and launcher.sit(5191, "defcon-player")
    launcher.stand_up(5191)


def test_a_seat_that_cannot_be_read_or_written_keeps_nobody_from_playing(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    file = home / "seats" / "owner-5191.json"
    file.parent.mkdir(parents=True)
    file.write_text("{half a", encoding="utf-8")
    assert launcher.sitter(5191) is None and launcher.sit(5191, "defcon-player")
    launcher.stand_up(5191)
    (home / "a file").write_text("", encoding="utf-8")
    monkeypatch.setenv("DEFCON_AI_HOME", str(home / "a file" / "is no folder"))
    assert launcher.sit(5191, "defcon-player") and launcher.sitter(5191) is None


# ---------------------------------------------------------------------------------------------------------------------
# Starting and stopping


def test_whoever_starts_a_client_sits_in_it(playback: Path) -> None:
    info = launcher.start(eyes=False, timeout=60, by="defcon-mcp")
    assert info.born == launcher._born(info.pid) > 1
    assert str(launcher.sitter(info.port)) == f"defcon-mcp (process {os.getpid()})"
    launcher.stop(info)
    assert launcher.sitter(info.port) is None and not launcher._lives(info.pid, info.born)


def test_two_that_start_at_the_same_moment_get_two_clients(playback: Path, another: Callable[..., Any]) -> None:
    """The other one has chosen the usual port, and its client does not listen yet."""
    another(launcher.DEFAULT_PORT)
    info = launcher.start(eyes=False, timeout=60)
    try:
        assert info.port != launcher.DEFAULT_PORT
        with pytest.raises(LaunchFailure, match=r"is taken: defcon-mcp \(process \d+\) is starting a client there"):
            launcher.start(port=launcher.DEFAULT_PORT, eyes=False, timeout=60)
    finally:
        launcher.stop(info)


def test_the_one_that_answers_must_be_the_one_that_was_started(server: Serve, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Somebody whose files are elsewhere was faster. Our client needs half a second to find that out, and the other one answers all the time."""
    other = server("lobby", "idle")
    program = tmp_path / "defcon-headless"
    program.write_text(f"import sys, time\ntime.sleep(0.6)\nprint('port {other.port} of 127.0.0.1 is not available')\nsys.exit(1)\n", encoding="utf-8")
    command = [sys.executable, "-u", str(program)]
    monkeypatch.setattr(launcher, "find_program", lambda explicit=None: command)
    monkeypatch.setattr(sys, "executable", "another Python")                        # So that it does not count as the mock of the tests, whose log says nothing
    monkeypatch.setattr(launcher, "_take_port", lambda wanted, me: other.port)
    with pytest.raises(LaunchFailure, match="ended at once with code 1. It said: port .* is not available"):
        launcher.start(eyes=False, timeout=60)
    assert launcher.running() == [] and not asked(other, "quit")


def test_a_client_is_not_stopped_under_somebody_else(server: Serve, another: Callable[..., Any]) -> None:
    game = server("lobby", "idle")
    info = register(game.port, another(1)[0])               # A process of its own. If it is ever ended here, that must not be the one that runs the tests
    pid, _ = another(game.port)
    with pytest.raises(InUse, match=rf"port {game.port} is in use: defcon-mcp \(process {pid}\) plays in it") as refused:
        launcher.stop(info)
    assert refused.value.message.endswith(f"{launcher.typed()} client stop --port {game.port}")
    assert refused.value.code == "in_use" and not asked(game, "quit") and info.file.exists()


def test_a_program_that_is_on_its_way_out_keeps_nobody_waiting(playback: Path, another: Callable[..., Any]) -> None:
    """Whoever closes Claude Desktop and then types `defcon client stop`, and the janitor of an arena that was killed."""
    info = launcher.start(eyes=False, timeout=60)
    launcher.stand_up(info.port)
    _, end = another(info.port)
    threading.Timer(0.3, end).start()
    launcher.stop(info)
    assert not launcher._lives(info.pid, info.born)


def test_a_client_that_is_named_is_stopped_all_the_same(playback: Path, another: Callable[..., Any]) -> None:
    info = launcher.start(eyes=False, timeout=60)
    launcher.stand_up(info.port)
    another(info.port)
    launcher.stop(info, force=True)
    assert not launcher._lives(info.pid, info.born) and launcher.running() == []


def test_whoever_has_the_port_after_our_client_ended_is_left_alone(server: Serve, another: Callable[..., Any]) -> None:
    game = server("lobby", "idle")
    pid, end = another(1)
    info = register(game.port, pid)
    end()
    launcher.stop(info)
    assert not asked(game, "quit") and not info.file.exists()
    info = register(game.port, pid, born=5)
    assert launcher.running() == [] and not info.file.exists() and game.greeted == []


def test_a_client_that_is_busy_is_not_forgotten(home: Path) -> None:
    info = register(launcher.free_port(0))
    assert launcher.running() == [] and info.file.exists(), "its process lives, it only does not answer now"


def test_the_matches_of_a_client_are_recorded_where_it_was_said(playback: Path, tmp_path: Path) -> None:
    playback.write_text(playback.read_text("utf-8").replace("print(", "import os\nprint(os.environ.get('DEFCON_REPLAYS'), "), encoding="utf-8")
    info = launcher.start(eyes=False, timeout=60, record=tmp_path / "my replays")
    try:
        said = Path(info.log).read_text("utf-8")
        assert info.replays == str(tmp_path / "my replays") and Path(info.replays).is_dir()
        assert said.startswith(info.replays) and "'--record'" in said
        assert [client.replays for client in launcher.running()] == [info.replays]
    finally:
        launcher.stop(info)
    info = launcher.start(eyes=False, timeout=60)
    launcher.stop(info)
    assert info.replays is None and "--record" not in Path(info.log).read_text("utf-8")


def test_what_a_program_plays_stays_out_of_the_archive_of_the_person(playback: Path, home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The game records every match without being asked, and its war archive holds the last fifty. Without a window it is ours, and so are its matches."""
    monkeypatch.setenv("DEFCON_GAME", str(playback))
    monkeypatch.delenv("DEFCON_REPLAYS", raising=False)

    def folder_of(**options: Any) -> str | None:
        info = launcher.start(timeout=60, **options)
        launcher.stop(info)
        return info.replays

    assert folder_of(eyes=True) == str(home / "replays") and (home / "replays").is_dir()
    assert folder_of(eyes=False) is None
    assert folder_of(eyes=True, record=home / "asked for") == str(home / "asked for")
    monkeypatch.setenv("DEFCON_REPLAYS", str(home / "of the user"))
    assert folder_of(eyes=True) == str(home / "of the user"), "whoever has set the variable has decided"
    assert folder_of(eyes=False) is None


# ---------------------------------------------------------------------------------------------------------------------
# Which client a program gets


def test_a_second_program_gets_a_client_of_its_own(playback: Path, server: Serve, another: Callable[..., Any], monkeypatch: pytest.MonkeyPatch) -> None:
    """Two chats in Claude Desktop: the second one used to land in the match of the first."""
    first = server("match", "defcon3_scouting")
    monkeypatch.setattr(launcher, "DEFAULT_PORT", first.port)
    register(first.port)
    another(first.port)
    client, info = launcher.connect_or_start(name="defcon-player")
    try:
        assert info is not None and client.port != first.port and client.status().phase == "idle"
        assert launcher.sitter(info.port) == Sitter(os.getpid(), launcher._born(os.getpid()), "defcon-player")
        assert not asked(first, "leave") and not asked(first, "quit")
    finally:
        client.close()
        if info:
            launcher.stop(info)


def test_a_client_that_nobody_plays_in_is_used(server: Serve) -> None:
    """`defcon client start --port ...`, then a player. Or a chat that was killed, and its client is still in the match."""
    game = server("match", "defcon3_scouting")
    register(game.port)
    client, info = launcher.connect_or_start(name="defcon-player")
    assert info is None and client.port == game.port
    assert str(launcher.sitter(game.port)).startswith("defcon-player")
    client.close()
    assert launcher.sitter(game.port) is None, "the seat is given back with the connection"


def test_a_client_that_was_left_behind_is_taken_over_and_stopped_in_the_end(playback: Path, another: Callable[..., Any]) -> None:
    """A player was killed, and its client goes on without it. Whoever finds it plays in it, and does not leave it behind a second time."""
    abandoned = launcher.start(eyes=False, timeout=60, stays=False)
    launcher.stand_up(abandoned.port)
    client, info = launcher.connect_or_start(name="defcon-player")
    assert info is not None and (info.pid, info.stays) == (abandoned.pid, False) and client.port == abandoned.port
    client.close()
    assert str(launcher.sitter(info.port)).startswith("defcon-player"), "nobody else gets it before it is stopped"
    launcher.stop(info)
    assert launcher.sitter(info.port) is None and not launcher._lives(abandoned.pid, abandoned.born)


def test_a_client_of_somebody_else_is_left_alone_until_it_is_named(server: Serve, playback: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    game = server("match", "defcon3_scouting")
    monkeypatch.setattr(launcher, "DEFAULT_PORT", game.port)
    with pytest.raises(NotReachable, match=f"was not started here, so it is left alone. To play in it, name it: --api 127.0.0.1:{game.port}"):
        launcher.connect_or_start(may_start=False)
    client, info = launcher.connect_or_start()
    assert info is not None and client.port != game.port
    client.close()
    launcher.stop(info)
    assert {method for _, method, _ in game.seen} == {"hello"}
    monkeypatch.setenv("DEFCON_API", f"127.0.0.1:{game.port}")
    client, info = launcher.connect_or_start(name="defcon-mcp")
    assert info is None and client.port == game.port and launcher.sitter(game.port) is not None
    client.close()


def test_whoever_names_a_client_gets_it_even_if_it_is_taken(server: Serve, another: Callable[..., Any]) -> None:
    game = server("match", "defcon3_scouting")
    pid, _ = another(game.port)
    client, _ = launcher.connect_or_start(game.address, name="defcon-player")
    assert client.status().phase == "playing"
    client.close()
    there = launcher.sitter(game.port)
    assert there is not None and there.pid == pid, "the seat stays with the one who had it"


def test_the_game_with_its_window_open_is_joined_and_its_match_is_not_ended(server: Serve, monkeypatch: pytest.MonkeyPatch) -> None:
    """Somebody has started the game with --api-port and plays. A program may help, but the match is not its to leave."""
    game = server("match", "defcon3_scouting")
    game.answers["hello"] = lambda params: {"result": {"protocol": 1, "game": "Defcon", "version": "1.6", "headless": False}}
    for method in ("leave", "quit", "host", "join"):
        game.answers[method] = lambda params: {"result": {"port": 5010}}
    monkeypatch.setattr(launcher, "DEFAULT_PORT", game.port)
    client, info = launcher.connect_or_start(name="defcon-mcp", may_start=False)
    assert info is None and client.port == game.port and client.status().phase == "playing"
    for end in (client.leave, client.quit):
        with pytest.raises(InUse, match="started by somebody else"):
            end()
    assert not asked(game, "leave") and not asked(game, "quit")
    client.host_game("a match of its own")
    client.leave()
    assert asked(game, "leave"), "what it has opened itself it may leave"
    with pytest.raises(InUse):
        client.leave()
    client.close()


def test_the_doctor_can_say_whose_client_answers(server: Serve, another: Callable[..., Any], monkeypatch: pytest.MonkeyPatch) -> None:
    game = server("lobby", "idle")
    assert launcher.whose(launcher.free_port(0)) is None
    assert launcher.whose(game.port) == f"A game client that was not started here answers on port {game.port}. The tools leave it alone unless it is named: --api 127.0.0.1:{game.port}"
    register(game.port)
    assert launcher.whose(game.port) == f"The game client on port {game.port} was started here, and nobody plays in it."
    pid, _ = another(game.port)
    assert launcher.whose(game.port) == f"The game client on port {game.port} was started here, and defcon-mcp (process {pid}) plays in it."

