"""What a newcomer has to know before the first match: the rules, a strategy guide, and what talk and deals are worth. The MCP server offers them as resources,
the autonomous player reads them to its model once, the last one only to a model that holds a lot."""

from __future__ import annotations

from importlib import resources


def _text(name: str) -> str:
    return (resources.files("defcon_ai") / "texts" / name).read_text(encoding="utf-8")


def rules() -> str:
    return _text("rules.md")


def strategy() -> str:
    return _text("strategy.md")


def table() -> str:
    """The others: what a deal is worth in this game, who hears what, and when words count."""
    return _text("table.md")
