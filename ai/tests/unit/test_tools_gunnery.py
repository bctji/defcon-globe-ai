"""Sharing out the missiles of a strike, on a small made-up world."""

from __future__ import annotations

from collections import Counter

import pytest

from defcon_ai import geo
from defcon_ai.gunnery import ARMING, Launcher, Plan
from defcon_ai.models import City, Enemy, Unit
from defcon_ai.resolver import Aim

# Two countries: twelve cities close together, and three far away from them and from each other
CITIES = [City(id=100000 + index, name=f"Near {index}", team=1, lon=2.0 * index, lat=0.0, population=4_000_000 - 100_000 * index) for index in range(12)] \
    + [City(id=100100 + index, name=f"Far {index}", team=2, lon=90.0 + 30 * index, lat=40.0, population=9_000_000) for index in range(3)]


def aim(city: City) -> Aim:
    return Aim(city.id, city.team, "city", city.lon, city.lat, city.name)


def sub(id: int, lon: float = -30.0, mirvs: int = 10, missiles: int = 10, hidden: bool = True) -> list[Launcher]:
    unit = Unit(id=id, type="sub", lon=lon, lat=0.0, nukes=missiles)
    return [Launcher(unit, "mirv", "mirv", mirvs, 10.0, 10.0, None, hidden), Launcher(unit, "subs", "launch", missiles, 20.0, 10.0, None, hidden)]


def test_one_mirv_does_the_work_of_many() -> None:
    plan = Plan([*sub(1), *sub(2)], CITIES)
    need = Counter({city.id: 2 for city in CITIES[:8]})
    plan.cover(need, [aim(city) for city in CITIES[:12]], 4)
    assert not +need, "every city has its two hits"
    assert len(plan.shots) <= 3 and all(shot.weapon == "mirv" and len(shot.lands) == 10 for shot in plan.shots)
    assert all(plan.hits[city.id] >= 2 for city in CITIES[:8])


def test_a_mirv_is_not_wasted_on_a_single_city() -> None:
    plan = Plan(sub(1), CITIES)
    need = Counter({CITIES[-1].id: 2})
    plan.cover(need, map(aim, CITIES), 4)
    assert not plan.shots
    plan.fill(need, [aim(CITIES[-1])], "subs")
    assert [shot.state for shot in plan.shots] == ["launch", "launch"] and not +need


def test_a_unit_fires_from_one_state_only() -> None:
    """It forgets the orders that wait when it changes its state."""
    plan = Plan(sub(1), CITIES)
    plan.cover(Counter({city.id: 1 for city in CITIES[:8]}), map(aim, CITIES), 4)
    need = Counter({CITIES[-1].id: 1})
    plan.fill(need, [aim(CITIES[-1])], "subs")
    assert need[CITIES[-1].id] == 1 and {shot.state for shot in plan.shots} == {"mirv"}


def test_what_cannot_be_had_is_left_in_need() -> None:
    plan = Plan(sub(1, missiles=3), CITIES)
    need = Counter({CITIES[0].id: 5, CITIES[1].id: 1})
    plan.fill(need, [aim(CITIES[0]), aim(CITIES[1])], "subs")
    assert need == {CITIES[0].id: 3, CITIES[1].id: 0}, "the first at every target comes before the second at any"
    assert len(plan.shots) == 3


def test_the_nearest_fires_and_the_hidden_stay_hidden_for_a_while() -> None:
    near, far = sub(1, lon=-10.0), sub(2, lon=-12.0)
    plan = Plan([*near, *far], CITIES)
    plan.fill(Counter({CITIES[0].id: 3}), [aim(CITIES[0])], "subs")
    assert {shot.unit.id for shot in plan.shots} == {1}, "20 s of waiting are better than a second submarine that everybody sees"
    plan.fill(Counter({CITIES[0].id: 4}), [aim(CITIES[0])], "subs")
    assert {shot.unit.id for shot in plan.shots} == {1, 2}


def test_what_is_on_the_way_counts() -> None:
    plan = Plan(sub(1), CITIES, {CITIES[0].id: 2})
    assert plan.worth(CITIES[0].id) == pytest.approx(CITIES[0].population / 8)
    assert plan.kills(aim(CITIES[0])) < Plan(sub(1), CITIES).kills(aim(CITIES[0]))


