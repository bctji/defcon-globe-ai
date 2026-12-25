"""Finds and starts a game client, and keeps track of those that run.

There are two. The game itself, started with --no-window, plays without showing anything and can draw pictures for models that see: it
is taken where it is found and where the computer can draw. `defcon-headless` needs no graphics at all, plays just as well, and answers
`no_graphics` to whoever asks for a picture: it is for servers, and for everywhere else.

Clients run in the background and outlive the command that started them. Each has a small file in the `clients` folder below `home()`,
so that other commands find them.

A client has one seat, so only one program can play in it: a chat in Claude Desktop, a player of its own, an autopilot at a terminal. Which one
that is stands in the `seats` folder (`Sitter`), and holds for as long as that program runs. Nobody is put into a seat that is taken, no client
is stopped under somebody else, and a client that was not started here is only used when it is named: with --api, or in DEFCON_API.

On Linux and macOS the programs of the Windows package (`defcon-headless.exe`, `Defcon.exe`) are run through Wine where it is installed,
so that the package is enough to play there too. DEFCON_WINE names another Wine, or switches this off with 0.
"""

from __future__ import annotations

import atexit
import io
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Iterator, Sequence

from .client import DEFAULT_PORT, GameClient
from .errors import DefconError, NotReachable

PROGRAM = "defcon-headless"
_WINDOWS = os.name == "nt"
GAME = "Defcon.exe" if _WINDOWS else "defcon"       # The complete game. Never looked for on the PATH: our own command has the same name
NO_WINDOW = "--no-window"


class LaunchFailure(DefconError):
    code = "launch_failure"


class InUse(DefconError):
    """The client is somebody else's. The text says whose, and what to do if it is meant all the same."""

    code = "in_use"


def home() -> Path:
    """Where this package keeps logs, transcripts and the list of clients. DEFCON_AI_HOME overrides it."""
    if os.environ.get("DEFCON_AI_HOME"):
        return Path(os.environ["DEFCON_AI_HOME"]).expanduser()          # No shell has seen what stands in the configuration of an MCP client
    if _WINDOWS:
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "defcon-ai"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "defcon-ai"
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "defcon-ai"


_MODULES = {"defcon": "defcon_ai", "defcon-mcp": "defcon_ai.mcp_server", "defcon-player": "defcon_ai.player.main", "defcon-table": "defcon_ai.player.table",
            "defcon-album": "defcon_ai.album", "defcon-arena": "defcon_ai.arena"}


def typed(command: str = "defcon") -> str:
    """How one of our commands has to be typed on this computer: `ai\\defcon` where install.bat has put it, `py -3.15 -m defcon_ai` elsewhere on Windows.

    The word alone is no advice there. In the folder of the game the Command Prompt takes `defcon` for Defcon.exe and starts the game."""
    if not _WINDOWS:
        return command
    package = Path(__file__).resolve().parents[2]
    if (package / f"{command}.bat").is_file() and Path(sys.prefix).resolve() == package / ".venv":
        try:
            shown = str((package / command).relative_to(Path.cwd()))
        except ValueError:
            shown = str(package / command)
        if "\\" not in shown:
            shown = f".\\{shown}"                 # PowerShell does not look into the current folder by itself
        return f'"{shown}"' if " " in shown else shown
    return f"py -{sys.version_info[0]}.{sys.version_info[1]} -m {_MODULES[command]}"


_ADVICE = re.compile(r"(?<![\w\\/.-])(defcon) (?=(?:api|autopilot|chat|cities|client|diplomacy|doctor|enemies|games|host|join|launch|leave|lobby|look|map|move|order|orders|"
                     r"place|ready|report|speed|status|strike|targets|units|wait|watch)\b)|(?<![\w\\/.-])(defcon-(?:mcp|player|table|album|arena)) (?=--?\w)")


def as_typed(text: str) -> str:
    """A text for a person at the terminal, with the commands that it advises the way they have to be typed on this computer."""
    return _ADVICE.sub(lambda found: f"{typed(found[1] or found[2])} ", text)


def take_every_letter() -> None:
    """Every command begins with this. What it prints into a file or for another program is UTF-8 then: before Python 3.15 it would be the code page on Windows, which
    does not have every letter of a chat, or of the name of a folder. A terminal shows a question mark for what it does not have."""
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding=None if stream.isatty() else "utf-8", errors="replace")


@dataclass
class ClientInfo:
    """A game client that we started."""

    pid: int
    port: int
    name: str
    command: list[str]
    log: str
    started: float
    born: int = 0                       # When its process began, see `_born`. 0: not known, the file is from an earlier version
    replays: str | None = None          # The folder that its matches are recorded in. None: they are not
    stays: bool = True                  # It goes on without the program that started it, like that of `defcon client start`. False: it was started for that one

    @property
    def file(self) -> Path:
        return home() / "clients" / f"{self.port}.json"


