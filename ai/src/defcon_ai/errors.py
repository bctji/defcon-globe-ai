"""What can go wrong when talking to the game."""

from __future__ import annotations


class DefconError(Exception):
    """Base class. `code` is stable and meant for programs, the text is meant for people and language models."""

    code = "error"

    def __init__(self, message: str, code: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code


class ApiError(DefconError):
    """The game refused a request. The codes are listed in docs/AGENT_API.md."""


class NotReachable(DefconError):
    """There is no game client at the address."""

    code = "not_reachable"


class ConnectionLost(DefconError):
    """The connection broke before the answer came. An order may or may not have been carried out."""

    code = "connection_lost"


class RequestTimeout(DefconError):
    """The game client did not answer in time."""

    code = "timeout"
