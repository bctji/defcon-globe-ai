"""Every method of the agent API: its parameters, its answer, and whether `GameClient` and models.py promise the same.

What needs a second player, a war or a late hour of the match is in the other files with `test_contract_` in their names.
"""

from __future__ import annotations

import dataclasses
import inspect
import typing
from types import UnionType
from typing import Any, Union, get_args, get_origin

import pytest

from defcon_ai import client as client_module
from defcon_ai import models
from defcon_ai.client import GameClient
from defcon_ai.errors import ApiError

from . import contract
from .contract import drift, drift_of_all, drift_of_units, eventually, nothing_drifted, place_some, refused_with

# Every method with its parameters as `help` tells them. A question mark: may be left out
METHODS = {
    "hello": "token? client?", "help": "method?", "status": "", "host": "name? password? max_teams? options? lan?", "join": "host port? password?", "leave": "", "quit": "",
    "find_games": "seconds?", "set_name": "name", "options": "", "set_option": "name value", "add_ai": "count?", "remove_ai": "team", "set_territory": "territory on?",
    "set_alliance": "alliance", "ready": "on?", "state": "sections?", "unit": "id", "targets": "id state? limit?", "can_place": "type lon lat",
    "suggest_placement": "type count? near?", "can_move_fleet": "fleet lon lat", "measure": "from to", "coverage": "lon lat", "impact": "id",
    "screenshot": "view? lon? lat? zoom? width? height? marks? layers? interface?", "events": "since? limit?", "subscribe": "on?",
    "wait": "seconds? until? timeout_real? since?", "place": "type lon lat", "place_fleet": "ships lon lat", "set_state": "id state", "attack": "id target? lon? lat?",
    "move": "id lon lat", "land": "id target", "move_fleet": "fleet lon lat", "clear_orders": "id last?", "set_speed": "speed", "chat": "text to?",
    "ceasefire": "team on", "share_radar": "team on", "propose": "what team?", "vote": "vote answer", "batch": "orders",
}
ORDERS = ("place", "place_fleet", "set_state", "attack", "move", "land", "move_fleet", "clear_orders", "set_speed", "chat", "ceasefire", "share_radar", "propose", "vote")

# How GameClient calls what the engine calls otherwise. `hello` and `help` are not for its users
CLIENT_NAMES = {"host": "host_game", "hello": "connect", "help": "request"}
NOT_IN_THE_CLIENT = {"impact"}                      # May become empty any time


# ---------------------------------------------------------------------------------------------------------------------
# The list of methods


def test_help_lists_the_methods_that_the_document_has(game: GameClient) -> None:
    told = {entry["method"]: entry["params"] for entry in game.request("help")["methods"]}
    gone, new = METHODS.keys() - told.keys(), told.keys() - METHODS.keys()
    other = {name: (METHODS[name], told[name]) for name in METHODS.keys() & told.keys() if METHODS[name] != told[name]}
    assert not gone, f"The engine has these methods no more: {gone}"
    assert not new, f"The engine has new methods: { {name: told[name] for name in new} }. Add them here, to client.py and to docs/AGENT_API_OBSERVED.md"
    assert not other, f"These methods have other parameters now (before, now): {other}"


def test_help_tells_about_one_method(game: GameClient) -> None:
    assert [entry["method"] for entry in game.request("help", {"method": "wait"})["methods"]] == ["wait"]
    refused_with(game, "bad_params", "help", method="fly")


def test_the_client_has_every_method() -> None:
    missing = {name for name in METHODS if not hasattr(GameClient, CLIENT_NAMES.get(name, name))}
    assert missing <= NOT_IN_THE_CLIENT, f"client.py has no method for {missing - NOT_IN_THE_CLIENT}"


def test_the_client_repeats_only_requests_that_change_nothing() -> None:
    """`LOOKING` is what may be sent a second time after a broken connection. An order in it could be carried out twice."""
    assert client_module.LOOKING <= METHODS.keys(), f"LOOKING has names that the engine does not know: {client_module.LOOKING - METHODS.keys()}"
    changing = {*ORDERS, "batch", "host", "join", "leave", "quit", "set_name", "set_option", "add_ai", "remove_ai", "set_territory", "set_alliance", "ready"}
    assert not client_module.LOOKING & changing


