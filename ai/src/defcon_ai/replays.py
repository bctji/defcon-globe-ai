"""The war archive at a shell: `defcon replays list` tells which matches were recorded, `defcon replays verify` whether a recording still plays the same war.

A recording (.dcrec) is no film. The game works the war out again from what the server has sent (tape.py), and it comes out the same only in a program that computes
everything as it was computed then. So the file has checksums of the world in it, and `defcon-headless --verify FILE` plays the match again and compares them. It does not
notice when something is missing: it compares as far as it can read, and a file that was cut off, or has one wrong byte, passes for the same with a part of its ticks. How
many there have to be is in the head of the file, and that makes the difference here:

    exit code of the game, and its last line                              what we make of it                                         our exit code
    0   SAME: 429 ticks, 6 hashes, 1.3 seconds (319 ticks per second)     same, if the head of the file has 429 ticks as well        0
    0   SAME: 26 ticks, 1 hashes, ...                                     damaged, if the head has more                              1
    1   DIFFERENT: the world of this program is not the recorded one      different: this version of the game makes another war       1
        after tick 125 (1 hashes were the same before that)               of the same orders
    1   STOPPED at tick 26 of 429                                         stopped: it cannot be played to its end                    1
    2   FILE: This match ended before it began. (on standard error)       damaged, if the head has ticks and none can be read        1
    2   FILE: This is not a recorded match. (the same)                    no verdict, but a reason. So is everything else            2

A file whose head is cut off or makes no sense is damaged as well (1), and the game is not asked. Where there is no `defcon-headless` to ask, the command ends with 3, like
every other that finds no game client. And nobody can tell a recording whose client was ended by force: the file is whole then, and only shorter than the match was.
"""

from __future__ import annotations

import os
import re
import shutil
import struct
import subprocess
import tempfile
import zlib
from contextlib import suppress
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Iterable, Literal, Sequence

from . import cinema, launcher
from .errors import DefconError, NotReachable
from .report import clock
from .tape import HEAD, RECORDING, CinemaError, Clock, Damaged, Recording, Tape, directory

Word = Literal["same", "damaged", "different", "stopped"]
SAID: dict[Word, tuple[int, str]] = {"same": (0, r"SAME: (\d+) ticks"), "different": (1, r"DIFFERENT: .* after tick (\d+)"), "stopped": (1, r"STOPPED at tick (\d+)")}
REFUSED = 2                             # The exit code of the game for a file that it does not play
COLUMNS = ("date", "winner", "game time", "file", "players")        # Players last: six of them are longer than a screen, and behind them nothing would line up
FORMAT = 1                              # Of the recordings that this module can read
LONGEST = 1_000_000                     # Ticks of a match, or seconds on its clock. That is a day of the ones and eleven of the others, so only a damaged head has more
PATIENCE = 60.0                         # Seconds in which the game has to start, on a computer that has other things to do as well
SLOWEST = 20                            # Ticks that it plays again in a second, at the very least. 200 to 900 were seen
ODD = re.compile(r'[^ -~]|[?*"<>|]' + ("" if os.name == "nt" else r"|\\"))         # What a Windows program may not be able to read in a path


class NoVerdict(DefconError):
    """Whether a recording plays the same could not be found out, and the text says why."""

    code = "no_verdict"


@dataclass
class Unreadable:
    """A file that cannot be read, or a whole folder, and a sentence about it."""

    file: str
    why: str


@dataclass
class Archive:
    """Another folder with recorded matches in it, and how many there are."""

    folder: str
    count: int

    def __str__(self) -> str:
        what = "One recorded match is" if self.count == 1 else f"{self.count} recorded matches are"
        return f'{what} in another archive: {launcher.typed()} replays list --folder "{self.folder}"'


@dataclass
class Verdict:
    """What came of playing a recording again."""

    file: str
    verdict: Word
    ticks: int | None                   # Of the match, by the head of the file. None: the head is damaged
    tick: int                           # How far the game came. In a different war the tick after which it noticed
    text: str
    game: str                           # Its last line, word for word. Empty if it was not asked

    @property
    def code(self) -> int:
        """The exit code of the command."""
        return 0 if self.verdict == "same" else 1


# ---------------------------------------------------------------------------------------------------------------------
# What there is


def named(name: str) -> Path:
    """A file or a folder as somebody has typed it, with the home folder for ~ if the shell has left it standing. What has that very name comes first, and what names no user
    stays as it is: a file can be called ~old.dcrec."""
    return Path(name if os.path.lexists(name) else os.path.expanduser(name))


