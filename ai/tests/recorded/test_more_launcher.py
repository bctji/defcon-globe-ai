"""Starting, finding and ending game clients once more: what a client is told, what stays behind when something goes wrong, and which client a program gets.
Small programs stand in for the game. Whatever becomes of a test, they end with it."""

from __future__ import annotations

import itertools
import json
import os
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Iterator

import pytest

from defcon_ai import cli, launcher
from defcon_ai.errors import NotReachable
from defcon_ai.launcher import ClientInfo, InUse, LaunchFailure
from defcon_testkit import defect
from defcon_testkit.server import TapeServer
from defcon_testkit.world import Clock

Game = Callable[..., str]
Processes = list[subprocess.Popen[Any]]
Serve = Callable[..., TapeServer]

SOURCE = str(Path(launcher.__file__).parent.parent)
PORTS = itertools.count(20000 + os.getpid() % 400 * 30)         # Below those that the system gives to any connection, so that nobody has one before our client does
posix = pytest.mark.skipif(os.name == "nt", reason="Windows has it in another way")

# A client that is in no match and answers what the launcher asks. The first line of its log says what it was told. Like the real one it goes to the folder of
# its data first
GAME = """
import json, os, socketserver, sys, threading
threading.Timer(60.0, os._exit, [9]).start()
options, token = sys.argv[1:], os.environ.get("DEFCON_API_TOKEN")
data = options[options.index("--data") + 1] if "--data" in options else ""
if os.path.isdir(data):
    os.chdir(data)
replays = os.environ.get("DEFCON_REPLAYS")
print(json.dumps({"options": options, "replays": replays and os.path.abspath(replays), "temporary": os.environ.get("TMPDIR")}))

class Connection(socketserver.StreamRequestHandler):
    def handle(self):
        for line in self.rfile:
            request = json.loads(line)
            method, given = request["method"], request.get("params") or {}
            known = {"hello": {"protocol": 1, "game": "Defcon", "version": "1.6", "headless": True}, "status": {"phase": "idle", "can_see": SEES}}
            answer = {"result": known.get(method, {})}
            if method == "hello" and given.get("token") != token:
                answer = {"error": {"code": "unauthorised", "message": "This client wants a token."}}
            if method == "quit":
                print("told to quit", flush=True)
            self.wfile.write(json.dumps({"id": request["id"], **answer}).encode() + b"\\n")
            if method == "quit" and QUITS:
                os._exit(0)

class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = daemon_threads = True

port = int(options[options.index("--api-port") + 1])
with Server(("127.0.0.1", port), Connection) as server:
    print(f"Agent API on 127.0.0.1:{port}", flush=True)
    server.serve_forever()
"""