def test_an_unknown_method_is_told_apart_from_a_refusal(game: GameClient) -> None:
    """eyes.py takes `unknown_method` for a game from before `screenshot`."""
    refused_with(game, "unknown_method", "take_a_picture")


# ---------------------------------------------------------------------------------------------------------------------
# models.py against the tables


def _accepts(annotation: Any) -> set[str]:
    """The words of contract.py that a type annotation of models.py can take."""
    if annotation is Any:
        return set(contract._KINDS) | {"null"}
    if get_origin(annotation) in (Union, UnionType):
        return {word for option in get_args(annotation) for word in _accepts(option)}
    if annotation is type(None):
        return {"null"}
    origin = get_origin(annotation) or annotation
    if dataclasses.is_dataclass(origin):
        return {"object"}
    return {bool: {"flag"}, int: {"int"}, float: {"int", "number"}, str: {"text"}, list: {"list"}, dict: {"object"}}[origin]


@pytest.mark.parametrize("name", contract.MODELS)
def test_a_record_of_the_models_has_the_fields_that_the_engine_sends(name: str) -> None:
    """No game is needed for this one, but it belongs here: the tables of contract.py are held against the engine by the other tests."""
    record, shape = getattr(models, name), contract.MODELS[name]
    hints = typing.get_type_hints(record)
    fields = {field.name for field in dataclasses.fields(record)} - {"raw"}
    assert not fields - shape.keys(), f"models.{name} expects fields that the engine never sends: {fields - shape.keys()}"
    unknown = shape.keys() - fields - contract.NOT_IN_THE_MODELS.get(name, set())
    assert not unknown, f"The engine sends fields that models.{name} does not have: {unknown}"
    wrong = {field: (shape[field], str(hints[field])) for field in fields if not set(shape[field].split()[:1]) <= _accepts(hints[field])}
    assert not wrong, f"models.{name} takes these for another type than the engine sends (engine, models): {wrong}"


# ---------------------------------------------------------------------------------------------------------------------
# Without a match


def test_status_without_a_match(game: GameClient) -> None:
    status = game.status()
    nothing_drifted(drift(contract.STATUS, status.raw, "status"))
    assert status.phase == "idle"
    assert status.connection is None and status.team is None and status.teams == [] and status.can_see is False


NEEDS_A_MATCH: dict[str, dict[str, Any]] = {
    "state": {}, "unit": {"id": 1}, "targets": {"id": 1}, "can_place": {"type": "silo", "lon": 10, "lat": 50}, "suggest_placement": {"type": "silo"},
    "can_move_fleet": {"fleet": 1, "lon": 0, "lat": 0}, "measure": {"from": {"lon": 0, "lat": 0}, "to": {"lon": 1, "lat": 1}}, "coverage": {"lon": 0, "lat": 0},
    "impact": {"id": 1}, "wait": {}, "set_option": {"name": "MaxTeams", "value": 3}, "add_ai": {}, "remove_ai": {"team": 1}, "set_territory": {"territory": "europe"},
    "set_alliance": {"alliance": 1}, "ready": {}, "place": {"type": "silo", "lon": 10, "lat": 50}, "place_fleet": {"ships": ["sub"], "lon": -20, "lat": 50},
    "set_state": {"id": 1, "state": "launch"}, "attack": {"id": 1, "target": 100000}, "move": {"id": 1, "lon": 0, "lat": 0}, "land": {"id": 1, "target": 2},
    "move_fleet": {"fleet": 1, "lon": 0, "lat": 0}, "clear_orders": {"id": 1}, "set_speed": {"speed": 1}, "chat": {"text": "hello"}, "ceasefire": {"team": 1, "on": True},
    "share_radar": {"team": 1, "on": True}, "propose": {"what": "leave"}, "vote": {"vote": 0, "answer": "yes"},
}


