"""The autopilot does what the doctrine says, on the boards of a real match. Every order is accepted here, and all that comes of it is that units change
their state."""

from __future__ import annotations

import functools
import re
from collections import Counter
from types import SimpleNamespace
from typing import Any, Callable

import pytest

from defcon_ai import geo, habits
from defcon_ai.approach import open_sea
from defcon_ai.autopilot import Autopilot
from defcon_ai.board import Board, Launch, Struck, ref
from defcon_ai.client import ApiError
from defcon_ai.doctrine import DEAD_HAND_AFTER, PATIENCE, Doctrine, moment
from defcon_ai.models import BUILDINGS, Enemy, Event
from defcon_ai.report import clock
from defcon_ai.salvo import BLAST, Place
from defcon_ai.toolbox import Toolbox
from defcon_ai.tooling import ToolFailure
from defcon_ai.worldmap import is_land

from defcon_testkit.world import RecordedClient, World

from .test_blasts import CASES, Game, board_of, hit_of

Seat = Callable[..., SimpleNamespace]
NOTHING_IN_REACH = "in this match nothing that is worth a look lies within reach of our fighters"         # Where the others live is a matter of luck


def at_defcon_1(seat: Seat, moment: str = "defcon1_begins") -> SimpleNamespace:
    """DEFCON 1 has just begun, nobody has fired yet, and all fleets are where they should be."""
    here = seat("match", moment, obliging=True)
    here.board.launches.clear()
    here.board.status.speed = 20
    for fleet in here.board.state.fleets:
        fleet.moving = True
    on_the_tape = here.client.set_state

    def set_state(id: int, state: str) -> None:
        on_the_tape(id, state)
        here.board.unit(id).state = state

    here.client.set_state = set_state
    here.board.refresh = lambda: here.board.status              # The tape would put everything back
    return here


def step(here: SimpleNamespace, **orders: Any) -> list[tuple[str, dict[str, Any], str]]:
    """What a fresh autopilot fires with these orders: type of the unit, parameters of the shot, and the state in which it fires."""
    pilot = Autopilot(here.tools, seed=1, doctrine=Doctrine(**{"fighters": "stay", **orders}))      # Scouts are none of our business here
    pilot.step()
    states: dict[int, str] = {}
    fired = []
    for method, params in here.world.orders():
        if method == "set_state":
            states[params["id"]] = params["state"]
        if method == "batch":
            for order in params["orders"]:
                if order["method"] == "attack":
                    unit = here.board.unit(order["params"]["id"])
                    fired.append((unit.type, order["params"], states.get(unit.id, unit.state)))
    return fired


def shots(here: SimpleNamespace) -> list[dict[str, Any]]:
    """The parameters of every shot that was ordered."""
    return [order["params"] for method, params in here.world.orders() if method == "batch" for order in params["orders"] if order["method"] == "attack"]


def aim_of(here: SimpleNamespace, params: dict[str, Any]) -> Any:
    """What a shot is aimed at: a city, a building, or a place where a silo of a computer player probably stands."""
    if "target" in params:
        return here.board.city(params["target"]) or here.board.enemy(params["target"])
    places = [Place(id, team.id, lon, lat, chance) for team in here.board.enemies() for land in team.territories for id, lon, lat, chance in habits.silos(land)]
    return next(place for place in places if (place.lon, place.lat) == (params["lon"], params["lat"]))


def kinds(fired: list[tuple[str, dict[str, Any], str]]) -> set[tuple[str, str]]:
    return {(type, state) for type, _, state in fired}


def test_without_orders_the_submarines_fire_their_mirvs_and_the_silos_defend(seat: Seat) -> None:
    fired = step(at_defcon_1(seat))
    assert ("sub", "mirv") in kinds(fired) and not any(type == "silo" for type, _ in kinds(fired))


def test_the_strike_hits_the_enemy_and_nobody_else(seat: Seat) -> None:
    here = at_defcon_1(seat)
    foes = {team.id for team in here.board.enemies()}
    fired = step(here, silos="all_out", doomsday="at_once", mirv="never")
    assert ("sub", "launch") in kinds(fired) and ("silo", "doomsday") in kinds(fired)
    for type, shot, _ in fired:
        assert aim_of(here, shot).team in foes
        assert (unit := here.board.unit(shot["id"])) is not None and unit.type == type and unit.nukes


def test_no_magazine_is_asked_for_more_than_it_has(seat: Seat) -> None:
    here = at_defcon_1(seat)
    shots = [(params["id"], state) for _, params, state in step(here, silos="all_out", mirv="never")]
    assert len(shots) > 100
    for id, state in set(shots):
        option = here.client.unit(id).option(state)
        assert option is not None and shots.count((id, state)) <= option.left


@pytest.mark.parametrize("release, attacked, fires", [("at_once", False, True), ("when_attacked", False, False), ("when_attacked", True, True), ("after_their_silos", True, False), ("hold", True, False)])
def test_release(seat: Seat, release: str, attacked: bool, fires: bool) -> None:
    here = at_defcon_1(seat)
    if attacked:
        here.board.launches.append(Launch(1, here.board.time, here.board.enemies()[0].id, 0.0, 0.0))
    assert bool(step(here, release=release)) is fires


def test_release_after_their_silos_have_begun_to_fire(seat: Seat) -> None:
    here = at_defcon_1(seat)
    silos = [enemy for enemy in here.board.state.enemies if enemy.type == "silo"]
    assert silos
    for silo in silos:
        silo.state = "launch"
    assert step(here, release="after_their_silos")


def test_first_comes_before_everything_else(seat: Seat) -> None:
    here = at_defcon_1(seat)
    team = here.board.enemies()[-1].id
    owners = [aim_of(here, params).team for type, params, _ in step(here, first=[f"t{team}"], mirv="never") if type == "sub"]
    assert owners.count(team) > 25 and set(owners[:20]) == {team}


def test_a_city_that_is_named_gets_most(seat: Seat) -> None:
    here = at_defcon_1(seat)
    small = min((city for city in here.board.enemy_cities() if city.population > 1_500_000), key=lambda city: city.population)
    aims = [aim_of(here, params).id for _, params, _ in step(here, first=[ref("c", small.id)], mirv="never")]
    assert aims[:2] == [small.id, small.id] and aims.count(small.id) == 3, "until less than 0.3 million would be worth another one"


def test_first_means_before_the_others_and_not_instead_of_them(seat: Seat) -> None:
    """With `first=c1 silos=all_out` all 120 missiles of the silos went at New York, and with a building named all of them at that building."""
    here = at_defcon_1(seat)
    city = max(here.board.enemy_cities(), key=lambda city: city.population)
    silo = next(enemy for enemy in here.board.state.enemies if enemy.type == "silo")
    for name, id in ((ref("c", city.id), city.id), (ref("e", silo.id), silo.id)):
        here = at_defcon_1(seat)
        aims = [aim_of(here, params).id for type, params, state in step(here, first=[name], silos="all_out", mirv="never", doomsday="never", bombers="stay") if type == "silo"]
        assert len(aims) == 120 and aims.count(id) <= 7 and len(set(aims)) > 25, name


