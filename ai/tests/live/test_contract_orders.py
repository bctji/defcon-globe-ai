"""Orders in the first minutes of a match: what they answer, when they take effect, and with which code they are refused.

All tests of this file share one match at the speed of real time, so none may count on what another one did.
"""

from __future__ import annotations

import time
from typing import Any, Iterator

import pytest

from .conftest import start_match
from defcon_ai import arsenal, launcher, toolbox
from defcon_ai.board import Board
from defcon_ai.client import MAX_BATCH, GameClient
from defcon_ai.errors import ApiError
from defcon_ai.toolbox import Toolbox

from . import contract
from .contract import an_event, eventually, first_of, newest, own_unit, place_some, refused_with, to_idle

BATCH_LIMIT = 200


@pytest.fixture(scope="module")
def war_room(client_info: launcher.ClientInfo) -> Iterator[GameClient]:
    """A match with two silos, one radar station, one airbase and a fleet of three."""
    with GameClient(port=client_info.port, name="tests") as client:
        to_idle(client)
        start_match(client, speed=1)
        place_some(client, silos=2)
        try:
            yield client
        finally:
            to_idle(client)


def a_foreign_city(client: GameClient) -> int:
    team = client.status().team
    return next(city.id for city in client.state("cities").cities if city.team != team)


def left_to_place(client: GameClient, kind: str) -> int:
    me = client.state("me").me
    assert me is not None
    return me.units_left[kind]


# ---------------------------------------------------------------------------------------------------------------------
# Placing


def test_place(war_room: GameClient) -> None:
    before, since = left_to_place(war_room, "radar"), newest(war_room)
    spot = war_room.suggest_placement("radar")[0]
    assert war_room.request("place", {"type": "radar", "lon": spot.lon, "lat": spot.lat}) == {"left": before - 1}, "the answer counts what is on its way"
    event = an_event(war_room, since, "placed", type="radar")
    contract.nothing_drifted(contract.drift_of_events([event]))
    assert own_unit(war_room, event["data"]["id"]) is not None
    assert left_to_place(war_room, "radar") == before - 1


def test_a_place_that_is_not_possible(war_room: GameClient) -> None:
    silo = first_of(war_room, "silo")
    refused_with(war_room, "invalid_position", "place", type="silo", lon=-30, lat=50)
    refused_with(war_room, "invalid_position", "place", type="silo", lon=-100, lat=40)
    message = refused_with(war_room, "invalid_position", "place", type="airbase", lon=silo["lon"], lat=silo["lat"])
    assert "more than 5" in message, f"buildings need 5 degrees between them, as the tool `place` says: {message}"
    refused_with(war_room, "bad_params", "place", type="sub", lon=-20, lat=50)


def test_place_fleet(war_room: GameClient) -> None:
    since = newest(war_room)
    spot = next(spot for spot in war_room.suggest_placement("sub", 12) if spot.max_ships == 6)
    number = war_room.place_fleet(["sub"] * 3, spot.lon, spot.lat)
    fleet = eventually(lambda: next((fleet for fleet in war_room.state("fleets").fleets if fleet.id == number and len(fleet.units) == 3), None), "the fleet is complete")
    assert not fleet.moving and fleet.target is None and fleet.eta is None
    assert {event["data"]["fleet"] for event in contract.raw_events(war_room, since, "placed") if event["data"]["type"] == "sub"} == {number}


def test_a_fleet_where_there_is_no_room_has_the_code_that_the_toolbox_tries_again_on(war_room: GameClient) -> None:
    """`Toolbox._place_fleets` goes on to the next spot after `invalid_position`, and gives up after anything else."""
    ship = first_of(war_room, "carrier")
    for ships, lon, lat in ((["sub"], 10.0, 50.0), (["battleship"] * 6, 5.0, 36.8), (["battleship"], ship["lon"], ship["lat"])):       # Land, a coast, and another ship
        with pytest.raises(ApiError) as refused:
            war_room.place_fleet(ships, lon, lat)
        if refused.value.code != "invalid_position":
            pytest.fail(f"place_fleet {ships} at {lon} {lat} was refused with invalid_position in build 5b, now with {refused.value.code}: {refused.value.message}")
    refused_with(war_room, "bad_params", "place_fleet", ships=["sub"] * 7, lon=-20, lat=50)
    refused_with(war_room, "bad_params", "place_fleet", ships=["silo"], lon=-20, lat=50)
    refused_with(war_room, "bad_params", "place_fleet", ships=[], lon=-20, lat=50)