@pytest.mark.parametrize("method", NEEDS_A_MATCH)
def test_without_a_match_the_code_is_not_connected(game: GameClient, method: str) -> None:
    """The player's loop takes `not_connected` from `wait` for the end of the match (brain.py)."""
    refused_with(game, "not_connected", method, **NEEDS_A_MATCH[method])


def test_every_method_was_thought_of() -> None:
    elsewhere = {"hello", "help", "status", "host", "join", "leave", "quit", "find_games", "set_name", "options", "screenshot", "events", "subscribe", "batch"}
    assert NEEDS_A_MATCH.keys() | elsewhere == METHODS.keys()


def test_what_works_without_a_match(game: GameClient) -> None:
    game.leave()
    game.set_name("Tester")
    assert game.options()
    assert isinstance(game.events()[0], list)
    game.subscribe()
    game.subscribe(False)
    for listing in game.find_games(0.3):
        nothing_drifted(drift(contract.LISTING, listing.raw, "find_games"))
    assert game.batch([]) == []


def test_the_headless_client_cannot_draw_and_says_so_with_the_code_that_eyes_expects(game: GameClient) -> None:
    with pytest.raises(ApiError) as refused:
        game.screenshot()
    assert refused.value.code == "no_graphics"


# ---------------------------------------------------------------------------------------------------------------------
# Wrong parameters


@pytest.mark.parametrize("method, params, code", [
    ("unit", {}, "bad_params"), ("unit", {"id": None}, "bad_params"), ("unit", {"id": "1"}, "bad_params"), ("unit", {"id": 1.5}, "bad_params"), ("unit", {"id": True}, "bad_params"),
    ("unit", {"id": -1}, "bad_params"), ("unit", {"id": 2 ** 31}, "bad_params"), ("unit", {"id": 2 ** 31 - 1}, "no_such_unit"), ("unit", {"id": 1, "x": 1}, "bad_params"),
    ("unit", {"id": 100000}, "not_your_unit"), ("impact", {"id": 100000}, "no_such_unit"), ("targets", {"id": 99999}, "no_such_unit"),
    ("can_place", {"type": "silo", "lon": 200, "lat": 0}, "invalid_position"), ("can_place", {"type": "silo", "lon": 0, "lat": 91}, "invalid_position"),
    ("can_place", {"type": "silo", "lon": "0", "lat": 0}, "bad_params"), ("can_place", {"type": "silo", "lon": 0}, "bad_params"), ("can_place", {"type": "fighter", "lon": 0, "lat": 0}, "bad_params"),
    ("suggest_placement", {"type": "silo", "near": [9, 48]}, "bad_params"), ("suggest_placement", {"type": "silo", "count": 0}, "bad_params"),
    ("measure", {"from": {"lon": 0, "lat": 0}}, "bad_params"), ("measure", {"from": "London", "to": "Paris"}, "bad_params"),
    ("can_move_fleet", {"fleet": 200, "lon": 0, "lat": 0}, "no_such_unit"), ("can_move_fleet", {"fleet": 256, "lon": 0, "lat": 0}, "bad_params"),
    ("state", {"sections": ["everything"]}, "bad_params"), ("events", {"since": -1}, "bad_params"), ("events", {"limit": 0}, "bad_params"),
    ("wait", {"until": ["peace"]}, "bad_params"), ("wait", {"seconds": -1}, "bad_params"), ("wait", {"timeout_real": 301}, "bad_params"), ("wait", {"seconds": "5"}, "bad_params"),
    ("set_speed", {"speed": 2}, "bad_params"), ("set_speed", {"speed": 1.5}, "bad_params"), ("ceasefire", {"team": 1}, "bad_params"), ("ceasefire", {"team": 1, "on": "yes"}, "bad_params"),
    ("ceasefire", {"team": 0, "on": True}, "bad_params"), ("ceasefire", {"team": 9, "on": True}, "bad_params"), ("propose", {"what": "marry", "team": 1}, "bad_params"),
    ("vote", {"vote": 77, "answer": "yes"}, "bad_params"), ("chat", {"text": ""}, "bad_params"), ("chat", {"text": "/quit"}, "bad_params"), ("chat", {"text": "x" * 601}, "bad_params"),
    ("chat", {"text": "x", "to": "allies"}, "bad_params"), ("batch", {"orders": {}}, "bad_params"),
])
def test_wrong_parameters(shared_match: GameClient, method: str, params: dict[str, Any], code: str) -> None:
    refused_with(shared_match, code, method, **params)