def test_the_end_does_not_belong_to_one_name(seat: Seat) -> None:
    """With the victory timer running all 60 doomsday missiles went at the one city that was named."""
    here = at_defcon_1(seat)
    here.board.status.victory_timer = 2000.0
    here.board.tracks.clear()
    city = max(here.board.enemy_cities(), key=lambda city: city.population)
    aims = [aim_of(here, params).id for type, params, state in step(here, first=[ref("c", city.id)], bombers="stay") if state == "doomsday"]
    assert len(aims) == 60 and aims.count(city.id) <= 7 and len(set(aims)) > 25


def test_nothing_is_fired_at_who_is_spared(seat: Seat) -> None:
    here = at_defcon_1(seat)
    team = here.board.enemies()[0].id
    city = max((city for city in here.board.enemy_cities() if city.team != team), key=lambda city: city.population)
    aims = [aim_of(here, params) for _, params, _ in step(here, spare=[f"t{team}", ref("c", city.id)], silos="all_out", doomsday="at_once")]
    assert aims and city not in aims and all(aim.team != team for aim in aims)


def test_nobody_is_left_when_everybody_is_spared(seat: Seat) -> None:
    here = at_defcon_1(seat)
    assert step(here, spare=[f"t{team.id}" for team in here.board.enemies()]) == []


@pytest.mark.parametrize("aim, silos_first", [("silos", True), ("cities", False)])
def test_aim(seat: Seat, aim: str, silos_first: bool) -> None:
    here = at_defcon_1(seat)
    silos = {enemy.id for enemy in here.board.state.enemies if enemy.type == "silo"}
    aims = [aim_of(here, params).id for type, params, _ in step(here, aim=aim, mirv="never") if type == "sub"]
    assert (aims[0] in silos) is silos_first
    if silos_first:
        assert {silo: aims.count(silo) for silo in silos} == dict.fromkeys(silos, 5), "a silo takes five hits"
        first_city = next((index for index, aim in enumerate(aims) if here.board.city(aim)), len(aims))
        assert any(aim < 0 for aim in aims[:first_city]) and not any(aim in silos or aim < 0 for aim in aims[first_city:]), "places where one probably stands come before the cities, too"


@pytest.mark.parametrize("field, state, type", [("mirv", "mirv", "sub"), ("doomsday", "doomsday", "silo")])
@pytest.mark.parametrize("word", ["at_once", "reserve", "never"])
def test_magazines_with_a_stock_of_their_own(seat: Seat, field: str, state: str, type: str, word: str) -> None:
    """Kept in reserve, they are only for silos that have begun to fire."""
    other = "doomsday" if field == "mirv" else "mirv"
    for firing in (False, True):
        here = at_defcon_1(seat)
        silos = [enemy for enemy in here.board.state.enemies if enemy.type == "silo"]
        if firing:
            silos[0].state = "launch"
            silos[0].lon, silos[0].lat = here.board.units("silo")[0].lon + 25, here.board.units("silo")[0].lat     # Near enough for the doomsday missiles
        here.board.state.units = [unit for unit in here.board.state.units if unit.type != "sub" or field == "mirv"]     # They would see to that silo first
        fired = [(aim_of(here, params).id, how) for _, params, how in step(here, **{field: word, other: "never"}) if how == state]
        assert bool(fired) is (word == "at_once" or word == "reserve" and firing)
        if word == "reserve" and firing:
            assert {aim for aim, _ in fired} == {silos[0].id}


@pytest.mark.parametrize("way, silos_used", [(20, 1), (100, 0)])
def test_silos_do_not_leave_their_defence_for_what_they_cannot_stop(seat: Seat, way: float, silos_used: int) -> None:
    """There was a time when all six went for the first enemy silo that fired, over any distance, and none of them defended when its missiles came."""
    here = at_defcon_1(seat)
    here.board.state.time = 1800 + 1600                             # Late, when nothing is too small for the submarines
    enemy, ours = next(enemy for enemy in here.board.state.enemies if enemy.type == "silo"), here.board.units("silo")
    enemy.state, enemy.lon, enemy.lat = "launch", ours[0].lon - way / 0.7, ours[0].lat
    here.board.state.units = [unit for unit in here.board.state.units if unit.type != "sub"]
    here.board.state.enemies = [other for other in here.board.state.enemies if other.type != "silo" or other is enemy]
    fired = [params["id"] for type, params, _ in step(here, bombers="stay") if type == "silo"]
    assert len(set(fired)) == silos_used and len(fired) == 5 * silos_used


@pytest.mark.parametrize("word, firing", [("defend", 0), ("half", 3), ("all_out", 6)])
def test_silos(seat: Seat, word: str, firing: int) -> None:
    here = at_defcon_1(seat)
    fired = step(here, silos=word, mirv="never")
    assert len({params["id"] for type, params, state in fired if type == "silo" and state == "launch"}) == firing


@pytest.mark.parametrize("word, fires", [("fire_everything", True), ("keep_defending", False)])     # Otherwise the match could go on for ever
def test_ending(seat: Seat, word: str, fires: bool) -> None:
    here = at_defcon_1(seat)
    here.board.status.victory_timer = 2000.0
    assert any(type == "silo" for type, _, _ in step(here, ending=word)) is fires


def test_units_that_somebody_else_ordered_are_left_alone(seat: Seat) -> None:
    here = at_defcon_1(seat)
    mine, now = here.board.units("sub")[0], here.board.time
    pilot = Autopilot(here.tools, seed=1, doctrine=Doctrine(release="hold", fighters="stay"))
    pilot.step()
    here.tools.touched[mine.id] = now                       # What the toolbox notes when a model gives an order
    pilot.doctrine = Doctrine(fighters="stay")
    pilot._next.clear()
    pilot.step()
    guns = {order["params"]["id"] for method, params in here.world.orders() if method == "batch" for order in params["orders"]}
    assert guns and mine.id not in guns


def test_who_takes_over_takes_everything(seat: Seat) -> None:
    """Orders from before the autopilot got the controls do not bind it."""
    here = at_defcon_1(seat)
    for sub in here.board.units("sub"):
        here.tools.touched[sub.id] = here.board.time
    assert step(here)


@pytest.mark.parametrize("field", ["submarines", "fleets"])
def test_ships_go_where_the_orders_say(seat: Seat, field: str) -> None:
    here = seat("match", "defcon4_sailing", obliging=True)
    types = {"sub"} if field == "submarines" else {"battleship", "carrier"}
    fleet, goals = next(fleet for fleet in here.board.state.fleets if {here.board.unit(id).type for id in fleet.units} <= types), {}
    here.client.can_move_fleet = lambda id, lon, lat: {"ok": not is_land(lon, lat), "eta": geo.distance(fleet.lon, fleet.lat, lon, lat) / geo.SUB_SPEED}     # The tape knows a few places only
    for word in ("home", "coasts") if field == "submarines" else ("home", "between", "coasts"):
        pilot = Autopilot(here.tools, seed=1, doctrine=Doctrine(**{field: word}))
        here.board.refresh()
        for other in here.board.state.fleets:                       # One alone, so that nobody shares anything with it
            other.moving = other.id != fleet.id
        pilot._sail()
        goals[word] = pilot._sent[fleet.id]

    def people_near(place: tuple[float, float], far: float) -> float:
        return sum(city.population for city in here.board.enemy_cities() if geo.distance(*place, city.lon, city.lat) < far)

    def to_home(word: str) -> float:
        return geo.distance(*goals[word], *pilot._home())

    def near_ours(word: str) -> float:
        """How far our people are from it, on average."""
        return sum(city.population * geo.distance(*goals[word], city.lon, city.lat) for city in here.board.my_cities()) / sum(city.population for city in here.board.my_cities())

    assert to_home("home") < to_home("coasts") and goals["home"] != goals["coasts"]
    if field == "submarines":
        assert near_ours("home") == min(map(near_ours, goals))
        places = [goals["coasts"], goals["home"], (fleet.lon, fleet.lat)]
        coasts, home, here_and_now = next(near for far in range(30, 180, 5) if any(near := [people_near(place, far) for place in places]))         # The enemy may be far away
        assert coasts > home and coasts >= here_and_now