def test_more_than_there_is(war_room: GameClient) -> None:
    for spot in war_room.suggest_placement("airbase", left_to_place(war_room, "airbase")):
        war_room.place("airbase", spot.lon, spot.lat)
    eventually(lambda: left_to_place(war_room, "airbase") == 0, "all airbases are placed")
    spot = war_room.suggest_placement("airbase")[0]
    refused_with(war_room, "none_left", "place", type="airbase", lon=spot.lon, lat=spot.lat)
    assert war_room.can_place("airbase", spot.lon, spot.lat) == (False, "The place is fine, but you have none left.")


# ---------------------------------------------------------------------------------------------------------------------
# Many orders at once


def test_a_batch_answers_for_every_order(war_room: GameClient) -> None:
    results = war_room.request("batch", {"orders": [
        {"method": "chat", "params": {"text": "one"}}, {"method": "place", "params": {"type": "silo", "lon": -30, "lat": 50}}, {"method": "status"}, {"method": "fly"}, {"params": {}}, 5,
    ]})["results"]
    assert [entry.get("error", {}).get("code") for entry in results] == [None, "invalid_position", "bad_params", "unknown_method", "bad_request", "bad_request"]
    assert results[0] == {"result": {}}


def test_batch_as_the_client_gives_it(war_room: GameClient) -> None:
    errors = war_room.batch([("chat", {"text": "one"}), ("clear_orders", {"id": 1_000_000})])
    assert errors[0] is None and isinstance(errors[1], ApiError) and errors[1].code == "no_such_unit"


def test_how_many_orders_fit_into_a_batch(war_room: GameClient) -> None:
    assert MAX_BATCH <= BATCH_LIMIT
    order = {"method": "clear_orders", "params": {"id": first_of(war_room, "silo")["id"]}}
    assert len(war_room.request("batch", {"orders": [order] * BATCH_LIMIT})["results"]) == BATCH_LIMIT
    refused_with(war_room, "bad_params", "batch", orders=[order] * (BATCH_LIMIT + 1))


# ---------------------------------------------------------------------------------------------------------------------
# States


def test_set_state(war_room: GameClient) -> None:
    silo = first_of(war_room, "silo")["id"]
    assert war_room.request("set_state", {"id": silo, "state": "defend"}) == {"already": True, "ready_in": 0}
    refused_with(war_room, "bad_params", "set_state", id=silo, state="Launch")
    refused_with(war_room, "bad_params", "set_state", id=silo)


@pytest.mark.parametrize("kind, state", [("silo", "launch"), ("sub", "launch"), ("sub", "active"), ("carrier", "bombers"), ("carrier", "antisub"), ("airbase", "bombers")])
def test_states_that_need_another_defcon(war_room: GameClient, kind: str, state: str) -> None:
    refused_with(war_room, "defcon_required", "set_state", id=first_of(war_room, kind)["id"], state=state)


def test_two_nuclear_states_are_open_from_the_start(war_room: GameClient) -> None:
    """That is why the toolbox has a house rule. When this fails, the engine has closed the hole, and the rule is not needed any more."""
    silo, sub = first_of(war_room, "silo")["id"], first_of(war_room, "sub")["id"]
    for unit, state in ((silo, "doomsday"), (sub, "mirv")):
        details = war_room.unit(unit)
        option = details.option(state)
        assert option is not None and option.allowed and option.left == 10, f"{details.type}, state {state}: {option}"


# ---------------------------------------------------------------------------------------------------------------------
# Attacks