# ---------------------------------------------------------------------------------------------------------------------
# Who sits where


@dataclass
class Sitter:
    """The program that plays in a game client of this computer."""

    pid: int
    born: int
    program: str

    def __str__(self) -> str:
        return f"{self.program} (process {self.pid})"


def _born(pid: int) -> int:
    """When a process began, in whatever unit the system counts. 0: there is none with this number, or it has ended. 1: there is one, and the system
    tells no more. The number alone does not say who it is: systems give it to another process later, and Windows does so soon."""
    if pid <= 0:
        return 0
    if _WINDOWS:
        return _born_on_windows(pid)
    try:
        state, *rest = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace").rpartition(")")[2].split()
        return 0 if state in "ZX" else int(rest[18])        # A zombie has ended, and only waits for its parent to notice
    except (OSError, ValueError, IndexError):
        pass
    try:
        os.kill(pid, 0)                                     # Only asks. On Windows the same call would send a Ctrl+C
    except ProcessLookupError:
        return 0
    except (OSError, OverflowError):                        # It is there, and belongs to somebody else
        pass
    return 1


def _born_on_windows(pid: int) -> int:
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)                                     # type: ignore[attr-defined]
    kernel.OpenProcess.argtypes, kernel.OpenProcess.restype = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD], wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.GetProcessTimes.argtypes = [wintypes.HANDLE, *[ctypes.POINTER(wintypes.FILETIME)] * 4]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(0x00100000 | 0x1000, False, pid)                                # To wait for it, and to ask about it
    if not handle:
        return 0 if ctypes.get_last_error() == 87 else 1                                        # type: ignore[attr-defined]  # 87: no such process
    try:
        if kernel.WaitForSingleObject(handle, 0) == 0:                                          # Has ended, and is remembered for as long as anybody holds a handle
            return 0
        times = [wintypes.FILETIME() for _ in range(4)]
        if not kernel.GetProcessTimes(handle, *map(ctypes.byref, times)):
            return 1
        return times[0].dwHighDateTime << 32 | times[0].dwLowDateTime
    finally:
        kernel.CloseHandle(handle)


def _lives(pid: int, born: int) -> bool:
    """Whether the process still runs, and is still the one that began then."""
    now = _born(pid)
    return now > 0 and (now == 1 or born in (0, 1, now))


_seats: set[Path] = set()               # The files of the seats that this process has taken
KEEPER = "DEFCON_SEAT_KEPT_BY"          # The number of a program that keeps seats for those that it starts, as the arena does: they may sit down there, and everybody else stays away


def _seat(port: int) -> Path:
    return home() / "seats" / f"owner-{port}.json"


def _sitter_in(file: Path) -> Sitter | None:
    for _ in range(3):
        try:
            found = Sitter(**json.loads(file.read_text(encoding="utf-8")))
            return found if _lives(found.pid, found.born) else None
        except FileNotFoundError:
            return None
        except (OSError, ValueError, TypeError):            # It is being written or deleted this very moment. Or it is from another version
            time.sleep(0.02)
    return None


def sitter(port: int) -> Sitter | None:
    """Who plays in the client at this port of this computer. None: nobody, as far as this package knows, or a program that has ended."""
    return _sitter_in(_seat(port))


def _is_for_us(there: Sitter) -> bool:
    return str(there.pid) in (str(os.getpid()), os.environ.get(KEEPER))


@contextmanager
def _one_at_a_time(folder: Path) -> Iterator[None]:
    """While this is held, no other program is in here. A lock of the operating system, which goes away by itself when its holder ends."""
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / "lock", "ab") as file:
        give_up = time.monotonic() + 5.0
        while not (held := _lock(file.fileno())) and time.monotonic() < give_up:       # Taking a seat takes milliseconds. Whoever cannot lock at all goes on without
            time.sleep(0.01)
        try:
            yield
        finally:
            if held:
                _lock(file.fileno(), False)


def _lock(file: int, on: bool = True) -> bool:
    try:
        if _WINDOWS:
            import msvcrt
            os.lseek(file, 0, os.SEEK_SET)
            msvcrt.locking(file, msvcrt.LK_NBLCK if on else msvcrt.LK_UNLCK, 1)                 # type: ignore[attr-defined]
        else:
            import fcntl
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB if on else fcntl.LOCK_UN)
        return True
    except OSError:
        return False


def sit(port: int, program: str) -> bool:
    """Takes the seat in the client at this port for this process, until `stand_up` or until the process ends. False: another program sits there."""
    file, me = _seat(port), Sitter(os.getpid(), _born(os.getpid()), program)
    try:
        # Without the lock, two programs that find the seat of one that has ended both get it: the second deletes the file that the first has just written
        with _one_at_a_time(file.parent):
            there = _sitter_in(file)
            if there:
                return _is_for_us(there)
            _remove(file)                                   # Whoever sat there has ended
            with open(file, "x", encoding="utf-8") as out:
                out.write(json.dumps(asdict(me)))
            _seats.add(file)
    except FileExistsError:                                 # Somebody was faster where nothing can be locked
        there = _sitter_in(file)
        return there is None or _is_for_us(there)
    except OSError:
        pass                                                # Nothing can be written here. It is better to play without this than not at all
    return True


