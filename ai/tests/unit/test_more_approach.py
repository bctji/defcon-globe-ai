"""Where submarines wait for DEFCON 1, once more: whoever has nothing to gain stays, what is closed to one fleet may be open to another, and a narrow country is land, too."""

from __future__ import annotations

import pytest

from defcon_ai import geo
from defcon_ai.approach import Point, approach, clear_way
from defcon_ai.worldmap import is_land
from defcon_testkit import defect

NEW_YORK = (-74.0, 40.7, 20.0)                              # Longitude, latitude and people
ATLANTIC, PACIFIC = (-40.0, 30.0), (-135.0, 35.0)           # Where our fleets are: 30 and 48 degrees from there


@pytest.mark.parametrize("people, others", [([NEW_YORK], [(-73.0, 40.0)]), ([(-74.0, 40.7, 0.0)], []), ([], [])], ids=["somebody else is nearer", "nobody is left there", "no enemy at all"])
def test_a_fleet_that_can_do_nothing_better_stays_where_it_is(people: list[tuple[float, float, float]], others: list[Point]) -> None:
    """Every place is as good as any other then, and the first ones of the net are those in the far south."""
    assert approach({1: ATLANTIC}, people, 40, lambda id, goal: True, others) == {1: ATLANTIC}


def test_a_place_that_is_closed_to_one_fleet_is_open_to_another() -> None:
    """For a bird the coast off New York is in reach of both. The game is asked for the fleet in the Pacific first, and lets it go nowhere."""
    goals = approach({1: PACIFIC, 2: ATLANTIC}, [NEW_YORK], 60, lambda id, goal: id == 2)
    assert goals[1] == PACIFIC and geo.distance(*goals[2], *NEW_YORK[:2]) < 4.5


@defect("approach.py:31-32", "only every second degree of a way is looked at, and nothing at all of one that is shorter than four. So narrow countries do not count, and the rules "
                             "believe that more than the game (autopilot.py:523). With South America as the only enemy they send submarines from the Caribbean to the Pacific, 17 to 32 "
                             "degrees for a bird. For a ship that is the way round the whole continent, which takes hours: on the tape `match` the game says 222 degrees from the "
                             "Atlantic to the Pacific off Central America, where a bird flies 69")
@pytest.mark.parametrize("start, goal", [((-83.1, 12.0), (-86.2, 12.0)), ((-80.0, 12.0), (-84.7, 9.0)), ((-76.9, 12.0), (-84.7, 6.0)), ((97.5, 8.5), (101.0, 8.5))],
                         ids=["Nicaragua", "Costa Rica", "Panama", "Malaya"])
def test_a_way_across_a_narrow_country_is_not_clear(start: Point, goal: Point) -> None:
    land = sum(is_land(*geo.between(*start, *goal, part / 100)) for part in range(1, 100)) / 100 * geo.distance(*start, *goal)
    assert not is_land(*start) and not is_land(*goal) and land > 1, "a degree of land and more, on the very map that is asked here"
    assert not clear_way(start, goal)
