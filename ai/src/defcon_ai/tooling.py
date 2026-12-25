"""Turns annotated Python methods into tools for language models.

    def place(self, what: Annotated[Literal["silo", "radar"], Doc("What to build.")], count: Annotated[int, Doc("How many.", 1, 12)] = 1) -> Outcome:
        '''Builds something.'''

`parameters` makes the JSON Schema that model providers want, `check` holds the arguments that a model sent against it. The MCP server reads the same
annotations (see mcp_server.py), so every tool is described in one place.
"""

from __future__ import annotations

import dataclasses
import inspect
import json
import math
import re
import types
from dataclasses import dataclass, field
from typing import Annotated, Any, Callable, Literal, Sequence, Union, get_args, get_origin, get_type_hints

from .errors import DefconError
from .models import Picture


class ToolFailure(DefconError):
    """The tool could not do what was asked. The text tells the model what to do differently."""

    code = "tool_failure"


@dataclass(frozen=True)
class Doc:
    """What a parameter means, and its limits if it is a number."""

    text: str
    low: float | None = None
    high: float | None = None


@dataclass
class Outcome:
    """Answer of a tool. `trouble`: something did not work, so the model should see this soon. `pictures`: for those who can see."""

    text: str
    trouble: bool = False
    pictures: list[Picture] = field(default_factory=list)


@dataclass(frozen=True)
class Tool:
    """A method that a language model can call."""

    name: str
    description: str
    schema: dict[str, Any]
    function: Callable[..., Outcome]
    read_only: bool = False

    def call(self, arguments: Any) -> Outcome:
        """Checks the arguments and runs the tool. Raises a `ToolFailure` (or another `DefconError`) with a text for the model. What was not done as the model wrote it
        comes first in the answer, also when the tool fails."""
        changes: list[str] = []
        try:
            outcome = self.function(**check({} if arguments is None else arguments, self.schema, changes))
        except DefconError as error:
            error.message = " ".join([*changes, error.message])
            error.args = (error.message,)
            raise
        return dataclasses.replace(outcome, text=f"{' '.join(changes)}\n{outcome.text}") if changes else outcome


def tools_of(owner: object, names: Sequence[str], read_only: Sequence[str] = ()) -> list[Tool]:
    """The named methods of an object as tools, in that order."""
    return [Tool(name, description(getattr(owner, name)), parameters(getattr(owner, name)), getattr(owner, name), name in read_only) for name in names]


_JSON_TYPES: dict[Any, str] = {str: "string", int: "integer", float: "number", bool: "boolean"}


def _type_schema(hint: Any) -> dict[str, Any]:
    origin = get_origin(hint)
    if origin is Annotated:
        base, *notes = get_args(hint)
        result = _type_schema(base)
        for note in notes:
            if isinstance(note, Doc):
                result["description"] = note.text
                if note.low is not None:
                    result["minimum"] = note.low
                if note.high is not None:
                    result["maximum"] = note.high
        return result
    if origin in (Union, types.UnionType):
        options = [option for option in get_args(hint) if option is not type(None)]
        if len(options) != 1:
            raise TypeError(f"cannot describe {hint}")
        return _type_schema(options[0])             # Leaving the parameter out is the same as null
    if origin is Literal:
        return {"type": "string", "enum": list(get_args(hint))}
    if origin is list:
        return {"type": "array", "items": _type_schema(get_args(hint)[0])}
    return {"type": _JSON_TYPES[hint]}


def parameters(function: Callable[..., Any]) -> dict[str, Any]:
    """The JSON Schema of the arguments."""
    hints = get_type_hints(function, include_extras=True)
    properties: dict[str, Any] = {}
    required = []
    for name, parameter in inspect.signature(function).parameters.items():
        if name == "self":
            continue
        properties[name] = _type_schema(hints[name])
        if parameter.default is inspect.Parameter.empty:
            required.append(name)
    return {"type": "object", "properties": properties, "required": required, "additionalProperties": False}