def stand_up(port: int) -> None:
    """Gives the seat back, if it is ours."""
    _give_back(_seat(port))


def _give_back(file: Path) -> None:
    there = _sitter_in(file)
    if there and there.pid == os.getpid():
        _remove(file)
    _seats.discard(file)


@atexit.register
def _give_all_back() -> None:
    for file in list(_seats):
        _give_back(file)


def _remove(file: Path) -> None:
    """Deletes a file of ours. On Windows that fails while anybody has it open, be it another command of ours or a virus scanner, so it is tried again."""
    for _ in range(20):
        try:
            file.unlink(missing_ok=True)
            return
        except OSError:
            time.sleep(0.05)


def _own_name() -> str:
    """What this program is called, for those who find it in a seat that they want."""
    name = Path(sys.argv[0] if sys.argv else "").stem
    return name if name and not name.startswith("__") else "defcon"


def whose(port: int = DEFAULT_PORT) -> str | None:
    """Who answers at a port of this computer, and whether the tools play there by themselves, in a sentence. None if nobody answers."""
    there = sitter(port)
    if any(info.port == port for info in running()):
        return f"The game client on port {port} was started here, and {there or 'nobody'} plays in it."
    try:
        with GameClient(port=port, name="launcher", timeout=5.0, connect_timeout=1.0, token=os.environ.get("DEFCON_API_TOKEN")) as client:
            window = client.server is not None and not client.server.headless
    except NotReachable:
        return None
    except DefconError as error:
        return f"Something answers on port {port} that the tools cannot play in: {error.message}"
    if window:
        return f"The game with its window open answers on port {port}, and {there or 'nobody'} plays in it from outside."
    return f"A game client that was not started here answers on port {port}. The tools leave it alone unless it is named: --api 127.0.0.1:{port}"


# ---------------------------------------------------------------------------------------------------------------------
# Where the programs are


def wine() -> str | None:
    """The Wine that runs Windows programs here. None on Windows, where it is not needed, and where there is none."""
    wanted = os.environ.get("DEFCON_WINE", "wine").strip()
    if _WINDOWS or wanted.lower() in ("", "0", "no", "off"):
        return None
    return shutil.which(wanted)


def _needs_wine(path: Path) -> bool:
    return not _WINDOWS and path.suffix.lower() == ".exe"


def _is_program(path: Path) -> bool:
    if _needs_wine(path):
        return path.is_file() and wine() is not None
    return path.is_file() and (_WINDOWS or os.access(path, os.X_OK))


def _full(found: str) -> str:
    """What `shutil.which` has found, as a full path: a program in the current folder of Windows comes as .\\defcon-headless.EXE, which is of no use to
    whoever starts it from another folder, such as Claude Desktop."""
    path = os.path.abspath(found)
    return str(Path(path).with_suffix(Path(path).suffix.lower())) if _WINDOWS else path


def _command(program: str) -> list[str]:
    """How to start a program: by itself, or through Wine."""
    emulator = wine() if _needs_wine(Path(program)) else None
    return [emulator, program] if emulator else [program]


def _package_folders() -> list[Path]:
    """Folders around the current one and around this file that look like the Windows package: the programs next to their "data" folder. And the one that
    DEFCON_GAME or DEFCON_DATA names: DEFCON_HEADLESS would say more, that the client without pictures is wanted always."""
    found: list[Path] = []
    named = [Path(os.environ["DEFCON_GAME"]).expanduser().parent] if os.environ.get("DEFCON_GAME") else []
    named += [Path(os.environ["DEFCON_DATA"]).expanduser()] if os.environ.get("DEFCON_DATA") else []
    for start in (*named, Path.cwd(), Path(__file__).resolve().parent):
        for folder in (start, *([] if start in named else start.parents[:5])):
            if (folder / "data").is_dir() and (folder / f"{PROGRAM}.exe").is_file() and folder not in found:
                found.append(folder)
    return found


