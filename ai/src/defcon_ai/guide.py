"""What a newcomer has to know before the first match: the rules and a strategy guide. The MCP server offers them as resources,
the autonomous player reads them to its model once."""

from __future__ import annotations

from importlib import resources


def _text(name: str) -> str:
    return resources.files("defcon_ai").joinpath("texts", name).read_text(encoding="utf-8")


def rules() -> str:
    return _text("rules.md")


def strategy() -> str:
    return _text("strategy.md")
