"""A conversation with Claude that has grown too long and goes on in a new one. The service accepts a thought only in the conversation in which it was thought, and refuses the whole
request otherwise, so the last exchanges go over without their thoughts. The stand-in for the service is as strict about that as the real one (test_harden_claude.py)."""

from __future__ import annotations

import io
from typing import Any

import pytest

pytest.importorskip("anthropic", reason="comes with the part [anthropic] of this package")

from defcon_ai.autopilot import Autopilot, Reflexes
from defcon_ai.models import Picture, Waited
from defcon_ai.player.brain import Player, Settings
from defcon_ai.player.budget import Budget
from defcon_ai.player.journal import Journal
from defcon_ai.player.memory import Memory, place_of
from defcon_ai.player.model import Message, ToolResult

from .small_game import seat
from .test_harden_claude import HELLO, WAIT, Answer, alone, call, fails, results, talk, text, thought, used  # noqa: F401 (two of them are fixtures)
from .test_memory_players import a_war

SCRIPT = [Answer([thought(f"Thought {number}."), text(f"Answer {number}."), call(f"toolu_{number}", seconds=60)], "tool_use") for number in range(12)]
PNG = Picture(format="png", width=1456, height=728, data="iVBORw0KGgo=")


def kinds(request: dict[str, Any]) -> list[tuple[str, list[str]]]:
    return [(message["role"], [block["type"] for block in message["content"]]) for message in request["messages"]]


def words(request: dict[str, Any]) -> str:
    return " ".join(block["text"] for message in request["messages"] for block in message["content"] if block["type"] == "text")


def after_three(talk: Any) -> tuple[Any, Any, Any]:  # noqa: F811
    mind, service = talk(*SCRIPT)
    reply = mind.send(HELLO, 20.0)
    for _ in range(2):
        reply = mind.send(results(reply), 20.0)
    return mind, service, reply


def test_the_last_exchanges_go_over_without_their_thoughts(talk: Any) -> None:  # noqa: F811
    mind, service, reply = after_three(talk)
    assert mind.begin_again("You play DEFCON.", [WAIT], "What was before.", 2, 1000, ["toolu_2"])[0] == 2 and mind.context() == 0
    reply = mind.send(results(reply), 20.0)
    assert reply.text == "Answer 3." and service.complaints == []
    assert kinds(service.requests[3]) == [("user", ["text"]), ("assistant", ["text", "tool_use"]), ("user", ["tool_result", "text"]), ("assistant", ["text", "tool_use"]), ("user", ["tool_result", "text"])]
    assert "What was before. Answer 1. What is new. Answer 2. What is new." == words(service.requests[3])
    mind.send(results(reply), 20.0)
    assert service.complaints == [], "what it thinks from now on belongs to this conversation, and goes back as it came"
    assert kinds(service.requests[4])[-2] == ("assistant", ["thinking", "text", "tool_use"]) and service.requests[4]["messages"][:5] == service.requests[3]["messages"], "and it only grows"


def test_with_their_thoughts_they_would_be_refused(talk: Any) -> None:  # noqa: F811
    """What a program does that simply cuts off the beginning. If this ever passes, the thoughts may stay."""
    mind, service, reply = after_three(talk)
    mind._messages = [{"role": "user", "content": [{"type": "text", "text": "What was before."}]}, *mind._messages[3:]]
    assert fails(mind, results(reply)).kind == "rejected" and len(service.complaints) == 1


def test_nothing_is_done_when_nothing_can_be_kept(talk: Any) -> None:  # noqa: F811
    mind, _, reply = after_three(talk)
    before = list(mind._messages)
    for answers, most, owed in ((0, 1000, ["toolu_2"]), (2, 3, ["toolu_2"]), (2, 1000, []), (2, 1000, ["toolu_1"])):
        assert mind.begin_again("You play DEFCON.", [WAIT], "What was before.", answers, most, owed) == (0, 0) and mind._messages == before
    assert mind.begin_again("You play DEFCON.", [WAIT], "What was before.", 9, 1000, ["toolu_2"])[0] == 3, "more than there are is all of them"


def test_pictures_stay_behind(talk: Any) -> None:  # noqa: F811
    mind, service = talk(*SCRIPT)
    first = mind.send(HELLO, 20.0)
    second = mind.send(Message([ToolResult(first.calls[0], "The map.", False, [PNG])], "Look at it.", [PNG]), 20.0)
    assert mind.begin_again("You play DEFCON.", [WAIT], "What was before.", 4, 1000, ["toolu_1"])[0] == 2
    mind.send(results(second), 20.0)
    assert service.complaints == [] and '"image"' not in str(service.requests[2]).replace("'", '"') and '"image"' in str(service.requests[1]).replace("'", '"')


def test_a_player_whose_conversation_grows_too_long(talk: Any) -> None:  # noqa: F811
    script = [Answer([thought(), text(f"Answer {number}."), call(f"toolu_{number}", seconds=60)], "tool_use", used(9000 + 900 * (number % 6), 100)) for number in range(40)]
    mind, service = talk(*script)
    game, log = a_war(), io.StringIO()
    cockpit = seat(game)
    cockpit._autopilot, cockpit._reflexes = Autopilot(cockpit.toolbox), Reflexes(cockpit.toolbox)

    def wait(*_: Any, **__: Any) -> Waited:
        game.time += 30.0
        game.phase = "finished" if game.time > 3200.0 else "playing"
        cockpit.board.refresh()
        return Waited(reason="timeout", time=game.time, last=len(game.happened))

    game.wait = wait                                                    # type: ignore[method-assign]
    memory = Memory(place_of("Claude"))
    memory.enter(cockpit.board)
    player = Player(cockpit, mind, Budget(), Journal(None, "test", echo=log, memory=memory),
                    Settings(name="Claude", eyes_every=0, linger=0.0, min_gap=0.0, min_game_gap=0.0, retry_first=0.0, context_limit=13000, refresh=0.0))
    player.play()
    assert service.complaints == [] and player.gone is None and "AUTOPILOT" not in log.getvalue()
    begun = [number for number, request in enumerate(service.requests) if number and len(request["messages"]) <= len(service.requests[number - 1]["messages"])]
    assert begun and "of the model are in it word for word." in log.getvalue()
    for number in begun:
        asked = service.requests[number]
        assert "The older part of this conversation was dropped" in asked["messages"][0]["content"][0]["text"] and f"Answer {number - 1}." in words(asked) and "thinking" not in str(kinds(asked))
