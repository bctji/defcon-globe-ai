"""What only happens later in a match: aircraft at DEFCON 3, nuclear weapons at DEFCON 1, and the end. Several minutes of real time, so all of it is `slow`.

    DEFCON_TEST_SLOW=1 python -m pytest tests/live/test_contract_late.py

The two seats hold their fire, because units open fire by themselves on whatever they see. The tests of the first match run in the order of its clock.
"""

from __future__ import annotations

from typing import Iterator

import pytest

from defcon_ai import geo, launcher, toolbox
from defcon_ai.board import Board
from defcon_ai.client import GameClient
from defcon_ai.models import Unit
from defcon_ai.toolbox import Toolbox
from defcon_testkit import slow

from . import contract
from .contract import (an_event, drift_of_events, drift_of_units, eventually, guest_info, newest, nothing_drifted, own_unit, place_some,  # noqa: F401 - fixtures
                      raw_events, refused_with, run_until, to_idle, two_seats)

pytestmark = slow
Seats = tuple[GameClient, GameClient]


@pytest.fixture(scope="module")
def late(client_info: launcher.ClientInfo, guest_info: launcher.ClientInfo) -> Iterator[Seats]:  # noqa: F811
    """A match at DEFCON 3. We hold Europe with everything but its radar stations placed, the other side holds Russia. Both hold their fire."""
    with GameClient(port=client_info.port, name="west") as west, GameClient(port=guest_info.port, name="east") as east:
        two_seats(west, east)
        place_some(west, silos=2, radars=0, airbases=4, ships=("battleship", "carrier", "sub"))
        place_some(east, silos=1, radars=1, airbases=1, ships=())
        for client in (west, east):
            other = next(seat.id for seat in client.status().teams if seat.kind != "me")
            client.ceasefire(other)
        run_until((west, east), defcon=3, timeout=70.0)
        try:
            yield west, east
        finally:
            to_idle(east)
            to_idle(west)


def set_speed(seats: Seats, speed: int) -> None:
    for client in seats:
        client.set_speed(speed)
    eventually(lambda: seats[0].status().speed == speed, f"the match runs at speed {speed}")


def flying(client: GameClient, kind: str) -> list[Unit]:
    return [unit for unit in client.state("units").units if unit.type == kind]


def launch_one(seats: Seats, base: int, state: str, lon: float, lat: float) -> Unit:
    """Sends one aircraft from a base to a place and waits until it is in the air."""
    west, kind = seats[0], {"fighters": "fighter", "bombers": "bomber"}[state]
    before = {unit.id for unit in flying(west, kind)}
    if (own_unit(west, base) or {})["state"] != state:
        west.set_state(base, state)
    west.attack(base, lon=lon, lat=lat)
    set_speed(seats, 20)
    unit = eventually(lambda: next((unit for unit in flying(west, kind) if unit.id not in before), None), f"a {kind} is in the air", timeout=20.0)
    set_speed(seats, 1)
    return unit


def fly_on(seats: Seats, seconds: float) -> None:
    """Lets game time pass, so that an aircraft is far enough from its base not to land before we have looked."""
    set_speed(seats, 10)
    seats[0].wait(seconds=seconds)
    set_speed(seats, 1)


def airbases(client: GameClient) -> list[Unit]:
    return [unit for unit in client.state("units").units if unit.type == "airbase"]


# ---------------------------------------------------------------------------------------------------------------------
# DEFCON 3


def test_what_was_not_placed_is_lost(late: Seats) -> None:
    west, _ = late
    me = west.state("me").me
    assert me is not None and not any(me.units_left.values()), f"the tools say that whatever is left at DEFCON 3 is lost: {me and me.units_left}"
    refused_with(west, "none_left", "place", type="radar", lon=10, lat=50)
    refused_with(west, "none_left", "place_fleet", ships=["sub"], lon=-20, lat=50)


def test_the_times_that_set_state_answers_are_those_of_unit(late: Seats) -> None:
    west, _ = late
    for kind, state in (("sub", "active"), ("sub", "passive"), ("carrier", "antisub"), ("carrier", "fighters")):
        unit = contract.first_of(west, kind)["id"]
        answer = west.request("set_state", {"id": unit, "state": state})
        assert answer["ready_in"] == contract.UNIT_STATES[kind][state][1], f"{kind} to {state}: {answer}"
        eventually(lambda: (own_unit(west, unit) or {})["state"] == state, f"the {kind} is in state {state}")       # noqa: B023 - used at once