def states(here: SimpleNamespace, state: str) -> set[int]:
    """The units that were ordered into this state."""
    single = [order["params"] for method, params in here.world.orders() if method == "batch" for order in params["orders"] if order["method"] == "set_state"]
    return {params["id"] for params in single + [params for method, params in here.world.orders() if method == "set_state"] if params["state"] == state}


def scattered(seat: Seat, word: str, people: bool = False) -> tuple[SimpleNamespace, Autopilot, list[tuple[float, float]]]:
    """Where all warships are sent with this order. `people`: the enemies are no computer players."""
    here = seat("match", "defcon4_sailing", obliging=True)
    for team in here.board.state.teams:
        team.kind = "human" if people and team.id != here.board.me else team.kind
    here.client.can_move_fleet = lambda id, lon, lat: {"ok": not is_land(lon, lat), "eta": 600.0}
    warships = [fleet.id for fleet in here.board.state.fleets if here.board.unit(fleet.units[0]).type != "sub"]
    pilot = Autopilot(here.tools, seed=1, doctrine=Doctrine(fleets=word))
    for _ in warships:
        here.board.refresh()
        for team in here.board.state.teams:
            team.kind = "human" if people and team.id != here.board.me else team.kind
        for fleet in here.board.state.fleets:
            fleet.moving = fleet.id not in warships or fleet.id in pilot._sent
        pilot._sail()
    return here, pilot, [pilot._sent[id] for id in warships]


@pytest.mark.parametrize("word", ["home", "between", "coasts"])
def test_warships_get_places_in_numbers_that_one_missile_cannot_share(seat: Seat, word: str) -> None:
    here, pilot, goals = scattered(seat, word)
    assert len(goals) >= 4 and all(geo.distance(*a, *b) > 2 for i, a in enumerate(goals) for b in goals[i + 1:])


def test_between_means_together_and_on_the_side_of_the_nearest_enemy(seat: Seat) -> None:
    """In a match against two enemies in the south one fleet was sent to the Greenland Sea and another alone to the Gulf of Guinea."""
    here, pilot, goals = scattered(seat, "between")
    home = pilot._home()
    enemy = min((pilot._centre(team) for team in here.board.enemies()), key=lambda centre: geo.distance(*home, *centre))
    middle = geo.between(*home, *enemy, 0.45)
    nearest = min(geo.distance(*point, *middle) for point in open_sea())
    assert all(geo.distance(*goal, *middle) < nearest + 15 for goal in goals), "around one place"


def test_home_means_where_the_submarines_of_computer_players_come_up(seat: Seat) -> None:
    """They wait for DEFCON 1 in the same few waters in nearly every match, and kill 40 million of us within five minutes."""
    here, pilot, goals = scattered(seat, "home")
    waters = sorted(pilot._waters(), key=lambda sea: -sea[2])
    assert waters and all(geo.distance(*sea[:2], *here_is) < 60 for sea in waters for here_is in [pilot._home()])
    assert waters[0][:2] in goals, "the likeliest first"
    assert len({goal for goal in goals if goal in {sea[:2] for sea in waters}}) >= min(len(goals), 3), "and not all of them to the same"


def test_home_means_near_our_people_if_nobody_knows_the_enemy(seat: Seat) -> None:
    def far(points: list[tuple[float, float]]) -> float:
        return sum(city.population * min(geo.distance(*point, city.lon, city.lat) for point in points) for city in cities) / sum(city.population for city in cities)
    here, pilot, goals = scattered(seat, "home", people=True)
    cities = here.board.my_cities()
    assert far(goals) < far(scattered(seat, "between")[2])


def test_carriers_listen_where_submarines_come_up(seat: Seat) -> None:
    here, pilot, goals = scattered(seat, "home")
    fleets = [fleet for fleet in here.board.state.fleets if fleet.id in pilot._hunters]
    assert fleets
    for fleet in fleets:
        fleet.lon, fleet.lat = pilot._sent[fleet.id]
    pilot._listen()
    carriers = {id for fleet in fleets for id in fleet.units if here.board.unit(id).type == "carrier"}
    assert carriers and states(here, "antisub") == carriers
    assert not carriers & {deck.id for deck in pilot._decks()}, "and send no aircraft meanwhile"
    pilot.doctrine = Doctrine(fleets="between")
    here.board.refresh()
    for carrier in here.board.units("carrier"):
        carrier.state = "antisub"
    pilot._listen()
    assert states(here, "fighters") == carriers


def test_every_ship_in_reach_gets_a_bomber_at_once(seat: Seat) -> None:
    """With one every half minute they reached the land bases after five minutes."""
    here = at_defcon_1(seat)
    base = here.board.units("airbase")[0]
    base.bombers, base.queue, base.state = 5, 0, "bombers"
    here.board.state.enemies = [Enemy(id=900 + n, type="battleship", team=1, lon=base.lon - 20 - n, lat=base.lat, visible=True) for n in range(3)]
    pilot = Autopilot(here.tools, seed=1, doctrine=Doctrine(release="hold", bombers="ships", fighters="stay"))
    pilot._hunt_ships()
    assert sorted(params["target"] for params in shots(here)) == [900, 901, 902]
    pilot._hunt_ships()
    assert len(shots(here)) == 3, "and the next one five minutes later"


def nobody_left(seat: Seat) -> SimpleNamespace:
    """The end is near, and all enemies are dead."""
    here = at_defcon_1(seat)
    here.board.status.victory_timer = 2000.0
    here.board.tracks.clear()
    here.board.state.enemies = []
    for city in here.board.state.cities:
        if city.team != here.board.me:
            city.population = 0
    return here


def test_at_the_end_silos_fire_at_empty_cities_by_position(seat: Seat) -> None:
    """The game refuses a city where nobody is left, and the match only ends when most missiles are gone."""
    here = nobody_left(seat)
    fired = [params for type, params, state in step(here, bombers="stay", doomsday="never") if type == "silo" and state == "launch"]
    assert len(fired) == 120 and all("target" not in params for params in fired)


