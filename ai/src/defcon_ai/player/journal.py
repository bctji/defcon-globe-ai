"""What happened in a match: a log that people read, and a transcript that programs can replay.

The log tells for every turn what the model saw, what it decided and why, and what came of it. The transcript has the same as one JSON
object per line, complete enough to tell the story again (`defcon-player --replay FILE`) or to let the recorded answers play once more
(`--provider replay`). Keys never get into either: everything is searched for them before it is written.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterator, Sequence, TextIO

from ..models import Picture
from ..report import clock
from .budget import Usage
from .keys import Secret, redact
from .model import Message, ModelFailure, Reply, ToolCall

if TYPE_CHECKING:
    from .memory import Memory

SHORT = 4                           # Lines of a report that the terminal shows


def story(record: dict[str, Any], brief: bool = False) -> list[str]:
    """The lines that tell one record. `brief`: for the terminal, where long reports are cut."""
    kind = record.get("kind")
    when = f"[{clock(record['time'])} D{record.get('defcon', '?')}] " if record.get("time") is not None else "[--:--:--] "

    def block(title: str, text: str, limit: int = SHORT) -> list[str]:
        lines = str(text).splitlines() or [""]
        if brief and len(lines) > limit:
            lines = [*lines[:limit], f"... {len(lines) - limit} more lines in the log"]
        return [f"{when}{title} {lines[0]}", *(f"    {line}" for line in lines[1:])]

    if kind == "start":
        budget = f", budget: {record['budget']}" if record.get("budget") else ""
        return [f'{when}START {record.get("name")} is played by {record.get("model")} ({record.get("provider")}), personality "{record.get("personality")}"{budget}']
    if kind == "system":
        return [f"{when}PROMPT {len(record.get('text', ''))} characters of instructions, tools: {', '.join(record.get('tools', []))}"]
    if kind == "saw":
        pictures = "".join(f" [picture {picture.get('width')}x{picture.get('height')}, about {picture.get('tokens')} tokens]" for picture in record.get("pictures", []))
        return block(f"SAW (turn {record.get('turn')}){pictures}", record.get("text", ""))
    if kind == "reply":
        lines: list[str] = []
        if record.get("thoughts"):
            lines += block("THINKS", record["thoughts"], 3)
        if record.get("text"):
            lines += block("SAYS", record["text"], 6)
        if record.get("stop") in ("refusal", "length"):
            lines.append(f"{when}STOPPED the model {'declined to answer' if record['stop'] == 'refusal' else 'ran out of room for its answer'}")
        return lines
    if kind == "did":
        arguments = ", ".join(f"{name}={json.dumps(value, ensure_ascii=False)}" for name, value in (record.get("arguments") or {}).items()) \
            if isinstance(record.get("arguments"), dict) else str(record.get("arguments"))
        mark = "!!" if record.get("failed") else "->"
        return [f"{when}DOES {record.get('tool')}({arguments})", *block(f"  {mark}", record.get("result", ""), 3)[0:1 if brief else None]]
    if kind == "plan":
        return block("PLAN", record.get("text", ""), 6)
    if kind in ("heard", "event"):      # For the memory (memory.py). The reports and the talk tell the same
        return []
    if kind == "talk":                  # What was said to us, what we thought about it, and what came of it
        lines = [f"{when}HEARD {line}" for line in record.get("heard") or []]
        lines += [f"{when}THINKS {record['thought']}"] if record.get("thought") else []
        lines += [f"{when}TALKS to {record.get('to')}: {record['say']}"] if record.get("say") else [f"{when}SAYS nothing to that"] if record.get("heard") else []
        lines += [f"{when}DEALS {record['deal']}"] if record.get("deal") else []
        lines += [f"{when}NOTES {record['remember']}"] if record.get("remember") else []
        return [*lines, *([f"{when}TELLS the playing half: {record['tell']}"] if record.get("tell") else [])]
    if kind == "by_itself":
        return block(str(record.get("who", "reflex")).upper(), record.get("text", ""), 2)
    if kind == "usage":
        if brief and record.get("who") == "voice":
            return []                   # Every line of the chat costs something, and the sum is in the next one of these
        return [f"{when}USAGE {record.get('line')}" + (f" | the model took {record['seconds']:.0f} s" if record.get("seconds") is not None else "")]
    if kind == "switch":
        return [f"{when}{'AUTOPILOT' if record.get('to') == 'autopilot' else 'MODEL'} {record.get('why')}"]
    if kind == "end":
        return block("END", record.get("text", ""), 12)
    return block(str(kind).upper(), record.get("text", ""))


def _without_keys(value: Any, secrets: Sequence[Secret | None]) -> Any:
    """The same record with every key taken out of every text in it, the names of its fields included."""
    if isinstance(value, str):
        return redact(value, secrets)
    if isinstance(value, dict):
        return {redact(name, secrets) if isinstance(name, str) else name: _without_keys(entry, secrets) for name, entry in value.items()}
    if isinstance(value, list):
        return [_without_keys(entry, secrets) for entry in value]
    return value


def file_name(title: str) -> str:
    """What the files about somebody are called after the date."""
    return "".join(letter if letter.isalnum() else "-" for letter in title)[:40]


class Journal:
    """`folder`: where the two files go, None for no files. `echo`: where the short version goes while the match runs. `memory`: the place of this player (memory.py), which gets
    every record after the keys were taken out of it, and nothing in any other way. What goes wrong there is said here."""

    def __init__(self, folder: Path | None, title: str, secrets: Sequence[Secret | None] = (), echo: TextIO | None = None, keep_pictures: bool = False, memory: Memory | None = None) -> None:
        self.secrets = list(secrets)
        self.memory = memory
        self.echo = echo
        self.started = time.monotonic()
        self.log_path: Path | None = None
        self.transcript_path: Path | None = None
        self.pictures: Path | None = None
        self._log: TextIO | None = None
        self._transcript: TextIO | None = None
        self._count = 0
        self._lock = threading.Lock()       # The part of the player that talks writes, too, on a thread of its own
        if folder is not None:
            folder.mkdir(parents=True, exist_ok=True)
            stem = f"{time.strftime('%Y%m%d-%H%M%S')}-{file_name(title)}"
            self.log_path, self.transcript_path = folder / f"{stem}.log", folder / f"{stem}.jsonl"
            self._log = open(self.log_path, "w", encoding="utf-8")
            self._transcript = open(self.transcript_path, "w", encoding="utf-8")
            if keep_pictures:
                self.pictures = folder / f"{stem}-pictures"

    def write(self, kind: str, time_: float | None = None, defcon: int | None = None, **data: Any) -> None:
        record = {"t": round(time.monotonic() - self.started, 2), "time": time_, "defcon": defcon, "kind": kind, **data}
        # Keys are taken out of the texts before they become JSON: in the finished line a key with a quote or a backslash looks different and
        # would stay, and a key of digits alone would be found in a number and break the line.
        record = _without_keys(json.loads(json.dumps(record, ensure_ascii=False, default=str)), self.secrets)
        line = json.dumps(record, ensure_ascii=False)
        full, short = story(record), story(record, brief=True) if self.echo else []
        with self._lock:
            if self._transcript:
                self._transcript.write(line + "\n")
                self._transcript.flush()
            if self._log and full:
                self._log.write("\n".join(full) + "\n")
                self._log.flush()
            if self.echo and short:
                print("\n".join(short), file=self.echo, flush=True)
        if self.memory is not None:
            self.memory.take(record)
            for trouble in self.memory.troubles():          # Each of them comes once, so this ends
                self.write("note", time_, defcon, text=trouble)

    def picture(self, picture: Picture, tokens: int) -> dict[str, Any]:
        """What the transcript says about a picture, and the file if pictures are kept."""
        about: dict[str, Any] = {"width": picture.width, "height": picture.height, "tokens": tokens, "view": picture.view, "zoom": picture.zoom}
        if self.pictures is not None:
            self.pictures.mkdir(parents=True, exist_ok=True)
            self._count += 1
            file = self.pictures / f"{self._count:04}-{clock(picture.time).replace(':', '')}.png"
            file.write_bytes(picture.image)
            about["file"] = str(file)
        return about

    def beside(self, name: str) -> Path | None:
        """A path next to the transcript, for whoever else writes something down about this match. None if no files are written."""
        return self.transcript_path.with_name(f"{self.transcript_path.stem}-{name}") if self.transcript_path else None

    def close(self) -> None:
        with self._lock:
            for file in (self._log, self._transcript):
                if file:
                    file.close()
            self._log = self._transcript = None


def read(path: Path) -> Iterator[dict[str, Any]]:
    """The records of a transcript. Lines that are not JSON are skipped: a match that was cut off ends in half a line."""
    with open(path, encoding="utf-8") as file:
        for line in file:
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if isinstance(record, dict):
                yield record


def tell(path: Path, out: TextIO) -> int:
    """Prints the story of a transcript. Returns how many records it had."""
    count = 0
    for record in read(path):
        lines = story(record)
        if lines:
            print("\n".join(lines), file=out)
        count += 1
    return count


class Replay:
    """The answers of a transcript, given again in their order, whatever the game does this time. For looking at a match once more
    step by step, and for trying changes to this program against the answers that a model really gave."""

    provider = "replay"
    sees = True

    def __init__(self, path: Path) -> None:
        self.name = path.name
        records = list(read(path))
        self.profile = next((record.get("profile") for record in records if record.get("kind") == "start"), None) or "full"       # How the model played: with tools or as the commander
        self._answers = [record for record in records if record.get("kind") == "reply"]
        self._next = 0

    def check(self) -> str | None:
        return f"{len(self._answers)} answers from {self.name} are played again{', the orders of a commander' if self.profile == 'commander' else ''}."

    def begin(self, system: str, tools: Sequence[Any]) -> None:
        pass

    def context(self) -> int:
        return 0

    def ask(self, system: str, message: Message, timeout: float, schema: dict[str, Any] | None = None, most: int | None = None) -> Reply:
        """The same for a commander, who is asked one question at a time."""
        return self.send(message, timeout)

    def send(self, message: Message, timeout: float) -> Reply:
        if self._next >= len(self._answers):
            raise ModelFailure("The transcript has no more answers.", "gone")
        record = self._answers[self._next]
        self._next += 1
        calls = [ToolCall(str(call.get("id")), str(call.get("name")), call.get("arguments")) for call in record.get("calls") or []]
        return Reply(str(record.get("text") or ""), str(record.get("thoughts") or ""), calls, record.get("stop") or ("tools" if calls else "end"), Usage())