# ---------------------------------------------------------------------------------------------------------------------
# Looking, in a match that has just begun


def test_status_in_a_match(shared_match: GameClient) -> None:
    eventually(lambda: shared_match.status().speed == 1, "the match runs at the speed that was asked for")      # At first it can say 20, while the client is behind
    status = shared_match.status()
    nothing_drifted(drift(contract.STATUS, status.raw, "status") + drift(contract.CONNECTION, status.raw["connection"], "status.connection")
                    + drift_of_all(contract.SEAT, status.raw["teams"], "status.teams"))
    assert status.connection is not None and status.connection.hosting and status.connection.in_sync
    assert status.phase == "playing" and status.defcon == 5 and 0 <= status.time < 360 and 0 < (status.next_defcon_in or 0) <= 360
    assert status.speeds_allowed == [1, 5, 10, 20] and status.speed == 1 and status.speed_requests == {str(status.team): 1}
    assert {seat.kind for seat in status.teams} == {"me", "cpu"} and status.other_humans == []


def test_state_with_everything(shared_match: GameClient) -> None:
    state = shared_match.state()
    raw = state.raw
    nothing_drifted(drift(contract.STATE, raw, "state") + drift(contract.ME, raw["me"], "state.me") + drift_of_all(contract.TEAM, raw["teams"], "state.teams")
                    + drift_of_all(contract.CITY, raw["cities"], "state.cities") + drift(contract.THREATS, raw["threats"], "state.threats")
                    + drift(contract.EARTH, raw["earth"], "state.earth"))
    assert state.me is not None and state.me.population == state.me.population_start == 100_000_000 and state.me.codes and state.me.credits is None
    assert raw["me"]["nukes"].keys() == {"silo", "sub", "airbase", "carrier", "bomber"}
    assert [team.kind for team in state.teams].count("me") == 1, "our own team is one of `teams`, board.py takes it out"
    assert len(state.cities) == 50 and min(city.id for city in state.cities) == 100000, "board.py takes ids from 100000 on for cities"


def test_the_usual_match_gives_what_the_rules_say(shared_match: GameClient) -> None:
    """texts/rules.md tells language models these numbers."""
    me = shared_match.state("me").me
    assert me is not None and me.units_left == contract.USUAL_UNITS


def test_only_the_sections_that_were_asked_for(shared_match: GameClient) -> None:
    assert shared_match.state("me").raw.keys() == {"time", "defcon", "me"}
    assert shared_match.request("state", {"sections": "me"}).keys() == {"time", "defcon", "me"}, "one name may stand without a list"
    every = [name for name in contract.STATE if name not in ("time", "defcon")]
    assert shared_match.state(*every).raw.keys() == contract.STATE.keys()


def test_suggest_placement(shared_match: GameClient) -> None:
    for kind in contract.USUAL_UNITS:
        spots = shared_match.suggest_placement(kind, 2, near=(3.0, 60.0))
        nothing_drifted(drift_of_all(contract.SPOT, (spot.raw for spot in spots), f"suggest_placement {kind}"))
        assert len(spots) == 2 and all(spot.why for spot in spots)
        assert all((spot.max_ships is not None) == (kind in models.SHIPS) for spot in spots), "only ships have max_ships"
        assert all(shared_match.can_place(kind, spot.lon, spot.lat) == (True, "") for spot in spots), "what it suggests must be possible"