def test_silos_whose_missiles_the_game_refuses_go_back_to_defence(seat: Seat) -> None:
    """In two of ten matches they stood ready to fire for up to an hour, fired nothing and did not defend."""
    here = nobody_left(seat)
    here.client.batch = lambda actions: [ApiError("no_target", "Nobody is left in Warsaw.") for _ in actions]
    pilot = Autopilot(here.tools, seed=1, doctrine=Doctrine(bombers="stay"))
    for _ in range(8):                                              # Three times with each of their magazines
        pilot._strike()
        here.board.refresh()
        here.tools.touched.clear()                                  # A minute later
    assert {silo.state for silo in here.board.units("silo")} == {"defend"}


def test_doomsday_missiles_at_once_are_all_out_at_once(seat: Seat) -> None:
    """2 of 60 were fired, and the slow missiles were ordered in the same silos, where they burned."""
    fired = step(at_defcon_1(seat), doomsday="at_once", silos="all_out")
    assert [state for type, _, state in fired if type == "silo"] == ["doomsday"] * 60


def test_new_orders_about_ships_send_them_somewhere_else(seat: Seat) -> None:
    here = seat("match", "defcon4_sailing", obliging=True)
    pilot = Autopilot(here.tools, seed=1)
    pilot._sent = {fleet.id: None for fleet in here.board.state.fleets}
    pilot.doctrine = Doctrine(silos="half")
    assert pilot._sent
    pilot.doctrine = Doctrine(silos="half", fleets="home")
    assert not pilot._sent


# ---------------------------------------------------------------------------------------------------------------------
# Orders that change while missiles wait in silos and submarines


@pytest.mark.parametrize("orders, silos_defend", [({"release": "hold"}, True), ({"spare": ["t1"]}, False), ({"silos": "defend"}, True)])
def test_new_orders_count_for_missiles_that_wait(seat: Seat, orders: dict[str, Any], silos_defend: bool) -> None:
    """A silo that was told to fire everything has ten minutes of work before it, and a commander who says "hold" means now."""
    here = at_defcon_1(seat)
    pilot = Autopilot(here.tools, seed=1, doctrine=Doctrine(silos="all_out", fighters="stay", bombers="stay"))
    guns = here.board.units("sub", "silo")
    for gun in guns:
        gun.state, gun.queue = "launch", 7
    pilot.doctrine = pilot.doctrine.changed(orders)
    done = pilot.step()
    told = here.world.orders()
    cleared = {order["params"]["id"] for method, params in told if method == "batch" for order in params["orders"] if order["method"] == "clear_orders"}
    assert cleared == {gun.id for gun in guns} and done[0].startswith("New orders: ") and not shots(here)
    defending = {params["id"] for method, params in told if method == "set_state" and params["state"] == "defend"}
    assert defending == ({silo.id for silo in here.board.units("silo")} if silos_defend else set())
    assert not any("New orders" in text for text in pilot.step()), "once"


@pytest.mark.parametrize("orders", [{"release": "at_once"}, {"first": ["t2"]}, {"silos": "all_out"}, {"fleets": "home"}])
def test_other_orders_leave_the_queues_alone(seat: Seat, orders: dict[str, Any]) -> None:
    here = at_defcon_1(seat)
    pilot = Autopilot(here.tools, seed=1, doctrine=Doctrine(release="when_attacked", fighters="stay"))
    pilot.doctrine = pilot.doctrine.changed(orders)
    pilot.step()
    assert not any(order["method"] == "clear_orders" for method, params in here.world.orders() if method == "batch" for order in params["orders"])


# ---------------------------------------------------------------------------------------------------------------------
# What the game refuses


def test_nobody_sails_away_who_was_just_told_to_fire(seat: Seat) -> None:
    """Rules that get the controls in the middle of a war have sent no fleet yet. In one step they ordered 98 MIRVs and sent the first fleet with 30 of them to a better sea. It dived, and they stayed on board."""
    here = seat("match", "defcon1_begins", obliging=True)
    here.client.can_move_fleet = lambda id, lon, lat: {"ok": True, "eta": 60.0}
    pilot = Autopilot(here.tools, seed=1)
    fired: set[int] = set()
    for _ in range(12):                                             # One fleet in every step
        pilot._next.clear()
        pilot.step()
        fired |= {params["id"] for params in shots(here) if here.board.unit(params["id"]).type == "sub"}
        here.board.refresh()
    sailed = {params["fleet"] for method, params in here.world.orders() if method == "move_fleet"}
    crews = {fleet.id: set(fleet.units) for fleet in here.board.state.fleets}
    assert len(fired) > 5 and sailed and not any(crews[fleet] & fired for fleet in sailed)


def test_a_fleet_that_was_refused_is_sent_again_and_keeps_nobody_waiting(seat: Seat) -> None:
    here = seat("match", "defcon4_sailing", obliging=True)
    fleets = here.board.state.fleets
    for fleet in fleets:
        fleet.moving = False
    here.client.can_move_fleet = lambda id, lon, lat: {"ok": not is_land(lon, lat), "eta": 600.0}
    pilot = Autopilot(here.tools, seed=1)
    sent: list[int] = []
    refused = fleets[0].id
    left = [3]                                                      # The match stands still for as many orders to this fleet

    def order(units: list[str], action: str, to: str) -> SimpleNamespace:
        id = int(units[0][1:])
        if id == refused and left[0]:
            left[0] -= 1
            raise ToolFailure("The match is paused.")
        sent.append(id)
        return SimpleNamespace(text="sails")

    here.tools.order = order
    for _ in range(len(fleets) + 3):
        try:
            pilot._sail()
        except ToolFailure:
            pass
    assert sorted(sent) == sorted(fleet.id for fleet in fleets) and sent[-1] == refused, "it comes last, but it comes"


def test_a_fleet_that_can_never_sail_is_given_up(seat: Seat) -> None:
    here = seat("match", "defcon4_sailing", obliging=True)
    here.board.state.fleets = here.board.state.fleets[:1]
    here.board.state.fleets[0].moving = False
    here.client.can_move_fleet = lambda id, lon, lat: {"ok": not is_land(lon, lat), "eta": 600.0}
    pilot = Autopilot(here.tools, seed=1)
    asked = []

    def order(*_: Any, **__: Any) -> SimpleNamespace:
        asked.append(1)
        raise ToolFailure("It cannot go there.")

    here.tools.order = order
    for _ in range(12):
        pilot._due("sail", 0, pilot._sail)
    assert len(asked) == 5


def test_scouts_begin_again_when_everything_in_their_reach_was_looked_at(seat: Seat) -> None:
    """Most cities of an enemy lie out of reach. Nobody waits until those have been seen."""
    here, pilot = looking(seat, fighters="scout")
    for base in here.board.units("airbase", "carrier"):
        base.state, base.fighters, base.queue = "fighters", 5, 0
    reach = {place.id for place in pilot._places() if any(geo.distance(base.lon, base.lat, place.lon, place.lat) < 44 for base in pilot._bases("fighters"))}
    if not reach:
        pytest.skip(NOTHING_IN_REACH)
    assert reach < {place.id for place in pilot._places()}
    pilot._looked |= reach | {here.board.state.enemies[0].id}       # Fighters were sent at that one, too
    here.board.refresh = lambda: here.board.status
    assert pilot._scout() is not None and here.board.state.enemies[0].id in pilot._looked


