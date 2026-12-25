"""Who fires at what, once more: what stands beside a target in the far north and whose it is, guns that are not ready yet, missiles that are left over at the end, and those that fly to
where nobody had seen a silo before."""

from __future__ import annotations

from collections import Counter
from typing import Any, Sequence

import pytest

from defcon_ai import geo, habits
from defcon_ai.autopilot import Autopilot
from defcon_ai.board import Board
from defcon_ai.doctrine import Doctrine
from defcon_ai.models import City, Enemy
from defcon_ai.salvo import Gun, Prospect, Shot, Target, plan
from defcon_ai.toolbox import Toolbox
from defcon_testkit import defect

from .small_game import SmallGame

MOSCOW, OMSK = 100025, 100027                               # At 56 north, 38 east, and at 55 north, 73 east


@pytest.fixture(autouse=True)
def _usual_speed(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every match sets it anew. With this one a missile needs 7.85 seconds for a degree."""
    monkeypatch.setattr(geo, "NUKE_SPEED", 0.20)


def city(id: int, people: float, lon: float, lat: float = 0.0) -> City:
    return City(id=id, name=f"City {id}", team=1, lon=lon, lat=lat, population=int(people * 1e6))


def building(id: int, type: str, lon: float, lat: float = 0.0) -> Enemy:
    return Enemy(id=id, type=type, team=1, lon=lon, lat=lat)


def salvo(guns: Sequence[Gun], targets: Sequence[Target], least: float) -> list[Shot]:
    """Single missiles, until one more is worth less than `least`."""
    return plan(guns, targets, Prospect(targets, [target for target in targets if isinstance(target, City)], {}, ()), False, least)


def test_in_the_far_north_a_missile_reaches_over_many_degrees_of_longitude() -> None:
    """Where Murmansk lies four of them are one and a half degrees of the globe."""
    one, other, town = building(1, "silo", 30, 68), building(2, "silo", 34, 68), city(7, 12, 34, 68)
    assert geo.distance(30, 68, 34, 68) == pytest.approx(1.5, abs=0.01)
    assert len(salvo([Gun(50, 20, 60, 0, 10, 20)], [one, other], 0.3)) == 5, "each of them hits both"
    assert Prospect([one], [], {}, (), [town]).gain([1]) == pytest.approx(5 - 12 / 4, abs=0.05), "and a quarter of what a hit on the town would cost us"


def test_an_airbase_is_worth_less_than_a_small_town() -> None:
    targets: list[Target] = [building(2, "airbase", 10), building(3, "radar", 20), city(1, 0.5, 0)]
    aims = [shot.aim.id for shot in salvo([Gun(50, 5, 0, 0, 10, 20)], targets, 0.1)]
    assert aims == [1, 2, 1, 2, 1, 3], "0.5, 0.3, 0.25, 0.2, 0.125 and 0.1. Two hits destroy an airbase, and one a radar station"


def test_who_has_to_wait_leaves_the_shot_to_somebody_who_hits_sooner() -> None:
    """A silo that defends needs its time before it can fire. The nearest one hits last then, although its missiles fly for only 79 seconds and those of the other for 314."""
    near, far = Gun(50, 10, 0, ready=300, reload=10, left=5), Gun(51, 40, 0, ready=0, reload=10, left=5)
    shots = salvo([near, far], [city(1, 1000, 0)], 0.3)
    assert [shot.gun for shot in shots] == [51] * 5 + [50] * 5
    assert [round(shot.after) for shot in (shots[0], shots[4], shots[5])] == [314, 354, 379]


def test_missiles_for_which_nothing_is_left_do_not_all_go_to_the_same_place() -> None:
    """At the end everything is fired, because the match waits for it."""
    shots = salvo([Gun(50, 5, 0, 0, 10, 9)], [city(id, 0, 10 * id) for id in (1, 2, 3)], 0.0)
    assert Counter(shot.aim.id for shot in shots) == {1: 3, 2: 3, 3: 3}


# ---------------------------------------------------------------------------------------------------------------------
# What the rules make of it


def rules(game: SmallGame, use_habits: bool = False, **orders: Any) -> Autopilot:
    """The rules with these orders. Only the two submarines fire, and they have enough for everything that is worth a missile."""
    board = Board(game)                                         # type: ignore[arg-type]
    return Autopilot(Toolbox(board, confirm_for=0.0), seed=1, doctrine=Doctrine(**{"fighters": "stay", "bombers": "stay", **orders}), use_habits=use_habits)


def fired(game: SmallGame, pilot: Autopilot, seconds: float = 0.0) -> Counter[Any]:
    """At what the rules fire so many seconds later, and how often: the numbers of cities and buildings, and bare positions."""
    for unit in game.units:
        if unit["type"] == "sub":
            unit["nukes"], unit["queue"] = 60, 0
    game.orders.clear()
    game.time += seconds
    pilot.board.refresh()
    pilot.step()
    return Counter((order["lon"], order["lat"]) if order.get("target") is None else order["target"] for order in game.given("attack"))


def silo(id: int, team: int, lon: float, lat: float) -> dict[str, Any]:
    return {"id": id, "type": "silo", "team": team, "lon": lon, "lat": lat, "visible": True, "state": "defend"}


@defect("salvo.py:55, autopilot.py:791-801", "whoever is spared is taken off the list of targets, and `Prospect` knows no building that is not on it. So the rule that nothing is fired "
                                             "that would hit somebody whom we spare holds for cities alone: the missiles for a city destroy the silo that the orders spare, or that of a "
                                             "team with which we have a ceasefire. In test_salvo.py the spared silo is among the targets, where the rules never put it")
@pytest.mark.parametrize("team, orders, ceasefire", [(1, {"spare": ["t1"]}, False), (2, {"spare": ["e203"]}, False), (1, {}, True)],
                         ids=["his team is spared", "it is named", "we have a ceasefire"])
def test_a_building_that_is_spared_is_not_hit_with_its_neighbour(team: int, orders: dict[str, Any], ceasefire: bool) -> None:
    """It stands one degree north of Moscow. Every building within two degrees of a missile is hit."""
    game = SmallGame()
    game.enemies = [silo(203, team, 38.0, 57.0)]
    game.teams[0]["we_ceasefire"] = ceasefire
    shots = fired(game, rules(game, **orders))
    assert shots[OMSK] > 0 and shots[203] == 0, "nothing is aimed at it"
    assert shots[MOSCOW] == 0


@defect("salvo.py:55, autopilot.py:821-824", "`Prospect` hears of our own cities and not of our own buildings. The rules fire at towns beside our silos and airbases as if nothing stood "
                                             "there, although `one missile hits all ships and buildings within 2 degrees` (texts/rules.md). On the tape `wreck` five warheads of their "
                                             "first salvo come down 1.25 degrees from an airbase of ours, and two destroy one")
def test_a_small_town_is_not_worth_a_silo_of_our_own() -> None:
    """A missile at it kills half a million people, which is one point. In our own silo a degree beside it burn ten missiles, and at an enemy's that counts for five."""
    def at_omsk(lon: float) -> int:
        game = SmallGame()
        game.people[OMSK] = 1_000_000
        game.units[0] |= {"lon": lon, "lat": 56.0}
        return fired(game, rules(game))[OMSK]

    assert at_omsk(60.0) == 2, "one point, half a point, and the third is not worth it. The silo is seven degrees away"
    assert at_omsk(73.0) == 0


@defect("autopilot.py:809-819, 833-836, salvo.py:64", "missiles at a mere place are counted under the number of that place. It is struck off the list when a silo is seen near it, and "
                                                      "they are forgotten with it, also while they are in the air: the silo gets five more. With the usual orders that is rare: on the "
                                                      "tape `match` silos showed themselves 12 to 15 minutes after DEFCON 1 had begun, and the first salvo was down. With silos=all_out 5 "
                                                      "of 28 such missiles were still on their way, and on the tape `russia`, where the rules begin to fire after nine minutes, all of "
                                                      "them")
def test_what_flies_to_a_place_counts_for_the_silo_that_shows_itself_there() -> None:
    _, lon, lat, _ = habits.silos("russia")[0]
    game = SmallGame()
    game.enemies = []
    pilot = rules(game, use_habits=True, spare=["t1"])
    assert fired(game, pilot)[lon, lat] == 5, "as many as a silo takes"
    game.nukes = [{"id": 700 + number, "team": 0, "mine": True, "lon": 30.0, "lat": 59.0, "target": {"lon": lon, "lat": lat}} for number in range(5)]
    game.enemies = [silo(301, 2, lon + 1, lat), silo(302, 2, 120.0, 62.0)]
    again = fired(game, pilot, 60)
    assert again[302] == 5, "there nothing is on its way"
    assert again[301] == 0, "half a degree beside the place"
