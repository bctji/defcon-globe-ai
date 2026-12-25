"""Tapes: what a program and a real game client said to each other, word by word.

A tape is a text file with one JSON object per line, packed with LZMA (`xzcat match.tape.xz` shows it). The first line says what the
tape is and which game was recorded. Every other line is one thing that passed by, `t` real seconds after the recording began:

    {"t": 1.204, "link": 1, "ask": {"id": 7, "method": "status"}}              the program asks
    {"t": 1.209, "link": 1, "answer": {"id": 7, "result": {...}}}              the game answers
    {"t": 1.350, "link": 1, "push": {"event": "defcon", "seq": 60, ...}}       the game tells by itself, after `subscribe`
    {"t": 1.400, "link": 1, "garbled": "...", "from": "program"}               a line that is not a JSON object
    {"t": 0.001, "link": 1, "is": "open"}                                      a connection begins, and later: "closed"
    {"t": 2.000, "moment": "defcon3_scouting", "about": "..."}                 from here on the match stands still and is asked everything
    {"t": 3.100, "moment": null}                                               ... until here
    {"t": 5.000, "call": {"tool": "place", "arguments": {...}}}                the recorded program begins to carry this out
    {"t": 5.900, "call": null}                                                 ... and is done with it

`python -m defcon_testkit.tape FILE...` tells what is on a tape. `python -m defcon_testkit.tape --known [NAME...]` writes down that the tests which know a match by heart know the one that is on it now.
"""

from __future__ import annotations

import functools
import json
import lzma
import sys
import threading
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Sequence

from . import DATA, KNOWN, sum_of

FORMAT = 1
ENDING = ".tape.xz"
POLLS = frozenset({"status", "state", "events"})        # What a board asks again and again
NOBODY = {"id": 999999, "fleet": 255}                   # Numbers that no unit and no fleet has. Every moment asks for them, to hear what the game says then


@dataclass(frozen=True)
class Exchange:
    """A request and the answer to it. The answer is kept as text, so that everybody who reads it gets a copy of his own."""

    place: int                      # Where on the tape the answer stands
    t: float
    link: int
    method: str
    params: dict[str, Any]
    line: str = field(repr=False)
    refused: bool = False

    @property
    def answer(self) -> dict[str, Any]:
        """{"result": ...} or {"error": {"code", "message"}}, a new copy each time."""
        answer: dict[str, Any] = json.loads(self.line)["answer"]
        answer.pop("id", None)
        return answer

    @property
    def result(self) -> Any:
        return self.answer.get("result")


@dataclass(frozen=True)
class Moment:
    """A piece of tape during which the match stood still."""

    name: str
    about: str
    start: int
    end: int


@dataclass(frozen=True)
class Call:
    """Something that the recorded program was told to do: a tool with its arguments, or the words of a command line."""

    number: int
    what: dict[str, Any]
    start: int
    end: int