# ---------------------------------------------------------------------------------------------------------------------
# Silos that nobody has seen


def looking(seat: Seat, **orders: Any) -> tuple[SimpleNamespace, Autopilot]:
    """DEFCON 1 begins, and the autopilot has looked round."""
    here = at_defcon_1(seat)
    pilot = Autopilot(here.tools, seed=1, doctrine=Doctrine(**{"fighters": "stay", "bombers": "stay", **orders}))
    pilot._look_for_silos()
    return here, pilot


def test_places_are_only_where_we_have_not_looked(seat: Seat) -> None:
    here, pilot = looking(seat)
    places, eyes = pilot._places(), [unit for unit in here.board.units() if unit.radar]
    assert places and {place.team for place in places} <= {team.id for team in here.board.enemies() if team.kind == "cpu"}
    for place in places:
        assert all(geo.distance(place.lon, place.lat, unit.lon, unit.lat) >= unit.radar - BLAST for unit in eyes), "we would have seen a silo there"
        assert all(geo.distance(place.lon, place.lat, silo.lon, silo.lat) > 5 for silo in here.board.state.enemies if silo.type == "silo" and silo.team == place.team)


def test_there_are_no_places_left_once_all_six_silos_of_a_team_were_seen(seat: Seat) -> None:
    here, pilot = looking(seat)
    team = pilot._places()[0].team
    for index in range(6):
        pilot._silos[1000 + index] = Enemy(id=1000 + index, type="silo", team=team, lon=0.0, lat=-80.0)
    assert team not in {place.team for place in pilot._places()}


def test_we_know_nothing_of_the_habits_of_people(seat: Seat) -> None:
    here, pilot = looking(seat)
    for team in here.board.state.teams:
        team.kind = "remote"
    assert pilot._places() == []


def test_missiles_go_where_unseen_silos_probably_stand_and_each_place_gets_its_share_once(seat: Seat) -> None:
    here, pilot = looking(seat)
    pilot.step()
    blind = [(params["lon"], params["lat"]) for params in shots(here) if "target" not in params]
    places = {(place.lon, place.lat) for place in pilot._places()}
    assert blind and set(blind) <= places and sum(pilot._blind.values()) == len(blind)
    before = len(shots(here))
    here.board.state.time += 3000                                   # All of it came down long ago, and nobody has told us whether it hit anything
    later = Counter((params["lon"], params["lat"]) for params in shots(here)[before:] if "target" not in params)
    pilot.step()
    assert all(count <= 5 for count in (Counter(blind) + later).values())


def test_nobody_fires_blindly_at_a_team_that_is_spared(seat: Seat) -> None:
    here, pilot = looking(seat, spare=["t1", "t2"])
    assert pilot._places() == []


def test_scouts_fly_where_silos_probably_stand(seat: Seat) -> None:
    here, pilot = looking(seat, fighters="scout")
    for base in here.board.units("airbase", "carrier"):
        base.state, base.fighters, base.queue = "fighters", 5, 0
    if pilot._scout() is None:
        pytest.skip(NOTHING_IN_REACH)
    goal = shots(here)[-1]
    assert any(geo.distance(goal["lon"], goal["lat"], place.lon, place.lat) < 0.1 for place in pilot._places())
    assert pilot._looked & {place.id for place in pilot._places()}


# ---------------------------------------------------------------------------------------------------------------------
# The dead hand. No two matches are the same: when our land was hit for the first time, and by whom, is read from the tape


@functools.lru_cache(maxsize=None)
def hits(until: str) -> list[tuple[float, int | None, int]]:
    """The nuclear weapons of others that had hit our land at a moment of the match: when, whose they were, and how many people died. What is one, test_blasts.py sees to."""
    board = Board(RecordedClient(World.at("match", until)))
    board.refresh()
    return [(event.time, event.data.get("by"), int(event.data.get("deaths") or 0)) for event in board.events
            if (event.event == "city_hit" and event.data["team"] == board.me or event.event == "lost" and event.data.get("type") in BUILDINGS) and event.data.get("by") != board.me and board.nuclear(event)]


FIRST_HIT = hits("defcon1_cities_hit")[0][0]


def guilty(until: str = "defcon1_cities_hit") -> list[int]:
    """Who has hit us by then: first who has killed most."""
    harm: Counter[int] = Counter()
    for _, by, deaths in hits(until):
        if by is not None:
            harm[by] += 1 + deaths
    return [team for team, _ in harm.most_common()]


def named(teams: list[int], between: str = ", then ") -> str:
    return between.join(f"t{team} Player {team}" for team in teams)


def nobody_there(seat: Seat, moment: str = "defcon1_cities_hit", storm: bool = False, **orders: Any) -> tuple[SimpleNamespace, Autopilot]:
    """`storm`: the foreign missiles that were in the air at this moment are still there."""
    here = at_defcon_1(seat, moment)
    if not storm:
        here.board.tracks.clear()
    if moment == "defcon1_cities_hit":                  # Nobody knows how long after the first hit this was
        here.board.state.time = min(here.board.time, FIRST_HIT + DEAD_HAND_AFTER - 10)
    pilot = Autopilot(here.tools, seed=1, doctrine=Doctrine(**{"release": "hold", "fighters": "stay", "bombers": "stay", "dead_hand": "armed", **orders}))
    pilot.step()
    return here, pilot


def later(here: SimpleNamespace, pilot: Autopilot, time: float) -> list[str]:
    """The same board, some time later, and what is done then. Nothing is in the air."""
    here.board.state.time = time
    pilot._last_step = time - 10                        # As if it had been asked all the while
    return pilot.step()


def targets(here: SimpleNamespace) -> list[Any]:
    """The cities and buildings that something was fired at. What goes at mere places is left out."""
    return [here.board.city(params["target"]) or here.board.enemy(params["target"]) for params in shots(here) if "target" in params]


def test_the_dead_hand_strikes_when_nobody_has_spoken_for_five_minutes(seat: Seat) -> None:
    here, pilot = nobody_there(seat)
    assert pilot.dead_hand_at == FIRST_HIT + DEAD_HAND_AFTER
    assert later(here, pilot, FIRST_HIT + DEAD_HAND_AFTER - 1) == [] and targets(here) == [] and pilot.dead_hand_fired is None
    done = later(here, pilot, FIRST_HIT + DEAD_HAND_AFTER + 1)
    assert done[0].startswith("DEAD HAND: nothing heard from the commander in this match, and ") and f"Everything goes at {named(guilty())}." in done[0]
    assert pilot.dead_hand_fired == FIRST_HIT + DEAD_HAND_AFTER + 1 and pilot.dead_hand_at is None
    assert targets(here) and {thing.team for thing in targets(here)} <= set(guilty()), "who has done us nothing yet is not touched"


