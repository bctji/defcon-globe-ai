"""What the player needs from a model, whoever makes it."""

from __future__ import annotations

import pytest

from defcon_ai.errors import DefconError
from defcon_ai.player.model import Message, ModelFailure, ToolCall, ToolResult, tool_definitions
from defcon_ai.tooling import Outcome, Tool


@pytest.mark.parametrize("kind", ["away", "rejected", "key", "gone"])
def test_a_failure_says_what_to_do_about_it(kind: str) -> None:
    failure = ModelFailure("It did not answer.", kind)              # type: ignore[arg-type]
    assert isinstance(failure, DefconError) and failure.code == "model_failure"
    assert (failure.kind, failure.message, str(failure)) == (kind, "It did not answer.", "It did not answer.")


def test_a_failure_without_a_kind_passes() -> None:
    assert ModelFailure("x").kind == "away"


def test_messages_do_not_share_their_lists() -> None:
    one, two = Message(), Message()
    one.results.append(ToolResult(ToolCall("1", "wait", {}), "ok"))
    assert two.results == [] and two.pictures == [] and ToolResult(ToolCall("1", "wait", {}), "ok").pictures == []


def test_what_vendors_are_told_about_a_tool() -> None:
    schema = {"type": "object", "properties": {}, "required": [], "additionalProperties": False}
    tool = Tool("rest", "Does nothing.", schema, lambda: Outcome("ok"))
    assert tool_definitions([tool]) == [{"name": "rest", "description": "Does nothing.", "schema": schema}]
    assert tool_definitions([]) == []
