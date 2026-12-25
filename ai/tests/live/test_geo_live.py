"""How fast things move only the game knows. The board asks it at the beginning of every match, and from then on geo.py has to agree with it.

What geo.py says before that are the speeds of the present version in the usual match. When only `test_what_holds_before_anybody_asks` fails, the game
has changed how fast something moves. That does no harm in a match, but the defaults in geo.py want to be brought up to date.
"""

from __future__ import annotations

import runpy
from typing import Any

import pytest

from defcon_ai import geo
from defcon_ai.board import LONG_WAY, Board
from defcon_ai.client import GameClient

from .conftest import start_match

ARCS = (5.0, 30.0, 55.64, 90.0, 150.0, 179.0)
SPEEDS = ("NUKE_SPEED", "BOMBER_SPEED", "FIGHTER_SPEED", "SHIP_SPEED", "SUB_SPEED")


@pytest.fixture(autouse=True)
def speeds_of_nobody(monkeypatch: pytest.MonkeyPatch) -> None:
    """Values that no game has, so that a test can only pass with those that the board has asked for. They are put back afterwards."""
    for name in SPEEDS:
        monkeypatch.setattr(geo, name, 7.0)


@pytest.fixture
def asked(shared_match: GameClient) -> GameClient:
    Board(shared_match).refresh()
    return shared_match


def agree(client: GameClient, arc: float) -> dict[str, Any]:
    """Holds geo.py against one answer of the game."""
    told = client.measure((0.0, 0.0), (arc, 0.0))
    assert told["distance"] == pytest.approx(arc, abs=0.06)
    assert geo.nuke_time(arc) == pytest.approx(told["nuke_time"], rel=0.003, abs=1.0)
    assert arc / geo.BOMBER_SPEED == pytest.approx(told["bomber_time"], rel=0.003, abs=1.0)
    assert arc / geo.FIGHTER_SPEED == pytest.approx(told["fighter_time"], rel=0.003, abs=1.0)
    if told.get("ship_time"):
        assert told["ship_distance"] / geo.SHIP_SPEED == pytest.approx(told["ship_time"], rel=0.003, abs=3.0)
    return told


@pytest.mark.parametrize("arc", ARCS)
def test_travel_times_are_those_of_the_game(asked: GameClient, arc: float) -> None:
    agree(asked, arc)


def test_what_holds_before_anybody_asks(shared_match: GameClient) -> None:
    """The values in geo.py are those of preview 5b. In preview 1 missiles were half as fast again, which is why the board asks the game."""
    if shared_match.measure((0.0, 0.0), (179.0, 0.0))["nuke_time"] < 1000:
        pytest.skip("this game has the faster missiles of preview 1")
    defaults = runpy.run_path(geo.__file__)
    for name in SPEEDS:
        setattr(geo, name, defaults[name])
    agree(shared_match, 179.0)


def test_distance_and_bearing_agree_with_the_game(shared_match: GameClient) -> None:
    for start, end in (((10.0, 50.0), (-74.0, 40.7)), ((139.7, 35.7), (-122.4, 37.8)), ((-58.4, -34.6), (37.6, 55.8)), ((0.0, 89.0), (180.0, 89.0))):
        told = shared_match.measure(start, end)
        assert geo.distance(*start, *end) == pytest.approx(told["distance"], abs=0.06)
        assert geo.distance(*start, *end) * geo.KM_PER_DEGREE == pytest.approx(told["km"], rel=0.002, abs=7.0)
        assert (geo.bearing(*start, *end) - told["bearing"] + 180.0) % 360.0 - 180.0 == pytest.approx(0.0, abs=0.06)


def test_a_big_world_is_slower_for_ships_and_aircraft(game: GameClient) -> None:
    """Speeds belong to the match, not only to the version of the game: with WorldScale 200 only missiles are as fast as ever.

    This test comes last, because it ends the match that the others share."""
    start_match(game, options={"GameMode": 6, "WorldScale": 200})
    Board(game).refresh()
    usual = runpy.run_path(geo.__file__)
    assert agree(game, LONG_WAY[1][0])["ship_time"], "the long way has to be one that ships can go"
    assert geo.NUKE_SPEED > 0 and geo.BOMBER_SPEED == pytest.approx(usual["BOMBER_SPEED"] / 2) and geo.SHIP_SPEED == pytest.approx(usual["SHIP_SPEED"] / 2)