def test_a_seat_in_which_nobody_plays_by_the_rules_can_ask_whether_it_is_due(seat: Seat) -> None:
    here = at_defcon_1(seat, "defcon1_cities_hit")
    here.board.state.time = min(here.board.time, FIRST_HIT + DEAD_HAND_AFTER - 10)
    pilot = Autopilot(here.tools, seed=1, doctrine=Doctrine(release="hold", fighters="stay", dead_hand="armed"))        # Mode `reflexes`: `step` is never called
    assert not pilot.dead_hand_due() and pilot.dead_hand_at == FIRST_HIT + DEAD_HAND_AFTER
    here.board.state.time = FIRST_HIT + DEAD_HAND_AFTER + 1
    assert pilot.dead_hand_due() and pilot.dead_hand_due(), "asking changes nothing"
    assert here.world.orders() == []
    assert pilot.step()[0].startswith("DEAD HAND") and not pilot.dead_hand_due() and targets(here)


def test_after_the_dead_hand_the_orders_say_what_it_did(seat: Seat) -> None:
    foes = guilty()
    here, pilot = nobody_there(seat, spare=[f"t{foes[0]}"])
    later(here, pilot, FIRST_HIT + DEAD_HAND_AFTER + 1)
    orders = pilot.doctrine
    assert (orders.release, orders.silos, orders.mirv, orders.doomsday, orders.ending) == ("at_once", "all_out", "at_once", "at_once", "fire_everything")
    assert orders.first == [f"t{team}" for team in foes], "nobody who has hit us is spared, whatever was said before"
    assert orders.spare == [f"t{team}" for team in (1, 2) if team not in foes]
    said = [params["text"] for method, params in here.world.orders() if method == "chat"]
    assert len(said) == 1 and said[0].startswith("Dead hand: our land was hit") and said[0].endswith(f"on its way to {' and '.join(f'Player {team}' for team in foes)}.")
    pilot.doctrine = Doctrine(release="hold")                   # The commander is back and has it stopped
    assert not any("DEAD HAND" in text for text in later(here, pilot, FIRST_HIT + 3 * DEAD_HAND_AFTER)), "once in a match"


def test_a_commander_who_is_heard_after_the_strike_has_his_own_orders_again(seat: Seat) -> None:
    """The model's "Do not fire yet" came 18 seconds after the hand had struck, and nothing could take the strike back."""
    here, pilot = nobody_there(seat, first=["t1"])
    assert pilot.back() == [], "nothing happens while the hand has not struck"
    before, struck = pilot.doctrine, FIRST_HIT + DEAD_HAND_AFTER + 1
    later(here, pilot, struck)
    ordered = len([params for params in shots(here) if here.board.unit(params["id"]).type in ("sub", "silo")])
    for gun in here.board.units("sub", "silo"):                     # Most of it still waits
        gun.queue = 5 if gun.state in ("launch", "mirv", "doomsday") else 0
    waiting = sum(gun.queue for gun in here.board.units("sub", "silo"))
    here.board.state.time = struck + 30
    said = pilot.back()
    done, stopped = said                                            # Both have the words "dead hand", by which a commander's staff finds them
    left = f"{ordered - waiting} missiles have left since then and cannot be called back." if ordered > waiting else "No missile has left since then."
    assert done == f"At {clock(struck)} the dead hand struck in your place, at {named(guilty(), ' and ')}. {left}"
    taken = re.fullmatch(r"The dead hand's strike is stopped. New orders: (\d+) missiles that waited in \d+ units taken back, \d silos? back to defence, \d+ bombers turned round. "
                         r"Your own orders are in force again. Nuclear weapons: not until this order is changed. release=at_once lets the strike go on. "
                         r"The dead hand is armed and counts 5 minutes from now.", stopped)
    assert taken and int(taken[1]) >= waiting, "those of bombers that had not started are among them"
    assert pilot.doctrine == before and pilot.dead_hand_fired is None and pilot.dead_hand_at == struck + 30 + DEAD_HAND_AFTER
    for gun in here.board.units("sub", "silo"):
        gun.queue = 0
    given = len(shots(here))
    for minute in range(1, 5):
        later(here, pilot, struck + 30 + 60 * minute)
    assert len(shots(here)) == given, "not one attack order after that"
    assert later(here, pilot, struck + 31 + DEAD_HAND_AFTER)[0].startswith("DEAD HAND: nothing heard from the commander for 5 minutes"), "but the hand counts again"
    assert pilot.back() and pilot.back() == [], "once for each strike"


def test_before_defcon_1_nothing_has_left_yet_and_he_is_told_so(seat: Seat) -> None:
    """The model of that match read "At 00:25:20 the dead hand fired in your place" and thought that all was over. It was not: nothing could leave for four more minutes."""
    here, pilot = nobody_there(seat)
    here.board.state.defcon = 2
    here.board.state.units = [unit for unit in here.board.state.units if unit.type not in ("bomber", "airbase", "carrier")]
    for gun in here.board.units("sub", "silo"):
        gun.state, gun.queue = "defend" if gun.type == "silo" else "passive", 0
    later(here, pilot, FIRST_HIT + DEAD_HAND_AFTER + 1)
    done, stopped = pilot.back()
    assert "No missile has left yet, because none may before 00:30:00." in done
    assert stopped.startswith("The dead hand's strike is stopped, and nothing waited to be fired.")


def test_what_his_own_orders_allow_is_fired_all_the_same(seat: Seat) -> None:
    here, pilot = nobody_there(seat, release="at_once", silos="all_out", doomsday="at_once")
    later(here, pilot, FIRST_HIT + DEAD_HAND_AFTER + 1)
    for gun in here.board.units("sub"):
        gun.queue = 5
    said = pilot.back()
    assert said[1].startswith("What the dead hand ordered and your own orders allow is fired all the same.") and "release=at_once" not in said[1]
    assert not any(order["method"] == "clear_orders" for method, params in here.world.orders() if method == "batch" for order in params["orders"])


def test_silos_defend_first_while_many_missiles_come_in(seat: Seat) -> None:
    """With 61 missiles in the air towards us, silos that all turn to fire would let every one of them through."""
    here, pilot = nobody_there(seat, storm=True)
    if not pilot._much_incoming():
        pytest.skip("in this match only a few missiles were in the air at that moment")
    done = later(here, pilot, FIRST_HIT + DEAD_HAND_AFTER + 1)
    assert done[0].endswith("The silos defend until fewer missiles come in, and fire then.")
    assert (pilot.doctrine.silos, pilot.doctrine.doomsday) == ("defend", "reserve") and not any(here.board.unit(params["id"]).type == "silo" for params in shots(here)) and shots(here)
    here.board.tracks.clear()
    later(here, pilot, FIRST_HIT + DEAD_HAND_AFTER + 60)
    assert {silo.id for silo in here.board.units("silo")} & {params["id"] for params in shots(here)}, "the sky is clear, and those that have anything left fire it"


def test_a_commander_who_is_back_is_obeyed(seat: Seat) -> None:
    """The dead hand keeps nothing back, but only as long as nobody says anything else."""
    here, pilot = nobody_there(seat)
    later(here, pilot, FIRST_HIT + DEAD_HAND_AFTER + 1)
    assert {here.board.unit(params["id"]).type for params in shots(here)} >= {"sub", "silo"}
    pilot.doctrine = pilot.doctrine.changed({"silos": "defend", "doomsday": "never", "ending": "keep_defending", "bombers": "stay"})
    for gun in here.board.units("sub", "silo"):
        gun.queue = 0
    before = len(shots(here))
    for minutes in (1, 2):
        later(here, pilot, FIRST_HIT + DEAD_HAND_AFTER + 60 * minutes)
    assert not any(here.board.unit(params["id"]).type == "silo" for params in shots(here)[before:])