def description(function: Callable[..., Any]) -> str:
    return inspect.cleandoc(function.__doc__ or "")


# ---------------------------------------------------------------------------------------------------------------------
# What models send

_NOTHING = ("", "null", "none", "undefined")            # How models write that they leave something out
_WRAPPERS = ("arguments", "parameters", "args", "input")
_TRUTH = {"true": True, "yes": True, "on": True, "1": True, "false": False, "no": False, "off": False, "0": False}
_NUMBERS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve")
_SAME = {"submarine": "sub", "base": "airbase", "airfield": "airbase"}
_FILLING = ("station", "missile", "nuclear", "aircraft", "the", "a")            # "radar station", "missile silo", "nuclear submarine", "aircraft carrier"
_PLACE = "longitude,latitude"                           # A parameter whose description says that it can be written like this takes a place
_WHERE = ("location", "position", "place", "where", "coordinates")


def check(arguments: Any, schema: dict[str, Any], changes: list[str] | None = None) -> dict[str, Any]:
    """The arguments as the schema wants them. Raises a ToolFailure that says in a sentence what is wrong with them, and what is possible.

    Models write the same thing in many ways, small ones above all: a number or a list as a text, `silos` for `silo`, "null" for nothing. What leaves no doubt is
    understood. What can be read in two ways is refused, because a refusal costs a turn, and a wrong guess may cost a match.

    `changes` is for whoever can tell the model about them: it gets a sentence for everything that is not done as it was written, which is a number that was out of range
    or a parameter that there is not. Without it these are refused as well, so that nothing is ever corrected in silence.
    """
    given = _unpack(arguments)
    if isinstance(given, list) and len(given) == 1:
        given = given[0]
    if isinstance(given, str) and not given.strip():
        given = {}
    if isinstance(given, dict) and not any(name in schema["properties"] for name in given):         # {"arguments": {...}}, or the whole call with its name
        inner = [_unpack(given[wrapper]) for wrapper in _WRAPPERS if wrapper in given]
        given = inner[0] if len(inner) == 1 and isinstance(inner[0], dict) else given
    if not isinstance(given, dict):
        raise ToolFailure("The arguments must be a JSON object.")
    return _Reader(schema, changes).read(given)


def _unpack(value: Any) -> Any:
    """The list or the object in a text that holds one as JSON, or as Python writes it. Anything else as it is."""
    if isinstance(value, str) and value.strip()[:1] in ("[", "{"):
        for text in (value, value.replace("'", '"')):
            try:
                return json.loads(text)
            except (ValueError, RecursionError):
                continue
    return value


def _bare(text: str, filling: Sequence[str] = ()) -> str:
    """A word or a name as it can be compared with others: small letters without anything in between, in the singular."""
    parts = []
    for part in re.findall(r"[a-z0-9]+", re.sub(r"(?<=[a-z])(?=[A-Z])", " ", text).lower()):
        if part.endswith("ies"):
            part = part[:-3] + "y"
        elif part.endswith(("ches", "shes", "xes")):
            part = part[:-2]
        elif part.endswith("s") and not part.endswith("ss"):
            part = part[:-1]
        parts.append(part)
    word = "".join([part for part in parts if part not in filling] or parts)
    return _SAME.get(word, word)


def _word(text: Any, words: Sequence[str]) -> str | None:
    """The one of the words that is meant: the same one in other clothes, such as "All-Out", "silos", "radar station" or "submarine". None if it is not certain."""
    if text in words or not isinstance(text, str):
        return text if text in words else None
    found = [word for word in words if _bare(word, _FILLING) == _bare(text, _FILLING)]
    return found[0] if len(found) == 1 else None