def test_a_fighter_and_where_it_can_land(late: Seats) -> None:
    west, _ = late
    base = airbases(west)[0]
    since = newest(west)
    fighter = launch_one(late, base.id, "fighters", base.lon + 9, base.lat)
    details = west.unit(fighter.id)
    nothing_drifted(drift_of_units([details.raw], "unit", details=True))
    assert {state.name: (state.range, state.prepare, state.reload, state.defcon) for state in details.states} == contract.UNIT_STATES["fighter"]
    assert fighter.speed == geo.FIGHTER_SPEED and (fighter.fuel or 0) > 43, f"a fresh fighter has fuel for 45 degrees: {fighter.fuel}"
    assert not raw_events(west, since, "idle"), "`idle` tells that no order waits any more. One that is carried out at once has never waited"

    carrier = next(unit for unit in west.state("units").units if unit.type == "carrier")
    assert carrier.fighters == 5, "a carrier has five fighters"
    assert "no room" in west.request("land", {"id": fighter.id, "target": carrier.id}).get("warning", ""), "and no room for a sixth"
    silo = contract.first_of(west, "silo")["id"]
    refused_with(west, "invalid_target", "land", id=fighter.id, target=silo)
    refused_with(west, "invalid_target", "attack", id=fighter.id, target=silo)
    assert "warning" in west.request("move", {"id": fighter.id, "lon": fighter.lon - 60, "lat": fighter.lat}), "a flight beyond its fuel comes with a warning"

    west.move(fighter.id, base.lon + 9, base.lat)
    fly_on(late, 25.0)
    west.land(fighter.id, base.id)
    eventually(lambda: (own_unit(west, fighter.id) or {}).get("landing") == base.id, "it is on its way home")
    set_speed(late, 20)
    arrived = an_event(west, since, "arrived", timeout=30.0, id=fighter.id)
    set_speed(late, 1)
    nothing_drifted(drift_of_events([arrived]))
    assert arrived["data"]["landed_on"] == base.id


def test_the_toolbox_knows_how_many_aircraft_fit_in(late: Seats) -> None:
    """`Toolbox.landing_pads` has numbers of its own. The game says how many fit in by warning about the first one that does not."""
    west, _ = late
    base = airbases(west)[0]
    fighter = launch_one(late, base.id, "fighters", base.lon + 9, base.lat)
    fly_on(late, 25.0)
    tools = Toolbox(Board(west))
    tools.board.refresh()
    pads = {pad.id for pad in tools.landing_pads(fighter)}
    for unit in west.state("units").units:
        if unit.type in ("airbase", "carrier"):
            full = "no room" in west.request("land", {"id": fighter.id, "target": unit.id}).get("warning", "")
            assert full == (unit.id not in pads), f"{unit.type} with {unit.fighters} fighters: the game says full={full}, the toolbox says {unit.id not in pads}"
    west.land(fighter.id, base.id)


def test_a_fighter_flies_45_degrees_whatever_its_airbase_says(late: Seats) -> None:
    """The state `fighters` of an airbase has a range of 65 degrees, and orders up to there are accepted without a warning. Whoever believes it loses the
    aircraft. The tool `options` hands this range on to language models."""
    west, _ = late
    base = airbases(west)[1]
    lon, lat = geo.destination(base.lon, base.lat, 300.0, 60.0)
    since = newest(west)
    assert west.request("attack", {"id": base.id, "lon": round(lon, 1), "lat": round(lat, 1)}).keys() == {"flight_time"}
    refused_with(west, "out_of_range", "attack", id=base.id, lon=round(geo.destination(base.lon, base.lat, 300.0, 66.0)[0], 2),
                 lat=round(geo.destination(base.lon, base.lat, 300.0, 66.0)[1], 2))
    set_speed(late, 20)
    lost = an_event(west, since, "lost", timeout=60.0, type="fighter", reason="fuel")
    set_speed(late, 1)
    nothing_drifted(drift_of_events([lost]))
    assert geo.distance(base.lon, base.lat, lost["data"]["lon"], lost["data"]["lat"]) == pytest.approx(45.0, abs=1.0)