def test_the_dead_hand_goes_first_at_who_killed_most(seat: Seat) -> None:
    here, pilot = nobody_there(seat, "defcon1_late", dead_hand="off")
    pilot.doctrine, pilot.heard = Doctrine(release="hold", dead_hand="armed"), None
    done = later(here, pilot, here.board.time)
    foes = guilty("defcon1_late")
    assert f"Everything goes at {named(foes)}." in done[0]
    assert pilot.doctrine.first == [f"t{team}" for team in foes] and pilot.doctrine.spare == [f"t{team}" for team in (1, 2) if team not in foes]


def test_the_dead_hand_reaches_every_team_that_has_hit_us(seat: Seat) -> None:
    """In a live match 335 of 335 orders at cities went to Africa, and its own sentence said "Everything goes at t1, then t2"."""
    here, pilot = nobody_there(seat, "defcon1_late", dead_hand="off")
    pilot.doctrine, pilot.heard = Doctrine(release="hold", dead_hand="armed"), None
    later(here, pilot, here.board.time)
    assert pilot.doctrine.first == ["t1", "t2"]
    teams = Counter(aim_of(here, params).team for params in shots(here))
    assert set(teams) == {1, 2} and min(teams.values()) > 20
    assert aim_of(here, shots(here)[0]).team == 1, "but the one who killed most comes first"


def test_a_word_from_the_commander_stops_the_clock(seat: Seat) -> None:
    here, pilot = nobody_there(seat)
    pilot.heard = FIRST_HIT + 200
    assert later(here, pilot, FIRST_HIT + 200 + DEAD_HAND_AFTER - 1) == [] and pilot.dead_hand_at == FIRST_HIT + 200 + DEAD_HAND_AFTER
    done = later(here, pilot, FIRST_HIT + 200 + DEAD_HAND_AFTER + 1)
    assert done[0].startswith("DEAD HAND: nothing heard from the commander for 5 minutes")


def test_whoever_arms_the_dead_hand_is_there(seat: Seat) -> None:
    here, pilot = nobody_there(seat, dead_hand="off")
    here.board.state.time = FIRST_HIT + 1000
    pilot.doctrine = pilot.doctrine.changed({"dead_hand": "armed"})
    assert pilot.dead_hand_at == FIRST_HIT + 1000 + DEAD_HAND_AFTER


def test_a_dead_hand_that_is_off_never_strikes(seat: Seat) -> None:
    here, pilot = nobody_there(seat, dead_hand="off")
    assert later(here, pilot, FIRST_HIT + 5000) == [] and targets(here) == [] and pilot.dead_hand_at is None


def test_nothing_strikes_while_our_land_is_whole(seat: Seat) -> None:
    here, pilot = nobody_there(seat, "defcon1_begins")          # No missile of theirs can have come down by then
    here.board.events.append(Event("lost", 10**6, here.board.time, {"type": "radar", "lon": 0.0, "lat": 50.0, "by": here.board.me}))         # Our own missile, on our own radar
    assert pilot.dead_hand_at is None and later(here, pilot, 5000.0) == [] and pilot.dead_hand_at is None


def test_a_silo_that_was_only_damaged_starts_the_clock(seat: Seat) -> None:
    here, pilot = nobody_there(seat, "defcon1_begins")
    silo = here.board.units("silo")[0].id
    for time, nuclear in ((2050.0, False), (2060.0, None)):         # Something was shot down above it, or nobody can tell
        here.board.struck.append(Struck(time, silo, by=1, nuclear=nuclear))
        later(here, pilot, time + 10)
        assert pilot.dead_hand_at is None
    here.board.struck.append(Struck(2100.0, silo, by=2, nuclear=True))
    later(here, pilot, 2110.0)
    assert pilot.dead_hand_at == 2100.0 + DEAD_HAND_AFTER
    assert "Everything goes at t2 Player 2." in later(here, pilot, 2100.0 + DEAD_HAND_AFTER + 1)[0]


