"""Who fires at what: the worth of hits, and the order in which a salvo spends its missiles."""

from __future__ import annotations

import pytest

from defcon_ai import geo, habits
from defcon_ai.models import TERRITORY_NAMES, City, Enemy
from defcon_ai.salvo import BLAST, HITS, Gun, Place, Prospect, order_for, plan


def city(id: int, people: float, lon: float, lat: float = 0.0, team: int = 1) -> City:
    return City(id=id, name=f"City {id}", team=team, lon=lon, lat=lat, population=int(people * 1e6))


def silo(id: int, lon: float, lat: float = 0.0, team: int = 1) -> Enemy:
    return Enemy(id=id, type="silo", team=team, lon=lon, lat=lat)


def gun(id: int, lon: float, left: int = 10, ready: float = 0.0, reload: float = 10.0) -> Gun:
    return Gun(id, lon, 0.0, ready, reload, left)


def prospect(targets: list, coming: dict[int, int] | None = None, spared: tuple[int, ...] = ()) -> Prospect:
    return Prospect(targets, [target for target in targets if isinstance(target, City)], coming or {}, spared)


def test_every_hit_on_a_city_kills_half_of_those_who_are_left() -> None:
    town = city(1, 8, 0)
    assert [prospect([town], {1: hits}).worth(1) for hits in (0, 1, 2)] == [8, 4, 2]


def test_the_first_hit_on_a_silo_burns_most_missiles_and_the_sixth_none() -> None:
    enemy = silo(1, 0)
    worth = [prospect([enemy], {1: hits}).worth(1) for hits in range(7)]
    assert worth[:5] == list(HITS["silo"]) and worth == sorted(worth, reverse=True) and worth[5:] == [0, 0]


def test_a_place_is_worth_its_chance_of_being_right() -> None:
    assert prospect([Place(-1, 1, 0, 0, 0.4)]).worth(-1) == pytest.approx(0.4 * HITS["silo"][0])


def test_a_missile_hits_every_building_within_two_degrees_of_where_it_comes_down() -> None:
    town, near, far = city(1, 2, 0), silo(2, BLAST - 0.1), silo(3, BLAST + 0.1)
    ahead = prospect([town, near, far])
    assert ahead.gain(ahead.falls(town, False)) == 2 + HITS["silo"][0]
    ahead.add([1])
    assert (ahead.hits[1], ahead.hits[2], ahead.hits[3]) == (1, 1, 0)


def test_what_was_fired_at_a_city_counts_for_the_silo_beside_it() -> None:
    assert prospect([city(1, 2, 0), silo(2, 1)], {1: 2}).worth(2) == HITS["silo"][2]


def test_a_mirv_at_a_place_still_takes_the_cities_around() -> None:
    towns = [city(id, 1, id) for id in range(1, 15)]
    ahead = prospect([*towns, Place(-1, 1, 0, 0, 0.5)])
    falls = ahead.falls(ahead.things[-1], True)
    assert falls[0] == -1 and len(falls) == 10 and all(id > 0 for id in falls[1:])
    assert ahead.falls(ahead.things[-1], False) == [-1]


def test_two_warheads_of_one_missile_on_the_same_city_are_not_worth_twice_the_first() -> None:
    town = city(1, 8, 0)
    assert prospect([town]).gain([1, 1]) == 12


def test_who_lives_near_a_target_is_hit_the_less_the_farther_away() -> None:
    """Measured: 47.5% die of a missile that comes down 0.1 degrees beside their city, 22.3% at 1.1 degrees, and nobody at two."""
    enemy = silo(1, 0)
    alone = prospect([enemy]).gain([1])
    assert prospect([enemy, city(2, 8, 1.0)]).gain([1]) == pytest.approx(alone + 4, abs=0.01)
    assert prospect([enemy, city(2, 8, 2.1)]).gain([1]) == alone
    after = prospect([enemy, city(2, 8, 1.0)], {1: 1})
    assert after.worth(2) == pytest.approx(6, abs=0.01), "a quarter of them is dead"