@pytest.mark.parametrize("arc, seconds", [(8.0, 260.0), (20.0, 304.0), (30.0, 382.0), (50.0, 693.0)])
def test_a_bomber_has_to_arm_its_missile_first(arc: float, seconds: float) -> None:
    """Measured on the engine, from the start to the hit."""
    base = Launcher(Unit(id=5, type="airbase", lon=0.0, lat=0.0), "bombers", "bombers", 1, 0.0, 120.0)
    assert base.time_to(arc, 0.0) == pytest.approx(seconds, abs=15.0)
    assert base.time_to(arc, 0.0) >= ARMING


def test_missiles_of_silos_and_submarines_fly_straight() -> None:
    assert sub(1)[1].time_to(0.0, 0.0) == pytest.approx(20.0 + geo.nuke_time(30.0))


# ---------------------------------------------------------------------------------------------------------------------
# What stands beside a target

BESIDE = Enemy(id=70, type="silo", team=1, lon=CITIES[0].lon, lat=1.5)              # Measured on the engine: hurt as if the missile had been meant for it
FARTHER = Enemy(id=71, type="silo", team=1, lon=CITIES[-1].lon, lat=CITIES[-1].lat + 2.1)


def test_a_building_beside_a_city_gets_the_hits_of_the_city() -> None:
    plan = Plan(sub(1), CITIES, buildings=[BESIDE, FARTHER])
    silo = Aim(70, 1, "silo", BESIDE.lon, BESIDE.lat, "e70 silo")
    need = Counter({CITIES[0].id: 3, 70: 5})
    plan.fill(need, [aim(CITIES[0]), silo], "subs")
    assert not +need and len(plan.shots) == 5, "three of the five that the silo needs come down beside it"
    assert plan.hits == Counter({CITIES[0].id: 3, 70: 5})
    plan.fill(Counter({CITIES[-1].id: 1}), [aim(CITIES[-1])], "subs")
    assert plan.hits[71] == 0


def test_warheads_of_a_mirv_count_for_what_stands_beside() -> None:
    radar = Enemy(id=72, type="radar", team=1, lon=CITIES[5].lon, lat=-1.5)
    plan = Plan(sub(1), CITIES, buildings=[radar])
    plan.cover(Counter({72: 1}), [aim(CITIES[3])], 1)
    assert len(plan.shots) == 1 and plan.hits[72] == plan.hits[CITIES[5].id] == 1


def test_a_position_without_a_name_can_be_a_target() -> None:
    plan = Plan(sub(1), CITIES, buildings=[BESIDE])
    place = Aim(-5, None, "place", BESIDE.lon, BESIDE.lat + 1.0, "2N 0E")
    need = Counter({-5: 2})
    plan.fill(need, [place], "subs")
    assert not +need and [shot.aim.params() for shot in plan.shots] == [{"lon": 0.0, "lat": 2.5}] * 2 and plan.hits[70] == 2


# ---------------------------------------------------------------------------------------------------------------------
# So many missiles, wherever they kill most


def test_a_salvo_uses_every_boat_and_spreads_over_the_people() -> None:
    """Four submarines were told to hit three cities, two missiles did all of that, and two boats had nothing to do in the first minute of the war."""
    plan = Plan([launcher for id in range(4) for launcher in sub(id)], CITIES)
    plan.spend([aim(city) for city in CITIES], 20, 1000.0, "mirv")
    assert len(plan.shots) == 20 and Counter(shot.unit.id for shot in plan.shots) == {0: 5, 1: 5, 2: 5, 3: 5}
    assert {city.id for city in CITIES if plan.hits[city.id]} == {city.id for city in CITIES}


def test_a_salvo_stops_where_nobody_is_left() -> None:
    plan = Plan(sub(1), CITIES)
    plan.spend([aim(CITIES[-1])], 10, CITIES[-1].population / 10, "subs")
    assert len(plan.shots) == 3, "a half, a quarter, an eighth of the people. The next would kill less than was worth a missile"
    plan.spend([aim(city) for city in CITIES], 99, 0.0, "mirv", "subs")
    assert len(plan.shots) == 10, "and a boat fires from one of its magazines only"