def test_suggest_placement_gives_twenty_at_most(shared_match: GameClient) -> None:
    """The tool `place` takes a count of up to 40 and hands on what is left of a kind: with four territories that is more than 20."""
    assert len(shared_match.suggest_placement("silo", 20)) == 20
    refused_with(shared_match, "bad_params", "suggest_placement", type="silo", count=21)


def test_can_place_gives_a_reason(shared_match: GameClient) -> None:
    for kind, lon, lat in (("silo", -30.0, 50.0), ("silo", -100.0, 40.0), ("battleship", 10.0, 50.0)):
        ok, reason = shared_match.can_place(kind, lon, lat)
        assert not ok and reason


def test_measure(shared_match: GameClient) -> None:
    told = shared_match.measure((-20.0, 50.0), (-60.0, 30.0))
    nothing_drifted(drift(contract.MEASURE, told, "measure"))
    assert told["ship_time"] and told["ship_distance"]
    assert shared_match.measure((10.0, 50.0), (-20.0, 50.0))["ship_time"] is None, "no ship sails from the middle of a continent"
    assert "distance" in shared_match.request("measure", {"from": 100000, "to": 100001}), "a city or a unit can be named by its id"


def test_coverage(shared_match: GameClient) -> None:
    nothing_drifted(drift(contract.COVERAGE, shared_match.coverage(10.0, 50.0), "coverage"))


def test_events_and_their_numbers(shared_match: GameClient) -> None:
    """`last` is the last one that was returned, `newest` the last one there is. client.py does not rely on either."""
    whole = shared_match.request("events", {"since": 0, "limit": 2000})
    nothing_drifted(drift(contract.EVENTS, whole, "events") + contract.drift_of_events(whole["events"]))
    numbers = [event["seq"] for event in whole["events"]]
    assert numbers == list(range(numbers[0], numbers[0] + len(numbers))), "the numbers of events have no gaps"
    first = shared_match.request("events", {"since": 0, "limit": 1})
    assert (first["last"], first["newest"]) == (numbers[0], whole["newest"])
    beyond = shared_match.request("events", {"since": whole["newest"] + 1000})
    assert (beyond["events"], beyond["last"]) == ([], whole["newest"]), "asking beyond the end is no error"
    refused_with(shared_match, "bad_params", "events", limit=2001)


# ---------------------------------------------------------------------------------------------------------------------
# With units


@pytest.fixture(scope="module")
def placed(client_info: Any) -> Any:
    """A match in which we have one unit of every kind that can be placed, for tests that only look at them."""
    from .conftest import start_match

    with GameClient(port=client_info.port, name="tests") as client:
        contract.to_idle(client)
        start_match(client, speed=1)
        fleet = place_some(client)
        try:
            yield client, fleet
        finally:
            contract.to_idle(client)


def test_units_and_fleets(placed: tuple[GameClient, int]) -> None:
    client, number = placed
    state = client.state("units", "fleets")
    nothing_drifted(drift_of_units(state.raw["units"]) + drift_of_all(contract.FLEET, state.raw["fleets"], "state.fleets"))
    assert {unit.type for unit in state.units} == {*models.BUILDINGS, *models.SHIPS}
    assert [fleet.id for fleet in state.fleets] == [number], "place_fleet returned the id that the fleet has now"
    assert sorted(state.fleets[0].units) == sorted(unit.id for unit in state.units if unit.fleet == number)


@pytest.mark.parametrize("kind", [*models.BUILDINGS, *models.SHIPS])
def test_a_fresh_unit_has_what_the_document_says(placed: tuple[GameClient, int], kind: str) -> None:
    unit = contract.first_of(placed[0], kind)
    assert {name: unit[name] for name in contract.FRESH[kind]} == contract.FRESH[kind]


