"""The logbook of a seat: which standing orders were given when, what was done by hand, and what the rules did. One JSON object per line.

    {"kind": "match", "time": 12.0, "at": "2026-12-25T03:50:00Z", "phase": "playing", "me": "t1", "teams": {"t0": "Red Star", "t1": "Tester"},
     "lands": {"t0": ["russia"], "t1": ["europe"]}, "replays": "/folder/of/recordings" or null, "orders": {...}}
    {"kind": "order", "time": 1712.0, "number": 1, "by": "commander", "changed": {"release": "hold"}, "words": {"release": "Nuclear weapons: ..."},
     "orders": {...}, "places": {"c31": {"name": "c31 Moscow", "lon": 37.6, "lat": 55.8}}}
    {"kind": "hand", "time": 1715.0, "tool": "strike", "arguments": {...}, "text": "..."}
    {"kind": "act", "time": 1722.5, "text": "Silos launch ..."}
    {"kind": "dead_hand", "time": 2410.0, "text": "DEAD HAND: nothing heard from the commander for 6 minutes, and ..."}      and an order by "dead hand" before it

`time` is the game's clock in seconds. Whoever tells the story of a match afterwards reads this beside the recording of the match (album.py does):
the orders are its chapters, and what was done under each stands below it. A logbook that cannot be written never disturbs the match: `trouble` says why.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Iterable, Mapping

from .board import Board, parse_ref, ref
from .doctrine import WORDS, Doctrine

LONGEST_TEXT = 600                  # Of an answer to a tool call. The whole of it is in the transcript of whoever called


def place(board: Board, short: str) -> dict[str, Any] | None:
    """What a short name of a report stands for: {"name": "c31 Moscow", "lon", "lat"} for a city, the same for a building of an enemy with its
    type as the name, {"name": "t2 Red Star"} for a team. None if the board knows nothing of that name."""
    parsed = parse_ref(short)
    if parsed is None:
        return None
    kind, id = parsed
    if kind == "c":
        city = board.city(id)
        return {"name": f"{ref('c', id)} {city.name}", "lon": city.lon, "lat": city.lat} if city else None
    if kind == "t":
        known = id == board.me or board.team(id) is not None or any(seat.id == id for seat in board.status.teams)
        return {"name": f"t{id} {board.team_name(id)}"} if known else None
    if kind == "e":
        enemy = board.enemy(id)
        return {"name": f"{ref('e', id)} {enemy.type}", "lon": enemy.lon, "lat": enemy.lat} if enemy else None
    return None


def name_of(board: Board, short: str) -> str:
    """A short name with what it stands for: "c31 Moscow", "t2 Red Star", "e210 silo". The short name alone if the board does not know it."""
    found = place(board, short)
    return str(found["name"]) if found else short


def sentences(board: Board, orders: Doctrine, fields: Iterable[str]) -> dict[str, str]:
    """These orders in plain words, one sentence each, also where an order is what the rules would do anyway (which `Doctrine.sentences` leaves out)."""
    said = orders.sentences(lambda short: name_of(board, short))
    found = {}
    for field in fields:
        if field in said:
            found[field] = said[field]
        elif field in WORDS:
            subject, _, words = WORDS[field]
            found[field] = f"{subject}: {words[getattr(orders, field)]}."
        elif field == "first":
            found[field] = "First: nobody in particular, whatever is worth most."
        elif field == "spare":
            found[field] = "Nobody is spared."
        elif field == "turn":
            found[field] = "We turn on nobody."
    return found


class Logbook:
    """`replays`: the folder in which the game client keeps the recordings of its matches, if anybody knows. It goes into the line of every match.
    `match`: what tells this match from others, if the caller knows (the number of the event with which it began). When the file ends with
    a match of that number, the logbook goes on in it: a program that is started a second time in the same match does not begin it anew."""

    def __init__(self, path: str | Path, replays: str | Path | None = None, match: int | None = None) -> None:
        self.path = Path(path)
        self.replays = str(replays) if replays else None
        self.match = match
        self.trouble: str | None = None             # Why the last line could not be written
        self.number = 0                             # Orders so far in this match
        self._begun = False                         # Whether the line of this match is in the file
        if match is not None:
            written = read(self.path, last_match=True)
            if written and written[0].get("kind") == "match" and written[0].get("match") == match:
                self._begun, self.number = True, sum(entry.get("kind") == "order" for entry in written)
        self._torn = True                           # Whether the file may end in the middle of a line: unknown before our first line, and after one that failed

    def new_match(self, match: int | None = None) -> None:
        """What is written next belongs to another match."""
        self._begun, self.number, self.match = False, 0, match

    def _write(self, board: Board, orders: Doctrine | None, entry: dict[str, Any]) -> None:
        lines = []
        if not self._begun:
            status = board.status
            seats = [seat for seat in status.teams if seat.id is not None and seat.id >= 0]
            lines.append({"kind": "match", "time": round(board.time, 1), "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "phase": status.phase,
                          "me": f"t{board.me}" if board.me is not None and board.me >= 0 else None, "teams": {f"t{seat.id}": seat.name for seat in seats},
                          "lands": {f"t{seat.id}": list(seat.territories) for seat in seats}, "replays": self.replays, "match": self.match,
                          "orders": (orders or Doctrine()).to_dict()})
        lines.append(entry)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as file:
                # A line that was cut off (the computer went down, the disk was full) must not swallow the next one, which would be read as its end
                file.write("\n" if self._torn and _ends_in_a_line(self.path) else "")
                file.writelines(json.dumps(line, ensure_ascii=False) + "\n" for line in lines)
            # Only now the match has its line. Had it counted before, one full disk would have left the match without one for ever, and whoever
            # reads the last match would have got the orders of the one before
            self.trouble, self._begun, self._torn = None, True, False
        except OSError as error:
            self.trouble, self._torn = f"{self.path}: {error.strerror or error}", True

    def order(self, board: Board, changed: Mapping[str, Any], orders: Doctrine, by: str = "commander", at: float | None = None) -> None:
        """Standing orders were changed: what was named, and everything that holds from now on. `at`: the game time, if it is not that of the board
        any more (a step of the autopilot can take a minute of the game, and the board goes on meanwhile)."""
        self.number += 1
        places = {short: found for short in [*orders.first, *orders.spare] if (found := place(board, short))}
        self._write(board, orders, {"kind": "order", "time": round(board.time if at is None else at, 1), "number": self.number, "by": by, "changed": dict(changed),
                                    "words": sentences(board, orders, changed), "orders": orders.to_dict(), "places": places})

    def hand(self, board: Board, tool: str, arguments: Mapping[str, Any], text: str, orders: Doctrine | None = None) -> None:
        """Somebody reached past the standing orders and did something with a tool."""
        self._write(board, orders, {"kind": "hand", "time": round(board.time, 1), "tool": tool, "arguments": dict(arguments), "text": text[:LONGEST_TEXT]})

    def acts(self, board: Board, texts: Iterable[str], orders: Doctrine | None = None, at: float | None = None) -> None:
        """What the rules did by themselves, one sentence each. The strike of the dead hand is a kind of its own. `at`: the game time at which the step began."""
        for text in texts:
            self._write(board, orders, {"kind": "dead_hand" if text.startswith("DEAD HAND") else "act", "time": round(board.time if at is None else at, 1), "text": text})


def _ends_in_a_line(path: Path) -> bool:
    """Whether the last line of the file was cut off before its end."""
    try:
        with open(path, "rb") as file:
            file.seek(0, os.SEEK_END)
            if not file.tell():
                return False
            file.seek(-1, os.SEEK_END)
            return file.read(1) != b"\n"
    except OSError:
        return False


def read(path: str | Path, last_match: bool = False) -> list[dict[str, Any]]:
    """The lines of a logbook, without those that are no JSON objects (a line that was being written). `last_match`: only from where the last match begins."""
    entries: list[dict[str, Any]] = []
    try:
        # A line can end in the middle of a letter that takes several bytes. That line is lost, the others are not
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return entries
    for line in text.splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict):
            entries.append(entry)
    if last_match:
        starts = [index for index, entry in enumerate(entries) if entry.get("kind") == "match"]
        entries = entries[starts[-1]:] if starts else entries
    return entries
