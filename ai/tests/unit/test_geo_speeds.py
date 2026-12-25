"""geo.py takes the speeds from what the game answers to `measure`. These answers are from the real one, for 179 degrees."""

from __future__ import annotations

from typing import Any

import pytest

from defcon_ai import geo

SPEEDS = ("NUKE_SPEED", "BOMBER_SPEED", "FIGHTER_SPEED", "SHIP_SPEED", "SUB_SPEED")
TODAY = {"distance": 179, "km": 19904, "bearing": 90, "nuke_time": 1406, "bomber_time": 3580, "fighter_time": 1790, "ship_distance": 207.2, "ship_time": 6905}
FIRST_PREVIEW = {**TODAY, "nuke_time": 937}
BIG_WORLD = {**TODAY, "bomber_time": 7160, "fighter_time": 3580, "ship_time": 13810}


@pytest.fixture(autouse=True)
def as_before(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in SPEEDS:
        monkeypatch.setattr(geo, name, getattr(geo, name))


@pytest.mark.parametrize(("told", "speeds"), [(TODAY, (0.2, 0.05, 0.1, 0.03, 0.02)), (FIRST_PREVIEW, (0.3, 0.05, 0.1, 0.03, 0.02)), (BIG_WORLD, (0.2, 0.025, 0.05, 0.015, 0.01))])
def test_speeds_of_three_games(told: dict[str, Any], speeds: tuple[float, ...]) -> None:
    geo.take_speeds(told)
    assert tuple(getattr(geo, name) for name in SPEEDS) == pytest.approx(speeds)
    assert geo.nuke_time(179) == pytest.approx(told["nuke_time"], abs=1)
    geo.take_speeds(TODAY)
    assert geo.SUB_SPEED == pytest.approx(0.02), "there and back again"


@pytest.mark.parametrize("told", [{}, {"distance": 0, "nuke_time": 0}, {"distance": 40.0, "nuke_time": None, "ship_distance": None, "ship_time": None}])
def test_what_the_game_does_not_say_stays(told: dict[str, Any]) -> None:
    before = [getattr(geo, name) for name in SPEEDS]
    geo.take_speeds(told)
    assert [getattr(geo, name) for name in SPEEDS] == before
