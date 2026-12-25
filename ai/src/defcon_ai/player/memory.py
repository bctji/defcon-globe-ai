"""A place of its own for every AI: what it saw, said, thought and did, and what it chose to keep.

A language model has no state but its window. Whatever it is to know at a moment has to be put in front of it at that moment, and what falls out of the
window is gone unless somebody has kept it. This keeps it, in one folder for each instance, which is the name that it plays under:

    <home of defcon-ai>/memory/<instance>/
        tape.sqlite3    THE TAPE. The program writes it: every record of the journal (journal.py), so all that the model saw, thought, said and did
        notes.md        THE NOTEBOOK. The model writes it: its plan and its notes, plain Markdown, one heading for each match

There is one way in, `Memory.take`, which the journal calls with every record after the keys were taken out of it. There are four ways back: the notebook,
the course of the match so far (made from the tape by rules and not by a model), the lines that have certain words in them, and the newest plan and note.
A person may open both files at any time, and edit the notebook also while a match runs: it is read again whenever it is shown.

The memory never stops a match. Whatever goes wrong with it (a folder that cannot be made, a file that is locked or damaged, a full disk) is told once,
in `troubles`, and whoever plays goes on without it.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import sqlite3
import threading
import time
import zlib
from collections import Counter, deque
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Any, Callable, Iterable, Iterator, Mapping, Sequence

from .. import launcher
from ..board import Board
from ..errors import DefconError
from ..logbook import LONGEST_MATCH, match_mark, same_match
from ..report import clock, listing, plural, quote, read_chat
from ..tooling import Doc, Outcome, Tool, ToolFailure, tools_of
from .brief import lands_of
from .budget import estimate_tokens
from .journal import read
from .keys import Secret, redact
from .orders import find_object

TAPE, NOTES, IN_USE = "tape.sqlite3", "notes.md", "in-use.json"
OFF = ("off", "none", "no")
BUSY = 0.25                         # Real seconds that a record waits for somebody who holds the tape
ONLY_NOW = " What happens from now on is only remembered until this program ends."
AGAIN = 5.0                         # Real seconds until it is tried again after that. What comes meanwhile waits
WAITING = 2000                      # Records that can wait
REMARK = 30.0                       # Real seconds between two marks that say how far the match is
LARGEST_NOTEBOOK = 4_000_000        # Bytes. Nobody has written so much by hand
LARGEST_COPY = 64_000_000           # Bytes of a tape that is copied into the memory of the program when its file cannot be written
MOST_PLACES = 20                    # Instances of the same name that run at once
NOTE_LIMIT = 400                    # Characters of a note that a model writes with its tool
RECALL = 700                        # Tokens of an answer to `recall`

UNSEARCHED = ("saw", "system", "usage", "start")                                    # Reports and instructions say the same words over and over
SEEING = ("situation", "look", "options", "recall", "plan", "note", "wait")         # Tools that decide nothing
IN_FULL, NEWEST_TALK = 3, 6         # Decisions and lines of chat, the newest, that come before everything older

# What makes a tape of the next version out of the one before. The first step makes a new tape. A step that was ever given to anybody is never changed
STEPS = ["""
CREATE TABLE matches (
    id INTEGER PRIMARY KEY,
    began TEXT NOT NULL,            -- When this player came into it, in UTC
    seat TEXT NOT NULL,             -- t0
    title TEXT NOT NULL,            -- Its heading in the notebook
    client TEXT NOT NULL,           -- The address of the game client
    mark TEXT NOT NULL              -- JSON: what tells this match from others
);
CREATE TABLE records (
    id INTEGER PRIMARY KEY,
    match INTEGER NOT NULL REFERENCES matches (id),
    at TEXT NOT NULL,               -- The clock on the wall, in UTC
    time REAL,                      -- The clock of the game, in seconds
    defcon INTEGER,
    kind TEXT NOT NULL,             -- As in the journal: saw, reply, did, orders, plan, noted, heard, event, by_itself, note (a remark of the program) and others
    who TEXT,                       -- Who said or did it, where that applies: me, t2, staff, leadership
    whom TEXT,                      -- To whom it was said: all, the alliance, you alone, t2
    text TEXT NOT NULL,
    data TEXT NOT NULL              -- JSON: the rest of the record
);
CREATE INDEX records_of_a_match ON records (match, kind);
CREATE VIEW story AS
    SELECT records.id, matches.began AS match, CASE WHEN time IS NULL THEN '' ELSE printf('%02d:%02d:%02d', time / 3600, time / 60 % 60, time % 60) END AS clock,
           defcon, kind, who, whom, text
    FROM records JOIN matches ON matches.id = records.match;