def find_program(explicit: str | None = None) -> list[str]:
    """The command that starts the client: what was given, DEFCON_HEADLESS, the PATH, or a build in the source tree around us."""
    wanted = explicit or os.environ.get("DEFCON_HEADLESS")
    if wanted:
        path = Path(wanted).expanduser()
        if path.suffix == ".py" and path.is_file():         # The mock of the tests
            return [sys.executable, str(path.resolve())]
        if _needs_wine(path) and path.is_file() and wine() is None:
            raise LaunchFailure(f"{wanted} is a Windows program, and there is no Wine here to run it with. Install Wine, or build the client for this system.")
        found = str(path.resolve()) if _is_program(path) else shutil.which(wanted)
        if not found:
            raise LaunchFailure(f"{wanted} is not a program that can be started.")
        return _command(_full(found))

    for folder in (None, os.pathsep.join([os.getcwd(), str(Path(sys.executable).parent)])):
        found = shutil.which(PROGRAM, path=folder)
        if found:
            return [_full(found)]
    for package in _package_folders():          # The Windows package, wherever the command is started from: also through Wine
        if _is_program(package / f"{PROGRAM}.exe"):
            return _command(str(package / f"{PROGRAM}.exe"))

    builds: list[Path] = []
    for root in _source_trees():
        builds += [path for pattern in (f"targets/headless/build/*/{PROGRAM}*", f"targets/headless/{PROGRAM}*") for path in root.glob(pattern) if _is_program(path)]
    if not _WINDOWS:
        builds = [path for path in builds if path.suffix != ".exe"]
    if builds:
        return [str(max(builds, key=lambda path: path.stat().st_mtime))]
    if not _WINDOWS and wine() is None and any((folder / f"{PROGRAM}.exe").is_file() for folder in (Path.cwd(), Path(__file__).resolve().parents[3])):
        raise LaunchFailure(f"{PROGRAM}.exe is here, but it is a Windows program and there is no Wine to run it with. Install Wine, or build the client for "
                            "this system with: make -C targets/headless")
    raise LaunchFailure(f"I cannot find {PROGRAM}. Build it with: make -C targets/headless - or set DEFCON_HEADLESS to where it is.")


def _is_ours(path: Path) -> bool:
    """Whether this is the command `defcon` of this package, which has the same name as the game: a script for Python."""
    try:
        with open(path, "rb") as file:
            beginning = file.read(4096)
    except OSError:
        return False
    return beginning.startswith(b"#!") and b"defcon_ai" in beginning


def find_game(explicit: str | None = None) -> list[str] | None:
    """The command that starts the complete game, which can draw: what was given, DEFCON_GAME, next to the headless client (as in the
    Windows package), or a build in the source tree around us. None if there is none."""
    wanted = explicit or os.environ.get("DEFCON_GAME")
    if wanted:
        path = Path(wanted).expanduser()
        if path.suffix == ".py" and path.is_file():         # The mock of the tests
            return [sys.executable, str(path.resolve())]
        if _needs_wine(path) and path.is_file() and wine() is None:
            raise LaunchFailure(f"{wanted} is a Windows program, and there is no Wine here to run it with. Install Wine, or build the game for this system.")
        if not _is_program(path):
            raise LaunchFailure(f"{wanted} is not a program that can be started.")
        return _command(str(path.resolve()))

    found: list[Path] = []
    try:
        beside = Path(find_program()[-1]).resolve().parent
        found += [path for path in (beside / GAME, beside / "Defcon.exe") if not _is_ours(path)]
    except LaunchFailure:
        pass
    for root in _source_trees():
        patterns = ("targets/msvc/Release/Defcon.exe", "targets/mingw/build/Defcon.exe") if _WINDOWS else ("targets/linux/build/*/defcon",)
        found += sorted((path for pattern in patterns for path in root.glob(pattern)), key=lambda path: path.stat().st_mtime, reverse=True)
    return next((_command(str(path)) for path in found if _is_program(path)), None)


def data_near(program: str) -> str | None:
    """The folder of the game that a client belongs to, if it can be told from where the program is: the folder that has "data" in it,
    next to the program (as in the Windows package) or a few levels above it (as in the source tree). The client needs it to find
    its cities and sea lanes, and looks in the current folder otherwise."""
    start = Path(program).resolve().parent
    for folder in (start, *start.parents[:5]):
        if (folder / "data").is_dir():
            return str(folder)
    return None


def _source_trees() -> list[Path]:
    """Folders around this file and the current one that hold the source of the game."""
    trees = []
    for start in (Path.cwd(), Path(__file__).resolve().parent):
        for folder in (start, *start.parents):
            if (folder / "targets" / "headless").is_dir() and folder not in trees:
                trees.append(folder)
    return trees


def _if_free(port: int) -> int | None:
    """The port if nobody uses it, or None. For 0: one that nobody uses."""
    with socket.socket() as probe:
        try:
            probe.bind(("127.0.0.1", port))
            return int(probe.getsockname()[1])
        except OSError:
            return None


def _free_ports(preferred: int) -> Iterator[int]:
    """Ports that nobody uses: the preferred one, those after it, then any."""
    yield from filter(None, map(_if_free, [*(range(preferred, min(preferred + 20, 65536)) if preferred else ()), *[0] * 5]))


def free_port(preferred: int = DEFAULT_PORT) -> int:
    """The preferred port if nobody uses it, or another one."""
    for port in _free_ports(preferred):
        return port
    raise LaunchFailure("There is no free port on this computer.")