def folders(name: str | None = None) -> list[Path]:
    """Where to look: in the folder that was named, or wherever the game clients that we start keep their matches. Those that run now know their folder, and for those of
    `defcon client start` it was written down (`remember`). For all that were not told otherwise it is DEFCON_REPLAYS, or the folder `replays` below `launcher.home()` (see
    `launcher.start`)."""
    if name:
        folder = named(name)
        try:
            os.scandir(folder).close()
        except (FileNotFoundError, NotADirectoryError):
            raise CinemaError(f"There is no folder {folder}.") from None
        except OSError as error:
            raise CinemaError(f"Cannot read {folder}: {error.strerror or error}") from error
        return [folder]
    known: list[str | Path | None] = [*(info.replays for info in launcher.running()), *filter(os.path.isdir, _remembered()), os.environ.get("DEFCON_REPLAYS"),
                                      launcher.home() / "replays"]
    return list(dict.fromkeys(Path(os.path.realpath(folder)) for folder in known if folder))


def remember(folder: str) -> None:
    """Writes down where a game client records. The launcher forgets a client when it is stopped, and then nobody would find its matches."""
    folder = os.path.realpath(folder)
    if folder not in (os.path.realpath(launcher.home() / "replays"), *_remembered()):
        with suppress(OSError), open(launcher.home() / "replays.txt", "a", encoding="utf-8", errors="surrogateescape") as file:
            file.write(f"{folder}\n")


def _remembered() -> list[str]:
    """The folders that were written down, one in a line."""
    with suppress(OSError):
        return [line for line in (launcher.home() / "replays.txt").read_text(encoding="utf-8", errors="surrogateescape").split("\n") if line]
    return []


def _files(folder: Path) -> list[Path]:
    """The recordings in a folder. None if it is not there: ours is made when something is recorded. Raises an OSError if it cannot be read."""
    with suppress(FileNotFoundError, NotADirectoryError):
        return sorted(folder / name for name in os.listdir(folder) if name.lower().endswith(RECORDING))
    return []


def read(file: Path) -> Recording:
    """The head of a recording. Raises a CinemaError if there is none: `Damaged` if it is cut off, or makes no sense. `Recording.read` takes what is there of a head, which is
    better than nothing for an album. In a list it would be a match without players."""
    head = b""
    with suppress(OSError), open(file, "rb") as stream:                         # Why a file cannot be read is said by the reader
        head = stream.read(64 * 1024)                                           # As much as the reader takes
    length = int.from_bytes(head[12:16], "little")
    if head[:8] == b"DEFCONRC" and len(head) < 16 + length:
        raise Damaged(f"{file} is damaged: its head is not all there.")
    recording, data = Recording.read(file), head[16:16 + length]
    known, _, end = directory(data)
    broken = data[end - 1:end] != b">" or data[end:].strip(b"\0") != b""        # The game puts one zero behind it
    if broken and known.get("Format", FORMAT) == FORMAT or not 0 <= recording.game_time <= LONGEST:
        raise Damaged(f"{file} is damaged: its head makes no sense.")
    return recording


def find(places: Iterable[Path]) -> tuple[list[Recording], list[Unreadable]]:
    """The recorded matches in these folders, the latest first, and what cannot be read of them."""
    found: list[Recording] = []
    trouble: list[Unreadable] = []
    for folder in places:
        try:
            files = _files(folder)
        except OSError as error:
            trouble.append(Unreadable(str(folder), f"Cannot read {folder}: {error.strerror or error}"))
            continue
        for file in files:
            try:
                found.append(read(file))
            except CinemaError as error:
                trouble.append(Unreadable(str(file), error.message))
    return sorted(found, key=lambda recording: (recording.date, recording.file.name), reverse=True), trouble


def elsewhere(places: Iterable[Path]) -> list[Archive]:
    """The archives with matches in them that are not among these folders: for one, that of the game in which somebody plays himself."""
    looked, found = {os.path.realpath(folder) for folder in places}, []
    try:
        archives = cinema.archives()
    except (OSError, RuntimeError):                                             # One of them is where we may not even look, or begins with ~ and the name of nobody
        return []
    for folder in archives:
        with suppress(OSError):
            if os.path.realpath(folder) not in looked and (files := _files(folder)):
                found.append(Archive(str(folder), len(files)))
    return found


def which(name: str, folder: str | None = None) -> Path:
    """The recording that somebody means. The list names a folder once and then only files, so a file that is not in the current folder is looked for where the list looks."""
    file = named(name)
    if os.path.basename(name) != name or os.path.lexists(file):
        return file
    found = [place / name for place in folders(folder) if os.path.isfile(place / name)]
    if len(found) > 1:
        raise NoVerdict(f"There are {len(found)} recordings called {name}: {', '.join(map(str, found))}. Name one with its folder.")
    return found[0] if found else file


