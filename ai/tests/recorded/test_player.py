"""The player that lets a language model play on its own, with a game that speaks from a tape and a model that says what the test has written down."""

from __future__ import annotations

from typing import Any, Callable, Iterator

import pytest

from defcon_ai.cockpit import Cockpit
from defcon_ai.errors import ConnectionLost
from defcon_ai.player import brain
from defcon_ai.player.brain import Player, Settings
from defcon_ai.player.budget import Budget, Usage
from defcon_ai.player.journal import Journal
from defcon_ai.player.model import Message, Reply, ToolCall
from defcon_testkit import defect
from defcon_testkit.server import TapeServer, Trouble
from defcon_testkit.world import Clock, World

from .test_seat import obliging

Serve = Callable[..., TapeServer]


class Scripted:
    """A language model that calls the tools of the script, one answer after the other, and then only waits."""

    provider, name, sees = "nobody", "scripted", False

    def __init__(self, *script: list[ToolCall]) -> None:
        self.script, self.heard = list(script), list[Message]()

    def check(self) -> None: ...

    def begin(self, system: str, tools: Any) -> None: ...

    def context(self) -> int:
        return 1000

    def send(self, message: Message, timeout: float) -> Reply:
        self.heard.append(message)
        calls = self.script.pop(0) if self.script else [ToolCall("w", "wait", {})]
        return Reply("", "", calls, "tools", Usage(100, 10))


@pytest.fixture
def match(server: Serve) -> TapeServer:
    """A match that is running, and that is over when somebody has waited for the second time."""
    game = obliging(server("match", "defcon3_scouting"))

    def wait(params: dict[str, Any]) -> dict[str, Any]:
        if len(game.asked("wait")) > 1:
            game.show(World.at("match", "finished"))
            game.answers.pop("status", None)
        return {"result": {"reason": "time", "time": 800.0, "events": [], "last": 169}}

    game.answers["wait"] = wait
    return game


@pytest.fixture
def seat_for(match: TapeServer) -> Iterator[Callable[[Scripted], Player]]:
    cockpit = Cockpit(match.address, may_start=False, interval=0.02)

    def sit(model: Scripted) -> Player:
        cockpit.connect().timeout = 1.0
        return Player(cockpit, model, Budget(), Journal(None, "test"), Settings(name="Tester", min_gap=0.0, min_game_gap=0.0, linger=0.0))         # type: ignore[arg-type]

    yield sit
    cockpit.close()


def test_a_model_plays_until_the_match_is_over(match: TapeServer, seat_for: Callable[[Scripted], Player]) -> None:
    """It reads the report, gives an order, hears how that went, and has the last word."""
    model = Scripted([ToolCall("1", "order", {"units": ["all silos"], "action": "cancel"})])
    status = seat_for(model).play()
    assert status.phase == "finished"
    assert model.heard[0].text.startswith("BRIEFING")
    assert [(result.call.name, result.failed) for result in model.heard[1].results] == [("order", False)]
    assert "THE MATCH IS OVER" in model.heard[-1].text


def test_a_game_that_stalls_for_a_moment_does_not_end_the_match(match: TapeServer, seat_for: Callable[[Scripted], Player]) -> None:
    match.trouble("wait", Trouble.SILENCE)
    model = Scripted()
    assert seat_for(model).play().phase == "finished"
    assert len(match.asked("wait")) > 1, "it went on"


@defect("player/brain.py:144-168", "when the game does not answer, the time is noted, and forgotten only when the next pause is over. A pause can last for minutes: if the game is away for a moment "
                                   "again, more than `game_patience` after the first time, the player gives up the match, although it was there all the while in between", raises=ConnectionLost)
def test_a_game_that_is_away_for_a_moment_twice_does_not_end_the_match(server: Serve, seat_for: Callable[[Scripted], Player], match: TapeServer, monkeypatch: pytest.MonkeyPatch) -> None:
    clock = Clock()
    monkeypatch.setattr(brain, "time", clock)

    def wait(params: dict[str, Any]) -> dict[str, Any]:
        """Nothing happens that needs the model, and each time forty seconds go by."""
        clock.now += 40.0
        asked = len(match.asked("wait"))
        if asked == 4:
            match.trouble("wait", Trouble.DROP)         # The next one
        if asked == 7:
            match.show(World.at("match", "finished"))
            match.answers.pop("status", None)
        return {"result": {"reason": "timeout", "time": 800.0, "events": [], "last": 169}}

    match.answers["wait"] = wait
    match.trouble("wait", Trouble.DROP)
    assert seat_for(Scripted()).play().phase == "finished"
