"""Sharing out the missiles of a strike once more: what else a warhead hits, where a salvo goes, who may fire at all, and when each missile comes down."""

from __future__ import annotations

from collections import Counter

import pytest

from defcon_ai import geo
from defcon_ai.gunnery import Launcher, Plan
from defcon_ai.models import City, Enemy, Unit
from defcon_ai.resolver import Aim
from defcon_testkit import defect


@pytest.fixture(autouse=True)
def _usual_speeds(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every match sets them anew. These are the ones of the usual match."""
    monkeypatch.setattr(geo, "NUKE_SPEED", 0.20)
    monkeypatch.setattr(geo, "BOMBER_SPEED", 0.05)


def towns(first: int, lon: float, *millions: float, apart: float = 5.0) -> list[City]:
    """Cities side by side on the equator, with so many million people each. Their numbers go on from the first."""
    return [City(id=100000 + number, name=f"Town {number}", team=1, lon=lon + apart * (number - first), lat=0.0, population=int(people * 1e6))
            for number, people in enumerate(millions, first)]


def aim(target: City | Enemy) -> Aim:
    return Aim(target.id, target.team, target.type if isinstance(target, Enemy) else "city", target.lon, target.lat, f"{target.id}")


def boat() -> list[Launcher]:
    """A hidden submarine, thirty degrees west of the first city, with ten MIRVs, the first after ten seconds, and ten ordinary missiles, the first after twenty."""
    unit = Unit(id=1, type="sub", lon=-30.0, lat=0.0, nukes=10)
    return [Launcher(unit, "mirv", "mirv", 10, 10.0, 10.0, 180.0, True), Launcher(unit, "subs", "launch", 10, 20.0, 10.0, 180.0, True)]


def airbase() -> Launcher:
    return Launcher(Unit(id=21, type="airbase", lon=0.0, lat=0.0), "bombers", "bombers", 5, 0.0, 120.0, 140.0)


# ---------------------------------------------------------------------------------------------------------------------
# What a MIRV brings


def test_every_warhead_at_a_city_hits_the_building_beside_it() -> None:
    """There are only three cities, so the ten warheads come down four times on the target and three times on each of the others."""
    cities = towns(1, 0.0, 5, 5, 5)
    plan = Plan(boat(), cities, buildings=[Enemy(id=70, type="silo", team=1, lon=0.0, lat=1.5)])
    need = Counter({70: 4})
    plan.cover(need, [aim(cities[0])], 4)
    assert len(plan.shots) == 1 and not +need
    assert plan.hits == {100001: 4, 100002: 3, 100003: 3, 70: 4}


def test_a_city_that_is_hit_four_times_counts_only_for_what_it_needs() -> None:
    """Three hits are wanted, and one that brings three is not worth a MIRV where four are the least."""
    cities = towns(1, 0.0, 5, 5, 5)
    plan, need = Plan(boat(), cities), Counter({city.id: 1 for city in cities})
    plan.cover(need, map(aim, cities), 4)
    assert plan.shots == [] and sum(need.values()) == 3
    plan.cover(need, map(aim, cities), 3)
    assert len(plan.shots) == 1 and set(need.values()) == {0}, "what comes down besides is not owed to anybody"


def test_the_mirvs_of_a_boat_come_down_one_after_the_other() -> None:
    """Thirty degrees are 236 seconds. The first starts after ten, and each of the others ten seconds later, with all of its warheads."""
    cities = towns(1, 0.0, *[5] * 10)
    plan = Plan(boat(), cities)
    plan.spend([aim(cities[0])], 3, 1000.0, "mirv")
    assert [round(shot.lands[0][1]) for shot in plan.shots] == [246, 256, 266]
    first, second = ([when for _, when in shot.lands] for shot in plan.shots[:2])
    assert len(first) == 10 and [later - sooner for sooner, later in zip(first, second)] == pytest.approx([10.0] * 10)


def test_a_boat_that_has_begun_with_its_mirvs_has_nothing_else_to_give() -> None:
    cities = towns(1, 0.0, *[5] * 10)
    plan = Plan(boat(), cities)
    assert (plan.free("mirv"), plan.free("subs")) == (10, 10)
    plan.spend([aim(cities[0])], 1, 1000.0, "mirv")
    assert (plan.free("mirv"), plan.free("subs"), plan.free("auto")) == (9, 0, 9)


# ---------------------------------------------------------------------------------------------------------------------
# Where a salvo goes


def test_a_salvo_of_mirvs_kills_those_who_were_named() -> None:
    """Of the two cities that were named the first has more people. The nine around the second are larger than both, and nobody has named them."""
    alone, among_others = towns(1, 0.0, 5, *[0.1] * 9, apart=1.0), towns(21, 90.0, 4, *[9] * 9, apart=1.0)
    plan = Plan(boat(), alone + among_others)
    plan.spend([aim(among_others[0]), aim(alone[0])], 1, 1000.0, "mirv")
    assert [shot.aim.id for shot in plan.shots] == [alone[0].id]


def test_a_silo_is_worth_as_much_as_a_city_of_three_million() -> None:
    cities, silo = towns(1, 0.0, 4, 2), Enemy(id=70, type="silo", team=1, lon=20.0, lat=0.0)
    plan = Plan(boat(), cities, buildings=[silo])
    plan.spend([aim(cities[1]), aim(silo), aim(cities[0])], 2, 1000.0, "subs")
    assert [shot.aim.id for shot in plan.shots] == [cities[0].id, silo.id]


@defect("gunnery.py:166-169", "the best target decides for a whole kind of missile: when nobody reaches it, the kind is used no more, although others are in reach. A "
                              "salvo of bombers at a team whose largest city is far away is refused with `None of these units reaches a target`, and one of bombers in "
                              "the air with little fuel, too")
def test_a_city_out_of_reach_does_not_end_a_salvo_of_bombers() -> None:
    far, near = [*towns(1, 160.0, 9), *towns(2, 100.0, 5)]
    plan = Plan([airbase()], [far, near])
    plan.spend([aim(near)], 1, 1000.0, "bombers")
    assert [shot.aim.id for shot in plan.shots] == [near.id]
    plan.spend([aim(far), aim(near)], 1, 1000.0, "bombers")
    assert [shot.aim.id for shot in plan.shots] == [near.id, near.id]


# ---------------------------------------------------------------------------------------------------------------------
# One missile at a time


def test_a_target_that_has_its_hits_leaves_the_rest_to_the_others() -> None:
    cities = towns(1, 0.0, 5, 5)
    plan, need = Plan(boat(), cities), Counter({cities[0].id: 1, cities[1].id: 3})
    plan.fill(need, [aim(city) for city in cities], "subs")
    assert [shot.aim.id for shot in plan.shots] == [100001, 100002, 100002, 100002] and not +need


def test_bombers_are_not_sent_farther_than_they_fly() -> None:
    near, far = [*towns(1, 139.0, 5), *towns(2, 141.0, 5)]
    plan, need = Plan([airbase()], [near, far]), Counter({100001: 1, 100002: 1})
    plan.fill(need, [aim(far), aim(near)], "bombers")
    assert [shot.aim.id for shot in plan.shots] == [near.id] and need == {near.id: 0, far.id: 1}