def row(recording: Recording) -> list[str]:
    """A match as a line of a table (`COLUMNS`)."""
    winner = next((team.name for team in recording.teams if team.id == recording.winner), "nobody") if recording.finished else "not finished"
    return [recording.date, winner, clock(recording.game_time), recording.file.name, ", ".join(_sides(recording))]


def rows(matches: Sequence[Recording], width: int | None = None) -> list[list[str]]:
    """The lines of a table of matches. `width`: of the screen. Players who do not fit on it stand in lines of their own below."""
    lines = [row(recording) for recording in matches]
    before = sum(max(map(len, cells)) + 2 for cells in list(zip(COLUMNS, *lines))[:-1])
    table = []
    for recording, line in zip(matches, lines):
        line[-1], *more = _folded(_sides(recording), (width or 0) - before)
        table += [line, *([*[""] * (len(COLUMNS) - 1), part] for part in more)]
    return table


def _folded(sides: Sequence[str], room: int) -> list[str]:
    """The players in lines of at most so many letters. In a single one if not even each of them fits into such a line: then nothing helps."""
    lines = [", ".join(sides)]
    if len(lines[0]) > room > max(map(len, sides), default=room):
        lines = [sides[0]]
        for side in sides[1:]:
            if len(f"{lines[-1]}, {side},") <= room:
                lines[-1] += f", {side}"
            else:
                lines[-1] += ","
                lines.append(side)
    return lines


def _sides(recording: Recording) -> list[str]:
    """The players in the order of their scores."""
    return [f"{team.name}{' (computer)' if team.computer else ''} {team.score}" for team in sorted(recording.teams, key=lambda team: -team.score)]


def facts(recording: Recording) -> dict[str, Any]:
    """A match for programs: everything that the head of the file says."""
    return {**asdict(recording), "file": str(recording.file)}


def nothing(places: Iterable[Path], trouble: Sequence[Unreadable] = (), asked: bool = False) -> str:
    """What to say when there is no match in these folders. Not of those that cannot be read: there may be some. And how one gets there, unless somebody has `asked` for a
    folder of his own."""
    looked = [str(folder) for folder in places if str(folder) not in {entry.file for entry in trouble}]
    lines = [f"There are no recorded matches in {', '.join(looked)}."] if looked else []
    if not asked:
        lines.append(f"The headless game client keeps its matches when it is told to: {launcher.typed()} client start --record")
    return "\n".join(lines)


# ---------------------------------------------------------------------------------------------------------------------
# Whether it is still the same war


def verify(file: Path, program: str | None = None, data: str | None = None, timeout: float | None = None) -> Verdict:
    """Has the headless game client play a recording again and says what came of it. Raises `NoVerdict` if that could not be found out, and `NotReachable` if there is no
    such program here. `program` and `data` are those of `launcher.start`, `timeout` is for the game. Without it the length of the match decides."""
    written = _written(file)
    try:
        recording = read(file)
    except Damaged as error:
        return Verdict(str(file), "damaged", None, 0, error.message, "")
    except CinemaError as error:
        raise NoVerdict(error.message) from error
    name, ticks = file.name, recording.ticks
    code, last, reason = _play_again(file, PATIENCE + min(max(ticks, 0), LONGEST) / SLOWEST if timeout is None else timeout, program, data)

    word: Word | None = None
    tick = 0
    for meant, (ending, pattern) in SAID.items():
        said = re.match(pattern, last)
        if said and code == ending:
            word, tick = meant, int(said[1])
    refused = word is None and code == REFUSED                  # It says that a match "ended before it began" when it can read nothing of it
    if word == "same" and tick != ticks or refused and ticks > 0 and not _begins(file):
        word = "damaged"
    if (refused or word not in ("same", None)) and _written(file) != written:
        raise NoVerdict(f"The match in {name} still goes on, and the game has just written to the file. Try again when it is over.")
    if word is None:
        raise NoVerdict(f"The game cannot play {name} again: {reason or f'it ended with code {code} and did not say why.'}")

    when = "" if word == "same" else _when(recording, tick)
    if tick >= ticks:
        what = f"its head speaks of {ticks} ticks, and there are {tick}"
    else:
        what = f"only {tick} of its {ticks} ticks can be read{when}" if tick else f"not one of its {ticks} ticks can be read"
    text = {
        "same": f"{name} plays the same: all {ticks} ticks." + ("" if recording.finished else f" It ends at {clock(recording.game_time)}, before the match was over."),
        "damaged": f"{name} is damaged: {what}.",
        "different": f"This version of the game makes another war of {name}, from tick {tick} on at the latest{when}."
                     + (f" It was recorded with version {recording.version}." if recording.version else ""),
        "stopped": f"{name} cannot be played to its end: the game stopped at tick {tick} of {ticks}{when}.",
    }[word]
    return Verdict(str(file), word, ticks, tick, text, reason if refused else last)