class Tape:
    def __init__(self, about: dict[str, Any], entries: Sequence[dict[str, Any]], lines: Sequence[str] | None = None) -> None:
        self.about = about
        self.entries = list(entries)
        self.exchanges: list[Exchange] = []
        self.moments: dict[str, Moment] = {}
        self.calls: list[Call] = []
        self.events: list[dict[str, Any]] = []          # Everything that happened, each event once, in the order of their numbers
        self._counted: list[tuple[int, int]] = []       # Where on the tape the game has said how many events there are, and the number
        self._read(lines or [_line(entry) for entry in entries])

    def _read(self, lines: Sequence[str]) -> None:
        asked: dict[tuple[int, Any], dict[str, Any]] = {}
        happened: dict[int, dict[str, Any]] = {}
        opened: tuple[str, str, int] | None = None
        called: tuple[dict[str, Any], int] | None = None
        for place, entry in enumerate(self.entries):
            if "ask" in entry:
                asked[entry["link"], _hashable(entry["ask"].get("id"))] = entry["ask"]
            elif "answer" in entry:
                answer = entry["answer"]
                request = asked.pop((entry["link"], _hashable(answer.get("id"))), None)
                if request is None or not isinstance(request.get("method"), str):
                    continue
                params = request.get("params")
                self.exchanges.append(Exchange(place, entry["t"], entry["link"], request["method"], params if isinstance(params, dict) else {}, lines[place], "error" in answer))
                if request["method"] in ("events", "wait") and isinstance(answer.get("result"), dict):
                    happened.update((event["seq"], event) for event in answer["result"].get("events") or [])
                    self._counted.append((place, int(answer["result"].get("newest") or answer["result"].get("last") or 0)))
            elif "push" in entry:
                happened[entry["push"]["seq"]] = entry["push"]
            elif "moment" in entry:
                if opened:
                    self.moments[opened[0]] = Moment(opened[0], opened[1], opened[2], place)
                opened = (entry["moment"], entry.get("about", ""), place) if entry["moment"] else None
            elif "call" in entry:
                if called:
                    self.calls.append(Call(len(self.calls), called[0], called[1], place))
                called = (entry["call"], place) if entry["call"] else None
        self.events = [happened[number] for number in sorted(happened)]

    def during(self, moment: str) -> list[Exchange]:
        """What was asked and answered while the match stood still."""
        if moment not in self.moments:
            raise KeyError(f'The tape "{self.about.get("title")}" has no moment "{moment}". It has: {", ".join(self.moments)}.')
        there = self.moments[moment]
        return [exchange for exchange in self.exchanges if there.start < exchange.place < there.end]

    def newest(self, place: int) -> int:
        """Number of the last event that had happened when the tape was at this place, as far as it says."""
        return max((number for where, number in self._counted if where <= place), default=0)

    def accepted(self, method: str, start: int = 0, end: int | None = None) -> list[tuple[int, dict[str, Any]]]:
        """Orders of one kind that the game has said yes to, alone or in a batch: where on the tape, and with which parameters."""
        found = []
        for exchange in self.exchanges:
            if exchange.refused or exchange.method not in (method, "batch") or not start <= exchange.place < (len(self.entries) if end is None else end):
                continue
            if exchange.method == method:
                found.append((exchange.place, exchange.params))
            else:
                found += [(exchange.place, order.get("params") or {}) for order, answer in zip(exchange.params["orders"], exchange.result["results"]) if order["method"] == method and "error" not in answer]
        return found

    def blows(self, team: int) -> list[tuple[float, int | None, int]]:
        """Every nuclear weapon of somebody else that hit the land of a team, a city of it or a building that was lost: when, whose it was if the game knows, and how many died. Of the first match."""
        found = []
        for event in self.events:
            data = event["data"]
            if event["event"] == "finished":
                break
            if (event["event"] == "city_hit" and data["team"] == team or event["event"] == "lost" and data.get("type") in ("silo", "radar", "airbase")) and data.get("by") != team:
                found.append((float(event["time"]), data.get("by"), int(data.get("deaths") or 0)))
        return found

    def save(self, path: Path) -> int:
        """Returns the size of the file."""
        text = "\n".join([json.dumps({"tape": FORMAT, **self.about}, ensure_ascii=False), *map(_line, self.entries)]) + "\n"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(lzma.compress(text.encode("utf-8"), preset=9 | lzma.PRESET_EXTREME))
        return path.stat().st_size

    @classmethod
    def load(cls, path: Path) -> "Tape":
        first, *lines = lzma.decompress(path.read_bytes()).decode("utf-8").splitlines()
        about = json.loads(first)
        if about.pop("tape", None) != FORMAT:
            raise ValueError(f"{path} is not a tape that this version can read.")
        return cls(about, [json.loads(line) for line in lines], lines)

    def tell(self) -> str:
        """What is on the tape, for people."""
        methods = Counter(exchange.method for exchange in self.exchanges)
        refused = Counter(str(exchange.answer["error"].get("code")) for exchange in self.exchanges if exchange.refused)
        lines = [f"{self.about.get('title')} ({self.about.get('made')}, {self.about.get('game')})", f"  made with: {self.about.get('by')}",
                 f"  {len(self.exchanges)} requests: {', '.join(f'{count} {name}' for name, count in methods.most_common())}",
                 f"  refused: {', '.join(f'{count} {code}' for code, count in refused.most_common()) or 'none'}",
                 f"  {len(self.events)} events: {', '.join(f'{count} {name}' for name, count in Counter(event['event'] for event in self.events).most_common())}"]
        lines += [f"  moment {moment.name}: {moment.about}" for moment in self.moments.values()]
        lines += [f"  call {call.number}: {json.dumps(call.what, ensure_ascii=False)}" for call in self.calls]
        return "\n".join(lines)


