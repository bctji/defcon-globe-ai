"""The player that lets a language model play on its own, with a game that speaks from a tape and a model that says what the test has written down."""

from __future__ import annotations

import io
import time
from typing import Any, Callable, Iterator

import pytest

from defcon_ai import toolbox
from defcon_ai.cockpit import Cockpit
from defcon_ai.player import brain
from defcon_ai.player.brain import Player, Settings
from defcon_ai.player.budget import Budget, Usage
from defcon_ai.player.journal import Journal
from defcon_ai.player.model import Message, Reply, ToolCall
from defcon_testkit import knows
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


@knows("match")
def test_the_staff_of_a_model_plays_by_its_orders(match: TapeServer, seat_for: Callable[[Scripted], Player], monkeypatch: pytest.MonkeyPatch) -> None:
    """In the first turn only the model acts. After it the built-in rules play the real board, and what the model has ordered by hand is left alone."""
    monkeypatch.setattr(toolbox, "time", Clock())           # On a tape no fleet begins to sail, and the rules would wait for it
    waits = len(match.asked("wait"))
    model = Scripted([ToolCall("1", "order", {"units": ["all silos"], "action": "cancel"}), ToolCall("2", "command", {"fighters": "stay", "bombers": "ships"}), ToolCall("3", "wait", {})])
    player = seat_for(model)
    player.settings.staff, player.journal.echo = True, io.StringIO()
    wait = match.answers["wait"]

    def slowly(params: dict[str, Any]) -> dict[str, Any]:
        time.sleep(0.4)                                     # The staff works meanwhile, twenty times as fast as usual
        return wait(params)

    match.answers["wait"] = slowly
    assert player.play().phase == "finished" and waits == 0
    orders = player.cockpit.autopilot.doctrine
    assert (orders.release, orders.dead_hand, orders.fighters, orders.bombers) == ("hold", "armed", "stay", "ships")
    assert "Nuclear weapons: not until this order is changed." in model.heard[0].text
    log = player.journal.echo.getvalue()
    before, after = log.split("The staff goes to work.")
    assert "STAFF" not in before and "STAFF" in after
    ships = {enemy["id"] for enemy in World.at("match", "defcon3_scouting").result("state")["enemies"] if enemy["type"] in ("battleship", "carrier", "sub")}
    targets = {params.get("target") for params in [*match.asked("attack"), *(order["params"] for batch in match.asked("batch") for order in batch["orders"] if order["method"] == "attack")]}
    assert targets & ships, "bombers that were told to hunt ships find one"
    assert not any(params.get("state") == "launch" for params in match.asked("set_state")), "no silo is made ready to fire"


def test_a_game_that_stalls_for_a_moment_does_not_end_the_match(match: TapeServer, seat_for: Callable[[Scripted], Player]) -> None:
    match.trouble("wait", Trouble.SILENCE)
    model = Scripted()
    assert seat_for(model).play().phase == "finished"
    assert len(match.asked("wait")) > 1, "it went on"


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
