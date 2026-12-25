"""Turns annotated Python methods into tools for language models.

    def place(self, what: Annotated[Literal["silo", "radar"], Doc("What to build.")], count: Annotated[int, Doc("How many.", 1, 12)] = 1) -> Outcome:
        '''Builds something.'''

`schema` makes the JSON Schema that model providers want, `check` holds the arguments that a model sent against it. The MCP server reads the same
annotations (see mcp_server.py), so every tool is described in one place.
"""

from __future__ import annotations

import inspect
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
        """Checks the arguments and runs the tool. Raises a `ToolFailure` (or another `DefconError`) with a text for the model."""
        return self.function(**check({} if arguments is None else arguments, self.schema))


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


def check(arguments: Any, schema: dict[str, Any]) -> dict[str, Any]:
    """The arguments, tidied up. Raises a ToolFailure that says what is wrong with them.

    Small mistakes that leave no doubt are forgiven: a number as text, a single value where a list belongs or the other way round, null for "not given".
    """
    if not isinstance(arguments, dict):
        raise ToolFailure("The arguments must be a JSON object.")
    properties = schema["properties"]
    unknown = [name for name in arguments if name not in properties]
    if unknown:
        raise ToolFailure(f"There is no parameter {', '.join(unknown)}. Parameters: {', '.join(properties) or 'none'}.")
    result = {name: _check_value(name, value, properties[name]) for name, value in arguments.items() if value is not None}
    missing = [name for name in schema["required"] if name not in result]
    if missing:
        raise ToolFailure(f"{', '.join(missing)} is missing.")
    return result


def _check_value(name: str, value: Any, schema: dict[str, Any]) -> Any:
    kind = schema["type"]
    if kind == "array":
        return [_check_value(name, entry, schema["items"]) for entry in (value if isinstance(value, list) else [value])]
    if kind == "string":
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            value = str(value)
        if isinstance(value, list) and value and all(isinstance(entry, str) for entry in value):
            value = "; ".join(value)
        if not isinstance(value, str):
            raise ToolFailure(f"{name} must be text.")
        if "enum" in schema and value not in schema["enum"]:
            tidy = value.strip().lower()
            if tidy not in schema["enum"]:
                raise ToolFailure(f'{name} cannot be "{value}". It is one of: {", ".join(schema["enum"])}.')
            value = tidy
        return value
    if kind == "boolean":
        if isinstance(value, str) and value.lower() in ("true", "false"):
            value = value.lower() == "true"
        if not isinstance(value, bool):
            raise ToolFailure(f"{name} must be true or false.")
        return value
    try:
        number = float(value) if not isinstance(value, bool) else None
    except (TypeError, ValueError):
        number = None
    if number is None or number != number or kind == "integer" and number != int(number):
        raise ToolFailure(f"{name} must be a {'whole number' if kind == 'integer' else 'number'}.")
    low, high = schema.get("minimum"), schema.get("maximum")
    if low is not None and number < low or high is not None and number > high:
        raise ToolFailure(f"{name} must be from {low:g} to {high:g}." if low is not None and high is not None else f"{name} is out of range.")
    return int(number) if kind == "integer" else number