def test_a_bomber(late: Seats) -> None:
    west, _ = late
    base = airbases(west)[2]
    assert west.request("set_state", {"id": base.id, "state": "bombers"})["ready_in"] == 120
    eventually(lambda: (own_unit(west, base.id) or {})["state"] == "bombers", "the airbase launches bombers now")
    foreign = next(city.id for city in west.state("cities").cities if city.team != west.status().team)
    refused_with(west, "defcon_required", "attack", id=base.id, target=foreign)
    bomber = launch_one(late, base.id, "bombers", base.lon - 5, base.lat + 2)
    details = west.unit(bomber.id)
    nothing_drifted(drift_of_units([details.raw], "unit", details=True))
    assert {state.name: (state.range, state.prepare, state.reload, state.defcon) for state in details.states} == contract.UNIT_STATES["bomber"]
    assert (bomber.fuel or 0) > 148 and bomber.speed == geo.BOMBER_SPEED
    assert toolbox.BOMBER_REACH == contract.UNIT_STATES["bomber"]["launch"][0], "from where a bomber fires its missile"


def test_an_airbase_without_fighters_turns_to_bombers_by_itself(late: Seats) -> None:
    """Units change their state on their own when they have nothing left for it. A later order `attack` then sends a bomber."""
    west, _ = late
    base = airbases(west)[3]
    fighters = base.fighters or 0
    for _ in range(fighters):
        west.attack(base.id, lon=base.lon + 3, lat=base.lat + 1)
    refused_with(west, "none_left", "attack", id=base.id, lon=base.lon + 3, lat=base.lat + 1)
    set_speed(late, 20)
    eventually(lambda: (own_unit(west, base.id) or {})["state"] == "bombers", "the airbase has turned to bombers", timeout=30.0)
    set_speed(late, 1)


# ---------------------------------------------------------------------------------------------------------------------
# DEFCON 1


def test_a_silo_that_launches(late: Seats) -> None:
    """35 seconds until the first missile, 30 between two, and more than five minutes until it defends again."""
    west, _ = late
    run_until(late, defcon=1, timeout=90.0)
    silo = contract.first_of(west, "silo")["id"]
    target = max((city for city in west.state("cities").cities if city.team != west.status().team), key=lambda city: city.population)
    refused_with(west, "invalid_target", "attack", id=silo, target=target.id)          # It still defends
    assert west.request("set_state", {"id": silo, "state": "launch"}) == {"ready_in": 35}
    eventually(lambda: (own_unit(west, silo) or {})["state"] == "launch", "the silo is in launch mode")
    answers = [west.request("attack", {"id": silo, "target": target.id}) for _ in range(20)]
    waits = [answer["launch_in"] for answer in answers[:4]]
    assert waits == pytest.approx([35, 65, 95, 125], abs=2), "orders wait their turn, and the answer says how long"
    assert all("warning" in answer for answer in answers), "we have a ceasefire with him"
    refused_with(west, "none_left", "attack", id=silo, target=target.id)
    eventually(lambda: (own_unit(west, silo) or {})["queue"] == 20, "all orders wait")
    west.clear_orders(silo, last=True)
    eventually(lambda: (own_unit(west, silo) or {})["queue"] == 19, "the last one is forgotten")

    set_speed(late, 10)
    first = eventually(lambda: next((unit.raw for unit in west.state("units").units if unit.id == silo and unit.nukes == 19), None), "the first missile is on its way", timeout=20.0)
    assert first["queue"] == 18, "a shot lowers the stock and the orders that wait by one"
    assert first["switching_in"] == first["ready_in"] > 0, "a silo that reloads says `switching_in`, too, though it does not switch"
    set_speed(late, 1)
    since = newest(west)
    west.clear_orders(silo)
    eventually(lambda: (own_unit(west, silo) or {})["queue"] == 0, "nothing waits any more")
    assert an_event(west, since, "idle", id=silo)["data"]["left"] == 19, "`idle` also comes when the orders are forgotten"
    began = {event["data"]["level"]: event["time"] for event in raw_events(west, 0, "defcon")}
    assert {level: began.get(level) for level in contract.DEFCON_BEGINS} == pytest.approx(contract.DEFCON_BEGINS, abs=2.5), "when the DEFCON levels begin"
    assert west.request("set_state", {"id": silo, "state": "defend"}) == {"ready_in": 340}