def _line(entry: dict[str, Any]) -> str:
    return json.dumps(entry, ensure_ascii=False, separators=(",", ":"))


def _hashable(id: Any) -> Any:
    return id if isinstance(id, (int, str, float, type(None))) else json.dumps(id)


@functools.lru_cache(maxsize=None)
def tape(name: str) -> Tape:
    """One of the tapes in `recorded/data`, by name. It is read once per test run."""
    path = DATA / f"{name}{ENDING}"
    if not path.exists():
        raise FileNotFoundError(f"There is no tape {path}. Make it with a real game client: python -m defcon_testkit.record {name}")
    return Tape.load(path)


class Recorder:
    """Writes down what passes by, from several threads, in the order in which it passes."""

    def __init__(self) -> None:
        self.entries: list[dict[str, Any]] = []
        self._lock = threading.Lock()
        self._began = time.monotonic()

    def note(self, **entry: Any) -> None:
        with self._lock:
            self.entries.append({"t": round(time.monotonic() - self._began, 3), **entry})


def thin(entries: Iterable[dict[str, Any]], every: float) -> list[dict[str, Any]]:
    """Leaves out most of what a board asks again and again: of the answers to `status` and `state` that lie outside the moments and the
    calls, one per `every` game seconds stays, and of those to `events` the ones that have any. What was refused stays, and so does
    everything else."""
    entries = list(entries)
    dropped: set[int] = set()
    asked: dict[tuple[int, Any], int] = {}
    kept: dict[str, tuple[Any, float]] = {}
    keep_all = False
    for place, entry in enumerate(entries):
        if "moment" in entry or "call" in entry:
            keep_all = bool(entry.get("moment") or entry.get("call"))
        elif "ask" in entry:
            asked[entry["link"], _hashable(entry["ask"].get("id"))] = place
        elif "answer" in entry and not keep_all:
            question = asked.pop((entry["link"], _hashable(entry["answer"].get("id"))), None)
            method = entries[question]["ask"].get("method") if question is not None else None
            result = entry["answer"].get("result")
            if question is None or method not in POLLS or not isinstance(result, dict):
                continue
            if method == "events":
                keep = bool(result.get("events"))
            else:
                phase, now = result.get("phase"), float(result.get("time") or 0.0)
                before = kept.get(str(method))
                keep = before is None or phase != before[0] or not 0 <= now - before[1] < every
                if keep:
                    kept[str(method)] = phase, now
            if not keep:
                dropped |= {question, place}
    return [entry for place, entry in enumerate(entries) if place not in dropped]


def main(words: Sequence[str]) -> int:
    if not words:
        print(__doc__)
        return 2
    if words[0] == "--known":           # The tests that know a match by heart are in line with these tapes
        sums = json.loads(KNOWN.read_text(encoding="utf-8")) if KNOWN.exists() else {}
        sums |= {name: sum_of(name) for name in words[1:] or sorted(path.name.removesuffix(ENDING) for path in DATA.glob(f"*{ENDING}"))}
        KNOWN.write_text(json.dumps(sums, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        print(f"{KNOWN}: {', '.join(sums)}")
        return 0
    for word in words:
        path = Path(word) if Path(word).exists() else DATA / f"{word}{ENDING}"
        print(f"{path.name}: {path.stat().st_size:,} bytes")
        print(Tape.load(path).tell())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