def test_what_a_silo_cannot_shoot_at(war_room: GameClient) -> None:
    silo = first_of(war_room, "silo")["id"]
    state = war_room.state("cities", "me")
    assert state.me is not None
    mine = next(city.id for city in state.cities if city.team == state.me.team)
    refused_with(war_room, "invalid_target", "attack", id=silo, target=mine)
    refused_with(war_room, "invalid_target", "attack", id=silo, target=a_foreign_city(war_room))        # It defends
    refused_with(war_room, "invalid_target", "attack", id=silo, lon=10, lat=10)
    refused_with(war_room, "no_such_unit", "attack", id=silo, target=99_999)
    refused_with(war_room, "bad_params", "attack", id=silo)


def test_what_does_not_attack_or_move(war_room: GameClient) -> None:
    radar, battleship = first_of(war_room, "radar")["id"], first_of(war_room, "battleship")["id"]
    refused_with(war_room, "not_permitted", "attack", id=radar, target=a_foreign_city(war_room))
    refused_with(war_room, "not_permitted", "move", id=radar, lon=0, lat=0)
    refused_with(war_room, "not_permitted", "move", id=battleship, lon=0, lat=0)        # move_fleet does that
    refused_with(war_room, "not_permitted", "land", id=battleship, target=radar)


def test_aircraft_stay_on_the_ground_until_defcon_3(war_room: GameClient) -> None:
    """The state `fighters` says `allowed` all the time, because it is the present one. The order tells the truth."""
    airbase = war_room.unit(first_of(war_room, "airbase")["id"])
    option = airbase.option("fighters")
    assert option is not None and option.allowed and option.defcon == 3
    refused_with(war_room, "defcon_required", "attack", id=airbase.id, lon=airbase.lon + 3, lat=airbase.lat)


# ---------------------------------------------------------------------------------------------------------------------
# Fleets


def test_move_fleet(war_room: GameClient) -> None:
    fleet = next(fleet for fleet in war_room.state("fleets").fleets if len(fleet.units) == 3)
    goal = next((lon, lat) for lon, lat in ((round(fleet.lon + east), round(fleet.lat + north)) for east, north in ((-4, 0), (4, 0), (0, 4), (0, -4), (-3, -3)))
                if war_room.can_move_fleet(fleet.id, lon, lat)["ok"])
    answer = war_room.request("move_fleet", {"fleet": fleet.id, "lon": goal[0], "lat": goal[1]})
    assert answer.keys() - {"warning"} == {"distance", "eta"} and answer["eta"] > 0

    def under_way() -> Any:
        now = next(entry for entry in war_room.state("fleets").fleets if entry.id == fleet.id)
        return now if now.moving else None

    now = eventually(under_way, "the fleet sails")
    assert now.target is not None and (now.target["lon"], now.target["lat"]) == goal and now.eta is not None and abs(now.eta - answer["eta"]) < 30
    eventually(lambda: "speed" in (own_unit(war_room, fleet.units[0]) or {}), "a ship that sails has a heading and a speed")
    refused_with(war_room, "invalid_position", "move_fleet", fleet=fleet.id, lon=10, lat=50)
    refused_with(war_room, "no_such_unit", "move_fleet", fleet=250, lon=0, lat=0)


# ---------------------------------------------------------------------------------------------------------------------
# Missiles before their time: the only way to see one within seconds