def _play_again(file: Path, limit: float, program: str | None, data: str | None) -> tuple[int, str, str]:
    """Runs `defcon-headless --verify` on a recording. Returns its exit code, the last line of its standard output, and why it refuses the file, if it does."""
    try:
        command = launcher.find_program(program)
    except launcher.LaunchFailure as error:
        raise NotReachable(error.message, error.code) from error
    except RuntimeError:                                        # It begins with ~ and the name of nobody
        raise NotReachable(f"{program or os.environ.get('DEFCON_HEADLESS')} is not a program that can be started.", launcher.LaunchFailure.code) from None
    data = data or os.environ.get("DEFCON_DATA") or launcher.data_near(command[-1])
    wine = len(command) > 1 and command[-1].lower().endswith(".exe")
    asked = Path(os.path.realpath(file))
    try:
        # Files, not pipes, for what it says: what Wine leaves running holds them open when the game has long ended
        with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err, tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            if wine or os.name == "nt":
                asked = _within_reach(asked, Path(folder))
            paths = [str(asked), *([os.path.realpath(named(data))] if data else [])]
            if wine:
                paths = [launcher.windows_path(path, command[0]) for path in paths]
            try:
                done = subprocess.run([*command, "--verify", paths[0], *(["--data", paths[1]] if data else [])], stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                                      timeout=min(limit, LONGEST), env=launcher.wine_environment() if wine else None)
            except subprocess.TimeoutExpired:
                raise NoVerdict(f"The game did not get through {file.name} within {limit:.0f} seconds. If this computer has much to do, give it more with --timeout.") from None
            except OSError as error:
                raise NotReachable(f"Cannot start {command[0]}: {error.strerror or error}", launcher.LaunchFailure.code) from error
            for stream in (out, err):
                stream.seek(0)
            said, grumbled = (stream.read().decode("utf-8", "replace") for stream in (out, err))
    except OSError as error:
        raise NoVerdict(f"The game cannot be asked about {file.name}, because nothing can be written to a temporary file here: {error.strerror or error}") from error
    return done.returncode, next((line.strip() for line in reversed(said.splitlines()) if line.strip()), ""), _reason(grumbled, asked.name)


def _within_reach(file: Path, folder: Path) -> Path:
    """The recording where the Windows program can open it. That is given its words in the code page of the computer, in which a folder with a Russian name may be "??????". It
    finds nothing there, and says that this is no recorded match. So if there is anything but plain letters in the path, it plays a copy in the folder for temporary files."""
    if ODD.search(str(file)):
        file = Path(shutil.copyfile(file, folder / f"recording{RECORDING}"))
    try:
        str(file).encode(cinema.LETTERS)                        # The folder for temporary files can have such letters as well: it is below that of the user
    except UnicodeEncodeError as error:
        raise NoVerdict(f'The game cannot read a path with "{error.object[error.start:error.end]}" in it. Copy the recording to a folder whose path has only plain letters, and '
                        "name it there.") from error
    return file


def _reason(said: str, name: str) -> str:
    """Why the game refuses a file. It writes `FILE: reason`, in the same line as its usual complaint that the files of the original game are not there."""
    said = re.sub(r"Cannot open \S+\s+File not found\.", "", said)
    return " / ".join(line.strip() for line in said.rpartition(f"{name}: ")[2].splitlines() if line.strip())


def _begins(file: Path) -> bool:
    """Whether anything can be read behind the head of a recording. True where that cannot be said: a newer game may write it in another way."""
    try:
        data = file.read_bytes()
        if directory(data[16:HEAD])[0].get("Format", FORMAT) != FORMAT:
            return True
        return zlib.decompress(data[HEAD + 8:HEAD + 8 + struct.unpack_from("<I", data, HEAD + 4)[0]]) != b""
    except OSError:
        return True
    except (struct.error, zlib.error):
        return False


def _written(file: Path) -> int:
    """When the file was written. While a match runs, the game writes its recording anew every half minute."""
    try:
        return file.stat().st_mtime_ns
    except OSError:
        return 0


def _when(recording: Recording, tick: int) -> str:
    """The game time of a tick, in brackets. Nothing if the recording does not say how fast the match ran: then it would only be a guess."""
    tape = Tape.read(recording)
    return f" ({clock(Clock.of(recording, tape).time(tick))} on the clock of the match)" if tape.speeds else ""