def _take_port(wanted: int | None, me: str) -> int:
    """The port for a new client, with its seat taken before the client runs: another command that starts one at the same moment chooses another port."""
    if not wanted:
        for port in _free_ports(DEFAULT_PORT):
            if sit(port, me):
                return port
        raise LaunchFailure("There is no free port on this computer.")
    advice = "Leave the port out, and a free one is found."
    if not 0 < wanted < 65536:
        raise LaunchFailure(f"{wanted} is no port, those go from 1 to 65535. {advice}")
    if not _if_free(wanted) and _answers(wanted):           # Nobody answers at a port that was just given back, and it cannot be bound yet either
        there = sitter(wanted)
        raise LaunchFailure(f"Port {wanted} is taken{f': {there} plays in the client there' if there else ' by another program'}. {advice}")
    if not sit(wanted, me):
        raise LaunchFailure(f"Port {wanted} is taken: {sitter(wanted) or 'another program'} is starting a client there. {advice}")
    return wanted


def start(name: str | None = None, port: int | None = None, program: str | None = None, data: str | None = None, extra: Sequence[str] = (),
          timeout: float = 30.0, eyes: bool | None = None, record: str | Path | None = None, by: str | None = None, stays: bool = True) -> ClientInfo:
    """Starts a client in the background and waits until its API answers. The seat in it is ours then (see `sit`), and free when this process has ended.

    `eyes`: True for the game itself without a window, which can draw pictures, False for the headless client. Without it: the game if it
    is there and can draw on this computer, unless a program was named here or in DEFCON_HEADLESS, or DEFCON_EYES is 0.

    `record`: the folder in which the client keeps its matches, each when it is left. Without it the headless client keeps none. The game keeps them
    always: here in the folder `replays` below `home()`, or where DEFCON_REPLAYS says, but not in the war archive of the person who plays on this
    computer. That has room for the last fifty matches, and ours would push out theirs.

    `by`: what this program is called, for others who find it in the seat. `stays`: whether the client goes on when this process has ended. If not,
    Windows ends it with us; elsewhere, or if that comes too late, the next program that looks for a client takes it over, and stops it in the end.

    Passwords do not belong on a command line that others can read, so matches are joined through the API and not with `extra`.
    """
    headless = ["--record", *extra] if record else extra                    # The game itself always records, and does not know this option
    if eyes is None:
        eyes = not program and not os.environ.get("DEFCON_HEADLESS") and os.environ.get("DEFCON_EYES", "1").strip().lower() not in ("0", "no", "off")
        game = find_game() if eyes else None
        if game:
            info = None
            try:
                info = _start(game, name, port, data, [NO_WINDOW, *extra], timeout, record, by, stays)
                with GameClient(port=info.port, name="launcher", timeout=5.0, token=os.environ.get("DEFCON_API_TOKEN")) as client:
                    if client.status().can_see:
                        return info
            except DefconError:
                pass
            if info:
                stop(info)                      # It runs, but cannot draw here. Then the small one will do
        return _start(find_program(program), name, port, data, headless, timeout, record, by, stays)
    if eyes:
        game = find_game(program)
        if not game:
            raise LaunchFailure(f"I cannot find the game itself ({GAME}). Build it (targets/linux, targets/msvc) or set DEFCON_GAME to where it is.")
        return _start(game, name, port, data, [NO_WINDOW, *extra], timeout, record, by, stays)
    return _start(find_program(program), name, port, data, headless, timeout, record, by, stays)


def _start(command: list[str], name: str | None, port: int | None, data: str | None, extra: Sequence[str], timeout: float,
           record: str | Path | None = None, by: str | None = None, stays: bool = True) -> ClientInfo:
    port = _take_port(port, by or _own_name())
    try:
        return _start_at(port, list(command), name, data, extra, timeout, record, stays)
    except BaseException as error:
        stand_up(port)
        if isinstance(error, OSError):
            raise LaunchFailure(f"A client needs a place for its files, and there is none: {error.strerror or error} ({error.filename}). Set DEFCON_AI_HOME to a folder in which we may write.") from error
        raise