def _position(value: Any) -> str | None:
    """A position as "longitude,latitude", from two numbers in this order or from an object that names them. None if it is none."""
    value = _unpack(value)
    if isinstance(value, dict):
        named = {str(key).lower(): entry for key, entry in value.items()}
        value = [next((named[key] for key in keys if key in named), None) for keys in (("lon", "lng", "long", "longitude"), ("lat", "latitude"))]
    if not isinstance(value, list) or len(value) != 2 or any(isinstance(entry, bool) for entry in value):
        return None
    try:
        lon, lat = (float(entry) for entry in value)
    except (TypeError, ValueError):
        return None
    return f"{lon:g},{lat:g}"


def _shown(value: Any) -> str:
    text = json.dumps(value, ensure_ascii=False, default=str)
    return text if len(text) <= 80 else f"{text[:77]}..."


class _Reader:
    """Reads the arguments of one call."""

    def __init__(self, schema: dict[str, Any], changes: list[str] | None) -> None:
        self.properties: dict[str, dict[str, Any]] = schema["properties"]
        self.required: Sequence[str] = schema["required"]
        self.changes = changes

    def read(self, given: dict[str, Any]) -> dict[str, Any]:
        named, unknown = self.names(given)
        if unknown:
            nothing, known = f"There is no parameter {', '.join(unknown)}", f"Parameters: {', '.join(self.properties) or 'none'}."
            if self.changes is None:
                raise ToolFailure(f"{nothing}. {known}")
            self.changes.append(f"{nothing}, so I left {'it' if len(unknown) == 1 else 'them'} out. {known}")
        result = {}
        for name, value in named.items():
            schema = self.properties[name]
            left_out = isinstance(value, str) and value.strip().lower() in _NOTHING and value not in schema.get("enum", ())
            if value is not None and not (left_out and name not in self.required):
                result[name] = self.value(name, value, schema)
        missing = [name for name in self.required if name not in result]
        if missing:
            raise ToolFailure(" ".join(f"{name} is missing." + self.words_of(self.properties[name]) for name in missing))
        return result

    def names(self, given: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
        """What was given for each parameter, and the names that are none. A name may be written in another way (`missilesEach`, `target` for `targets`), and whoever
        gives a `location`, or `lon` and `lat`, means the one parameter that takes a place."""
        named = {name: value for name, value in given.items() if name in self.properties}
        rest = {name: value for name, value in given.items() if name not in self.properties}
        free = [name for name in self.properties if name not in named]
        for name in list(rest):
            meant = [other for other in free if _bare(other) == _bare(str(name))]
            if len(meant) == 1 and meant[0] not in named:
                named[meant[0]] = rest.pop(name)
        places = [name for name in free if name not in named and _PLACE in self.properties[name].get("description", "")]
        where = [name for name in rest if str(name).lower() in _WHERE]
        if len(places) == 1 and len(where) == 1:
            named[places[0]] = rest.pop(where[0])
        elif len(places) == 1 and _position(rest):
            named[places[0]] = _position(rest)
            rest = {name: value for name, value in rest.items() if not re.fullmatch(r"(?i)lon|lng|long|longitude|lat|latitude", str(name))}
        return named, [str(name) for name in rest]

    @staticmethod
    def words_of(schema: dict[str, Any]) -> str:
        words = schema.get("items", schema).get("enum")
        return f" It is one of: {', '.join(words)}." if words else ""

    def value(self, name: str, value: Any, schema: dict[str, Any]) -> Any:
        kind = schema["type"]
        if kind == "array":
            return self.several(name, value, schema["items"])
        while isinstance(value, list) and len(value) == 1:
            value = value[0]
        return {"string": self.text, "boolean": self.truth}.get(kind, self.number)(name, value, schema)

    def several(self, name: str, value: Any, items: dict[str, Any]) -> list[Any]:
        """A list, also if it was written as a text. Words from the schema may be counted: "2 battleships, 1 carrier", or {"battleship": 2, "carrier": 1}."""
        value, words = _unpack(value), items.get("enum")
        if isinstance(value, str) and re.fullmatch(r"\s*\[.*\]\s*", value, re.DOTALL):         # [u57, u58], which is no JSON
            value = [part.strip(" \t\n\"'") for part in value.strip()[1:-1].split(",")]
        elif isinstance(value, str) and words:
            value = [part for part in re.split(r"[,;+&\n]|\band\b", value) if part.strip()]
        elif isinstance(value, dict) and words and all(isinstance(count, int) and 0 <= count <= 100 for count in value.values()):
            value = [word for word, count in value.items() for _ in range(count)]
        elif not isinstance(value, list):
            value = [value]
        elif len(value) == 1 and isinstance(value[0], list) and value[0] and all(isinstance(entry, str) for entry in value[0]):
            value = value[0]
        result: list[Any] = []
        for entry in value:
            counted = re.fullmatch(r"\s*(\d{1,2})\s*x?\s+(\D.*)", entry) if words and isinstance(entry, str) else None
            if entry is not None:
                result += [self.value(name, counted[2] if counted else entry, items)] * (int(counted[1]) if counted else 1)
        return result

    def text(self, name: str, value: Any, schema: dict[str, Any]) -> str:
        if "enum" in schema:
            word = _word(value, schema["enum"])
            if word is None:
                others = [other for other, entry in self.properties.items() if other != name and _word(value, entry.get("items", entry).get("enum", ()))]
                raise ToolFailure(f"{name} cannot be {_shown(value)}.{self.words_of(schema)}" + (f" {_shown(value)} is a word for {others[0]}." if len(others) == 1 else ""))
            return word
        inside = _unpack(value)
        if isinstance(inside, list) and inside and all(isinstance(entry, str) for entry in inside):
            value = inside
        if _PLACE in schema.get("description", ""):
            value = _position(value) or ([_position(entry) or entry for entry in value] if isinstance(value, list) else value)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return str(int(value)) if math.isfinite(value) and value == int(value) else str(value)
        if isinstance(value, list) and value and all(isinstance(entry, str) for entry in value):
            return "; ".join(value)
        if not isinstance(value, str):
            raise ToolFailure(f"{name} must be text, not {_shown(value)}.")
        return value

    def truth(self, name: str, value: Any, schema: dict[str, Any]) -> bool:
        if isinstance(value, str):
            value = _TRUTH.get(value.strip().lower(), value)
        if not isinstance(value, (bool, int, float)) or value not in (0, 1):
            raise ToolFailure(f"{name} must be true or false, not {_shown(value)}.")
        return bool(value)

    def number(self, name: str, value: Any, schema: dict[str, Any]) -> float:
        whole, low, high = schema["type"] == "integer", schema.get("minimum"), schema.get("maximum")
        written = value.strip().lower() if isinstance(value, str) else value
        if whole and written in ("all", "max", "maximum") and high is not None and self.changes is not None:
            self.changes.append(f"{name} was {_shown(value)}: I used {high:g}, which is the most.")
            return int(high)
        try:
            number = math.nan if isinstance(value, bool) else float(_NUMBERS.index(written) if written in _NUMBERS else written)
        except (TypeError, ValueError):
            number = math.nan
        if not math.isfinite(number) or whole and number != int(number):
            raise ToolFailure(f"{name} must be a {'whole number' if whole else 'number'}, not {_shown(value)}.")
        limit = low if low is not None and number < low else high if high is not None and number > high else None
        if limit is not None:
            if self.changes is None or whole and number <= 0 < limit:          # Nothing at all is not the least of something: whoever wants no missile must not get one
                raise ToolFailure(f"{name} must be from {low:g} to {high:g}." if low is not None and high is not None else f"{name} must be at {'least' if limit == low else 'most'} {limit:g}.")
            self.changes.append(f"{name} was {number:g}, the {'least' if limit == low else 'most'} is {limit:g}: I used {limit:g}.")
            number = limit
        return int(number) if whole else number