def test_a_missile_from_the_order_to_the_flight(war_room: GameClient) -> None:
    silo = next(unit.raw for unit in reversed(war_room.state("units").units) if unit.type == "silo")
    since = newest(war_room)
    assert war_room.request("set_state", {"id": silo["id"], "state": "doomsday"}) == {"ready_in": 1}
    eventually(lambda: (own_unit(war_room, silo["id"]) or {})["state"] == "doomsday", "the silo has its new state")
    target = war_room.targets(silo["id"], limit=1)[0]
    answer = war_room.request("attack", {"id": silo["id"], "target": target.id})
    assert answer.keys() == {"launch_in", "flight_time"} and answer["flight_time"] == target.flight_time

    missile = eventually(lambda: next((entry for entry in war_room.state("nukes").nukes if entry.mine), None), "the missile flies")
    contract.nothing_drifted(contract.drift_of_missile(missile.raw, "state.nukes (ours)"))
    assert missile.target["id"] == target.id and missile.visible and missile.raw["state"] == "flight"
    assert missile.impact_in is not None and abs(missile.impact_in - target.flight_time) < 10
    idle = an_event(war_room, since, "idle", id=silo["id"])
    contract.nothing_drifted(contract.drift_of_events([idle]))
    assert idle["data"]["left"] == 9 and (own_unit(war_room, silo["id"]) or {})["nukes"] == silo["nukes"], "these ten missiles are not among its twenty"
    assert not contract.raw_events(war_room, since, "launch"), "`launch` tells of the launches of others, never of our own"

    impact = war_room.request("impact", {"id": missile.id})
    contract.nothing_drifted(contract.drift_of_missile(impact, "impact", contract.IMPACT) + contract.drift_of_all(contract.PATH_POINT, impact["path"], "impact.path"))
    assert impact["path"][0]["in"] == 0 and impact["path"][-1]["altitude"] == 0 and abs(impact["path"][-1]["in"] - impact["impact_in"]) < 0.2

    # An own missile is a unit, too: it can be destroyed on the way, and a MIRV can be split
    details = war_room.unit(missile.id)
    contract.nothing_drifted(contract.drift_of_units([details.raw], "unit", details=True))
    assert {state.name for state in details.states} == contract.UNIT_STATES["nuke"].keys()
    assert war_room.request("set_state", {"id": missile.id, "state": "disarm"}) == {"ready_in": 10}
    war_room.set_speed(10)
    eventually(lambda: all(entry.id != missile.id for entry in war_room.state("nukes").nukes), "the missile has destroyed itself", timeout=15.0)
    war_room.set_speed(1)
    eventually(lambda: war_room.status().speed == 1, "the match runs at speed 1 again")
    assert not [event for event in contract.raw_events(war_room, since) if event["data"].get("id") == missile.id], "and nobody tells us about it"


def stock(client: GameClient, unit: int, state: str) -> int:
    option = client.unit(unit).option(state)
    assert option is not None
    return option.left


def test_a_change_of_state_forgets_the_orders_that_wait(war_room: GameClient) -> None:
    """Without a word: the answer has no warning, and there is no event `idle`. The missiles that those orders had claimed are free again."""
    silo = first_of(war_room, "silo")["id"]
    war_room.set_state(silo, "doomsday")
    eventually(lambda: (own_unit(war_room, silo) or {})["state"] == "doomsday", "the silo has its new state")
    before, flying = stock(war_room, silo, "doomsday"), {missile.id for missile in war_room.state("nukes").nukes}
    target = war_room.targets(silo, limit=1)[0].id
    for _ in range(before):
        war_room.attack(silo, target)
    eventually(lambda: stock(war_room, silo, "doomsday") == 0, "`left` counts what waiting orders have claimed as gone")
    since = newest(war_room)
    assert war_room.request("set_state", {"id": silo, "state": "defend"}) == {"ready_in": 340}
    eventually(lambda: (own_unit(war_room, silo) or {})["state"] == "defend", "the silo defends again")
    launched = [missile for missile in war_room.state("nukes").nukes if missile.id not in flying]
    assert (own_unit(war_room, silo) or {})["queue"] == 0 and len(launched) < before
    assert stock(war_room, silo, "doomsday") == before - len(launched)
    assert not contract.raw_events(war_room, since, "idle")