"""]


# ---------------------------------------------------------------------------------------------------------------------
# Where it is


def home() -> Path:
    return launcher.home() / "memory"


def place_of(named: str, only_a_name: bool = False) -> Path:
    """The folder of an instance. `named`: its name, or the path of a folder, which has a slash in it or begins with a point or a tilde. `only_a_name`: whatever it has in it. What
    somebody is called in a match is no path."""
    if not only_a_name and ("/" in named or "\\" in named or named.startswith((".", "~"))):
        return Path(named).expanduser()
    folder = folder_name(named)
    with contextlib.suppress(OSError):
        for there in sorted(home().iterdir()):                      # "claude" is Claude, on every system and not only where the names of files say so
            if there.name.casefold() == folder.casefold():
                return there
    return home() / folder


def folder_name(name: str) -> str:
    """The name of an instance as that of a folder. Where a sign has to be replaced, a few letters at the end keep "Red/Blue" and "Red-Blue" apart."""
    clean = re.sub(r"[^\w .+()-]", "-", " ".join(name.split())).strip(" .")[:60].rstrip(" .")
    if clean == name and not re.fullmatch(r"(con|prn|aux|nul|com\d|lpt\d)(\..*)?", clean, re.IGNORECASE):          # Windows has devices of these names
        return clean
    return f"{clean or 'player'}-{zlib.crc32(name.encode('utf-8', 'replace')):08x}"


_taken: set[Path] = set()           # The places that players of this process have


def _claim(folder: Path) -> bool:
    """Takes a place for a player that runs. False: another one that runs has it, in this program or in another."""
    if folder in _taken:
        return False
    me = launcher.Sitter(os.getpid(), launcher._born(os.getpid()), "defcon-player")
    try:
        with launcher._one_at_a_time(folder):                       # Which makes it, if it is not there
            there = launcher._sitter_in(folder / IN_USE)
            if there and there.pid != me.pid:
                return False
            (folder / IN_USE).write_text(json.dumps(asdict(me)), encoding="utf-8")
    except OSError:
        pass                                                        # Nothing can be written here. Whoever opens the tape hears why
    _taken.add(folder)
    return True


def _give_back(folder: Path) -> None:
    if folder in _taken:
        _taken.discard(folder)
        with contextlib.suppress(OSError):
            (folder / IN_USE).unlink(missing_ok=True)


# ---------------------------------------------------------------------------------------------------------------------
# The tape


@dataclass
class Row:
    """One record on the tape."""

    id: int
    match: int
    at: str
    time: float | None
    defcon: int | None
    kind: str
    who: str
    whom: str
    text: str
    data: dict[str, Any]

    @property
    def said(self) -> bool:
        """Whether it is a line in the chat of the game."""
        return self.kind == "heard" or self.kind == "talk" and bool(self.text) or self.kind == "did" and self.data.get("tool") == "chat" and not self.data.get("failed")

    @property
    def speaker(self) -> str:
        return "you" if self.kind != "heard" else f"{self.who} {self.data.get('name', '')}".strip()


COLUMNS = "id, match, at, time, defcon, kind, who, whom, text, data"


def _utc(moment: float | None = None) -> str:
    return datetime.fromtimestamp(time.time() if moment is None else moment, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _columns(record: Mapping[str, Any], match: int, at: str) -> list[tuple[Any, ...]]:
    """A record of the journal as a row. What was said in the chat is the text of its row, whoever said it, and not what the tool answered. The part of a player that talks (voice.py)
    writes down in one record what it was asked and what it said, and that makes two rows: a question is nothing that anybody looks for."""
    kind = str(record.get("kind") or "?")
    if kind == "talk" and record.get("asked"):
        asked = {"kind": "saw", "time": record.get("time"), "defcon": record.get("defcon"), "who": "voice", "text": record["asked"]}
        return [*_columns(asked, match, at), *_columns({name: value for name, value in record.items() if name != "asked"}, match, at)]
    rest = {name: value for name, value in record.items() if name not in ("kind", "t", "time", "defcon") and (value or value == 0 and value is not False)}
    who, whom = rest.pop("who", None), rest.pop("to", None) if kind == "heard" else None
    text = rest.pop("text", None) or rest.get("why") or rest.get("line")
    if kind == "did":
        who, text, arguments = "me", rest.pop("result", ""), rest.get("arguments")
        if rest.get("tool") == "chat" and isinstance(arguments, dict) and not rest.get("failed"):
            text, whom, rest["result"] = arguments.get("text"), arguments.get("to") or "all", text
    elif kind == "orders":
        who = rest.pop("by", None)
    elif kind == "talk":
        who, whom, text = "me", rest.pop("to", None), rest.pop("say", None)
    elif kind in ("reply", "plan", "noted"):
        who = "me"
    return [(match, at, record.get("time"), record.get("defcon"), kind, None if who is None else str(who), None if whom is None else str(whom), _whole(str(text or "")),
             _whole(json.dumps(rest, ensure_ascii=False, default=str)))]


def _whole(text: str) -> str:
    """Without halves of letters, which no file can hold."""
    return text.encode("utf-8", "replace").decode("utf-8")


class Newer(Exception):
    """The tape was written by a later version of this program."""


class Tape:
    """The records of one instance in a file of SQLite. `path` None: only in the memory of this program. Everything here may raise `sqlite3.Error` or `OSError`."""

    def __init__(self, path: Path | None, write: bool = True) -> None:
        self.path = path
        self.words = False                          # Whether there is an index of the words. Not every SQLite can make one
        if path is not None and write:
            path.parent.mkdir(parents=True, exist_ok=True)
        where = ":memory:" if path is None else str(path) if write else f"{path.absolute().as_uri()}?mode=ro"
        self.base = sqlite3.connect(where, timeout=BUSY, isolation_level=None, check_same_thread=False, uri=not write)
        try:
            version = int(self.base.execute("PRAGMA user_version").fetchone()[0])
            if version > len(STEPS):
                raise Newer(f"it has version {version}, and this program knows versions up to {len(STEPS)}")
            if write:
                with contextlib.suppress(sqlite3.OperationalError):         # So that others can read while we write. Not every file system can do it
                    self.base.execute("PRAGMA journal_mode = WAL")
                self.base.execute("PRAGMA synchronous = NORMAL")
                for number in range(version, len(STEPS)):
                    self._step(number)
                self._index()
            else:
                self.words = self.base.execute("SELECT 1 FROM sqlite_master WHERE name = 'words'").fetchone() is not None
        except BaseException:
            self.base.close()
            raise

    def _step(self, number: int) -> None:
        try:
            self.base.executescript(f"BEGIN IMMEDIATE;\n{STEPS[number]}\nPRAGMA user_version = {number + 1};\nCOMMIT;")
        except sqlite3.Error:
            with contextlib.suppress(sqlite3.Error):
                self.base.execute("ROLLBACK")
            raise

    def _index(self) -> None:
        """An index of the words, if this SQLite can make one, brought up to date: another one, which could not, may have written meanwhile."""
        try:
            self.base.execute("CREATE VIRTUAL TABLE IF NOT EXISTS words USING fts5 (text, data, content = 'records', content_rowid = 'id')")
            self.base.execute("CREATE TABLE IF NOT EXISTS indexed (upto INTEGER NOT NULL)")
            self.words = True
            self._read_words()
        except sqlite3.OperationalError as error:
            self.words = False
            if "locked" in str(error):
                raise

    def _read_words(self) -> None:
        upto = self.base.execute("SELECT max(upto) FROM indexed").fetchone()[0] or 0
        newest = self.base.execute("SELECT max(id) FROM records").fetchone()[0] or 0
        if newest > upto:
            self.base.execute(f"INSERT INTO words (rowid, text, data) SELECT id, text, data FROM records WHERE id > ? AND kind NOT IN ({_marks(UNSEARCHED)})", (upto, *UNSEARCHED))
            self.base.execute("DELETE FROM indexed")
            self.base.execute("INSERT INTO indexed VALUES (?)", (newest,))

    def add(self, rows: Sequence[tuple[Any, ...]]) -> None:
        """All of them or none."""
        self.base.execute("BEGIN IMMEDIATE")
        try:
            self.base.executemany("INSERT INTO records (match, at, time, defcon, kind, who, whom, text, data) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
            if self.words:
                self._read_words()
            self.base.execute("COMMIT")
        except BaseException:
            with contextlib.suppress(sqlite3.Error):
                self.base.execute("ROLLBACK")
            raise

    def new_match(self, seat: str, title: str, client: str, mark: Mapping[str, Any], began: str | None = None) -> int:
        """The number of a match that is on the tape from now on."""
        return int(self.base.execute("INSERT INTO matches (began, seat, title, client, mark) VALUES (?, ?, ?, ?, ?)", (began or _utc(), seat, title, client, json.dumps(mark))).lastrowid or 0)

    def matches(self) -> list[dict[str, Any]]:
        """Every match, the oldest first, with how many records it has, how far its clock came and how it ended."""
        named = self.base.cursor()
        named.row_factory = sqlite3.Row
        found = [dict(row) for row in named.execute(
            "SELECT matches.*, count(records.id) AS records, max(records.time) AS clock, max(records.at) AS until, "
            "(SELECT text FROM records AS ends WHERE ends.match = matches.id AND ends.kind = 'end' ORDER BY ends.id DESC LIMIT 1) AS ended "
            "FROM matches LEFT JOIN records ON records.match = matches.id GROUP BY matches.id ORDER BY matches.id")]
        for match in found:
            match["mark"] = json.loads(match["mark"])
        return found

    def rows(self, match: int, kinds: Sequence[str] = (), after: int = 0) -> list[Row]:
        """The records of a match, or those of some kinds, in the order in which they were written."""
        only = f" AND kind IN ({_marks(kinds)})" if kinds else ""
        return [_row(row) for row in self.base.execute(f"SELECT {COLUMNS} FROM records WHERE match = ? AND id > ?{only} ORDER BY id", (match, after, *kinds))]

    def levels(self, match: int) -> dict[int, tuple[float, int]]:
        """When each DEFCON level was first seen in a match: the clock and the record. What was done by itself is written down later than it was done, and does not count."""
        found: dict[int, tuple[float, int]] = {}
        for level, when, id in self.base.execute("SELECT defcon, time, id FROM records WHERE match = ? AND kind <> 'by_itself' AND defcon NOTNULL AND time NOTNULL ORDER BY id", (match,)):
            found.setdefault(level, (when, id))
        return found

    def newest(self, match: int) -> int:
        """The number of the newest record of a match, 0 if it has none."""
        return int(self.base.execute("SELECT max(id) FROM records WHERE match = ?", (match,)).fetchone()[0] or 0)

    def find(self, words: Sequence[str], matches: Sequence[int], most: int, any_of_them: bool = False) -> list[Row]:
        """The newest records with all of these words, or with any of them. The words are only ever looked for: nothing in them can act as a command."""
        if not words or not matches:
            return []
        those, found = f"match IN ({_marks(matches)}) AND kind NOT IN ({_marks(UNSEARCHED)})", []
        columns = ", ".join(f"records.{name}" for name in COLUMNS.split(", "))
        if self.words:
            wanted = (" OR " if any_of_them else " ").join('"' + word.replace('"', '""') + '"*' for word in words)
            with contextlib.suppress(sqlite3.OperationalError):
                found = [_row(row) for row in self.base.execute(f"SELECT {columns} FROM words JOIN records ON records.id = words.rowid WHERE words MATCH ? AND {those} "
                                                                "ORDER BY records.id DESC LIMIT ?", (wanted, *matches, *UNSEARCHED, most))]
        if not found:                               # Without an index, and for what stands in the middle of a word
            like = (" OR " if any_of_them else " AND ").join("(text LIKE ? ESCAPE '\\' OR data LIKE ? ESCAPE '\\')" for _ in words)
            patterns = ["%" + re.sub(r"([%_\\])", r"\\\1", word) + "%" for word in words for _ in range(2)]
            found = [_row(row) for row in self.base.execute(f"SELECT {COLUMNS} FROM records WHERE ({like}) AND {those} ORDER BY id DESC LIMIT ?", (*patterns, *matches, *UNSEARCHED, most))]
        return found

    def close(self) -> None:
        with contextlib.suppress(sqlite3.Error):
            self.base.close()


def _marks(values: Sequence[Any]) -> str:
    return ", ".join("?" * len(values))


def _row(values: tuple[Any, ...]) -> Row:
    id, match, at, when, defcon, kind, who, whom, text, data = values
    try:
        rest = json.loads(data)
    except (TypeError, ValueError):                 # Somebody has changed it by hand
        rest = {}
    return Row(id, match, at, when, defcon, kind, who or "", whom or "", str(text or ""), rest if isinstance(rest, dict) else {})


# ---------------------------------------------------------------------------------------------------------------------
# The notebook


class Notebook:
    """What a model chose to keep. A person can read and change it at any time, so it is read from its file whenever somebody asks, and whatever stands under the heading of a
    match belongs to it, whoever wrote it. Everything here may raise `OSError`."""

    PLAN = re.compile(r"\W*plan\b\s*(?:\((?P<clock>[\d:]+)\))?\s*:?\W*(?P<text>.*)", re.IGNORECASE)
    KEY = re.compile(r"\s*<!--\s*(\S+)\s*-->\s*$")

    def __init__(self, path: Path, name: str) -> None:
        self.path, self.name = path, name

    def _load(self) -> tuple[str, bool]:
        """All of it, and whether it is in UTF-8. Editors on Windows also save in other ways, and nobody shall lose a letter by that."""
        try:
            if self.path.stat().st_size > LARGEST_NOTEBOOK:
                raise OSError(f"it has more than {LARGEST_NOTEBOOK / 1e6:.0f} MB")
            raw = self.path.read_bytes()
        except FileNotFoundError:
            return "", True
        for encoding in ("utf-16",) if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig", "cp1252"):
            with contextlib.suppress(UnicodeDecodeError):
                return raw.decode(encoding), encoding == "utf-8-sig"
        return raw.decode("latin-1"), False

    def parts(self) -> list[tuple[str, str, list[str]]]:
        """Every heading with its key (which match it is, "" if somebody else has written it) and the lines below it, the oldest first."""
        lines = self._load()[0].splitlines()
        return [(*self._heading(lines[start]), [line.strip() for line in lines[start + 1:end] if line.strip()]) for start, end in self._bounds(lines)]

    @staticmethod
    def _bounds(lines: Sequence[str]) -> list[tuple[int, int]]:
        starts = [index for index, line in enumerate(lines) if line.startswith("## ")]
        return list(zip(starts, [*starts[1:], len(lines)]))

    def _heading(self, line: str) -> tuple[str, str]:
        key = self.KEY.search(line)
        return line[3:key.start() if key else None].strip(), key[1] if key else ""

    def _where(self, lines: Sequence[str], title: str, key: str) -> tuple[int, int] | None:
        """Where the part of a match is: at its key, or at its heading if somebody has taken the key away."""
        found = [(self._heading(lines[start]), (start, end)) for start, end in self._bounds(lines)]
        return next((where for (_, there), where in found if there == key), None) or next((where for (heading, there), where in found if heading == title and not there), None)

    def of(self, title: str, key: str) -> tuple[str, list[str]]:
        """What it has about a match: the plan, and the other lines, the oldest first."""
        lines = self._load()[0].splitlines()
        where = self._where(lines, title, key)
        if where is None:
            return "", []
        start, end = where
        plan = self._plan(lines, start, end)
        found = self.PLAN.fullmatch(" ".join(line.strip() for line in lines[plan[0]:plan[1]])) if plan else None
        rest = [line.strip() for index, line in enumerate(lines[start + 1:end], start + 1) if line.strip() and not (plan and plan[0] <= index < plan[1])]
        return found["text"].strip() if found else "", rest

    @staticmethod
    def _plan(lines: Sequence[str], start: int, end: int) -> tuple[int, int] | None:
        """Where the plan of a match is: a paragraph that begins with the word."""
        first = next((index for index in range(start + 1, end) if re.match(r"\W{0,3}plan\b\s*[(:]", lines[index], re.IGNORECASE)), None)
        if first is None:
            return None
        return first, next((index for index in range(first + 1, end) if not lines[index].strip() or lines[index].lstrip().startswith(("- ", "* "))), end)

    def write(self, title: str, key: str, line: str, plan: bool = False) -> None:
        """Puts a line under the heading of a match, which is made if it is not there: at its end, or, as its plan, at its beginning in place of the one before."""
        before, plain = self._load()
        lines = before.splitlines()
        if not before.strip():
            lines = [f"# The notebook of {self.name}", "",
                     "What this player chose to keep, in its own words: its plan at the top of every match, then its notes. You may change this file at any time, also",
                     "while it plays: it is read again whenever it is shown to the model, and what you write under the heading of a match is shown with the rest.",
                     "What you delete here is still on the tape beside it (tape.sqlite3)."]
        where = self._where(lines, title, key)
        if where is None:
            lines += [*([""] if lines and lines[-1].strip() else []), f"## {title} <!-- {key} -->", ""]
            where = len(lines) - 2, len(lines)
        start, end = where
        there = self._plan(lines, start, end) if plan else None
        if there:
            lines[there[0]:there[1]] = [line]
        elif plan:
            lines[start + 1:start + 1] = ["", line] if start + 1 < end and not lines[start + 1].strip() else ["", line, ""]
        else:
            while end > start + 1 and not lines[end - 1].strip():
                end -= 1
            gap = [""] if end == start + 1 or not lines[end - 1].lstrip().startswith(("- ", "* ")) else []      # A list needs an empty line before it
            lines[end:end] = [*gap, line]
        while not lines[-1].strip():                                            # So that the next line can be put at the end without touching what is there
            lines.pop()
        self._save(before, "\n".join(lines) + "\n", plain)

    def _save(self, before: str, after: str, plain: bool) -> None:
        if "\r\n" in before:
            after = after.replace("\n", "\r\n")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if plain and before and after.startswith(before):                       # The usual case, and the one that disturbs nobody who has the file open
            with open(self.path, "ab") as file:
                file.write(after[len(before):].encode("utf-8", "replace"))
            return
        draft = self.path.with_name(f"{self.path.name}.new")
        draft.write_bytes(after.encode("utf-8", "replace"))
        for _ in range(5):                                                      # On Windows it fails while somebody has the file open, be it a virus scanner
            with contextlib.suppress(PermissionError):
                os.replace(draft, self.path)
                return
            time.sleep(0.02)
        self.path.write_bytes(draft.read_bytes())
        draft.unlink(missing_ok=True)


# ---------------------------------------------------------------------------------------------------------------------
# The course of a match


@dataclass
class Entry:
    """One line of the course. `short`: how it is told when it is old. "": then it is only counted."""

    time: float
    order: int
    kind: str                       # turn, decision, idle (an answer that changed nothing), talk
    full: str
    short: str = ""


def _shortened(text: str, most: int) -> str:
    """The beginning of a text on one line, whole words, and three points if there was more."""
    text = " ".join(text.split())
    return text if len(text) <= most else text[:most - 2].rsplit(" ", 1)[0].rstrip(" ,;:.") + " ..."


def _pairs(changed: Any) -> str:
    """Orders the way they are typed: "release=hold first=t1,c31 spare=nobody"."""
    if not isinstance(changed, dict):
        return str(changed or "")
    return " ".join(f"{name}={','.join(map(str, value)) or 'nobody' if isinstance(value, list) else value}" for name, value in changed.items())


def _call(row: Row) -> str:
    arguments = row.data.get("arguments")
    given = ", ".join(f"{name}={value if isinstance(value, (int, float)) else json.dumps(value, ensure_ascii=False)}" for name, value in arguments.items()) if isinstance(arguments, dict) else ""
    return f"{row.data.get('tool')}({given})"


# A small model takes "t2 must not be hit" for an order of today, wherever it stands
EARLIER = "FROM YOUR NOTEBOOK, EARLIER MATCHES. They are over, and t1, t2 and so on were others then"
KINDS = ("reply", "orders", "did", "talk", "heard", "event", "switch", "by_itself", "end")       # What the course is made of


def entries(rows: Iterable[Row], levels: Mapping[int, tuple[float, int]] | None = None) -> list[Entry]:
    """The course of a match, line by line, in the order of the game's clock: its turning points, what this player decided and why, and what was said. `levels`: when each
    DEFCON level was first seen, for tapes on which nobody has written down when it began."""
    found: list[Entry] = []
    told: set[int] = set()
    why, deeds, at = "", list[str](), (0.0, 0)
    decided = False                             # Something of a model is waiting to be told

    def finish() -> None:
        """What the model said, and all that it did until it was asked again, is one decision."""
        nonlocal why, deeds, decided
        if decided and (why or deeds):
            tools = Counter(deed.partition("(")[0] for deed in deeds if "(" in deed)
            orders = [deed for deed in deeds if "(" not in deed]
            short = "; ".join([*(_shortened(deed, 160) for deed in orders), *(name + (f" {count} times" if count > 1 else "") for name, count in tools.items())])
            more = [f"and {len(deeds) - 4} more orders"] if len(deeds) > 4 else []
            done = "; ".join([*deeds[:4], *more])
            reason = f'"{_shortened(why, 260)}"' if why else ""
            found.append(Entry(*at, "decision", f"you: {done}" + (f", because {reason}" if reason else ""), f"you: {short}") if done else
                         Entry(*at, "idle", f"you changed nothing: {reason}", f'you changed nothing: "{_shortened(why, 70)}"'))
        why, deeds, decided = "", [], False

    for row in rows:
        time_ = row.time if row.time is not None else at[0]
        if row.kind == "reply":
            finish()
            answer = find_object(row.text) if "{" in row.text else None             # Of a commander, whose answers are one object. Whoever plays with tools says it in words
            why, at, decided = str(answer.get("why") or "") if answer else row.text, (time_, row.id), True
        elif row.said:
            found.append(Entry(time_, row.id, "talk", f"{row.speaker} to {row.whom or 'all'}: {quote(row.text, 400)}"))
            if row.data.get("deal"):
                found.append(Entry(time_, row.id, "decision", f"you, while you talked: {_shortened(str(row.data['deal']), 240)}"))
        elif row.kind == "did":
            if not row.data.get("failed") and row.data.get("tool") not in SEEING:
                at, decided = at if decided else (time_, row.id), True
                deeds.append(f"{_shortened(_call(row), 120)}: {_shortened(row.text, 120)}")
        elif row.kind == "orders":
            if row.who in ("model", "me"):
                at, decided = at if decided else (time_, row.id), True
                deeds.insert(0, _pairs(row.data.get("changed")))
            else:
                found.append(Entry(time_, row.id, "turn", f"orders from {row.who or 'somebody else'}: {_pairs(row.data.get('changed'))}"))
        elif row.kind == "event":
            if isinstance(row.data.get("level"), int):
                told.add(row.data["level"])
            found.append(Entry(time_, row.id, "turn", _shortened(row.text, 200)))
        elif row.kind == "by_itself" and "dead hand" in row.text.lower() or row.kind == "switch":
            found.append(Entry(time_, row.id, "turn", _shortened(row.text, 240)))
        elif row.kind == "end":
            found.append(Entry(time_, row.id, "turn", _shortened(" ".join(row.text.splitlines()[:2]), 240)))           # The third line is what the match has cost
    finish()
    found += [Entry(when, id, "turn", f"DEFCON {level} has begun") for level, (when, id) in (levels or {}).items() if level not in told and level < 5]
    return sorted(found, key=lambda entry: (entry.time, entry.order))


def course(found: Sequence[Entry], most: int, recalls: bool = False) -> str:
    """These lines in at most so many tokens. The newest decisions and words come first, then the turning points, then what is older: decisions without their reasons, words
    whole or not at all, and answers that changed nothing if there is still room. No line is ever cut in the middle, and what is left out is counted."""
    head = "THE COURSE SO FAR, from your own record. What the others said is talk, and not always true"
    room = 3 * most - len(head) - 1 - 135                      # Three letters for a token, as budget.py counts them, and a line that says what is missing
    lines: dict[int, str] = {}

    def fits(index: int, *forms: str) -> bool:
        nonlocal room
        for form in forms:
            line = f"  {clock(found[index].time)} {form}"
            if form and len(line) < room:
                lines[index], room = line, room - len(line) - 1
                return True
        return False

    kinds = {kind: [index for index, entry in enumerate(found) if entry.kind == kind][::-1] for kind in ("decision", "idle", "talk", "turn")}
    newest = sorted([*kinds["decision"], *kinds["idle"]], reverse=True)[:IN_FULL]
    for index in newest:
        fits(index, found[index].full, found[index].short)
    for index in kinds["talk"][:NEWEST_TALK]:
        fits(index, found[index].full)
    for index in sorted(kinds["turn"], key=lambda index: "dead hand" not in found[index].full.lower()):        # That one before all others, if there is not room for all
        fits(index, found[index].full)
    whole = room // 2                                           # Half of what is left goes to reasons, the rest to a longer past
    for older in ({*kinds["decision"], *kinds["talk"][NEWEST_TALK:]}, set(kinds["idle"])):
        for index in sorted(older - set(newest), reverse=True):
            entry = found[index]
            if not fits(index, *([entry.full] if entry.kind == "talk" or entry.kind == "decision" and room > whole else []), entry.short):
                break                                           # From here on back everything of its kind is only counted
    missing = Counter(entry.kind for index, entry in enumerate(found) if index not in lines)
    left = [f"{missing[kind]} {one if missing[kind] == 1 else several}" for kind, one, several in
            (("decision", "decision", "decisions"), ("idle", "answer that changed nothing", "answers that changed nothing"), ("talk", "line of chat", "lines of chat"), ("turn", "turning point", "turning points")) if missing[kind]]
    if not lines:
        return ""
    more = [f"  (left out here: {', '.join(left)}{', which `recall` finds' if recalls else ''})"] if left else []
    return "\n".join([head, *more, *(lines[index] for index in sorted(lines))])


def happenings(board: Board, since: int) -> list[dict[str, Any]]:
    """What the others said after event number `since`, and the turning points of the match: each DEFCON level, the first launch of each team, alliances. As records for the
    journal. The reports tell them too, but a report is a page of text, and these are what a player looks for later."""
    found: list[dict[str, Any]] = []
    first = {launch.team: launch.seq for launch in reversed(board.launches)}
    for event in board.events:
        if event.seq <= since:
            continue
        data, team = event.data, event.data.get("team")
        if event.event == "chat":
            who, to, text = read_chat(event)
            if who >= 0 and who != board.me:
                found.append({"kind": "heard", "time_": event.time, "seq": event.seq, "who": f"t{who}", "name": board.team_name(who), "to": to, "text": text})
        elif event.event == "defcon" and isinstance(data.get("level"), int):
            found.append({"kind": "event", "time_": event.time, "seq": event.seq, "level": data["level"], "text": f"DEFCON {data['level']} has begun"})
        elif event.event == "launch" and isinstance(team, int) and first.get(team, event.seq) == event.seq:
            first[team] = event.seq
            found.append({"kind": "event", "time_": event.time, "seq": event.seq, "team": team, "text": "you launched your first missile" if team == board.me else f"t{team} {board.team_name(team)} launched his first missile"})
        elif event.event == "alliance" and isinstance(team, int) and team != board.me:
            found.append({"kind": "event", "time_": event.time, "seq": event.seq, "team": team, "text": f"t{team} {board.team_name(team)} is {'your ally' if data.get('ally') else 'in another alliance than you'}"})
    return found


# ---------------------------------------------------------------------------------------------------------------------
# Both together


class Memory:
    """The place of one AI instance while it plays. `place`: its folder (`place_of` finds it by a name). `secrets`: keys that must not get into it, for whoever writes without a
    journal. Nothing here raises: what goes wrong is in `troubles`, each thing once, and whoever has a journal says it there."""

    def __init__(self, place: str | Path, secrets: Sequence[Secret | None] = ()) -> None:
        self.place = Path(place)
        self.secrets = list(secrets)
        self.name = self.place.name
        self.notebook: Notebook | None = None
        self.tape: Tape | None = None
        self.match = 0                              # The number of this match on the tape. 0: none yet
        self.title = self.key = ""                  # Its heading in the notebook, and what finds it again
        self.known = 0                              # Records that the tape had of this match when we came into it
        self.recalls = False                        # Whether the model has the tool `recall`, so that it can be told of it
        self._mark: dict[str, Any] = {}
        self._marked = 0.0
        self._not_ours: set[int] = set()            # Matches on the tape that are no earlier ones: what somebody wanted to forget, and what others play at this moment
        self._waiting: deque[tuple[Any, ...]] = deque(maxlen=WAITING)
        self._early: list[dict[str, Any]] = []      # What came before anybody said which match this is
        self._again = 0.0                           # When to try a tape again that somebody held, on the monotonic clock
        self._told: set[str] = set()
        self._untold: list[str] = []
        self._claimed: Path | None = None           # The place that is ours for as long as we play
        self._useless = False                       # Nothing worked, so nothing is kept
        self._lock = threading.RLock()

    # -----------------------------------------------------------------------------------------------------------------
    # Into a match

    def enter(self, board: Board, fresh: bool = False) -> str:
        """From here on everything is about the match that runs at this board. If the memory has it already, it goes on in it. `fresh`: not even then. Returns a sentence for the journal."""
        with self._lock:
            try:
                return self._enter(board, fresh)
            except Exception as error:  # noqa: BLE001 - whatever it is, it must not stop a match
                self._useless, self._early = True, []
                self._trouble("cannot be used", error)
                return "This player has no memory in this match."

    def _enter(self, board: Board, fresh: bool) -> str:
        try:
            mark = match_mark(board)
        except DefconError:                         # A game that keeps no events
            mark = {"match": None, "oldest": 0, "last": 0, "time": round(board.time, 1), "written": time.time()}
        mark["table"] = sorted([seat.id, seat.name, *seat.territories] for seat in board.status.teams)
        seat, client = f"t{board.me}", f"{getattr(board.client, 'host', '')}:{getattr(board.client, 'port', '')}"
        wanted, busy = self.place, list[Path]()
        chosen: tuple[Path, Tape, dict[str, Any] | None] | None = None
        for number in range(1, MOST_PLACES + 1):
            place = wanted if number == 1 else wanted.with_name(f"{wanted.name}-{number}")
            if chosen is not None and not place.exists():
                break
            if not _claim(place):
                busy.append(place)
                continue
            tape = self._open(place)
            match = _this_one(tape, mark, seat, client)
            if match or chosen is None:
                if chosen:
                    chosen[1].close()
                    _give_back(chosen[0])
                chosen = place, tape, match
                if match:
                    break
            else:
                tape.close()
                _give_back(place)
        if chosen is None:
            raise OSError(f"{MOST_PLACES} players of this name run already")
        self.place, self.tape, same = chosen
        self._claimed, self._mark, self._marked = self.place, mark, time.monotonic()
        self.notebook = Notebook(self.place / NOTES, wanted.name)
        now, known = _utc(), self.tape.matches()
        self._not_ours = {match["id"] for match in known if _at_this_table(match, mark, client)}
        if same and not fresh:
            self.match, self.title, self.key, self.known = same["id"], same["title"], _key(same["began"]), same["records"]
            self._not_ours.discard(self.match)
            says = f"This match is in the memory of {self.name} already: {plural(self.known, 'record')}, the last at {clock(same['clock'] or 0)}. It goes on from there."
        else:
            taken = {key for _, key, _ in self._parts()} | {_key(match["began"]) for match in known}
            while _key(now) in taken:                       # Two matches in one second: only the second is told from the first by its moment
                now = _utc(_seconds(now) + 1)
            self.title, self.key = _title(board), _key(now)
            try:
                self.match = self.tape.new_match(seat, self.title, client, mark, now)
            except sqlite3.Error as error:                  # Somebody has held the tape since before we came
                self._trouble(f"cannot write its tape {self.tape.path}", error, ONLY_NOW)
                self.tape = self._in_here(self.tape)
                self.match = self.tape.new_match(seat, self.title, client, mark, now)
            says = f"What happens in this match is kept in the memory of {self.name} ({self.place})." + (" What it knew of this match is left aside, as you asked." if same else "")
        if busy and self.place != wanted:
            says += f" Another player of the name {wanted.name} runs at this moment and has that place, so this one has its own."
        early, self._early = self._early, []
        for record in early:
            self.take(record)
        return says

    def _open(self, place: Path) -> Tape:
        """The tape of a place. If its file cannot be used, one that lasts as long as this program, with what could be read from the file."""
        path = place / TAPE
        try:
            tape = Tape(path)
            tape.matches()                          # A file can be damaged further down than at its beginning
            return tape
        except (sqlite3.Error, OSError, Newer) as error:
            self._trouble(f"cannot write its tape {path}", error, ONLY_NOW)
        with contextlib.suppress(sqlite3.Error, OSError, Newer):
            return self._in_here(Tape(path, write=False))
        return Tape(None)

    @staticmethod
    def _in_here(tape: Tape) -> Tape:
        """A tape in the memory of this program, with all that can be read from the one that is given up."""
        copy = Tape(None)
        try:
            if tape.path is None or tape.path.stat().st_size <= LARGEST_COPY:
                tape.base.backup(copy.base)
                copy.matches()
                copy._index()
        except (sqlite3.Error, OSError):
            copy.close()
            copy = Tape(None)
        tape.close()
        return copy

    # -----------------------------------------------------------------------------------------------------------------
    # What goes in

    def take(self, record: Mapping[str, Any]) -> None:
        """One record of the journal, from which the keys were taken out already. A `plan` and what was `noted` go into the notebook as well. A note about the other players says so:
        about="others"."""
        with self._lock:
            if self._useless:
                return
            try:
                if not self.match:
                    self._early = [*self._early, dict(record)][-WAITING:]
                    return
                self._waiting.extend(_columns(record, self.match, _utc()))
                if isinstance(record.get("time"), (int, float)):
                    self._mark["time"] = max(self._mark["time"], record["time"])
                self._flush()
                if record.get("kind") in ("plan", "noted"):
                    self._write_down(record)
                elif record.get("kind") == "talk" and record.get("remember"):                       # What the part that talks has noted about the others
                    self._write_down({"kind": "noted", "time": record.get("time"), "text": record["remember"]})
            except Exception as error:  # noqa: BLE001 - whatever it is, it must not stop a match
                self._trouble("does not take what happens", error)

    def note(self, text: str, time: float | None = None, defcon: int | None = None, about: str = "") -> None:
        """A line for the notebook and the tape, for whoever has no journal that would hand it over."""
        self.take({"kind": "noted", "time": time, "defcon": defcon, "text": redact(" ".join(text.split()), self.secrets), "about": about})

    def plan(self, text: str, time: float | None = None, defcon: int | None = None) -> None:
        """The same for the plan, which stands at the top of the match in place of the one before."""
        self.take({"kind": "plan", "time": time, "defcon": defcon, "text": redact(" ".join(text.split()), self.secrets)})

    def _flush(self) -> None:
        assert self.tape is not None
        if time.monotonic() < self._again:
            return
        try:
            self.tape.add(list(self._waiting))
            self._waiting.clear()
            if time.monotonic() - self._marked >= REMARK:
                self._marked, self._mark["written"] = time.monotonic(), time.time()
                self.tape.base.execute("UPDATE matches SET mark = ? WHERE id = ?", (json.dumps(self._mark), self.match))
        except sqlite3.Error as error:
            if "locked" in str(error) or "busy" in str(error):
                self._again = time.monotonic() + AGAIN
                self._trouble(f"cannot write its tape {self.tape.path}, because another program holds it", error, " What happens meanwhile waits.")
                return
            self._trouble(f"cannot write its tape {self.tape.path} any more", error, ONLY_NOW)     # The disk is full, or the file is damaged or gone
            self.tape = self._in_here(self.tape)
            if not any(match["id"] == self.match for match in self.tape.matches()):
                self.tape.base.execute("INSERT INTO matches VALUES (?, ?, ?, ?, ?, ?)", (self.match, _utc(), "", self.title, "", json.dumps(self._mark)))
            self.tape.add(list(self._waiting))
            self._waiting.clear()

    def _write_down(self, record: Mapping[str, Any]) -> None:
        text, when = " ".join(str(record.get("text") or "").split()), clock(record.get("time") or 0.0)
        if not text or self.notebook is None:
            return
        is_plan = record.get("kind") == "plan"
        try:
            _, lines = self.notebook.of(self.title, self.key)
            if not is_plan and lines and _without_clock(lines[-1]) == text:         # A commander repeats its note as long as nothing has changed
                return
            self.notebook.write(self.title, self.key, f"PLAN ({when}): {text}" if is_plan else f"- {when} {text}", is_plan)
        except OSError as error:
            self._trouble(f"cannot write its notebook {self.notebook.path}", error, " What it notes is still on the tape.")

    def _trouble(self, what: str, error: BaseException, more: str = "") -> None:
        if what not in self._told:
            self._told.add(what)
            self._untold.append(f"The memory of {self.name} {what}: {getattr(error, 'strerror', None) or error or type(error).__name__}.{more} The match goes on.")

    def troubles(self) -> list[str]:
        """What went wrong since somebody asked the last time. Nothing is said twice."""
        with self._lock:
            untold, self._untold = self._untold, []
            return untold

    # -----------------------------------------------------------------------------------------------------------------
    # What comes back

    def _parts(self) -> list[tuple[str, str, list[str]]]:
        try:
            return self.notebook.parts() if self.notebook else []
        except OSError as error:
            self._trouble(f"cannot read its notebook {self.notebook.path if self.notebook else ''}", error)
            return []

    def _rows(self, kinds: Sequence[str] = (), after: int = 0) -> list[Row]:
        """The records of this match, also those that still wait to be written."""
        with self._lock:
            found: list[Row] = []
            newest = 0
            try:
                if self.tape and self.match:
                    found, newest = self.tape.rows(self.match, kinds, after), self.tape.newest(self.match)
            except sqlite3.Error as error:
                self._trouble("cannot read its tape", error)
            waiting = [_row((max(newest, after) + number, *columns)) for number, columns in enumerate(self._waiting, 1)]
            return [*found, *(row for row in waiting if not kinds or row.kind in kinds)]

    def _of_this_match(self) -> tuple[str, list[str]]:
        try:
            return self.notebook.of(self.title, self.key) if self.notebook and self.match else ("", [])
        except OSError as error:
            self._trouble(f"cannot read its notebook {self.notebook.path if self.notebook else ''}", error)
            return "", []

    @property
    def last_plan(self) -> str:
        """The newest plan of this match, as it stands in the notebook now, where a person may have changed it. From the tape if the notebook has none."""
        return self._of_this_match()[0] or next((row.text for row in reversed(self._rows(("plan",)))), "")

    @property
    def last_note(self) -> str:
        """The newest note of this match that was meant for himself, and not about the others. As it stands in the notebook now, if somebody has changed it there."""
        lines = self._of_this_match()[1]
        newest = next((row for row in reversed(self._rows(("noted",))) if not row.data.get("about")), None)
        if newest is None:
            return _without_clock(lines[-1]) if lines and not self._rows(("talk", "noted")) else ""
        begins = f"- {clock(newest.time or 0.0)} "
        there = [line.removeprefix(begins) for line in lines if line.startswith(begins)]
        return newest.text if newest.text in there or not there else there[-1]

    def about_others(self) -> list[tuple[float, str]]:
        """What was noted about the other players in this match, the oldest first: when, and what."""
        return [(row.time or 0.0, text) for row in self._rows(("talk", "noted")) if (text := str(row.data.get("remember") or "") or (row.text if row.data.get("about") == "others" else ""))]

    def own_words(self) -> list[tuple[float, str, str]]:
        """What this player has said in the chat of this match, the oldest first: when, to whom, and what. The game tells nobody what he has said himself."""
        return [(row.time or 0.0, row.whom or "all", row.text) for row in self._rows(("talk", "did")) if row.said]

    @property
    def begun(self) -> bool:
        """Whether the model has said anything in this match already: before its program was started again, or before another way to play took over."""
        return bool(self._rows(("reply",)))

    def orders(self, own: bool = False) -> dict[str, Any]:
        """The standing orders that held when this match was written about last, as far as anybody has given any. The game knows nothing of them, so whoever starts again has to give them again.
        `own`: only what the model itself has ordered."""
        found: dict[str, Any] = {}
        for row in self._rows(("orders", "did")):
            given = row.data.get("changed") if row.kind == "orders" and (not own or row.who == "model") else \
                row.data.get("arguments") if row.data.get("tool") == "command" and not row.data.get("failed") else None
            found |= {name: value for name, value in given.items() if value is not None} if isinstance(given, dict) else {}
        return found

    @property
    def heard_until(self) -> int:
        """The number of the last event of the game that `happenings` has made a record of."""
        return max((int(row.data["seq"]) for row in self._rows(("heard", "event")) if isinstance(row.data.get("seq"), int)), default=0)

    def notes(self, most: int) -> str:
        """What the notebook has about this match, without the plan, in at most so many tokens. The newest lines, if there is no room for all."""
        lines = [line.removeprefix("- ").removeprefix("* ") for line in self._of_this_match()[1]]
        head = "YOUR NOTEBOOK, what you wrote down in this match"
        kept, left = _newest(lines, 3 * most - len(head) - 70)
        if not kept:
            return ""
        more = f" ({plural(left, 'older line')} not shown{', `recall` finds them' if self.recalls else ''})" if left else ""
        return "\n".join([f"{head}{more}", *kept])

    def earlier(self, most: int, lines_each: int = 3) -> str:
        """The last lines of the notebook about each match before this one, the newest matches first, in at most so many tokens. For the beginning of a match."""
        now = {self.key, *(_key(match["began"]) for match in self._matches() if match["id"] in self._not_ours)}
        room, found = 3 * most - len(EARLIER) - 1, list[str]()
        for title, key, lines in reversed(self._parts()):
            if key in now:
                continue
            block = [f"  {title}", *(f"    {_shortened(line.removeprefix('- '), 300)}" for line in lines[-lines_each:])]
            if len(block) < 2 or sum(map(len, block)) + len(block) > room:
                continue
            room -= sum(map(len, block)) + len(block)
            found += block
        return "\n".join([EARLIER, *found]) if found else ""

    def _entries(self) -> list[Entry]:
        with self._lock:
            rows, levels = self._rows(KINDS), {}
            with contextlib.suppress(sqlite3.Error):                # Then `_rows` has said so
                levels = self.tape.levels(self.match) if self.tape and self.match else {}
            return entries(rows, levels)

    def course(self, most: int) -> str:
        """What happened in this match so far, what this player decided and why, and what was said, in at most so many tokens."""
        return course(self._entries(), most, self.recalls)

    def lately(self, decisions: int = 3, most: int = 200) -> list[str]:
        """The last decisions with their reasons, one line each with its clock, the oldest first, in at most so many tokens."""
        found = [f"{clock(entry.time)} {entry.full}" for entry in self._entries() if entry.kind in ("decision", "idle")][-decisions:] if decisions else []
        while found and sum(len(line) + 3 for line in found) > 3 * most:
            del found[0]
        return found

    def talk(self, most: int = 4) -> list[str]:
        """The last lines of the chat, word for word, whoever said them, the oldest first."""
        return [f"{clock(entry.time)} {entry.full}" for entry in [entry for entry in self._entries() if entry.kind == "talk"][-most:]] if most else []

    def recall(self, about: str = "", most: int = 600) -> str:
        """The lines of the tape and the notebook with these words in them, the newest first, in at most so many tokens. Without words: the notebook and the course."""
        words = _words_of(about)
        if not words:
            return "\n\n".join(filter(None, [self.notes(most // 2), self.course(most // 2)])) or "There is nothing in your memory of this match yet."
        found, some = self._look_for(words), ""
        if not found and len(words) > 1:
            found, some = self._look_for(words, any_of_them=True), ", which have some of these words"
        if not found:
            return f"Nothing in your memory has the words {quote(about, 100)}."
        head = f"FROM YOUR MEMORY about {quote(about, 100)}, the newest first{some}"
        kept, room = list[str](), 3 * most - len(head) - 50
        for line in found:
            if len(line) + 3 > room:
                break
            kept.append(f"  {line}")
            room -= len(line) + 3
        return "\n".join([head, *kept, *([f"  (and {plural(len(found) - len(kept), 'older line')})"] if len(found) > len(kept) else [])])

    def _look_for(self, words: Sequence[str], any_of_them: bool = False) -> list[str]:
        hit, known = any if any_of_them else all, self._matches()
        matches = {match["id"]: match for match in known if match["id"] not in self._not_ours}
        aside = {_key(match["began"]) for match in known if match["id"] in self._not_ours}
        lines: list[tuple[str, float, int, str]] = []
        noted: set[str] = set()
        for title, key, written in self._parts():
            for line in written:
                if key not in aside and hit(word in line.casefold() for word in words):
                    text = line.removeprefix("- ")
                    when = re.match(r"(?:PLAN \()?(\d+):(\d\d):(\d\d)", text)
                    lines.append((key, sum(int(part) * unit for part, unit in zip(when.groups(), (3600, 60, 1))) if when else 0.0, 1,
                                  f"{'' if key == self.key else f'[{title[:16]}] '}(your notebook) {_shortened(text, 400)}"))
                    noted.add(_without_clock(text))
        with self._lock:
            try:
                rows = self.tape.find(words, list(matches), 120, any_of_them) if self.tape else []
            except sqlite3.Error as error:
                self._trouble("cannot read its tape", error)
                rows = []
        for row in rows:
            if row.text in noted or row.kind == "did" and row.data.get("tool") in SEEING:
                continue
            if row.kind == "reply" and not hit(word in f"{row.text} {row.data.get('thoughts', '')}".casefold() for word in words):
                continue                            # Only its calls have these words. What came of them stands in rows of their own, and a question is no answer
            key, title = _key(matches[row.match]["began"]) if row.match != self.match else self.key, matches[row.match]["title"]
            lines.append((key, row.time or 0.0, 0, f"{'' if key == self.key else f'[{title[:16]}] '}{clock(row.time or 0.0)} {_told(row, words)}"))
        return [text for *_, text in sorted(lines, key=lambda line: (line[0] == self.key, *line[:3]), reverse=True)]

    def _matches(self) -> list[dict[str, Any]]:
        with self._lock:
            try:
                return self.tape.matches() if self.tape else []
            except sqlite3.Error as error:
                self._trouble("cannot read its tape", error)
                return []

    @property
    def position(self) -> int:
        """The number of the newest record of this match, for `mistakes`."""
        with self._lock:
            try:
                return self.tape.newest(self.match) if self.tape else 0
            except sqlite3.Error as error:
                self._trouble("cannot read its tape", error)
                return 0

    def mistakes(self, since: int = 0, most: int = 3) -> list[str]:
        """The calls of tools that were refused after record number `since`, those of the same kind together, each with what the tool said about it, which is how it is done right."""
        refused = Counter((str(row.data.get("tool")), _shortened(row.text, 220)) for row in self._rows(("did",), since) if row.data.get("failed"))
        return [f"you called {tool} {'once' if times == 1 else 'twice' if times == 2 else f'{times} times'} in a way that was refused: {text}" for (tool, text), times in refused.most_common(most)]

    def close(self) -> None:
        with self._lock:
            with contextlib.suppress(Exception):                    # The match is over, and there is nobody left to tell
                if self.tape is not None and self._claimed and self.match:
                    self._again, self._marked = 0.0, -REMARK        # With the last mark, by which a player that is started again finds the match
                    self._flush()
            if self.tape is not None:
                self.tape.close()
            self.tape, self._useless = None, True
            if self._claimed:
                _give_back(self._claimed)
                self._claimed = None


class MemoryTools:
    """The two tools with which a model uses its memory itself, for whoever offers tools to one. `write`: how a note gets into the memory. Whoever has a journal lets that hand it over."""

    def __init__(self, memory: Memory, write: Callable[[str], None] | None = None) -> None:
        self.memory, self.write = memory, write or memory.note
        memory.recalls = True

    def tools(self) -> list[Tool]:
        return tools_of(self, ["note", "recall"])

    def note(self, text: Annotated[str, Doc("One thing in one sentence, such as: t2 promised not to fire at me before DEFCON 1 is five minutes old")]) -> Outcome:
        """Writes one line into your notebook: something that you want to find again when this conversation is forgotten.

        A promise that you were given or gave, what you have learned about another player, what you want to do later. Nobody else reads it. It comes back to you when the older part
        of the conversation is dropped, after an interruption, and some of it in later matches.
        """
        words = " ".join(text.split())
        if not words:
            raise ToolFailure("The note is empty.")
        if len(words) > NOTE_LIMIT:                 # Not cut: whatever stands in the notebook is what the model has written
            raise ToolFailure(f"That has {len(words)} characters, and a note has {NOTE_LIMIT} at most. Write one thing in one sentence, and another note for the next.")
        self.write(words)
        return Outcome("Noted.")

    def recall(self, about: Annotated[str | None, Doc('Words to look for, such as "t2 promise". Without them: your notebook and the course of this match')] = None) -> Outcome:
        """Looks into your memory: what you noted, ordered and said, and what was said to you, in this match and in earlier ones, the newest first.

        It holds more than this conversation. Ask it before you go by what you believe somebody has promised or done.
        """
        return Outcome(self.memory.recall(about or "", RECALL))


def _this_one(tape: Tape, mark: Mapping[str, Any], seat: str, client: str) -> dict[str, Any] | None:
    """The match that runs, if this tape has it: the same mark, at the same client, in the same seat, and its clock has gone on."""
    for match in reversed(tape.matches()):
        if match["seat"] == seat and match["client"] == client and same_match(match["mark"], mark) and float(mark["time"]) >= (match["clock"] or 0.0) - 1:
            return match
    return None


def _at_this_table(match: Mapping[str, Any], mark: Mapping[str, Any], client: str) -> bool:
    """Whether a match on the tape is the one that is played now, seen from any of its seats: the same people with the same lands, and its clock has gone on since. What another
    player of the same name has noted about it is no memory of an earlier match. It is what an opponent thinks."""
    then, age, went_by = match["mark"], float(mark["written"]) - float(match["mark"].get("written") or 0), float(mark["time"]) - (match["clock"] or 0.0)
    if match["client"] == client and None not in (then.get("match"), mark["match"]) and then["match"] != mark["match"]:
        return False                                # The game client itself says that it is another one
    return then.get("table") == mark["table"] and 0 <= age < LONGEST_MATCH and -1 <= went_by <= 20 * age + 60


def _seconds(stamp: str) -> float:
    try:
        return datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return 0.0


def _key(began: str) -> str:
    """What marks the part of a match in the notebook: 20261225-055943, the moment when the player came into it."""
    return re.sub(r"[-:Z]", "", began).replace("T", "-")


def _title(board: Board) -> str:
    """The heading of a match: when, in which seat, and who else plays."""
    others = [f"{' '.join(seat.name.split()) or f't{seat.id}'} ({lands_of(seat.territories)}{', a human' if seat.kind == 'human' else ''})" for seat in board.status.teams if seat.id != board.me and seat.id is not None and seat.id >= 0]
    mine = next((seat.territories for seat in board.status.teams if seat.id == board.me), [])
    return f"{time.strftime('%Y-%m-%d %H:%M')}, {lands_of(mine)} (t{board.me}), with {', '.join(others) or 'nobody'}".replace("<!--", "").replace("-->", "")


def _without_clock(line: str) -> str:
    return re.sub(r"^(?:[-*] )?(?:\d+:\d\d:\d\d )?", "", line)


def _newest(lines: Sequence[str], room: int) -> tuple[list[str], int]:
    """The last lines that fit into so many letters, whole, and how many do not."""
    kept: list[str] = []
    for line in reversed(lines):
        if len(line) + 3 > room:
            break
        kept.insert(0, f"  {line}")
        room -= len(line) + 3
    return kept, len(lines) - len(kept)


def _words_of(about: str) -> list[str]:
    """What to look for: words and short names, without the signs around them."""
    return list(dict.fromkeys(word for part in about.casefold().split() if (word := part.strip("\"'.,;:!?()[]{}*%_^-")) and any(letter.isalnum() for letter in word)))[:12]


def _told(row: Row, words: Sequence[str]) -> str:
    """One record as one line, or the part of it that has the words."""
    if row.said:
        return f"{row.speaker} to {row.whom or 'all'}: {quote(row.text, 400)}"
    text = " ".join((f"{_call(row)}: {row.text}" if row.kind == "did" else f"{_pairs(row.data.get('changed'))} ({row.text})" if row.kind == "orders" else row.text).split())
    if len(text) > 300:
        at = max(0, min((place for word in words if (place := text.casefold().find(word)) >= 0), default=0) - 80)
        at = text.rfind(" ", 0, at) + 1 if at else 0
        text = ("... " if at else "") + _shortened(text[at:], 300)
    names = {"reply": "you said", "did": "you did", "orders": f"orders by {row.who or 'somebody'}", "by_itself": f"done by the {row.who or 'staff'}", "plan": "your plan", "noted": "you noted"}
    return f"{names.get(row.kind, row.kind)}: {text}"


# ---------------------------------------------------------------------------------------------------------------------
# A tape from a journal


_SAID = re.compile(r'\s*(t\d+) (?:"([^"]*)" says(?: (to you alone|to his allies))?|(.+?) to (all|the alliance|you alone|t\d+)): "(.*)"')
_TALKED = re.compile(r'\[(\d+):(\d\d)\] (t\d+) "([^"]*)" to (all|the allies|you alone): "(.*)"')
_SEATS = re.compile(r'(t\d+) (?:is )?"([^"]*)"[^.]*? holds ([^.,]+)')


def _from_a_report(text: str, launched: set[str]) -> Iterator[dict[str, Any]]:
    """What a report or a brief says about the chat and the first launches, for journals from before these were written down by themselves."""
    for line in text.splitlines():
        said = _SAID.fullmatch(line)
        if said:
            who, name, private, name_too, to, words = said.groups()
            yield {"kind": "heard", "who": who, "name": name or name_too, "to": to or {"to you alone": "you alone", "to his allies": "the alliance"}.get(private or "", "all"), "text": words}
        elif "launched nuclear missiles, for the first time in this match" in line:
            new = [who for who in re.findall(r"\b(t\d+ .+?)(?= and t\d+ | ha(?:s|ve) )", line.partition(": ")[2] or line) if who not in launched]
            launched.update(new)
            if new:
                yield {"kind": "event", "text": f"{listing(new)} launched {'their first missiles' if len(new) > 1 else 'his first missile'}"}


def from_journal(file: str | Path, place: str | Path) -> str:
    """Puts an old match on the tape of an instance, from the transcript that was written about it (journal.py). Returns what came of it. Raises `DefconError`."""
    file, place = Path(file), Path(place)
    try:
        records = list(read(file))
    except (OSError, UnicodeDecodeError) as error:
        raise DefconError(f"{file} cannot be read: {getattr(error, 'strerror', None) or 'it is no text file. The transcripts of this program end in .jsonl'}.") from None
    if not any(record.get("kind") in ("start", "reply", "saw") for record in records):
        raise DefconError(f"{file} is no transcript of a match.")
    stamp = re.match(r"(\d{8}-\d{6})", file.name)
    last = max((record["t"] for record in records if isinstance(record.get("t"), (int, float))), default=0.0)
    began = time.mktime(time.strptime(stamp[1], "%Y%m%d-%H%M%S")) if stamp else file.stat().st_mtime - last
    first = next((str(record.get("text")) for record in records if record.get("kind") == "saw"), "")
    seats = {who: (name, lands.strip()) for who, name, lands in _SEATS.findall(first)}
    mine = re.search(r"YOU hold ([^:]+):|the commander of ([^.]+?) in a match", "\n".join([first, *(str(record.get("text")) for record in records[:4])]))
    title = (f"{time.strftime('%Y-%m-%d %H:%M', time.localtime(began))}, {(mine[1] or mine[2]) if mine else 'an earlier match'}"
             + (f", with {', '.join(f'{name} ({lands})' for name, lands in seats.values())}" if seats else ""))
    try:
        tape = Tape(place / TAPE)
    except (sqlite3.Error, OSError, Newer) as error:
        raise DefconError(f"The tape {place / TAPE} cannot be written: {error}.") from None
    try:
        if any(match["mark"].get("journal") == file.name for match in tape.matches()):
            return f"{file.name} is on the tape of {place.name} already."
        clocks = [record["time"] for record in records if isinstance(record.get("time"), (int, float))]
        # The mark of a match that is over: no match that runs is ever taken for it
        match = tape.new_match("", title, "", {"match": None, "oldest": 0, "last": 0, "time": max(clocks, default=0.0), "written": 0.0, "journal": file.name}, _utc(began))
        knows = any(record.get("kind") in ("heard", "event") for record in records)
        talks = any(record.get("kind") == "talk" for record in records)
        rows, launched = list[tuple[Any, ...]](), set[str]()
        for record in records:
            at = _utc(began + (record.get("t") or 0.0))
            rows += _columns(record, match, at)
            if record.get("kind") == "saw" and not knows and not talks:
                more = list(_from_a_report(str(record.get("text")), launched))
            elif record.get("kind") == "saw" and not knows:                         # Who talks has written down what he has heard, and the reports only say it once more
                more = [found for found in _from_a_report(str(record.get("text")), launched) if found["kind"] != "heard"]
            elif record.get("kind") == "talk" and not knows:
                more = [{"kind": "heard", "time": 60.0 * (60 * int(said[1]) + int(said[2])), "who": said[3], "name": said[4], "to": said[5].replace("allies", "alliance"), "text": said[6]}
                        for line in record.get("heard") or [] if (said := _TALKED.fullmatch(str(line)))]
            else:
                more = []
            for found in more:
                rows += _columns({"time": record.get("time"), "defcon": record.get("defcon"), **found}, match, at)
        tape.add(rows)
    except sqlite3.Error as error:
        raise DefconError(f"The tape {tape.path} cannot be written: {error}.") from None
    finally:
        tape.close()
    return f"{plural(len(rows), 'record')} of {title} are on the tape of {place.name} now ({place / TAPE})."


# ---------------------------------------------------------------------------------------------------------------------
# For people


def _reader(place: Path, match: int | None = None) -> Memory:
    """A memory that is only read, at one of its matches or the newest. Raises `DefconError`."""
    if not (place / TAPE).exists() and not (place / NOTES).exists():
        there = [folder.name for folder in instances()]
        raise DefconError(f"There is no memory of {place.name} in {place.parent}." + (f" There are {', '.join(there)}." if there else " Nobody has played yet with one."))
    memory = Memory(place)
    memory.notebook = Notebook(place / NOTES, place.name)
    if (place / TAPE).exists():
        try:
            memory.tape = Tape(place / TAPE, write=False)
            matches = memory.tape.matches()
        except (sqlite3.Error, OSError, Newer) as error:
            raise DefconError(f"The tape {place / TAPE} cannot be read: {error}.") from None
        chosen = next((found for found in reversed(matches) if match in (None, found["id"])), None)
        if chosen is None and (matches or match is not None):
            raise DefconError(f"There is no match {match} in the memory of {place.name}. It has {', '.join(str(found['id']) for found in matches) or 'none'}.")
        if chosen:
            memory.match, memory.title, memory.key = chosen["id"], chosen["title"], _key(chosen["began"])
    return memory


def instances() -> list[Path]:
    """The folders of all instances that have a memory."""
    with contextlib.suppress(OSError):
        return sorted(folder for folder in home().iterdir() if (folder / TAPE).exists() or (folder / NOTES).exists())
    return []


def tell(named: str | None, match: int | None = None, words: str | None = None, most: int = 4000) -> tuple[Any, str]:
    """What `defcon memory` says, as data and as text: the instances and their matches, or the notebook and the course of a match of one, or the lines of one with these words."""
    if named is None:
        found, lines = [], []
        for place in instances():
            memory = _reader(place)
            matches = memory._matches()
            found.append({"name": place.name, "folder": str(place), "matches": [{name: entry[name] for name in ("id", "began", "until", "title", "records", "clock", "ended")} for entry in matches]})
            lines += [f"{place.name}  {place}", *(f"  {entry['id']:>3}  {entry['title']}\n       {plural(entry['records'], 'record')}, clock {clock(entry['clock'] or 0)}"
                                                 + (f". {(entry['ended'].splitlines() or [''])[1 if len(entry['ended'].splitlines()) > 1 else 0]}" if entry["ended"] else "") for entry in matches)]
            memory.close()
        return found, "\n".join(lines) or f"There is no memory yet. A player that plays with `defcon-player` gets one in {home()}."
    memory = _reader(place_of(named), match)
    try:
        if words is not None:
            text = memory.recall(words, most)
            return {"name": memory.name, "match": memory.match, "words": words, "text": text}, text
        plan, notes = memory._of_this_match()
        course_, title = memory.course(most), f"{memory.name}: {memory.title or 'no match yet'}"
        text = "\n\n".join(filter(None, [title, f"ITS PLAN\n  {plan}" if plan else "", "\n".join(["ITS NOTEBOOK", *(f"  {line}" for line in notes)]) if notes else "", course_]))
        return {"name": memory.name, "folder": str(memory.place), "match": memory.match, "title": memory.title, "plan": plan, "notes": notes, "course": course_.splitlines()[1:],
                "troubles": memory.troubles()}, text
    finally:
        memory.close()


def tokens(text: str) -> int:
    """How long a text is, in the measure of all budgets here."""
    return estimate_tokens(text)
