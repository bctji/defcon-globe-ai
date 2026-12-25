"""What a recorded match says about itself, without the game: who has played, how it ended, how fast the clock ran, and what was said.

The game keeps every match in its war archive (replays/2026-12-25_022426.dcrec). Such a file is no film. It holds what the server has sent, and the game plays the
match again from that, so it is small, and all sides are in it. Seen in files of preview 5b:

    "DEFCONRC", 4096, the length of the head, the head: a directory with Date, Ticks, GameTime, Winner, and the name, score and losses of every side
    from byte 4096 on blocks: their length, their packed length, and as much zlib data. In the blocks one record after the other:
        "L" tick, length, a letter of the server: a directory. "E" tick, number of ticks without a letter. "H" tick, a checksum of 8 bytes. "M" and 40 bytes, a mark

A tick is a tenth of a second for the players, whatever the speed of the match, and also while it stands still. What computer players do is not in the file: the game
works it out again. Numbers are little-endian.
"""

from __future__ import annotations

import math
import struct
import zlib
from bisect import bisect_right
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Iterator, NamedTuple

from .errors import DefconError

RECORDING = ".dcrec"
HEAD = 4096
DEFCON_AT = {5: 0.0, 4: 360.0, 3: 720.0, 2: 1200.0, 1: 1800.0}              # Game time of the levels in a usual match
LANDS = ("north_america", "south_america", "europe", "russia", "south_asia", "africa")                # By their numbers in a letter
EVERYBODY = 100                         # The channel of a chat message to all
BEGINS = 5.0                            # The speed that every person's seat asks for until he says otherwise. No letter says it: 471 ticks without a wish were 234 seconds
TEAMS = 100                             # More than any match has. The head of a damaged file can speak of two billion


class CinemaError(DefconError):
    """Something is wrong with a recording, a film or the game that has to make it."""

    code = "cinema"


class Damaged(CinemaError):
    """A file that is a recording, and whose head cannot be believed."""


@dataclass
class RecordedTeam:
    """One side, as the head of a recording has it. `dead` and `kills` are people."""

    id: int
    name: str = ""
    computer: bool = False
    score: int = 0
    dead: int = 0
    kills: int = 0


@dataclass
class Recording:
    """What the head of a recording says about the match. The game writes the file anew every half minute, so the recording of a client that was ended by force stops
    before the match did: then it is not `finished`."""

    file: Path
    date: str = ""                      # "2026-12-25 02:27", local time
    version: str = ""
    start_tick: int = 0
    ticks: int = 0
    game_time: float = 0.0
    finished: bool = False
    winner: int | None = None           # Nobody: the game writes 999
    dead: int = 0
    teams: list[RecordedTeam] = field(default_factory=list)

    @classmethod
    def read(cls, file: Path) -> "Recording":
        """Raises a CinemaError if the file is not a recording: `Damaged` if it is one whose head makes no sense. One that breaks off in its head tells what is there."""
        try:
            with open(file, "rb") as stream:
                head = stream.read(64 * 1024)
        except OSError as error:
            raise CinemaError(f"Cannot read {file}: {error.strerror or error}") from error
        if head[:8] != b"DEFCONRC" or len(head) < 20:
            raise CinemaError(f"{file} is not a recorded match.")
        try:                                                    # One wrong byte is enough for a text where a number should be, or for two billion teams of two
            facts = directory(head[16:16 + struct.unpack("<I", head[12:16])[0]])[0]
            winner, count, time = int(facts.get("Winner", -1)), int(facts.get("Teams", 0)), float(facts.get("GameTime", 0))
            if not 0 <= count < TEAMS:
                raise ValueError(f"{count} teams")              # A list of two billion takes all the memory of the computer
            if not math.isfinite(time):
                raise ValueError(f"{time} seconds")             # No clock can show them
            teams = [RecordedTeam(int(facts.get(f"Team{n}Id", n)), str(facts.get(f"Team{n}Name", "")), bool(facts.get(f"Team{n}AI")), int(facts.get(f"Team{n}Score", 0)),
                                  int(facts.get(f"Team{n}Dead", 0)), int(facts.get(f"Team{n}Kills", 0))) for n in range(count)]
            return cls(Path(file), str(facts.get("Date", "")), str(facts.get("Version", "")), int(facts.get("StartTick", 0)), int(facts.get("Ticks", 0)),
                       time, bool(facts.get("Finished")), winner if any(team.id == winner for team in teams) else None, int(facts.get("Dead", 0)), teams)
        except (ValueError, OverflowError, RecursionError) as error:
            raise Damaged(f"{file} is damaged: its head makes no sense.") from error


