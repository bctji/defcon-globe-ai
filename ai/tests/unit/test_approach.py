"""Where submarines should wait for DEFCON 1. The game's own word on where ships can go is a function here."""

from __future__ import annotations

import pytest

from defcon_ai import geo
from defcon_ai.approach import NET, Point, approach, clear_way, open_sea
from defcon_ai.places import CLOSED_SEAS, SEAS
from defcon_ai.worldmap import is_land

NEW_YORK, LISBON, LAGOS = (-74.0, 40.7, 20.0), (-9.1, 38.7, 5.0), (3.4, 6.5, 12.0)
MIDDLE = (-40.0, 30.0)                                      # Of the Atlantic


def anywhere(id: int, goal: Point) -> bool:
    return True


def way(a: Point, city: tuple[float, float, float]) -> float:
    return geo.distance(*a, city[0], city[1])


def test_the_net_lies_over_the_open_sea() -> None:
    net = open_sea()
    assert 1500 < len(net) < 4000 and not any(is_land(*point) for point in net)
    assert all(geo.distance(*point, sea.lon, sea.lat) > sea.size for point in net for sea in CLOSED_SEAS)
    assert all(min(geo.distance(sea.lon, sea.lat, *point) for point in net) < 5.1 for sea in SEAS), "every sea that ships can enter has a point"


def test_a_fleet_goes_as_near_to_the_people_as_it_can() -> None:
    goal = approach({1: MIDDLE}, [NEW_YORK], 60, anywhere)[1]
    assert way(goal, NEW_YORK) < NET + 1.5
    short = approach({1: MIDDLE}, [NEW_YORK], 10, anywhere)[1]
    assert geo.distance(*MIDDLE, *short) <= 10 and way(short, NEW_YORK) < way(MIDDLE, NEW_YORK) - 7


def test_fleets_share_the_enemies_among_themselves() -> None:
    goals = approach({1: MIDDLE, 2: MIDDLE, 3: MIDDLE}, [NEW_YORK, LISBON, LAGOS], 60, anywhere)
    for city in (NEW_YORK, LISBON, LAGOS):
        assert min(way(goal, city) for goal in goals.values()) < 7


def test_what_others_do_already_counts() -> None:
    assert way(approach({1: MIDDLE}, [NEW_YORK, LAGOS], 60, anywhere)[1], NEW_YORK) < 6, "where most people are"
    assert way(approach({1: MIDDLE}, [NEW_YORK, LAGOS], 60, anywhere, others=[(-72.0, 39.0)])[1], LAGOS) < 7


def test_the_game_has_the_last_word() -> None:
    asked: list[Point] = []

    def only_east(id: int, goal: Point) -> bool:
        asked.append(goal)
        return goal[0] > -50

    goal = approach({1: MIDDLE}, [NEW_YORK], 60, only_east)[1]
    assert goal == MIDDLE or goal[0] > -50
    assert len(asked) == len(set(asked)), "nothing is asked twice"


def test_a_fleet_stays_where_nothing_is_nearer() -> None:
    assert approach({1: MIDDLE}, [NEW_YORK], 0, anywhere) == {1: MIDDLE}
    assert approach({1: MIDDLE}, [NEW_YORK], 60, lambda id, goal: False) == {1: MIDDLE}
    assert approach({}, [NEW_YORK], 60, anywhere) == {}


@pytest.mark.parametrize("start, goal, clear", [((-40, 30), (-60, 35), True), ((-70, 38), (-122, 36), False), ((-20, 0), (60, 0), False)])
def test_a_straight_way_must_not_cross_land(start: Point, goal: Point, clear: bool) -> None:
    assert clear_way(start, goal) is clear
