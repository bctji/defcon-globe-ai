"""The autopilot does what the doctrine says, on the boards of a real match. Every order is accepted here, and all that comes of it is that units change
their state."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Callable

import pytest

from defcon_ai import geo
from defcon_ai.autopilot import Autopilot
from defcon_ai.board import Launch, ref
from defcon_ai.doctrine import DEAD_HAND_AFTER, Doctrine, moment

Seat = Callable[..., SimpleNamespace]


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
        target = here.board.city(shot["target"]) or here.board.enemy(shot["target"])
        assert target is not None and target.team in foes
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
    aims = [params["target"] for type, params, _ in step(here, first=[f"t{team}"], mirv="never") if type == "sub"]
    owners = [(here.board.city(aim) or here.board.enemy(aim)).team for aim in aims]
    assert owners.count(team) > 25 and set(owners[:20]) == {team}


def test_a_city_that_is_named_gets_most(seat: Seat) -> None:
    here = at_defcon_1(seat)
    small = min((city for city in here.board.enemy_cities() if city.population > 1_500_000), key=lambda city: city.population)
    aims = [params["target"] for _, params, _ in step(here, first=[ref("c", small.id)], mirv="never")]
    assert aims[:2] == [small.id, small.id] and aims.count(small.id) == 3, "until less than 0.3 million would be worth another one"


def test_nothing_is_fired_at_who_is_spared(seat: Seat) -> None:
    here = at_defcon_1(seat)
    team = here.board.enemies()[0].id
    city = max((city for city in here.board.enemy_cities() if city.team != team), key=lambda city: city.population)
    aims = {params["target"] for _, params, _ in step(here, spare=[f"t{team}", ref("c", city.id)], silos="all_out", doomsday="at_once")}
    assert aims and city.id not in aims
    assert all((here.board.city(aim) or here.board.enemy(aim)).team != team for aim in aims)


def test_nobody_is_left_when_everybody_is_spared(seat: Seat) -> None:
    here = at_defcon_1(seat)
    assert step(here, spare=[f"t{team.id}" for team in here.board.enemies()]) == []


@pytest.mark.parametrize("aim, silos_first", [("silos", True), ("cities", False)])
def test_aim(seat: Seat, aim: str, silos_first: bool) -> None:
    here = at_defcon_1(seat)
    silos = {enemy.id for enemy in here.board.state.enemies if enemy.type == "silo"}
    aims = [params["target"] for type, params, _ in step(here, aim=aim, mirv="never") if type == "sub"]
    assert (aims[0] in silos) is silos_first
    if silos_first:
        assert {silo: aims.count(silo) for silo in silos} == dict.fromkeys(silos, 5), "a silo takes five hits"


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
        here.board.state.units = [unit for unit in here.board.state.units if unit.type != "sub" or field == "mirv"]     # They would see to that silo first
        fired = [(params["target"], how) for _, params, how in step(here, **{field: word, other: "never"}) if how == state]
        assert bool(fired) is (word == "at_once" or word == "reserve" and firing)
        if word == "reserve" and firing:
            assert {aim for aim, _ in fired} == {silos[0].id}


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
    fleet = next(fleet for fleet in here.board.state.fleets if {here.board.unit(id).type for id in fleet.units} <= types)
    goals = {}
    for word in ("home", "coasts") if field == "submarines" else ("home", "between", "coasts"):
        pilot = Autopilot(here.tools, seed=1, doctrine=Doctrine(**{field: word}))
        goals[word] = pilot._sea_for(fleet, field == "submarines")
        assert goals[word] is not None and here.world.result("can_move_fleet", fleet=fleet.id, lon=goals[word].lon, lat=goals[word].lat)["ok"]

    def people_near(lon: float, lat: float) -> float:
        return sum(city.population for city in here.board.enemy_cities() if geo.distance(lon, lat, city.lon, city.lat) < 40)

    def to_home(word: str) -> float:
        return geo.distance(goals[word].lon, goals[word].lat, *pilot._home())

    assert to_home("home") == min(map(to_home, goals)) < to_home("coasts")
    assert people_near(goals["coasts"].lon, goals["coasts"].lat) > max(people_near(goals["home"].lon, goals["home"].lat), people_near(fleet.lon, fleet.lat))


def test_new_orders_about_ships_send_them_somewhere_else(seat: Seat) -> None:
    here = seat("match", "defcon4_sailing", obliging=True)
    pilot = Autopilot(here.tools, seed=1)
    pilot._sent = {fleet.id: None for fleet in here.board.state.fleets}
    pilot.doctrine = Doctrine(silos="half")
    assert pilot._sent
    pilot.doctrine = Doctrine(silos="half", fleets="home")
    assert not pilot._sent


# ---------------------------------------------------------------------------------------------------------------------
# The dead hand. On the tape the first missile hits a city of ours at 2023.5 s, and it is from t2. Later most of our dead are t1's

FIRST_HIT = 2023.5


def nobody_there(seat: Seat, moment: str = "defcon1_cities_hit", **orders: Any) -> tuple[SimpleNamespace, Autopilot]:
    here = at_defcon_1(seat, moment)
    pilot = Autopilot(here.tools, seed=1, doctrine=Doctrine(**{"release": "hold", "fighters": "stay", "bombers": "stay", "dead_hand": "armed", **orders}))
    pilot.step()
    return here, pilot


def later(here: SimpleNamespace, pilot: Autopilot, time: float) -> list[str]:
    """The same board, some time later, and what is done then."""
    here.board.state.time = time
    pilot._last_step = time - 10                        # As if it had been asked all the while
    return pilot.step()


def targets(here: SimpleNamespace) -> list[Any]:
    aims = [order["params"]["target"] for method, params in here.world.orders() if method == "batch" for order in params["orders"] if order["method"] == "attack"]
    return [here.board.city(aim) or here.board.enemy(aim) for aim in aims]


def test_the_dead_hand_strikes_when_nobody_has_spoken_for_five_minutes(seat: Seat) -> None:
    here, pilot = nobody_there(seat)
    assert pilot.dead_hand_at == FIRST_HIT + DEAD_HAND_AFTER
    assert later(here, pilot, FIRST_HIT + DEAD_HAND_AFTER - 1) == [] and targets(here) == [] and pilot.dead_hand_fired is None
    done = later(here, pilot, FIRST_HIT + DEAD_HAND_AFTER + 1)
    assert done[0].startswith("DEAD HAND: nothing heard from the commander in this match, and ") and "Everything goes at t2 Player 2." in done[0]
    assert pilot.dead_hand_fired == FIRST_HIT + DEAD_HAND_AFTER + 1 and pilot.dead_hand_at is None
    assert targets(here) and {thing.team for thing in targets(here)} == {2}, "the other one has done us nothing yet"


def test_a_seat_in_which_nobody_plays_by_the_rules_can_ask_whether_it_is_due(seat: Seat) -> None:
    here = at_defcon_1(seat, "defcon1_cities_hit")
    pilot = Autopilot(here.tools, seed=1, doctrine=Doctrine(release="hold", fighters="stay", dead_hand="armed"))        # Mode `reflexes`: `step` is never called
    assert not pilot.dead_hand_due() and pilot.dead_hand_at == FIRST_HIT + DEAD_HAND_AFTER
    here.board.state.time = FIRST_HIT + DEAD_HAND_AFTER + 1
    assert pilot.dead_hand_due() and pilot.dead_hand_due(), "asking changes nothing"
    assert here.world.orders() == []
    assert pilot.step()[0].startswith("DEAD HAND") and not pilot.dead_hand_due() and {thing.team for thing in targets(here)} == {2}


def test_after_the_dead_hand_the_orders_say_what_it_did(seat: Seat) -> None:
    here, pilot = nobody_there(seat, spare=["t2"])
    later(here, pilot, FIRST_HIT + DEAD_HAND_AFTER + 1)
    orders = pilot.doctrine
    assert (orders.release, orders.silos, orders.mirv, orders.doomsday, orders.ending) == ("at_once", "all_out", "at_once", "at_once", "fire_everything")
    assert orders.first == ["t2"] and orders.spare == ["t1"], "nobody who has hit us is spared, whatever was said before"
    said = [params["text"] for method, params in here.world.orders() if method == "chat"]
    assert len(said) == 1 and said[0].startswith("Dead hand: our land was hit") and said[0].endswith("on its way to Player 2.")
    pilot.doctrine = Doctrine(release="hold")                   # The commander is back and has it stopped
    assert not any("DEAD HAND" in text for text in later(here, pilot, FIRST_HIT + 3 * DEAD_HAND_AFTER)), "once in a match"


def test_the_dead_hand_goes_first_at_who_killed_most(seat: Seat) -> None:
    here, pilot = nobody_there(seat, "defcon1_late", dead_hand="off")
    pilot.doctrine, pilot.heard = Doctrine(release="hold", dead_hand="armed"), None
    done = later(here, pilot, here.board.time)
    assert "Everything goes at t1 Player 1, then t2 Player 2." in done[0] and pilot.doctrine.first == ["t1", "t2"] and pilot.doctrine.spare == []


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
    here, pilot = nobody_there(seat, "defcon1_incoming")        # One radar is gone by then, but that was a missile of our own
    assert pilot.dead_hand_at is None and later(here, pilot, 5000.0) == []


def test_a_silo_that_was_only_damaged_starts_the_clock(seat: Seat) -> None:
    here, pilot = nobody_there(seat, "defcon1_begins")
    here.board.units("silo")[0].life -= 10
    later(here, pilot, 2100.0)
    assert pilot.dead_hand_at == 2100.0 + DEAD_HAND_AFTER


def test_if_nobody_knows_who_it_was_it_goes_at_everybody_who_is_not_spared(seat: Seat) -> None:
    here, pilot = nobody_there(seat, "defcon1_begins", spare=["t1"])
    here.board.units("silo")[0].life -= 10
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