def directory(data: bytes, at: int = 0) -> tuple[dict[str, Any], list[dict[str, Any]], int]:
    """A directory as the game writes it: "<", its name, a count, then name, type and value of each entry, then the directories in it, ">". Returns the entries, those
    of the directories in it, and where it ends. Stops at what it does not know."""
    facts: dict[str, Any] = {}
    inner: list[dict[str, Any]] = []

    def text() -> str:
        nonlocal at
        length = data[at]
        at += 1 + length
        return data[at - length:at].decode("latin-1")

    try:
        if data[at] != ord("<"):
            return facts, inner, at
        at += 1
        text()
        count = data[at]
        at += 1
        for _ in range(count):
            name, kind = text(), data[at]
            at += 1
            if kind in (1, 2, 7):
                form, size = {1: ("<i", 4), 2: ("<f", 4), 7: ("<d", 8)}[kind]
                facts[name] = struct.unpack_from(form, data, at)[0]
                at += size
            elif kind == 3:
                facts[name] = data[at]
                at += 1
            elif kind == 4:
                facts[name] = text()
            elif kind == 5:
                facts[name] = bool(data[at])
                at += 1
            else:
                return facts, inner, at
        count = data[at]
        at += 1
        for _ in range(count):
            entries, deeper, at = directory(data, at)
            inner += [entries, *deeper]
        at += 1
    except (IndexError, struct.error):
        pass
    return facts, inner, at


def letters(file: Path) -> Iterator[tuple[int, dict[str, Any]]]:
    """Everything that the server has sent in the match, each with its tick. Ends where the file is not as we know it."""
    data, at = file.read_bytes(), HEAD
    while at + 8 <= len(data):
        packed = struct.unpack_from("<I", data, at + 4)[0]
        try:
            block = zlib.decompress(data[at + 8:at + 8 + packed])
        except zlib.error:
            return                                      # The game was still writing
        at += 8 + packed
        here = 0
        while here + 9 <= len(block):
            mark = block[here:here + 1]
            if mark == b"L":
                tick, length = struct.unpack_from("<iI", block, here + 1)
                facts, inner, _ = directory(block, here + 9)
                yield from ((tick, entries) for entries in (facts, *inner) if entries)
                here += 9 + length
            elif mark in (b"E", b"H", b"M"):
                here += {b"E": 9, b"H": 13, b"M": 41}[mark]
            else:
                return


class Said(NamedTuple):
    """A chat message."""

    tick: int
    team: int
    text: str


