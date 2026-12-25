"""One question instead of ten tools: what a commander is asked, and how its answer is read.

A model of a few billion parameters cannot keep ten tools with long descriptions in mind, and does not need to. The commander (commander.py)
asks it one question at a time, whose answers are few and all listed in the question. The question is written twice. In words, at the end of the
brief, because a model reads only words. And as a JSON Schema, which most servers for local models turn into a grammar: then the model cannot write
anything else, neither prose nor a name that does not exist.

`read` understands answers of servers that have no grammar as well, and forgives everything that leaves no doubt.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Iterator, Sequence

# Characters. The model is told how many words to write. These only stop one that does not stop, because a grammar cuts in the middle of a word
WHY_LIMIT = 260
SAY_LIMIT = 200
NOTE_LIMIT = 320
NOTHING = ("", "none", "nothing", "no", "null", "-", "...", "n/a", "silence")
UNSAID = tuple(word for word in NOTHING if word != "no")        # The same where a sentence is asked for. There "No." is an answer


@dataclass(frozen=True)
class Field:
    """One thing to decide. `choices` are all the answers there are, with what they mean; without them it is free text or a number."""

    name: str
    text: str                               # What it is about, for the question in words
    choices: tuple[str, ...] = ()
    many: int = 0                           # How many of the choices may be named, 0 for exactly one
    low: int | None = None                  # Numbers
    high: int | None = None
    limit: int = 0                          # Free text: characters
    usual: Any = None                       # What an answer without this field means
    optional: bool = False                  # May be left out, and then stays as it is

    def schema(self) -> dict[str, Any]:
        if self.many:
            return {"type": "array", "items": {"type": "string", "enum": list(self.choices)}, "maxItems": self.many}
        if self.choices:
            return {"type": "string", "enum": list(self.choices)}
        if self.low is not None:
            return {"type": "integer", "enum": list(range(self.low, (self.high or self.low) + 1))}      # An enum, because not every grammar knows limits
        return {"type": "string", "maxLength": self.limit}


@dataclass
class Question:
    fields: list[Field] = field(default_factory=list)

    def schema(self) -> dict[str, Any]:
        """For the servers that hold a model to it. The order counts: the reason comes before the decision."""
        return {"type": "object", "properties": {part.name: part.schema() for part in self.fields},
                "required": [part.name for part in self.fields if not part.optional], "additionalProperties": False}

    def words(self) -> str:
        """The same for the model to read."""
        always = [f'  "{part.name}": {part.text}' for part in self.fields if not part.optional]
        sometimes = [f'  "{part.name}": {part.text}' for part in self.fields if part.optional]
        return "\n".join(["ANSWER with one JSON object. It always has these keys:", *always,
                          *(["and these only where you change an order. Leave out what stays as it is:", *sometimes] if sometimes else [])])

    def get(self, name: str) -> Field | None:
        return next((part for part in self.fields if part.name == name), None)


class Unreadable(ValueError):
    """The answer has no decision in it. The text says why, in words for the model."""


def read(text: str, question: Question) -> tuple[dict[str, Any], list[str]]:
    """The decision in an answer, and what was wrong with it but could be put right or left out. Optional fields are only in it if they were in the
    answer. Raises `Unreadable`."""
    found = find_object(text)
    if found is None:
        raise Unreadable("There was no JSON object in it.")
    names = {re.sub(r"[^a-z]", "", part.name): part.name for part in question.fields}
    given: dict[str, Any] = {}
    remarks: list[str] = []
    for key, value in found.items():
        name = names.get(re.sub(r"[^a-z]", "", str(key).lower()))
        if name:
            given[name] = value
        else:
            remarks.append(f'nobody asked for "{key}"')
    if not given:
        raise Unreadable(f"It had none of the keys {', '.join(part.name for part in question.fields)}.")
    decision: dict[str, Any] = {}
    for part in question.fields:
        if part.optional and (given.get(part.name) is None or part.many and given[part.name] in ([], "")):
            continue                        # An empty list is how a small model says that it has nothing to say. To empty a list it has to write "none"
        value, remark = _value(part, given.get(part.name))
        if remark:
            remarks.append(remark)
            if part.optional and part.choices and (not part.many or not value):
                continue                    # Better no change than one that nobody asked for. A list of names that nobody knows is no empty list
        decision[part.name] = value
    return decision, remarks


def _value(part: Field, value: Any) -> tuple[Any, str]:
    if value is None:
        return ([] if part.many else part.usual if part.usual is not None else ""), ""
    if part.many:
        entries = value if isinstance(value, list) else re.split(r"[,;]|\band\b", str(value))
        named = [(_choice(str(entry), part.choices), str(entry)) for entry in entries if str(entry).strip().lower() not in NOTHING]
        unknown = [entry for choice, entry in named if choice is None]
        chosen = list(dict.fromkeys(choice for choice, _ in named if choice is not None))
        return chosen[:part.many], f"{', '.join(unknown)} cannot be {part.name}" if unknown else ""
    if part.choices:
        choice = _choice(str(value[0] if isinstance(value, list) and value else value), part.choices)
        return (choice, "") if choice is not None else (part.usual if part.usual is not None else part.choices[0], f"{part.name} cannot be {value}")
    if part.low is not None:
        number = re.search(r"\d+", str(value))
        if number is None:
            return part.usual if part.usual is not None else part.low, f"{part.name} must be a number"
        return max(part.low, min(part.high or part.low, int(number[0]))), ""
    words = " ".join(str(value).split())
    return ("" if words.lower().strip(".!\"' ") in UNSAID else words), ""


def _choice(text: str, choices: Sequence[str]) -> str | None:
    """The choice that was meant: "C25", "c25 Moscow" and "Moscow (c25)" are all c25, and "at once" is at_once."""
    wanted = text.strip().strip("\"'").lower()
    for choice in choices:
        if choice.lower() in (wanted, re.sub(r"[\s-]+", "_", wanted)):
            return choice
    words = re.findall(r"[a-z]+\d+|[a-z_]+", wanted)
    found = [choice for choice in choices if choice.lower() in words]
    return found[0] if len(found) == 1 else None


def find_object(text: str) -> dict[str, Any] | None:
    """The first JSON object in a text that may have other things around it: thoughts, a fence, a sentence. An object that was cut off counts as
    far as it goes."""
    decoder = json.JSONDecoder(strict=False)
    while tag := _tag(text, decoder):
        before, behind = text[:tag.start()], text[tag.end():]
        text = behind if tag[0] == "</think>" else f"{before} {behind.partition('</think>')[2]}"        # Not every server passes on where the thoughts begin
    for match in re.finditer(r"\{", text):
        for attempt in _readings(text[match.start():]):
            try:
                found, _ = decoder.raw_decode(attempt)
            except ValueError:
                continue
            if isinstance(found, dict) and found:
                inner = next(iter(found.values())) if len(found) == 1 else None         # {"answer": {...}}
                return inner if isinstance(inner, dict) and inner else found
    return None


def _tag(text: str, decoder: json.JSONDecoder) -> re.Match[str] | None:
    """The first tag with which thoughts begin or end. One inside of a complete object is only a word: another player has typed it into the chat, and the answer repeats it."""
    end = 0                                     # Of the last complete object
    for match in re.finditer(r"</?think>|\{", text) if "think>" in text else ():
        if match.start() < end:
            continue
        if match[0] != "{":
            return match
        try:
            _, end = decoder.raw_decode(text, match.start())
        except ValueError:
            pass
    return None


def _readings(text: str) -> Iterator[str]:
    """The text as it is, and then with the small mistakes put right that models make without a grammar: Python's quotes and words, commas too many,
    an end that is missing."""
    yield text
    text = re.sub(r"\bTrue\b", "true", re.sub(r"\bFalse\b", "false", re.sub(r"\bNone\b", "null", text)))
    if '"' not in text:
        text = text.replace("'", '"')
    text = re.sub(r"([{,]\s*)([A-Za-z_]\w*)(\s*:)", r'\1"\2"\3', text)
    text = re.sub(r",(\s*[}\]])", r"\1", text)
    stack: list[str] = []
    ends: list[tuple[int, str]] = []            # Where something was complete, and the brackets that were open there
    quoted = escaped = False
    for index, letter in enumerate(text):
        if escaped:
            escaped = False
        elif letter == "\\":
            escaped = True
        elif letter == '"':
            quoted = not quoted
        elif quoted:
            continue
        elif letter in "{[":
            stack.append("}" if letter == "{" else "]")
        elif letter in "}]" and stack:
            stack.pop()
            if not stack:
                yield text[:index + 1]
                return
        elif letter == ",":
            ends.append((index, "".join(reversed(stack))))
    yield text + ('"' if quoted else "") + "".join(reversed(stack))
    for index, brackets in reversed(ends):
        yield text[:index] + brackets