def test_a_mirv_that_is_split_early(war_room: GameClient) -> None:
    """Nine warheads start for the cities that `arsenal.spread` names, and the missile itself flies on to its target as the tenth. Without an order it splits at half
    of its way: tests/unit/test_tools_arsenal.py has such splits from the real game, which would take minutes here."""
    sub = first_of(war_room, "sub")["id"]
    war_room.set_speed(10)
    war_room.set_state(sub, "mirv")
    eventually(lambda: (own_unit(war_room, sub) or {})["state"] == "mirv", "the submarine is ready to launch", timeout=20.0)
    war_room.set_speed(1)
    state = war_room.state("me", "cities", "nukes")
    assert state.me is not None
    foreign, flying = [city for city in state.cities if city.team != state.me.team], {missile.id for missile in state.nukes}
    target = max(foreign, key=lambda city: city.population)
    war_room.attack(sub, target.id)
    mirv = eventually(lambda: next((missile for missile in war_room.state("nukes").nukes if missile.id not in flying), None), "the missile flies", timeout=20.0)
    assert mirv.raw["mirv"] is True and mirv.raw["split_in"] > 0
    assert war_room.request("set_state", {"id": mirv.id, "state": "split"}) == {"ready_in": 1}

    def warheads() -> Any:
        found = {missile.id: missile for missile in war_room.state("nukes").nukes if missile.id not in flying}
        return found if len(found) == arsenal.WARHEADS else None

    found = eventually(warheads, "the missile has split into ten", timeout=20.0)
    itself = found.pop(mirv.id)
    assert itself.target["id"] == target.id and itself.raw["mirv"] is False and itself.raw["split_in"] is None
    assert sorted(missile.target["id"] for missile in found.values()) == sorted(city.id for city in arsenal.spread(target.lon, target.lat, foreign))


def test_the_house_rule_of_the_toolbox_covers_every_state_that_launches_missiles(war_room: GameClient) -> None:
    """Whatever may fire a nuclear missile before DEFCON 1 has to be in NUCLEAR_STATES."""
    launching = {(kind, state) for kind, states in contract.UNIT_STATES.items() for state, (reach, *_) in states.items() if reach == 180 and kind != "nuke"}
    assert launching == {(kind, state) for kind, states in toolbox.NUCLEAR_STATES.items() for state in states}


# ---------------------------------------------------------------------------------------------------------------------
# Chat


def test_a_line_of_chat_holds_120_characters(war_room: GameClient) -> None:
    assert war_room.request("chat", {"text": "x" * 120}) == {}
    assert war_room.request("chat", {"text": "x" * 121}) == {"messages": 2}
    assert war_room.request("chat", {"text": "word " * 119}) == {"messages": 5}
    since = newest(war_room)
    war_room.chat("something of our own")
    time.sleep(0.5)
    assert not contract.raw_events(war_room, since, "chat"), "nobody hears himself"


@pytest.mark.xfail(strict=False, reason="drift: toolbox.CHAT_LIMIT is 128, the engine splits after 120 characters")
def test_the_toolbox_splits_where_the_game_does() -> None:
    assert toolbox.CHAT_LIMIT <= 120
    assert all(len(part) <= 120 for part in toolbox.tidy_chat("a word and one more, " * 20))


# ---------------------------------------------------------------------------------------------------------------------
# The toolbox on top of it


def test_the_toolbox_reads_what_the_engine_answers(war_room: GameClient) -> None:
    tools = Toolbox(Board(war_room))
    silo = first_of(war_room, "silo")["id"]
    text = tools.options(f"u{silo}").text
    assert "launch" in text and "NOT NOW" in text and "reaches everywhere" in text
    assert tools.situation(full=True).text.startswith("BRIEFING")


def test_time_passes_as_the_speed_says(war_room: GameClient) -> None:
    """Ten steps per second of real time: 0.1, 0.5, 1 or 2 seconds of game time each. `clock` may be a second behind `time`."""
    began, start = war_room.status().time, time.monotonic()
    waited = war_room.wait(seconds=2.0)
    assert waited.reason == "time" and 2.0 <= waited.time - began < 3.0
    assert 1.5 < time.monotonic() - start < 4.0
    status = war_room.status()
    hours, minutes, seconds = (int(part) for part in status.clock.split(":"))
    assert -1.01 <= hours * 3600 + minutes * 60 + seconds - status.time <= 0.01
