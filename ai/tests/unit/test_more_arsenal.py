"""Magazines while they are being emptied, and the warheads of a MIRV whatever the order in which the cities come."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from defcon_ai.arsenal import Arsenal, Magazine, spread
from defcon_ai.models import City, Unit, UnitDetails, UnitState

DATA = json.loads((Path(__file__).parent / "mirv_splits.json").read_text(encoding="utf-8"))         # Of the real game
FOREIGN = [City(id=id, name=name, team=team, lon=lon, lat=lat, population=1) for id, name, team, lon, lat in DATA["cities"] if team not in (0, 1)]       # Team 0 fires, team 1 is its ally


class Game:
    """Knows how many missiles of the second kind each unit has."""

    def __init__(self, **left: int) -> None:
        self.left = left

    def unit(self, id: int) -> UnitDetails:
        return UnitDetails(id=id, states=[UnitState(name=name, left=left) for name, left in self.left.items()])


def test_what_was_fired_is_gone_when_the_submarine_hides_again() -> None:
    """The magazine was counted before it fired. Whoever plans the next strike must not find ten MIRVs in it that are not there."""
    game, sub = Game(mirv=10), Unit(id=5, type="sub", state="passive", nukes=10)
    arsenal = Arsenal(game)                                                 # type: ignore[arg-type]
    assert arsenal.magazine(sub) == Magazine(10, 10)
    for state, left in (("mirv", 7), ("mirv", 4), ("passive", 4)):
        sub.state, game.left["mirv"] = state, left
        arsenal.look([sub])
        assert arsenal.magazine(sub) == Magazine(10, left), state


def test_a_silo_that_has_begun_with_its_doomsday_missiles_is_asked_at_once() -> None:
    """Also between two looks at the board."""
    game, silo = Game(doomsday=10), Unit(id=1, type="silo", state="defend", nukes=20)
    arsenal = Arsenal(game)                                                 # type: ignore[arg-type]
    assert arsenal.magazine(silo) == Magazine(20, 10)
    silo.state, game.left["doomsday"] = "doomsday", 3
    assert arsenal.magazine(silo) == Magazine(20, 3)


def test_a_silo_has_never_less_than_nothing() -> None:
    """A hit halves its missiles, and the orders for those that burned still wait. In the sum of all silos they must not count against the others."""
    assert Arsenal(Game(doomsday=10)).magazine(Unit(id=1, type="silo", state="launch", nukes=3, queue=8)) == Magazine(0, 10)      # type: ignore[arg-type]


@pytest.mark.parametrize("split", DATA["splits"], ids=lambda split: str(split["target"]))
def test_the_order_of_the_cities_makes_no_difference(split: dict[str, Any]) -> None:
    """The game goes by their numbers. A list that is sorted in another way, by people for example, must not send the warheads elsewhere."""
    for cities in (FOREIGN[::-1], sorted(FOREIGN, key=lambda city: city.name)):
        assert sorted(city.id for city in spread(*split["aim"], cities)) == sorted(id for id, _ in split["warheads"])
