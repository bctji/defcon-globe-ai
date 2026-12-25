"""What the player needs from a language model, whoever makes it.

A model here is a conversation: it is given the system prompt and the tools once, then one message after the other, and answers each with
text and tool calls. The conversation belongs to the model's own module, because every vendor wants it back in its own form (Claude, for
example, wants its thinking returned untouched), and it only ever grows at the end: `begin` is the one way to shorten it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Literal, Protocol, Sequence

from ..errors import DefconError
from ..models import Picture
from ..tooling import Tool
from .budget import Usage

Stop = Literal["end", "tools", "length", "refusal"]
FailureKind = Literal["away", "rejected", "key", "gone", "window"]


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: Any                      # What the model sent: an object if all is well
    broken: str | None = None           # Why the arguments could not be read


@dataclass
class ToolResult:
    """Answer to a tool call. Pictures go to models that can see."""

    call: ToolCall
    text: str
    failed: bool = False
    pictures: list[Picture] = field(default_factory=list)


@dataclass
class Message:
    """What the player tells the model: answers to its tool calls first, then news, then pictures."""

    results: list[ToolResult] = field(default_factory=list)
    text: str = ""
    pictures: list[Picture] = field(default_factory=list)


@dataclass
class Reply:
    text: str                           # What the model said
    thoughts: str                       # What it let us know of its reasoning, if anything
    calls: list[ToolCall]
    stop: Stop
    usage: Usage
    served_by: str = ""                 # The model that answered, if the vendor says so
    seconds: float = 0.0


class ModelFailure(DefconError):
    """The model did not answer. `kind` says what to do about it:

    away      try again later, the autopilot plays meanwhile: no network, too many requests, the service is down
    rejected  the request itself was refused. A new conversation may help, once
    key       the key is missing, wrong or not allowed to use the model. Nothing will change in this match
    gone      it will not work in this match for another reason, for example a model name that does not exist
    window    the conversation is longer than the server can hold. A shorter one works. `window` is how many tokens it holds, if it said so

    `slow`: the model is there, but did not answer in the time that it had. `puzzling`: the refusal may be about something in the request that not every
    server knows. `retry_after`: how many seconds the service wants to be left alone, if it said so. `usage`: what the attempt has cost all the same.
    """

    code = "model_failure"

    def __init__(self, message: str, kind: FailureKind = "away", window: int | None = None, slow: bool = False, retry_after: float | None = None,
                 usage: Usage | None = None) -> None:
        super().__init__(message)
        self.kind = kind
        self.window = window
        self.slow = slow
        self.puzzling = False
        self.retry_after = retry_after
        self.usage = usage


class Model(Protocol):
    provider: str
    name: str
    sees: bool                          # Whether pictures may be sent

    def check(self) -> str | None:
        """Asks the vendor whether key and model are fine, before a match is joined. Costs nothing. Returns a remark for the user, or raises
        a `ModelFailure`."""

    def begin(self, system: str, tools: Sequence[Tool]) -> None:
        """Starts a new conversation and forgets the one before."""

    def send(self, message: Message, timeout: float) -> Reply:
        """Adds the message to the conversation and returns the model's answer, which is added too. Raises a `ModelFailure`; the
        conversation is then as it was before."""
        ...

    def context(self) -> int:
        """How many tokens the conversation had when the model last read it."""
        ...


def newest(messages: Sequence[dict[str, Any]], answers: int, most: int, size: Callable[[dict[str, Any]], int]) -> tuple[list[dict[str, Any]], int]:
    """The end of a conversation, and how long it is by `size`: the last `answers` answers of the model with everything after them, or as many as fit into `most`. It always begins with
    an answer, so a call and its result are never parted: what stands before an answer belongs to the one before it."""
    starts = [index for index, entry in enumerate(messages) if entry["role"] == "assistant"]
    for start in starts[-answers:] if answers > 0 else []:
        length = sum(map(size, messages[start:]))
        if length <= most:
            return list(messages[start:]), length
    return [], 0


def tool_definitions(tools: Sequence[Tool]) -> list[dict[str, Any]]:
    """Name, description and JSON Schema of each tool, the three things that every vendor asks for."""
    return [{"name": tool.name, "description": tool.description, "schema": tool.schema} for tool in tools]