def test_a_submarine_that_comes_up(late: Seats) -> None:
    west, _ = late
    sub = contract.first_of(west, "sub")
    fleet = sub["fleet"]
    answer = west.request("set_state", {"id": sub["id"], "state": "launch"})
    assert answer["ready_in"] == 20 and "surface" in answer["warning"]
    eventually(lambda: (own_unit(west, sub["id"]) or {})["state"] == "launch", "the submarine has come up")
    here = next(entry for entry in west.state("fleets").fleets if entry.id == fleet)
    goal = next((lon, lat) for lon, lat in ((round(here.lon + east), round(here.lat + north)) for east, north in ((-4, 0), (4, 0), (0, 4), (0, -4), (-3, -3)))
                if west.can_move_fleet(fleet, lon, lat)["ok"])
    assert "dive" in west.request("move_fleet", {"fleet": fleet, "lon": goal[0], "lat": goal[1]}).get("warning", ""), "a fleet that sails takes its submarines down again"


def test_a_bomber_fires_from_afar_and_comes_home(late: Seats) -> None:
    """`strike` works out how long bombers take with `BOMBER_REACH`. That holds for targets that are at least 37 degrees away: a bomber needs 240 seconds
    after it has taken off until it can fire, and flies 12 degrees meanwhile."""
    west, east = late
    team = west.status().team
    base = airbases(west)[2]
    for client, other in ((west, east.status().team), (east, team)):            # We have to shoot, and nobody shall shoot at us
        client.ceasefire(int(other or 0), client is east)
    cities = [city for city in west.state("cities").cities if city.team != team and city.population]
    city = min((city for city in cities if geo.distance(base.lon, base.lat, city.lon, city.lat) > 39), key=lambda city: geo.distance(base.lon, base.lat, city.lon, city.lat))
    before = {unit.id for unit in flying(west, "bomber")}
    if (own_unit(west, base.id) or {})["state"] != "bombers":
        west.set_state(base.id, "bombers")
    since = newest(west)
    west.attack(base.id, city.id)
    set_speed(late, 10)
    bomber = eventually(lambda: next((unit for unit in flying(west, "bomber") if unit.id not in before and unit.state == "launch"), None), "a bomber with a missile", timeout=40.0)
    assert bomber.nukes == 1 and bomber.ready_in > 220, f"a bomber can fire 240 seconds after it has taken off, not {bomber.ready_in}"
    set_speed(late, 20)
    missile = eventually(lambda: next((missile for missile in west.state("nukes").nukes if missile.mine and (missile.target or {}).get("id") == city.id), None), "it has fired",
                         timeout=60.0, pause=0.02)
    assert geo.distance(missile.lon, missile.lat, city.lon, city.lat) == pytest.approx(toolbox.BOMBER_REACH, abs=0.8)
    home = eventually(lambda: next((unit for unit in flying(west, "bomber") if unit.id == bomber.id and unit.landing is not None), None), "it flies home without being told")
    assert home.nukes == 0 and home.state == "naval"
    assert an_event(west, since, "arrived", timeout=90.0, id=bomber.id)["data"]["landed_on"]


# ---------------------------------------------------------------------------------------------------------------------
# The end


def test_the_end_of_a_match(game: GameClient) -> None:
    """A victory timer that starts with the first shot allowed and runs for no time at all ends the match a little after DEFCON 3."""
    from defcon_ai import session

    session.host(game, "Short", None, 1, {"GameMode": 6, "VictoryTrigger": 100, "VictoryTimer": 0})
    eventually(lambda: next(entry["value"] for entry in game.options() if entry["name"] == "VictoryTimer") == 0, "the options are set")
    session.enter_lobby(game, "Tester", ["europe"], None, True)
    game.wait_for_phase("playing")
    place_some(game, ships=("sub",))
    since = newest(game)
    game.set_speed(20)
    status = game.wait_for_phase("finished", timeout=90.0)
    nothing_drifted(contract.drift(contract.STATUS, status.raw, "status"))
    events = raw_events(game, since)
    nothing_drifted(drift_of_events(events))
    kinds = [event["event"] for event in events]
    assert kinds.index("finished") < kinds.index("phase"), "`finished` comes first, and between the two everything that was hidden is sighted"
    finished = an_event(game, since, "finished")["data"]
    assert finished["draw"] == status.draw and finished["winner"] == status.winner and finished["scores"].keys() == {str(seat.id) for seat in status.teams}
    assert all(team.raw["nukes"] is not None for team in game.state("teams").teams), "now everybody's missiles are counted openly"

    silo = contract.first_of(game, "silo")["id"]
    refused_with(game, "wrong_phase", "set_state", id=silo, state="launch")
    refused_with(game, "wrong_phase", "set_speed", speed=1)
    game.chat("good game")
    assert game.unit(silo).id == silo and game.wait(timeout_real=0.1).reason == "timeout"
    assert game.host_game("Next") > 0, "a new match can be opened from here"
