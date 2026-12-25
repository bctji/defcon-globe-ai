"""When the missile of a bomber in the air comes down, held against the bombers of a recorded match: where each of them was, and when the game said that a missile of ours had
come down at its target."""

from __future__ import annotations

from typing import Any

import pytest

from defcon_ai import geo
from defcon_ai.gunnery import Launcher
from defcon_ai.models import Unit
from defcon_testkit import defect, knows
from defcon_testkit.tape import tape

BOMBERS = [448, 525, 572, 573, 610, 627]        # Each got through to its target, 59 to 77 degrees away


@pytest.fixture(autouse=True)
def _usual_speeds(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every match sets them anew. These are the ones of the recorded match."""
    monkeypatch.setattr(geo, "NUKE_SPEED", 0.20)
    monkeypatch.setattr(geo, "BOMBER_SPEED", 0.05)


def seen(bomber: int, arming: bool) -> tuple[float, Unit]:
    """The first look at the board at which this bomber was in the air with its missile, and still had to arm it or had done so. The time, and what the game said of it."""
    for exchange in tape("russia").exchanges:
        state: dict[str, Any] = exchange.result if exchange.method == "state" and not exchange.refused and not exchange.params else {}
        for unit in state.get("units") or []:
            if unit["id"] == bomber and unit["nukes"] and unit["destination"] and (unit["ready_in"] > 0) is arming:
                return state["time"], Unit.read(unit)
    raise AssertionError(f"bomber {bomber} is not on the tape like that")


@knows("russia")
@pytest.mark.parametrize("arming", [False, pytest.param(True, marks=defect(
    "gunnery.py:42-45", "a bomber in the air arms its missile while it flies, and here the one is added to the other. During the first four minutes of its flight the "
    "missile is promised two to three minutes too late, and others are thought to be sooner there"))], ids=["armed", "arming"])
@pytest.mark.parametrize("bomber", BOMBERS)
def test_the_missile_of_a_bomber_comes_down_when_it_was_promised(bomber: int, arming: bool) -> None:
    time, unit = seen(bomber, arming)
    goal = unit.destination["lon"], unit.destination["lat"]
    promised = time + Launcher(unit, "bombers", "launch", 1, unit.busy_for, 120.0).time_to(*goal)
    down = [event for event in tape("russia").events if event["event"] == "arrived" and event["data"].get("type") == "nuke"]
    hits = [event["time"] for event in down if geo.distance(event["data"]["lon"], event["data"]["lat"], *goal) < 0.2]
    assert hits
    assert min(abs(hit - promised) for hit in hits) < 10