def test_our_own_people_near_a_target_count_against_it() -> None:
    """A commander's missile at a silo killed a million of his own people 1.7 degrees away."""
    enemy, home = silo(1, 0), city(7, 12, 0.5)
    assert Prospect([enemy], [], {}, (), [home]).gain([1]) < 0 < Prospect([enemy], [], {}, (), [city(7, 12, 1.9)]).gain([1])
    assert Prospect([enemy], [], {}, (7,), [city(7, 4, 1.9)]).gain([1]) == pytest.approx(HITS["silo"][0] - 0.2), "a silo with twenty missiles is worth more than some thousands of them"


def test_nothing_is_fired_that_would_kill_many_who_are_spared() -> None:
    enemy = silo(1, 0)
    assert prospect([enemy, city(2, 8, 1.0)], spared=(2,)).gain([1]) < 0
    assert prospect([enemy, city(2, 8, 1.99)], spared=(2,)).gain([1]) > 0, "but some thousands at the very edge do not save a silo"


def test_nothing_is_fired_that_would_hit_somebody_who_is_spared() -> None:
    towns = [city(id, 1, id) for id in range(1, 15)]
    ahead = prospect(towns, spared=(3,))
    assert ahead.gain(ahead.falls(towns[0], True)) < 0 < ahead.gain(ahead.falls(towns[0], False))
    beside = prospect([towns[0], silo(20, 1.0)], spared=(20,))
    assert beside.gain([1]) < 0, "not even by the blast"
    assert plan([gun(50, 10)], [towns[2]], ahead, False, 0.0) == []


def test_a_salvo_begins_with_what_is_worth_most_and_ends_when_nothing_is_worth_it() -> None:
    towns = [city(1, 8, 0), city(2, 5, 10)]
    shots = plan([gun(50, 5)], towns, prospect(towns), False, 2.0)
    assert [shot.aim.id for shot in shots] == [1, 2, 1, 2, 1], "8, 5, 4, 2.5, 2"


def test_whoever_hits_first_fires_until_he_has_nothing_left() -> None:
    town = city(1, 1000, 0)
    near, far = gun(50, 10, left=2), gun(51, 40, left=5)
    shots = plan([near, far], [town], prospect([town]), False, 10.0)
    assert [shot.gun for shot in shots] == [50, 50, 51, 51, 51, 51, 51]
    assert shots[0].after == pytest.approx(geo.nuke_time(10)) and shots[1].after == pytest.approx(geo.nuke_time(10) + 10)


def test_a_silo_that_reloads_slowly_leaves_the_second_shot_to_somebody_else() -> None:
    town = city(1, 1000, 0)
    shots = plan([gun(50, 10, reload=30), gun(51, 11, reload=30)], [town], prospect([town]), False, 300.0)
    assert [shot.gun for shot in shots] == [50, 51]


def test_the_order_comes_before_the_worth() -> None:
    small, large = city(1, 1, 0), city(2, 10, 10)
    shots = plan([gun(50, 5, left=2)], [small, large], prospect([small, large]), False, 0.6, lambda target: (target.id,))
    assert [shot.aim.id for shot in shots] == [1, 2]


def test_a_city_where_nobody_is_left_is_aimed_at_by_its_position() -> None:
    """The game refused every missile at one, a hundred times in a match, while all silos stood there ready to fire and did not defend."""
    assert order_for(city(1, 0, 5, 6)) == {"lon": 5, "lat": 6} and order_for(city(1, 3, 5, 6)) == {"target": 1}


def test_a_bare_place_is_aimed_at_by_its_position() -> None:
    assert order_for(Place(-1, 1, 12.5, -3.0, 0.5)) == {"lon": 12.5, "lat": -3.0} and order_for(silo(7, 1)) == {"target": 7}


def test_the_habits_name_every_territory_and_no_place_twice() -> None:
    ids = [id for land in TERRITORY_NAMES for id, *_ in habits.silos(land)]
    assert set(habits.SILOS) == set(TERRITORY_NAMES) and len(ids) == len(set(ids)) and all(id < 0 for id in ids)
    for land in TERRITORY_NAMES:
        chances = [chance for _, _, _, chance in habits.silos(land)]
        assert all(0 < chance <= 1 for chance in chances) and 2 < sum(chances) < 6.1, "there are six silos in a match"
        spots = [(lon, lat) for _, lon, lat, _ in habits.silos(land)]
        assert min(geo.distance(*a, *b) for i, a in enumerate(spots) for b in spots[i + 1:]) > 0.5
    assert habits.silos("atlantis") == []