@pytest.mark.parametrize("kind", [*models.BUILDINGS, *models.SHIPS])
def test_the_states_of_a_unit(placed: tuple[GameClient, int], kind: str) -> None:
    """Names, ranges in degrees, seconds to prepare and to reload, and the DEFCON from which a state is allowed."""
    details = placed[0].unit(contract.first_of(placed[0], kind)["id"])
    nothing_drifted(drift_of_units([details.raw], "unit", details=True) + drift_of_all(contract.UNIT_STATE, details.raw["states"], f"unit ({kind}).states"))
    told = {state.name: (state.range, state.prepare, state.reload, state.defcon) for state in details.states}
    assert told == contract.UNIT_STATES[kind], f"the states of a {kind} have changed (range, prepare, reload, DEFCON)"
    assert details.option(details.state) is not None
    now = next(state for state in details.states if state.raw["current"])
    assert now.name == details.state and now.allowed, "the present state counts as allowed, even where DEFCON does not let it do anything yet"
    for state in details.states:
        assert state.allowed == (state.reason is None)
        assert state.allowed or state.defcon < 5


def test_what_toolbox_calls_nuclear_exists() -> None:
    from defcon_ai.toolbox import NUCLEAR_STATES

    for kind, names in NUCLEAR_STATES.items():
        assert set(names) <= contract.UNIT_STATES[kind].keys()


def test_the_states_that_the_tool_order_tells_models_about_exist() -> None:
    """The note on `state` lists them as "silo: launch, defend. airbase: fighters, bombers. ..."."""
    from defcon_ai.toolbox import Toolbox

    note = typing.get_type_hints(Toolbox.order, include_extras=True)["state"].__metadata__[0].text
    listed = {}
    for sentence in note.split(". "):
        kind, colon, names = sentence.partition(":")
        if colon and kind.strip() in contract.UNIT_STATES:
            listed[kind.strip()] = {name.strip(" .") for name in names.split(",")}
    assert {"silo", "airbase", "carrier", "sub", "bomber"} <= listed.keys(), f"the note on `state` has another form now, so this test cannot read it: {note}"
    for kind, names in listed.items():
        assert names <= contract.UNIT_STATES[kind].keys(), f"the tool `order` tells models about states of a {kind} that do not exist: {names - contract.UNIT_STATES[kind].keys()}"


def test_targets(placed: tuple[GameClient, int]) -> None:
    client, _ = placed
    silo = contract.first_of(client, "silo")["id"]
    assert client.targets(silo) == [], "a silo that defends has nothing to shoot at now"
    found = client.targets(silo, "launch", 100)
    nothing_drifted(drift_of_all(contract.TARGET, (target.raw for target in found), "targets"))
    assert found and all(target.type == "city" and target.name and target.team != client.status().team for target in found)
    assert [target.population for target in found] == sorted((target.population or 0 for target in found), reverse=True), "best first"
    assert len(client.targets(silo, "launch", 3)) == 3
    refused_with(client, "bad_params", "targets", id=silo, limit=101)
    refused_with(client, "bad_params", "targets", id=silo, state="dance")


def test_can_move_fleet(placed: tuple[GameClient, int]) -> None:
    client, number = placed
    fleet = client.state("fleets").fleets[0]
    there = client.can_move_fleet(number, round(fleet.lon - 3), round(fleet.lat))
    nothing_drifted(drift(contract.CAN_MOVE, there, "can_move_fleet"))
    refused = client.can_move_fleet(number, 10.0, 50.0)
    nothing_drifted(drift(contract.CAN_MOVE, refused, "can_move_fleet"))
    assert not refused["ok"] and refused["reason"] and refused["eta"] is None


def test_signatures_of_the_client_know_every_parameter() -> None:
    """Parameters that GameClient cannot pass on. `measure` has two positions, `help` is not for its users."""
    other_names = {"measure": {"from": "start", "to": "end"}, "state": {"sections": "sections"}, "batch": {"orders": "orders"}, "suggest_placement": {}}
    for method, params in METHODS.items():
        if method in ("hello", "help") or not hasattr(GameClient, CLIENT_NAMES.get(method, method)):
            continue
        known = set(inspect.signature(getattr(GameClient, CLIENT_NAMES.get(method, method))).parameters)
        for name in (word.rstrip("?") for word in params.split()):
            assert other_names.get(method, {}).get(name, name) in known, f"GameClient.{CLIENT_NAMES.get(method, method)} does not know the parameter {name}"
