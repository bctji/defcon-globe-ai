"""Magazines, and where the warheads of a MIRV go. The splits in mirv_splits.json are those of the real game."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from defcon_ai.arsenal import WARHEADS, Arsenal, Magazine, flight_times, spread
from defcon_ai.errors import ApiError
from defcon_ai.models import City, Unit, UnitDetails, UnitState

DATA = json.loads((Path(__file__).parent / "mirv_splits.json").read_text(encoding="utf-8"))
CITIES = [City(id=id, name=name, team=team, lon=lon, lat=lat, population=1) for id, name, team, lon, lat in DATA["cities"]]
FOREIGN = [city for city in CITIES if city.team not in (0, 1)]          # Team 0 fires, team 1 is its ally


@pytest.mark.parametrize("split", DATA["splits"], ids=lambda split: str(split["target"]))
def test_the_warheads_go_where_the_game_sent_them(split: dict[str, Any]) -> None:
    assert sorted(city.id for city in spread(*split["aim"], FOREIGN)) == sorted(id for id, _ in split["warheads"])


@pytest.mark.parametrize("split", DATA["splits"], ids=lambda split: str(split["target"]))
def test_and_when(split: dict[str, Any]) -> None:
    cities = {city.id: city for city in CITIES}
    times = flight_times(tuple(split["from"]), tuple(split["aim"]), [cities[id] for id, _ in split["warheads"]])
    assert times == pytest.approx([split["flight"], *(seconds for _, seconds in split["warheads"])], abs=2.0)


def test_a_mirv_always_has_nine_more_warheads() -> None:
    assert len(spread(0.0, 0.0, FOREIGN[:4])) == WARHEADS - 1           # Four cities get two or three each
    assert spread(0.0, 0.0, []) == []                                    # Then all of them go to the target


class Game:
    """Knows how many missiles of the second kind each unit has, and counts how often it is asked."""

    def __init__(self, **left: int) -> None:
        self.left, self.asked = left, 0

    def unit(self, id: int) -> UnitDetails:
        self.asked += 1
        if id == 99:
            raise ApiError("There is no unit 99.", "no_such_unit")
        return UnitDetails(id=id, states=[UnitState(name=name, left=left) for name, left in self.left.items()])


def test_two_magazines_and_what_waits_in_them() -> None:
    arsenal = Arsenal(Game(launch=16, defend=-1, doomsday=7))           # type: ignore[arg-type]
    assert arsenal.magazine(Unit(id=1, type="silo", state="launch", nukes=20, queue=4)) == Magazine(16, 7)
    assert arsenal.magazine(Unit(id=1, type="silo", state="doomsday", nukes=20, queue=3)) == Magazine(20, 7)       # The game has taken the three off the seven
    assert arsenal.magazine(Unit(id=2, type="airbase", state="bombers", nukes=10)) == Magazine()


def test_the_game_is_asked_again_only_when_something_may_have_changed() -> None:
    game = Game(mirv=10)
    arsenal, sub = Arsenal(game), Unit(id=5, type="sub", state="passive", nukes=10)        # type: ignore[arg-type]
    for _ in range(3):
        arsenal.look([sub])
        assert arsenal.magazine(sub) == Magazine(10, 10)
    assert game.asked == 1
    sub.state, game.left["mirv"] = "mirv", 6
    arsenal.look([sub])
    assert arsenal.magazine(sub) == Magazine(10, 6)
    assert game.asked == 2


def test_the_numbers_of_units_come_again_in_the_next_match() -> None:
    game = Game(mirv=2)
    arsenal = Arsenal(game)                                             # type: ignore[arg-type]
    assert arsenal.magazine(Unit(id=5, type="sub", state="passive", nukes=10)) == Magazine(10, 2)
    arsenal.look([])
    game.left["mirv"] = 10
    assert arsenal.magazine(Unit(id=5, type="sub", state="passive", nukes=10)) == Magazine(10, 10)


def test_an_old_game_has_no_second_magazine_and_a_dead_unit_has_nothing() -> None:
    assert Arsenal(Game(launch=20)).magazine(Unit(id=1, type="silo", state="defend", nukes=20)) == Magazine(20, 0)      # type: ignore[arg-type]
    assert Arsenal(Game()).magazine(Unit(id=99, type="silo", state="defend", nukes=20)) == Magazine()      # type: ignore[arg-type]