@pytest.mark.parametrize("case", [case for case in CASES if "perimeter" in case["from"]], ids=lambda case: case["city"]["name"])
def test_wrecks_that_fall_on_a_city_do_not_wake_the_dead_hand(case: dict[str, Any]) -> None:
    """A small model held its fire and armed the hand. In DEFCON 2 its own guns shot down a fighter near Nizhny Novgorod, and five minutes later everything was ordered at everybody."""
    game = Game(case["events"], case["city"] | {"team": 0}, case["defcon"])
    board = board_of(game)
    pilot = Autopilot(Toolbox(board), doctrine=Doctrine(release="hold", dead_hand="armed"))
    hit = hit_of(case)
    assert any(event.seq == hit.seq for event in board.events) and not pilot.dead_hand_due() and pilot.dead_hand_at is None
    board.events.append(Event("city_hit", 10**6, hit.time + 60, hit.data | {"team": 0, "deaths": hit.data["left"] // 2, "left": hit.data["left"] // 2}))
    pilot.dead_hand_due()
    assert pilot.dead_hand_at == hit.time + 60 + DEAD_HAND_AFTER, "half of a city is dead: that was one"


def test_what_the_board_cannot_tell_at_once_is_asked_again(seat: Seat) -> None:
    here, pilot = nobody_there(seat, "defcon1_begins")
    city, answers = here.board.my_cities()[0], [None, None, True]
    here.board.nuclear = lambda event: answers.pop(0)
    here.board.events.append(Event("city_hit", 10**6, 2100.0, {"id": city.id, "team": here.board.me, "by": None, "deaths": 100_000, "left": 7_000_000}))
    for time in (2101.0, 2102.0):
        later(here, pilot, time)
        assert pilot.dead_hand_at is None
    later(here, pilot, 2103.0)
    assert pilot.dead_hand_at == 2100.0 + DEAD_HAND_AFTER and answers == []


def test_if_nobody_knows_who_it_was_it_goes_at_everybody_who_is_not_spared(seat: Seat) -> None:
    here, pilot = nobody_there(seat, "defcon1_begins", spare=["t1"])
    city = here.board.my_cities()[0]
    here.board.events.append(Event("city_hit", 10**6, 2100.0, {"id": city.id, "team": here.board.me, "by": None, "deaths": 3_600_000, "left": 3_800_000}))
    later(here, pilot, 2100.0)
    done = later(here, pilot, 2100.0 + DEAD_HAND_AFTER + 1)
    assert "Everything goes at all enemies." in done[0] and {thing.team for thing in targets(here)} == {2}


def test_the_moment_at_which_the_dead_hand_counts(seat: Seat) -> None:
    here, pilot = nobody_there(seat)
    here.board.state.time = FIRST_HIT + 100
    found = moment(here.board, (), pilot.dead_hand_at)
    assert found is not None and found.name == "dead_hand_counts" and "fires in 200 s unless you speak" in found.why
    again = moment(here.board, ("dead_hand_counts",), pilot.dead_hand_at)
    assert again is None or again.name != "dead_hand_counts"


def test_what_a_moment_says_of_the_first_exchange_is_true(seat: Seat) -> None:
    board = seat("match", "defcon1_late").board
    found = moment(board, [f"silos_fire_t{team.id}" for team in board.state.teams] + ["victory_timer"])
    assert found is not None and found.name == "first_exchange_over"
    hit = {event.data["id"]: event.data["team"] for event in board.events if event.event == "city_hit"}
    assert f"minutes after the first missile, {len(hit)} cities are hit, {sum(team == board.me for team in hit.values())} of them ours." in found.why
    assert f"we {board.state.me.population / 1e6:.0f}M, " + ", ".join(f"t{team.id} {team.name} {team.population / 1e6:.0f}M" for team in board.state.teams) in found.why


# ---------------------------------------------------------------------------------------------------------------------
# A commander with units in his own hands


def ordered_by_hand(here: SimpleNamespace, pilot: Autopilot, *units: Any) -> None:
    """He gives these an order between two steps of the rules."""
    for unit in units:
        here.tools.touched[unit.id] = here.board.time


def test_the_silos_in_his_hand_belong_to_the_half_that_fires(seat: Seat) -> None:
    """He fired three of six, the rules took the other three for their half, and for a minute nobody defended."""
    here = at_defcon_1(seat)
    pilot = Autopilot(here.tools, seed=1, doctrine=Doctrine(silos="half", fighters="stay", bombers="stay"))
    pilot._last_step, pilot._at_war = here.board.time - 5, True
    his = here.board.units("silo")[:2]
    for silo in his:
        silo.state, silo.queue = "launch", 5
    ordered_by_hand(here, pilot, *his)
    pilot.step()
    used = {params["id"] for params in shots(here) if here.board.unit(params["id"]).type == "silo"}
    assert len(used) == 1 and not used & {silo.id for silo in his}


def test_a_unit_is_ours_again_when_its_work_is_done(seat: Seat) -> None:
    here = at_defcon_1(seat)
    pilot = Autopilot(here.tools, seed=1, doctrine=Doctrine(release="hold", fighters="stay", bombers="stay"))
    pilot.step()
    sub, silo = here.board.units("sub")[0], here.board.units("silo")[0]
    here.board.fleet(sub.fleet).moving = False
    pilot._sent = {fleet.id: (0.0, 0.0) for fleet in here.board.state.fleets}       # All are where they should be
    ordered_by_hand(here, pilot, sub, silo)

    def ours(after: float) -> tuple[bool, bool]:
        here.board.state.time = pilot._last_step + after
        pilot.step()
        free = {unit.id for unit in pilot._free("sub", "silo")}
        return sub.id in free, silo.id in free

    sub.queue = 4
    assert ours(10) == (False, False)
    sub.queue = 0
    assert ours(10) == (True, False), "the salvo is fired. The silo was only told to change its state, and stays as he wants it"
    assert ours(150) == ours(150) == ours(150) == (True, False) and ours(160) == (True, True), "for ten minutes at the most"


def test_submarines_that_he_has_sent_on_their_way_fire_with_the_others(seat: Seat) -> None:
    """One order to sail, five minutes before DEFCON 1, would have kept 80 missiles silent for the first five minutes of the war."""
    here = at_defcon_1(seat)
    here.board.state.defcon = 2
    pilot = Autopilot(here.tools, seed=1, doctrine=Doctrine(fighters="stay", bombers="stay"))
    pilot.step()
    ordered_by_hand(here, pilot, *here.board.units("sub"))
    here.board.state.time += 10
    pilot.step()
    assert pilot._free("sub") == []
    here.board.state.defcon = 1
    here.board.state.time += 10
    pilot.step()
    assert {here.board.unit(params["id"]).type for params in shots(here)} == {"sub"}


def test_new_orders_turn_fleets_round_that_are_under_way(seat: Seat) -> None:
    here = seat("match", "defcon4_sailing", obliging=True)
    here.client.can_move_fleet = lambda id, lon, lat: {"ok": not is_land(lon, lat), "eta": 600.0}
    pilot = Autopilot(here.tools, seed=1, doctrine=Doctrine(fleets="coasts"))
    warships = {fleet.id for fleet in here.board.state.fleets if here.board.unit(fleet.units[0]).type != "sub"}
    pilot._sent = {fleet.id: (0.0, 0.0) for fleet in here.board.state.fleets}
    pilot._diving = {fleet.id for fleet in here.board.state.fleets} - warships
    pilot.doctrine = pilot.doctrine.changed({"fleets": "home"})
    for _ in range(len(here.board.state.fleets) + 1):
        pilot._sail()
    assert {params["fleet"] for method, params in here.world.orders() if method == "move_fleet"} == warships, "and the submarines go on"


def test_the_rules_wait_with_building_for_a_commander(seat: Seat) -> None:
    here = seat("match", "defcon5_empty", obliging=True)
    here.board.status.speed = 20
    found = moment(here.board)
    assert found is not None and found.name == "before_placing" and "t1 Player 1 " in found.why and found.orders == ("first", "spare", "submarines", "fleets")
    assert (after := moment(here.board, ["before_placing"])) is None or after.name != "start", "the same question is not asked twice"
    pilot = Autopilot(here.tools, seed=1)
    pilot.commanded = True
    assert pilot.step() == [] and here.world.orders() == []
    pilot.heard = here.board.time
    pilot._next.clear()
    assert "Placed" in pilot.step()[0]
    silent = Autopilot(here.tools, seed=1)
    silent.commanded = True
    here.board.state.time = PATIENCE + 1
    assert silent.step(), "but not for ever"


def test_airbases_stand_towards_whom_the_commander_names_first(seat: Seat) -> None:
    here = seat("match", "defcon5_empty", obliging=True)
    asked: list[tuple[str, Any]] = []
    here.tools.place = lambda what, count, near=None, ships=None: asked.append((what, near)) or SimpleNamespace(text="Placed.")
    here.board.state.me.units_left = {"airbase": 4}
    team = here.board.enemies()[1]
    for orders in (Doctrine(), Doctrine(first=[f"t{team.id}"])):
        Autopilot(here.tools, seed=1, doctrine=orders).build_something()
    assert asked[0] == ("airbase", None) and asked[1][1].startswith("towards ")
    lon, lat = map(float, asked[1][1].removeprefix("towards ").split(","))
    assert geo.distance(lon, lat, *Autopilot(here.tools)._centre(team)) < 0.2


def test_scouts_are_shared_out_between_the_enemies(seat: Seat) -> None:
    here, pilot = looking(seat, fighters="scout")
    for base in here.board.units("airbase", "carrier"):
        base.state, base.fighters, base.queue = "fighters", 9, 0
    here.board.refresh = lambda: here.board.status
    in_reach = {place.team for place in pilot._places() if any(geo.distance(base.lon, base.lat, place.lon, place.lat) < 44 for base in pilot._bases("fighters"))}
    if len(in_reach) < 2:
        pytest.skip(NOTHING_IN_REACH)
    pilot._scout()
    pilot._scout()
    assert pilot._scouted == dict.fromkeys(in_reach, 1)