def _start_at(port: int, command: list[str], name: str | None, data: str | None, extra: Sequence[str], timeout: float, record: str | Path | None,
              stays: bool) -> ClientInfo:
    where = command[-1]                         # The program, or the mock of the tests behind Python
    mock = command[0] == sys.executable
    command += ["--api-port", str(port)]
    if name:
        command += ["--name", name]
    through_wine = len(command) > 1 and _needs_wine(Path(where))
    data = data or os.environ.get("DEFCON_DATA") or data_near(where)
    if data:
        game_folder = str(Path(data).expanduser().resolve())
        command += ["--data", windows_path(game_folder, command[0]) if through_wine else game_folder]
    command += extra

    folder = home() / "clients"
    folder.mkdir(parents=True, exist_ok=True)
    log = folder / f"{port}.log"
    options: dict[str, Any] = {"creationflags": 0x00000200 | 0x08000000} if _WINDOWS else {"start_new_session": True}      # New process group, no console window
    if through_wine:
        options["env"] = wine_environment()
    replays = str(Path(record).expanduser().resolve()) if record else None
    if NO_WINDOW in extra and not replays:
        replays = str(Path(os.environ.get("DEFCON_REPLAYS") or home() / "replays").expanduser().resolve())      # In full: the game goes to its data before it looks
    if replays:
        Path(replays).mkdir(parents=True, exist_ok=True)
        options["env"] = {**(options.get("env") or os.environ), "DEFCON_REPLAYS": replays}
    with open(log, "wb") as output:
        try:
            process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT, close_fds=True, **options)     # type: ignore[call-overload]
        except OSError as error:
            raise LaunchFailure(f"Cannot start {command[0]}: {error.strerror or error}") from error
    try:
        if not stays:
            _tie(process.pid)                   # At once: this process may be ended while it waits for the client
        return _wait_for(process, ClientInfo(process.pid, port, name or "", command, str(log), time.time(), _born(process.pid), replays, stays), timeout, mock)
    except BaseException:                       # Ctrl+C, too. It is in no list yet, so nobody could stop it later
        process.kill()
        raise


def _wait_for(process: "subprocess.Popen[bytes]", info: ClientInfo, timeout: float, mock: bool) -> ClientInfo:
    """Waits until a client that has just been started answers, and writes it into the list. Raises if it does not in this time."""
    port, log = info.port, Path(info.log)
    give_up = time.monotonic() + timeout
    trust = give_up                             # From when on an answer is enough, whatever the log says
    while True:
        trouble: DefconError | None = None
        try:
            with GameClient(port=port, name="launcher", timeout=5.0, token=os.environ.get("DEFCON_API_TOKEN")):
                trust = min(trust, time.monotonic() + 3.0)
        except DefconError as error:
            trouble = error
        if process.poll() is not None:
            raise LaunchFailure(f"The client ended at once with code {process.returncode}. It said: {_last_words(log)}") from trouble
        if trouble is None and (mock or f":{port}" in _log_text(log) or time.monotonic() > trust):
            break                               # It is ours that answers. If somebody else got the port first, ours says so and ends, half a second later
        if time.monotonic() > give_up:
            raise LaunchFailure(f"The client does not answer after {timeout:g} seconds. It said: {_last_words(log)}") from trouble
        time.sleep(0.1 if trouble else 0.02)
    info.file.write_text(json.dumps(asdict(info)), encoding="utf-8")
    return info


def wine_environment() -> dict[str, str]:
    """The environment for a program that runs through Wine: quiet, and without what makes the Wine of Debian and Ubuntu die at once.

    That Wine keeps its server's files in /run/user/<uid>, which exists where somebody is logged in. In containers and for services it does
    not, and then the folder named by TMPDIR is taken, on a path that ends in "free(): invalid pointer". Without TMPDIR it takes /tmp and lives.
    """
    environment = dict(os.environ)
    environment.setdefault("WINEDEBUG", "-all")
    if hasattr(os, "getuid") and not Path(f"/run/user/{os.getuid()}").is_dir():
        environment.pop("TMPDIR", None)
    return environment


def windows_path(path: str, emulator: str = "wine") -> str:
    """A path of this system as a program under Wine has to be given it. Wine shows the whole file system as drive Z unless it was told otherwise."""
    tool = shutil.which("winepath", path=os.pathsep.join([str(Path(emulator).resolve().parent), os.environ.get("PATH", "")]))
    if tool:
        try:
            answer = subprocess.run([tool, "-w", path], capture_output=True, encoding="locale", timeout=30.0, env=wine_environment(), stdin=subprocess.DEVNULL, check=False)
            if answer.returncode == 0 and answer.stdout.strip():
                return answer.stdout.strip().splitlines()[-1]
        except (OSError, subprocess.SubprocessError):
            pass
    return "Z:" + path.replace("/", "\\")


def _log_text(log: Path) -> str:
    try:
        return log.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _last_words(log: Path) -> str:
    return " / ".join(_log_text(log).strip().splitlines()[-4:]) or "nothing"