@dataclass
class Tape:
    """What the letters of a recording tell: when the match ran how fast, what was said to all, and which land the players have chosen who are no computers."""

    speeds: list[tuple[int, float]] = field(default_factory=list)               # From which tick on, and how fast
    chat: list[Said] = field(default_factory=list)
    lands: dict[int, list[str]] = field(default_factory=dict)

    @classmethod
    def read(cls, recording: Recording) -> "Tape":
        """An empty one if there is nothing to be found."""
        tape = cls()
        wishes = {team.id: BEGINS for team in recording.teams if not team.computer}
        try:
            for tick, letter in letters(recording.file):
                what, team, wish = letter.get("c"), letter.get("db"), letter.get("do")
                # The slowest wish counts, also of those who have not said a word. A newer version may write something else than a speed there, and that is no wish
                if what == "cp" and isinstance(team, int) and isinstance(wish, (int, float)) and 0 <= wish < math.inf:
                    wishes[team] = float(wish)
                    if not tape.speeds or tape.speeds[-1][1] != min(wishes.values()):
                        tape.speeds.append((max(tick, recording.start_tick), min(wishes.values())))
                elif what == "cs" and isinstance(team, int) and letter.get("dq") == EVERYBODY and str(letter.get("dr") or "").strip():
                    words = str(letter["dr"]).strip()
                    if tape.chat and tape.chat[-1][:2] == (tick, team):                 # A long message comes in pieces
                        words = f"{tape.chat.pop().text} {words}"
                    tape.chat.append(Said(tick, team, words))
                elif what == "cf" and isinstance(team, int) and isinstance(letter.get("df"), int) and 0 <= letter["df"] < len(LANDS):
                    land, mine = LANDS[letter["df"]], tape.lands.setdefault(team, [])
                    if land in mine:                                                    # Asking for it again gives it back
                        mine.remove(land)
                    else:
                        mine.append(land)
        except OSError:
            pass
        return tape

    def run(self, start: int) -> list[tuple[int, float, float]]:
        """Pieces of even speed: from which tick on, at how many game seconds, and how many of them go by with a tick."""
        found = [(start, 0.0, BEGINS / 10)]
        for tick, speed in self.speeds:
            last, seconds, pace = found[-1]
            found.append((max(tick, last), seconds + pace * max(0, tick - last), speed / 10))
        return found


class Clock:
    """Which tick of a recording is which moment of the match. With a tape it is right to within two seconds: compared with 288 hits in a match that stood still 42 times,
    with 30 orders in one that never did, and with the game's own clock in one with four people, who did not ask for a speed at once. Without a tape the way from one known
    moment to the next is taken as straight: `known` has ticks with their game time. `end`: the game time at which the match was over. The clock of the game stands still from
    then on, and so does this one, however long the recording goes on."""

    def __init__(self, known: Iterable[tuple[int, float]] = (), tape: Tape | None = None, start: int = 0, end: float = math.inf) -> None:
        self.end = end
        self._run = tape.run(start) if tape and tape.speeds else [(0, 0.0, 0.1)]
        self._ticks = [piece[0] for piece in self._run]
        self.known: list[tuple[int, float]] = []
        for tick, seconds in sorted(set(known)):
            if not self.known or tick > self.known[-1][0] and seconds >= self.known[-1][1]:
                self.known.append((tick, seconds))
        self.known = self.known or [(start, 0.0)]

    @classmethod
    def of(cls, recording: Recording, tape: Tape | None = None) -> "Clock":
        """From the beginning of a match to its end. With a tape nobody has to know at which tick the end was. The last tick could mislead: a recording goes on for a while when
        the match is over."""
        start, last = recording.start_tick, max(recording.ticks, recording.start_tick + 1)
        if tape and tape.speeds:
            return cls([(start, 0.0)], tape, start, recording.game_time or math.inf)            # Where a head has broken off nobody knows the end
        return cls([(start, 0.0), (last, recording.game_time)], tape, start)

    def _pace(self, tick: float) -> float:
        """Game seconds by the tape alone."""
        begins, seconds, pace = self._run[max(0, bisect_right(self._ticks, tick) - 1)]
        return seconds + pace * max(0.0, tick - begins)

    def time(self, tick: float) -> float:
        after = bisect_right([entry[0] for entry in self.known], tick)
        if after == 0:
            first, seconds = self.known[0]
            return round(max(0.0, seconds - self._pace(first) + self._pace(tick)), 3)
        before, seconds = self.known[after - 1]
        way = self._pace(tick) - self._pace(before)
        if after < len(self.known):
            later, then = self.known[after]
            whole = self._pace(later) - self._pace(before)
            way = (then - seconds) * (way / whole if whole > 0 else (tick - before) / (later - before))
        return round(min(self.end, seconds + way), 3)

    def tick(self, seconds: float) -> int:
        """The first tick at which so much game time has passed. For what comes after the end of the match it is the one of the end."""
        seconds = min(seconds, self.end)
        low, high = self.known[0][0], self.known[-1][0] + 1
        while self.time(high) < seconds and high < 1 << 30:
            low, high = high, high * 2
        while low < high:
            middle = (low + high) // 2
            if self.time(middle) >= seconds - 1e-6:
                high = middle
            else:
                low = middle + 1
        return low