@pytest.fixture(autouse=True)
def processes(monkeypatch: pytest.MonkeyPatch) -> Iterator[Processes]:
    """All that is started while a test runs, one after the other. What still runs at its end is ended."""
    started: Processes = []
    popen = subprocess.Popen

    def start(*arguments: Any, **options: Any) -> subprocess.Popen[Any]:
        started.append(popen(*arguments, **options))
        return started[-1]

    monkeypatch.setattr(subprocess, "Popen", start)
    yield started
    for process in started:
        with process:
            process.kill()


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Clients and seats of these tests are nobody else's, and neither is the usual port."""
    monkeypatch.setenv("DEFCON_AI_HOME", str(tmp_path / "home"))
    for name in ("DEFCON_HEADLESS", "DEFCON_GAME", "DEFCON_DATA", "DEFCON_EYES", "DEFCON_REPLAYS", "DEFCON_WINE", "DEFCON_API", "DEFCON_API_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(launcher, "DEFAULT_PORT", launcher.free_port(next(PORTS)))
    return tmp_path / "home"


@pytest.fixture
def game(tmp_path: Path) -> Game:
    """Writes such a program. `sees`: it can draw. `quits`: it ends when it is told to."""

    def write(name: str = "client.py", sees: bool = False, quits: bool = True) -> str:
        file = tmp_path.resolve() / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(f"SEES, QUITS = {sees}, {quits}\n{GAME}", encoding="utf-8")
        return str(file)

    return write


@pytest.fixture
def silent(tmp_path: Path) -> str:
    """A program that runs and never answers."""
    file = tmp_path.resolve() / "silent.py"
    file.write_text("import time\ntime.sleep(60)\n", encoding="utf-8")
    return str(file)


def told(info: ClientInfo) -> dict[str, Any]:
    """What a client was told when it was started: its options, and what it found in its environment."""
    return dict(json.loads(Path(info.log).read_text("utf-8").splitlines()[0]))


def option(info: ClientInfo, name: str) -> str | None:
    options = told(info)["options"]
    return str(options[options.index(name) + 1]) if name in options else None


def register(port: int, pid: int, **more: Any) -> ClientInfo:
    """Writes a client down as one that we started."""
    info = ClientInfo(pid, port, "", [], "", 0.0, **{"born": launcher._born(pid), **more})
    info.file.parent.mkdir(parents=True, exist_ok=True)
    info.file.write_text(json.dumps(info.__dict__), encoding="utf-8")
    return info


def one_that_has_ended() -> int:
    """The number of a process that is gone."""
    process = subprocess.Popen([sys.executable, "-c", ""])
    process.wait(20)
    return process.pid


def refusal() -> str:
    """What a program hears that may not start a client of its own."""
    with pytest.raises(NotReachable) as refused:
        launcher.connect_or_start(name="defcon-mcp", may_start=False)
    return refused.value.message


# ---------------------------------------------------------------------------------------------------------------------
# Which program is started, and what it is told


def test_the_game_itself_is_only_for_those_who_have_named_no_program(game: Game, monkeypatch: pytest.MonkeyPatch) -> None:
    """It can draw for models that see. Whoever names a client gets that one, and DEFCON_EYES=0 is for those who want no pictures."""
    drawing, small, mine = game("drawing.py", sees=True), game("small.py"), game("mine.py")
    monkeypatch.setenv("DEFCON_GAME", drawing)

    def started(**options: Any) -> tuple[str, bool]:
        info = launcher.start(timeout=20, **options)
        launcher.stop(info)
        return info.command[1], "--no-window" in told(info)["options"]

    assert started() == (drawing, True)
    assert started(program=mine) == (mine, False)
    monkeypatch.setenv("DEFCON_HEADLESS", small)
    assert started() == (small, False)
    monkeypatch.delenv("DEFCON_HEADLESS")
    monkeypatch.setattr(launcher, "find_program", lambda explicit=None: [sys.executable, small])
    monkeypatch.setenv("DEFCON_EYES", "0")
    assert started() == (small, False)


def test_a_game_that_cannot_draw_here_makes_room_for_the_small_client(game: Game, processes: Processes, monkeypatch: pytest.MonkeyPatch) -> None:
    """As on a server without a display. Only one of the two may stay, or a client that nobody has asked for runs there for ever."""
    blind, small = game("blind.py"), game("small.py")
    monkeypatch.setenv("DEFCON_GAME", blind)
    monkeypatch.setattr(launcher, "find_program", lambda explicit=None: [sys.executable, small])
    info = launcher.start(timeout=20)
    assert info.command[1] == small and launcher.running() == [info]
    processes[0].wait(20)
    launcher.stop(info)


def test_a_folder_of_the_game_that_is_named_wins_over_the_others(game: Game, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The entry for Claude Desktop sets DEFCON_DATA for everything that is started there. An album still needs its own copy of the data, with other settings."""
    program, folders = game("package/bin/client.py"), {name: tmp_path.resolve() / name for name in ("package", "for all", "for this one")}
    for folder in folders.values():
        (folder / "data").mkdir(parents=True)

    def data(**options: Any) -> str | None:
        info = launcher.start(program=program, eyes=False, timeout=20, **options)
        launcher.stop(info)
        return option(info, "--data")

    assert data() == str(folders["package"]), "the one that the program lies in"
    monkeypatch.setenv("DEFCON_DATA", str(folders["for all"]))
    assert data() == str(folders["for all"])
    assert data(data=str(folders["for this one"])) == str(folders["for this one"])


@posix
def test_a_client_that_runs_through_wine_is_told_what_wine_needs(game: Game, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Its paths are those of Windows, as `winepath` says them, and TMPDIR would kill it where nobody is logged in: also when its matches are recorded."""
    says = """echo "wine: started for the first time"; [ "$1" = -w ] && printf '%s\\n' 'G:\\globe' || echo "$2" """
    (tmp_path / "bin").mkdir()
    for name, script in (("wine", f'exec "{sys.executable}" "$@"'), ("winepath", says)):
        (tmp_path / "bin" / name).write_text(f"#!/bin/sh\n{script}\n", encoding="utf-8")
        (tmp_path / "bin" / name).chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    monkeypatch.setattr(os, "getuid", lambda: 987654321)            # Nobody is logged in under this number
    info = launcher.start(program=game("defcon-headless.exe"), data=str(tmp_path), eyes=False, timeout=20, record=tmp_path / "replays")
    launcher.stop(info)
    assert info.command[0] == str(tmp_path / "bin" / "wine") and option(info, "--data") == "G:\\globe"
    assert told(info)["temporary"] is None and told(info)["replays"] == info.replays


@posix
def test_ctrl_c_at_the_terminal_does_not_reach_the_client(game: Game) -> None:
    """The terminal sends it to all processes of the group in front. Whoever plays wants to leave the match then, and needs the client for that."""
    info = launcher.start(program=game(), eyes=False, timeout=20)
    assert os.getpgid(info.pid) != os.getpgrp()
    launcher.stop(info)


def test_a_port_that_was_just_given_back_can_be_asked_for_again(game: Game) -> None:
    """`defcon client stop`, and at once `defcon client start` with the same --port. For a minute the system gives such a port only to those who insist, as the
    game does."""
    port = launcher.DEFAULT_PORT
    with socket.create_server(("127.0.0.1", port)) as listener, socket.create_connection(("127.0.0.1", port)) as there:
        here, _ = listener.accept()
        here.close()
        assert there.recv(1) == b"", "the port has to wait if its own side hangs up first"
    info = launcher.start(program=game(), port=port, eyes=False, timeout=20)
    assert info.port == port
    launcher.stop(info)


@pytest.mark.parametrize("wish, folder", [("my replays", "work/my replays"), ("~/my replays", "me/my replays")], ids=["from the current folder", "with a tilde"])
@defect("launcher.py:555", "DEFCON_REPLAYS is passed on as it is, and the game goes to the folder of its data before it looks. With a path that begins in our current "
                           "folder, or with ~, we make one folder and the game looks for another: the recordings lie where nobody looks for them, or there are none")
def test_the_game_records_in_the_folder_that_we_have_made_for_it(wish: str, folder: str, game: Game, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    place = tmp_path.resolve()
    for name in ("work", "me", "globe/data"):
        (place / name).mkdir(parents=True)
    monkeypatch.chdir(place / "work")
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(place / "me"))
    monkeypatch.setenv("DEFCON_REPLAYS", wish)
    info = launcher.start(program=game(), eyes=True, data=str(place / "globe"), timeout=20)
    launcher.stop(info)
    assert told(info)["replays"] == info.replays == str(place / folder)


# ---------------------------------------------------------------------------------------------------------------------
# A start that fails


def test_a_client_that_does_not_answer_in_time_is_ended(silent: str, processes: Processes) -> None:
    """It runs in the background and is in no list yet, so nobody else can end it."""
    with pytest.raises(LaunchFailure, match="does not answer after 0.2 seconds"):
        launcher.start(program=silent, eyes=False, timeout=0.2)
    processes[0].wait(20)
    assert launcher.sitter(launcher.DEFAULT_PORT) is None, "others may have the port now"


def test_the_end_of_the_log_says_why_a_client_did_not_start(tmp_path: Path) -> None:
    program = tmp_path / "broken.py"
    program.write_text("for part in range(9):\n    print('loading part', part)\nprint('There is no data folder here')\nraise SystemExit(1)\n", encoding="utf-8")
    with pytest.raises(LaunchFailure) as failure:
        launcher.start(program=str(program), eyes=False, timeout=20)
    assert failure.value.message.endswith("It said: loading part 6 / loading part 7 / loading part 8 / There is no data folder here")


@defect("launcher.py:568-584", "only the end of its time ends a client that does not answer yet. When its start is broken off (Ctrl+C, a program that is told to end), it "
                               "runs on in the background, at the usual port and in no list: `defcon client stop --all` says that there is none", raises=pytest.fail.Exception, at="the client still runs")
def test_a_start_that_is_broken_off_leaves_no_client_behind(silent: str, processes: Processes, monkeypatch: pytest.MonkeyPatch) -> None:
    clock = Clock()

    def ctrl_c(seconds: float) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(clock, "sleep", ctrl_c)
    monkeypatch.setattr(launcher, "time", clock)
    with pytest.raises(KeyboardInterrupt):
        launcher.start(program=silent, eyes=False, timeout=20)
    try:
        processes[0].wait(1.0)
    except subprocess.TimeoutExpired:
        pytest.fail("the client still runs")


@defect("launcher.py:547-559", "`sit` goes on where nothing can be written, because it is better to play than not. The start of a client ends in a traceback there, and a "
                               "model reads that it is a mistake in defcon-mcp", raises=OSError)
def test_where_nothing_can_be_written_a_client_starts_or_the_reason_is_told(game: Game, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "in the way").write_text("", encoding="utf-8")
    monkeypatch.setenv("DEFCON_AI_HOME", str(tmp_path / "in the way" / "home"))
    try:
        launcher.stop(launcher.start(program=game(), eyes=False, timeout=20))
    except LaunchFailure as failure:
        assert "in the way" in failure.message


# ---------------------------------------------------------------------------------------------------------------------
# Ending what was started, and nothing else


def test_a_client_that_wants_a_token_is_found_and_told_to_quit(game: Game, monkeypatch: pytest.MonkeyPatch) -> None:
    """Whoever could start it with the token has to be able to end it as well."""
    monkeypatch.setenv("DEFCON_API_TOKEN", "between us")
    info = launcher.start(program=game(), eyes=False, timeout=20)
    assert launcher.running() == [info]
    launcher.stop(info)
    assert "told to quit" in Path(info.log).read_text("utf-8")


def test_a_client_that_does_not_quit_when_it_is_told_to_is_ended(game: Game, processes: Processes) -> None:
    info = launcher.start(program=game(quits=False), eyes=False, timeout=20)
    launcher.stop(info, timeout=0.2)
    processes[0].wait(20)
    assert "told to quit" in Path(info.log).read_text("utf-8") and not info.file.exists()


def test_a_client_that_still_writes_its_recording_is_left_to_it(server: Serve, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """It hangs up as soon as it is told to quit, and then needs a while for a long match. Ended by force it would lose the last half minute of it."""
    recording, clock, game = tmp_path / "recording", Clock(), server("lobby", "idle", port=launcher.DEFAULT_PORT)
    client = subprocess.Popen([sys.executable, "-c", "import sys; sys.stdin.read(); open(sys.argv[1], 'w').write('complete')", str(recording)], stdin=subprocess.PIPE)
    done = clock.now + 9.0

    def hang_up(parameters: dict[str, Any]) -> dict[str, Any]:
        game.refuse()
        return {"result": {}}

    def sleep(seconds: float) -> None:
        clock.now += seconds
        if clock.now > done and client.returncode is None:
            client.communicate(timeout=20)

    game.answers["quit"] = hang_up
    monkeypatch.setattr(clock, "sleep", sleep)
    monkeypatch.setattr(launcher, "time", clock)
    launcher.stop(register(game.port, client.pid))
    assert game.asked("quit") and recording.is_file() and recording.read_text("utf-8") == "complete"


@defect("cli.py:673-688, launcher.py:637-644", "`running` leaves out a client of ours that does not answer, and `defcon client stop` knows no other list. So the one that "
                                               "needs it most, a client that hangs, cannot be stopped: No client is running that was started here", raises=pytest.fail.Exception, at="It still runs")
def test_a_client_of_ours_that_hangs_can_be_stopped(silent: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    client = subprocess.Popen([sys.executable, silent])
    info = register(launcher.DEFAULT_PORT, client.pid)
    monkeypatch.setattr(launcher, "time", Clock())
    cli.main(["client", "stop", "--port", str(info.port)])
    try:
        client.wait(1.0)
    except subprocess.TimeoutExpired:
        pytest.fail(f"It still runs, and the answer was: {capsys.readouterr().out.strip()}")


@defect("launcher.py:678", "the file in the register is named by the port alone, and `stop` deletes it even if a new client has written it since. That one runs on, "
                           "and is in no list")
def test_whoever_has_the_port_by_now_stays_in_the_register(server: Serve) -> None:
    game = server("lobby", "idle", port=launcher.DEFAULT_PORT)
    old, new = register(game.port, one_that_has_ended(), born=5), register(game.port, os.getpid())
    launcher.stop(old)
    assert not game.asked("quit") and launcher.running() == [new]


@defect("launcher.py:634", "the file of an earlier version does not say when its process began, and then nobody looks whether that process is there at all: whoever "
                           "answers at its port by now counts as started here. `defcon client stop` ends his game, and a program that may only visit may leave his match")
def test_an_old_file_does_not_make_the_game_of_somebody_else_ours(server: Serve, home: Path) -> None:
    game = server("match", "defcon3_scouting", port=launcher.DEFAULT_PORT)
    old = {"pid": one_that_has_ended(), "port": game.port, "name": "", "command": [], "log": "", "started": 0.0}
    (home / "clients").mkdir(parents=True)
    (home / "clients" / f"{game.port}.json").write_text(json.dumps(old), encoding="utf-8")
    assert launcher.running() == []


@posix
@pytest.mark.skipif(not hasattr(os, "waitid"), reason="here nobody can wait for a process without taking notice of its end")
@defect("launcher.py:665-677", "where there is no /proc (macOS), a client of ours that has ended counts as living until somebody takes notice of its end, and `stop` does "
                               "that only after it has waited for it: 15 seconds for every program that closes its client, and at last SIGTERM for nobody")
def test_a_client_that_has_ended_is_not_waited_for_where_there_is_no_proc(monkeypatch: pytest.MonkeyPatch) -> None:
    read, clock = Path.read_text, Clock()

    def without_proc(path: Path, *arguments: Any, **options: Any) -> str:
        if path.parts[:2] == ("/", "proc"):
            raise FileNotFoundError(2, "No such file or directory", str(path))
        return read(path, *arguments, **options)

    monkeypatch.setattr(Path, "read_text", without_proc)
    client = subprocess.Popen([sys.executable, "-c", ""])
    info = register(launcher.DEFAULT_PORT, client.pid)
    os.waitid(os.P_PID, client.pid, os.WEXITED | os.WNOWAIT)
    monkeypatch.setattr(launcher, "time", clock)
    began = clock.now
    launcher.stop(info)
    assert clock.now - began < 1.0


# ---------------------------------------------------------------------------------------------------------------------
# Which client a program gets


def with_its_window_open(server: Serve) -> TapeServer:
    """The game as a person has started it, at the usual port."""
    game = server("match", "defcon3_scouting", port=launcher.DEFAULT_PORT)
    game.answers["hello"] = lambda params: {"result": {"protocol": 1, "game": "Defcon", "version": "1.6", "headless": False}}
    return game


def test_a_client_on_another_computer_takes_no_seat_here(server: Serve, monkeypatch: pytest.MonkeyPatch) -> None:
    """The seats are those of this computer. At the same port of this one there may be a client that somebody wants to play in."""
    friends, connect = server("match", "defcon3_scouting", port=launcher.DEFAULT_PORT), socket.create_connection
    monkeypatch.setattr(socket, "create_connection", lambda address, *a, **o: connect(("127.0.0.1", address[1]) if address[0] == "100.64.0.7" else address, *a, **o))
    client, _ = launcher.connect_or_start(f"100.64.0.7:{friends.port}", name="defcon-player")
    assert client.status().phase == "playing" and launcher.sitter(friends.port) is None
    client.close()


def test_a_match_that_a_program_has_joined_itself_is_its_own_to_leave(server: Serve) -> None:
    game = with_its_window_open(server)
    game.answers["join"] = game.answers["leave"] = lambda params: {"result": {}}
    client, _ = launcher.connect_or_start(name="defcon-mcp", may_start=False)
    with pytest.raises(InUse):
        client.leave()
    client.join("100.64.0.7")
    client.leave()
    assert len(game.asked("leave")) == 1
    client.close()


def test_a_game_that_does_not_talk_to_us_keeps_nobody_from_playing(server: Serve, game: Game, monkeypatch: pytest.MonkeyPatch) -> None:
    """The client at the usual port wants a token. Whoever has none gets a client of his own, and is called there what he has asked for."""
    other = server("match", "defcon3_scouting", port=launcher.DEFAULT_PORT, token="somebody else's")
    monkeypatch.setenv("DEFCON_HEADLESS", game())
    client, info = launcher.connect_or_start(name="defcon-mcp", player="Tester")
    assert info is not None and client.port == info.port != other.port
    there = launcher.sitter(info.port)
    assert option(info, "--name") == "Tester" and there is not None and there.program == "defcon-mcp"
    client.close()
    launcher.stop(info)


@pytest.mark.parametrize("token, protocol, reason", [("somebody else's", 1, "token"), (None, 2, "version")], ids=["it wants a token", "it is of another version"])
@defect("launcher.py:774-785", "what is wrong with the client at the usual port is thrown away. Whoever may not start one reads `All game clients that run here are "
                               "taken: .`, and nobody is in the list")
def test_whoever_gets_no_client_hears_what_is_wrong_with_the_one_that_is_there(token: str | None, protocol: int, reason: str, server: Serve) -> None:
    game = server("lobby", "idle", port=launcher.DEFAULT_PORT, token=token)
    if token is None:
        game.answers["hello"] = lambda params: {"result": {"protocol": protocol, "game": "Defcon", "version": "1.7", "headless": False}}
    said = refusal()
    assert reason in said and "are taken" not in said


@defect("launcher.py:779-781", "a second program is kept from the game with its window open by the words for a headless client: it was not started here, and to play in "
                               "it, name it. Whoever does that plays in one seat with the first program, and each gives the other's units orders")
def test_a_second_program_hears_that_somebody_plays_in_the_open_game_already(server: Serve) -> None:
    game = with_its_window_open(server)
    code = f"import sys; sys.path.insert(0, {SOURCE!r}); from defcon_ai import launcher; print(launcher.sit({game.port}, 'defcon-player'), flush=True); sys.stdin.read()"
    first = subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    assert first.stdout is not None and first.stdout.readline() == "True\n"
    assert f"defcon-player (process {first.pid})" in refusal()
