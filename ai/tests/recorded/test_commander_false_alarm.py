"""A small model that commands, at the moment in which the Perimeter match went wrong, with a whole seat and whole boards from a tape (see test_false_alarm.py).

The dead hand had struck at 00:25:20, on a wreck that it took for a nuclear weapon. Eighteen seconds later came the answer of the model, "hold" and "do not fire yet", four minutes before the first missile
could leave. The program between the two threw it away. Here is that answer, word for word."""

from __future__ import annotations

import io
from typing import Any, Callable

import pytest

from defcon_ai.cockpit import Cockpit
from defcon_ai.player import brain
from defcon_ai.player.brain import Settings
from defcon_ai.player.budget import Budget, Usage
from defcon_ai.player.commander import Commander
from defcon_ai.player.journal import Journal
from defcon_ai.player.model import Message, Reply
from defcon_testkit.server import TapeServer
from defcon_testkit.tape import tape
from defcon_testkit.world import World

ANSWER = """{"why": "Our land is hit; we must decide if we let the dead hand fire now or wait.", "note": "T4's silos are silent traps; T1 is weak. Wait for T1/T4 to fire their own missiles. If they do, kill them first. If not, let the dead hand do the rest. Do not fire yet.", "say": "T1 and T4 are silent; I wait for them to fire.", "release": "hold", "dead_hand": "armed", "first": ["none"], "silos": "defend"}"""
STRUCK = '{"why": "The dead hand fired in my place; I am back in command.", "note": "Do not fire yet."}'         # And this is what it said when it was asked again, with its own orders in force


class Slow:
    """The model of that match: its first answer comes when five minutes of the war are over. `meanwhile` is what happens until then."""

    provider, name, sees, effort = "nobody", "slow", False, "none"

    def __init__(self, meanwhile: Callable[[], object]) -> None:
        self.meanwhile, self.asked = meanwhile, list[str]()

    def ask(self, system: str, message: Message, timeout: float, schema: Any = None, most: int | None = None) -> Reply:
        self.asked.append(message.text)
        if len(self.asked) == 1:
            self.meanwhile()
        return Reply(ANSWER if len(self.asked) == 1 else STRUCK, "", [], "end", Usage(1400, 140))


@pytest.mark.parametrize("answered", [True, False], ids=["with its answer", "and without it"])
def test_the_answer_of_the_perimeter_match_ends_the_war_before_it_begins(server: Callable[..., TapeServer], monkeypatch: pytest.MonkeyPatch, answered: bool) -> None:
    monkeypatch.setattr(brain, "PULSE", 1e6)                        # A server that gives no sign of life while it works, as in that match
    events = [event | ({"data": event["data"] | {"by": 1, "deaths": 900_000, "left": 900_000}} if event["event"] == "city_hit" else {}) for event in tape("wreck").events]
    game, log = server("wreck", "wreck", obliging=True), io.StringIO()

    def go_to(moment: str) -> None:
        game.show(World.at("wreck", moment, obliging=True).put_to_sea(), events)
        game.happen(tape("wreck").newest(tape("wreck").moments[moment].end))

    def the_hand_strikes() -> None:
        """What the real one took a wreck for is a nuclear weapon here, because today's hand knows the difference."""
        autopilot = cockpit.autopilot
        cockpit.tick()
        autopilot._land_hit = cockpit.board.time - 400.0
        autopilot.heard = None
        cockpit.tick()
        assert autopilot.dead_hand_fired is not None and autopilot.doctrine.release == "at_once"

    go_to("wreck")
    cockpit = Cockpit(game.address, may_start=False, mode="full")
    try:
        model = Slow(the_hand_strikes)
        player = Commander(cockpit, model, Budget(), Journal(None, "test", echo=log), Settings(name="Perimeter", eyes_every=0, orders={"release": "hold", "dead_hand": "armed"}))      # type: ignore[arg-type]
        player.tools = {tool.name: tool for tool in player._make_tools()}
        cockpit.tick()
        if answered:
            player._take_turn()
            assert cockpit.autopilot.doctrine.release == "hold" and "so its own orders" not in log.getvalue()
            player._gather()
            moment = player._moment()
            assert moment is not None and moment.name == "dead_hand_struck" and "No missile has left yet" in moment.why
            player._take_turn()
            assert "Your own orders are in force again" in model.asked[1] and cockpit.autopilot.doctrine.release == "hold"
        else:
            the_hand_strikes()
        go_to("defcon1_begins")                                     # Twelve minutes later. The tape has nothing in between, in which he would have been asked every three minutes
        if answered:
            player._take_turn()
        for _ in range(3):
            cockpit.tick()
        fired = [order for params in game.asked("batch") for order in params["orders"] if order["method"] == "attack"]
        assert bool(fired) is not answered
    finally:
        cockpit.close()