def started_here() -> list[ClientInfo]:
    """Clients that we started and whose process has not ended, also if they do not answer just now: on a busy computer that can take longer than anybody wants to wait.
    Forgets those that have ended."""
    found = []
    for file in sorted((home() / "clients").glob("*.json")):
        try:
            info = ClientInfo(**json.loads(file.read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            continue                                        # The file is from another version
        # The file of an earlier version does not say when the process began, and its number alone can be anybody's by now. That one has to answer, or `stop` could end a stranger
        if _lives(info.pid, info.born) and (info.born or _answers(info.port)):
            found.append(info)
        else:
            _remove(file)                                   # Whoever answers at its port by now is somebody else
    return found


def running() -> list[ClientInfo]:
    """Those of them that answer within a few seconds, so that somebody can play in them."""
    found = []
    for info in started_here():
        try:
            with GameClient(port=info.port, name="launcher", timeout=5.0, connect_timeout=1.0, token=os.environ.get("DEFCON_API_TOKEN")):
                found.append(info)
        except DefconError:
            pass
    return found


def stop(info: ClientInfo, timeout: float = 5.0, force: bool = False) -> None:
    """Asks the client to quit, and ends it if it does not. Raises `InUse` if another program plays in it.

    `force`: not even then. For whoever has named this very client, and not only asked for what runs here."""
    patience = time.monotonic() + 1.0
    while not force and (there := sitter(info.port)) and there.pid != os.getpid():
        if time.monotonic() > patience:                     # It is not just on its way out
            raise InUse(f"The game client on port {info.port} is in use: {there} plays in it. End that program first, or name the client to stop it all the same: "
                        f"{typed()} client stop --port {info.port}")
        time.sleep(0.1)
    if not info.born or _lives(info.pid, info.born):        # If it has ended, whoever answers at its port by now is somebody else
        try:
            with GameClient(port=info.port, name="launcher", timeout=timeout, connect_timeout=1.0, token=os.environ.get("DEFCON_API_TOKEN")) as client:
                client.quit()
        except DefconError:
            pass
        give_up = time.monotonic() + timeout
        while _lives(info.pid, info.born) and not _reaped(info.pid):
            if time.monotonic() > give_up and (_answers(info.port) or time.monotonic() > give_up + 2 * timeout):        # Without an answer it is busy with its recording
                try:
                    os.kill(info.pid, signal.SIGTERM)
                except OSError:
                    pass
                break
            time.sleep(0.05)
    _reaped(info.pid)                                       # Leaves no zombie if it was our own child
    if _registered(info.file) in (None, (info.pid, info.born)):
        _remove(info.file)
        stand_up(info.port)                                 # Else another client has this port by now, and whoever sits there stays


def _reaped(pid: int) -> bool:
    """Whether this was a child of ours that has ended. Where there is no /proc, as on macOS, it counts as living until somebody has taken notice of its end."""
    if _WINDOWS:
        return False
    try:
        return os.waitpid(pid, os.WNOHANG)[0] == pid
    except OSError:
        return False


def _registered(file: Path) -> tuple[int, int] | None:
    """Number and beginning of the process that this file of the list is about now."""
    try:
        found = json.loads(file.read_text(encoding="utf-8"))
        return int(found["pid"]), int(found.get("born") or 0)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _answers(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except OSError:
        return False


class _Seated(GameClient):
    """A connection that has the seat in the client with it, and gives it back when it is closed."""

    _taken = False

    def take(self, program: str) -> bool:
        """Takes the seat if it is free. Also true if this process has it already or whoever has started it keeps it, and for a client on another computer, of which we know nothing."""
        if self.host not in ("127.0.0.1", "localhost", "::1"):
            return True
        there = sitter(self.port)
        if there:
            return _is_for_us(there)
        self._taken = sit(self.port, program)
        return self._taken

    def keep(self) -> None:
        """The seat stays ours when the connection is closed, because the client is ours to stop."""
        self._taken = False

    def close(self) -> None:
        super().close()
        if self._taken:
            self._taken = False
            stand_up(self.port)


class _Guest(_Seated):
    """In the game that a person has started, with its window open. We play in it, but only what we opened or joined ourselves is ours to leave."""

    _entered = False

    def host_game(self, *arguments: Any, **options: Any) -> int:
        port = super().host_game(*arguments, **options)
        self._entered = True
        return port

    def join(self, *arguments: Any, **options: Any) -> None:
        super().join(*arguments, **options)
        self._entered = True

    def leave(self) -> None:
        if not self._entered:
            raise InUse(f"This match was in the game at {self.host}:{self.port} before this program came, and the game was started by somebody else, so it is theirs "
                        f"to leave: in the window of the game. If you may end it, start this program with --api {self.host}:{self.port}.")
        super().leave()
        self._entered = False

    def quit(self) -> None:
        raise InUse(f"The game at {self.host}:{self.port} was started by somebody else, so it is theirs to close.")


def connect_or_start(address: str | None = None, name: str = "defcon-ai", may_start: bool = True, player: str | None = None) -> tuple[GameClient, ClientInfo | None]:
    """A connection to a game client that this program may play in, and that client itself if it is ours to stop in the end.

    A client that is named (`address`, or DEFCON_API) is taken as it is. Otherwise: one that was started here and that no other program plays in, then the
    game with its window open at the usual port, because whoever opened a port for programs there wants company. If there is neither, one is started.
    Ours to stop is one that is started here now, or that a program had started for itself and left behind.
    """
    if address or os.environ.get("DEFCON_API"):
        named = _Seated.from_environment(address, name=name)
        try:
            named.connect()
        except DefconError:
            named.close()
            raise
        assert isinstance(named, _Seated)
        named.take(name)                        # So that others keep away. If somebody plays there already, we were told to join them
        return named, None

    token = os.environ.get("DEFCON_API_TOKEN") or None
    clients = running()
    for info in sorted(clients, key=lambda info: info.port != DEFAULT_PORT):
        client = _Seated(port=info.port, token=token, name=name)
        try:
            if client.take(name):
                client.connect()
                if info.stays:
                    return client, None
                client.keep()
                _tie(info.pid)
                return client, info
        except DefconError:
            pass
        client.close()
    refusal = NotReachable("All game clients that run here are taken: "
                           + ", ".join(f"{sitter(info.port) or 'another program'} plays on port {info.port}" for info in clients) + f". Start another one with: {typed()} client start")
    if all(info.port != DEFAULT_PORT for info in clients):
        guest = _Guest(port=DEFAULT_PORT, token=token, name=name)
        try:
            if not guest.connect().headless and guest.take(name):
                return guest, None
            there = sitter(guest.port)
            refusal = NotReachable(f"{there} plays in the game at {guest.host}:{guest.port} already. Start a client of your own with: {typed()} client start" if there else
                                   f"The game client at {guest.host}:{guest.port} was not started here, so it is left alone. To play in it, name it: --api {guest.host}:{guest.port}")
        except NotReachable as error:
            refusal = error
        except DefconError as error:            # Another version, or it wants a token that we do not have
            refusal = NotReachable(f"The game client at {guest.host}:{guest.port} does not let us in: {error.message}")
        guest.close()
    if not may_start:
        raise refusal

    info = start(name=player, by=name, stays=False)
    ours = GameClient(port=info.port, token=token, name=name)
    ours.connect()
    return ours, info


_job: Any = None                        # Of Windows. It ends its members when the last handle to it is closed, and ours is closed when this process ends


def _tie(pid: int) -> None:
    """Has Windows end a client together with this process, in whatever way that ends. When somebody closes the console window or uses the task manager,
    nothing of ours runs any more, and the match would go on with nobody at the controls."""
    global _job
    if not _WINDOWS:
        return                                  # Signals can be caught here. A client whose program was killed waits for the next one that wants a seat
    import ctypes
    from ctypes import wintypes

    class Basic(ctypes.Structure):
        _fields_ = [("process_time", ctypes.c_int64), ("job_time", ctypes.c_int64), ("flags", wintypes.DWORD), ("least", ctypes.c_size_t), ("most", ctypes.c_size_t),
                    ("processes", wintypes.DWORD), ("affinity", ctypes.c_size_t), ("priority", wintypes.DWORD), ("scheduling", wintypes.DWORD)]

    class Extended(ctypes.Structure):
        _fields_ = [("basic", Basic), ("io", ctypes.c_uint64 * 6), ("process_memory", ctypes.c_size_t), ("job_memory", ctypes.c_size_t),
                    ("process_peak", ctypes.c_size_t), ("job_peak", ctypes.c_size_t)]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)                                     # type: ignore[attr-defined]
    kernel.CreateJobObjectW.argtypes, kernel.CreateJobObjectW.restype = [ctypes.c_void_p, wintypes.LPCWSTR], wintypes.HANDLE
    kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel.OpenProcess.argtypes, kernel.OpenProcess.restype = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD], wintypes.HANDLE
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    if _job is None:
        job, limits = kernel.CreateJobObjectW(None, None), Extended()
        limits.basic.flags = 0x2000                                                             # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not job or not kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
            return
        _job = job
    handle = kernel.OpenProcess(0x0100 | 0x0001, False, pid)                                    # Putting it into a job needs both rights: to set quotas and to end it
    if handle:
        kernel.AssignProcessToJobObject(_job, handle)
        kernel.CloseHandle(handle)


def own_addresses() -> list[tuple[str, str]]:
    """Addresses at which others can reach this computer, with a word on which network that is."""
    found: dict[str, str] = {}
    # No packet is sent by this, it only asks the system which address it would use
    for target, note in (("100.100.100.100", "Tailscale"), ("192.0.2.1", "local network"), ("10.255.255.255", "local network"), ("192.168.255.255", "local network")):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            try:
                probe.connect((target, 9))
                address = probe.getsockname()[0]
            except OSError:
                continue
        first, second = (int(part) for part in address.split(".")[:2])
        is_tailscale = first == 100 and 64 <= second < 128
        if not address.startswith("127.") and address != "0.0.0.0" and (is_tailscale or note != "Tailscale"):
            found.setdefault(address, "Tailscale" if is_tailscale else note)
    return list(found.items())
