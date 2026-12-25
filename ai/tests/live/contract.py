"""The agent API as build 5b of the game speaks it, as data: which fields every answer and every event has, and what kind of value.

docs/AGENT_API_OBSERVED.md tells the same in words. The tests in this folder hold the engine against it, in both directions: a field that is
gone and a field that is new are both drift. When a test fails because the engine has changed on purpose, change the table here and the
document, and look whether models.py wants to know about it.

A shape is a dictionary of field names. The words behind a name say what the value is:

    int number text flag list object any        what it is. "number" may or may not have decimals: the game writes 7, not 7.0
    null                                        it may be null, too
    absent                                      it may be missing
"""

from __future__ import annotations

import time
from typing import Any, Callable, Iterable, Iterator, Mapping, TypeVar

import pytest

from .conftest import FIRST_PORT
from defcon_ai import launcher
from defcon_ai.client import GameClient
from defcon_ai.errors import ApiError, DefconError

T = TypeVar("T")
Shape = Mapping[str, str]

# ---------------------------------------------------------------------------------------------------------------------
# Answers

HELLO: Shape = {"protocol": "int", "game": "text", "version": "text", "headless": "flag"}

STATUS: Shape = {
    "phase": "text", "connection": "object null", "team": "int null", "name": "text null", "spectator": "flag", "time": "number null", "clock": "text null",
    "defcon": "int null", "next_defcon_in": "number null", "speed": "int null", "speed_requests": "object", "speeds_allowed": "list", "teams": "list",
    "spectators": "list", "victory_timer": "number null", "winner": "int null", "draw": "flag", "error": "text null", "can_see": "flag",
}
CONNECTION: Shape = {"host": "text", "port": "int", "hosting": "flag", "latency_real": "number", "in_sync": "flag"}
SEAT: Shape = {"id": "int", "name": "text", "kind": "text", "alliance": "int", "ready": "flag", "territories": "list", "score": "number"}

OPTION: Shape = {"name": "text", "value": "any", "editable": "flag", "min": "int absent", "max": "int absent", "default": "int absent", "choices": "list absent",
                 "max_length": "int absent"}

STATE: Shape = {
    "time": "number", "defcon": "int", "me": "object null", "teams": "list", "units": "list", "fleets": "list", "enemies": "list", "allies": "list", "nukes": "list",
    "cities": "list", "votes": "list", "threats": "object", "earth": "object",
}
ME: Shape = {
    "team": "int", "name": "text", "alliance": "int", "territories": "list", "units_left": "object", "credits": "int null", "unit_costs": "object absent", "nukes": "object",
    "score": "number", "population": "int", "population_start": "int", "kills": "int", "deaths": "int", "collateral": "int", "codes": "flag",
}
TEAM: Shape = {
    "id": "int", "name": "text", "kind": "text", "alliance": "int", "ally": "flag", "ceasefire": "flag null", "shares_radar": "flag", "we_ceasefire": "flag",
    "we_share_radar": "flag", "territories": "list", "score": "number", "population": "int", "kills": "int", "deaths": "int", "collateral": "int", "nukes": "int null",
}
UNIT: Shape = {
    "id": "int", "type": "text", "lon": "number", "lat": "number", "state": "text", "ready_in": "number", "switching_in": "number", "life": "int", "nukes": "int null",
    "fighters": "int null", "bombers": "int null", "radar": "number", "range": "number", "target": "int null", "queue": "int", "fleet": "int null",
}
MOVES: Shape = {"heading": "number absent", "speed": "number absent"}           # Ships have these while their fleet sails
FLIES: Shape = {"heading": "number absent", "speed": "number absent", "fuel": "number null", "destination": "object null", "landing": "int null"}
UNIT_EXTRAS: Mapping[str, Shape] = {"battleship": MOVES, "carrier": MOVES, "sub": MOVES, "fighter": FLIES, "bomber": FLIES, "nuke": FLIES}
UNIT_STATE: Shape = {
    "name": "text", "current": "flag", "left": "int", "range": "number", "prepare": "number", "reload": "number", "defcon": "int", "allowed": "flag", "reason": "text null",
}
FLEET: Shape = {
    "id": "int", "lon": "number", "lat": "number", "units": "list", "moving": "flag", "target": "object null", "eta": "number null", "speed": "number",
}
ENEMY: Shape = {
    "id": "int", "type": "text", "team": "int", "lon": "number", "lat": "number", "visible": "flag", "seen_ago": "number", "state": "text null",
    "heading": "number absent", "speed": "number absent",
}
MISSILE: Shape = {
    "id": "int", "team": "int", "mine": "flag", "lon": "number", "lat": "number", "altitude": "number null", "target": "object null", "impact_in": "number null",
    "impact_error": "number null", "estimate": "object null", "fraction": "number null", "mirv": "flag", "split_in": "number null", "threatens": "int null",
    "state": "text absent", "visible": "flag", "seen_ago": "number", "heading": "number absent", "speed": "number absent",
}
MISSILE_TARGET: Shape = {"lon": "number", "lat": "number", "id": "int absent", "type": "text absent", "name": "text absent"}
ESTIMATE: Shape = {
    "quality": "text", "lon": "number absent", "lat": "number absent", "semi_major": "number absent", "semi_minor": "number absent", "axis": "number absent",
    "places": "list absent", "places_inside": "int absent",
}
ESTIMATE_PLACE: Shape = {"id": "int", "type": "text", "name": "text absent", "team": "int", "lon": "number", "lat": "number", "inside": "flag"}
IMPACT: Shape = {**MISSILE, "path": "list", "apogee": "number null"}
PATH_POINT: Shape = {"lon": "number", "lat": "number", "altitude": "number", "in": "number"}
THREATS: Shape = {"inbound": "int", "unresolved": "int", "first_impact_in": "number null", "places": "list"}
THREAT_PLACE: Shape = {
    "id": "int", "type": "text", "name": "text absent", "team": "int", "lon": "number", "lat": "number", "missiles": "int", "impact_in": "number",
    "impact_error": "number", "certain": "flag",
}
CITY: Shape = {
    "id": "int", "name": "text", "team": "int", "lon": "number", "lat": "number", "population": "int", "population_start": "int", "capital": "flag",
}
VOTE: Shape = {
    "vote": "int", "what": "text", "by": "int", "team": "int absent", "alliance": "int absent", "yes": "int", "no": "int", "abstain": "int", "needed": "int",
    "seconds_left_real": "number", "my_answer": "text null",
}
EARTH: Shape = {
    "sun": "object", "lights": "int", "lights_start": "int", "fires": "int", "soot": "number", "sunlight": "number", "cooling": "number",
}
TARGET: Shape = {
    "id": "int", "type": "text", "name": "text absent", "team": "int", "lon": "number", "lat": "number", "distance": "number", "odds": "number", "flight_time": "number",
    "state": "text null absent", "population": "int absent", "incoming": "int",
}
SPOT: Shape = {"lon": "number", "lat": "number", "why": "text", "max_ships": "int absent"}
MEASURE: Shape = {
    "distance": "number", "km": "number", "bearing": "number", "nuke_time": "number", "bomber_time": "number", "fighter_time": "number", "ship_distance": "number null",
    "ship_time": "number null",
}
COVERAGE: Shape = {"radar": "flag", "silos": "int", "enemy_silos_known": "int"}
CAN_MOVE: Shape = {"ok": "flag", "distance": "number null", "eta": "number null", "reason": "text null"}
LISTING: Shape = {
    "name": "text", "host": "text", "port": "int", "teams": "int", "max_teams": "int", "password": "flag", "in_progress": "flag", "version": "text",
}
WAITED: Shape = {"reason": "text", "time": "number", "events": "list", "last": "int"}
EVENTS: Shape = {"events": "list", "last": "int", "newest": "int"}
EVENT: Shape = {"event": "text", "seq": "int", "time": "number", "data": "object"}

# ---------------------------------------------------------------------------------------------------------------------
# What the events carry

_THING: Shape = {"id": "int", "type": "text", "lon": "number", "lat": "number"}

EVENT_DATA: Mapping[str, Shape] = {
    "phase": {"phase": "text", "error": "text absent"},
    "defcon": {"level": "int"},
    "speed": {"speed": "int"},
    "chat": {"from": "int null", "name": "text null", "to": "text", "text": "text"},
    "launch": {"team": "int", "lon": "number", "lat": "number", "more": "flag"},
    "sighted": {**_THING, "team": "int"},
    "lost": {**_THING, "fleet": "int absent", "by": "int null absent", "reason": "text null absent"},
    "destroyed": {**_THING, "team": "int", "by": "int null"},
    "city_hit": {"id": "int", "city": "text", "team": "int", "deaths": "int", "left": "int", "by": "int null"},
    "placed": {**_THING, "fleet": "int absent"},
    "arrived": {"lon": "number", "lat": "number", "id": "int absent", "type": "text absent", "fleet": "int absent", "landed_on": "int absent"},
    "idle": {**_THING, "fleet": "int absent", "state": "text", "left": "int"},
    "alliance": {"team": "int", "alliance": "int", "ally": "flag", "shares_radar": "flag"},
    "vote": {**VOTE, "result": "text null"},
    "victory_timer": {"seconds": "number"},
    "finished": {"winner": "int null", "draw": "flag", "scores": "object"},
}
NEVER_SEEN = ("out_of_sync",)           # The game knows this event, but it could not be provoked, so nothing is known about its data

# ---------------------------------------------------------------------------------------------------------------------
# What models.py leaves out. A field may leave this list any time, the tests only mind when one is missing here

NOT_IN_THE_MODELS: Mapping[str, set[str]] = {
    "Me": {"name", "alliance", "unit_costs"},
    "Team": {"collateral", "nukes"},
    "UnitState": {"current"},
    "Enemy": {"heading", "speed"},
    "State": {"earth"},
    "Target": {"state"},
}
MODELS: Mapping[str, Shape] = {
    "Hello": HELLO, "Status": STATUS, "Connection": CONNECTION, "Seat": SEAT, "Me": ME, "Team": TEAM, "Unit": {**UNIT, **FLIES}, "UnitState": UNIT_STATE, "Fleet": FLEET,
    "Enemy": ENEMY, "Missile": MISSILE, "Estimate": ESTIMATE, "Candidate": ESTIMATE_PLACE, "Impact": IMPACT, "Threats": THREATS, "ThreatenedPlace": THREAT_PLACE, "City": CITY, "State": STATE, "Target": TARGET, "Spot": SPOT, "Listing": LISTING, "Event": EVENT, "Waited": WAITED,
}

# ---------------------------------------------------------------------------------------------------------------------
# Units: every state with its range in degrees, the seconds to prepare and to reload, and the DEFCON from which it is allowed

UNIT_STATES: Mapping[str, Mapping[str, tuple[float, float, float, int]]] = {
    "silo": {"launch": (180, 35, 30, 1), "defend": (30, 340, 60, 5), "doomsday": (180, 1, 1, 5)},
    "radar": {"scan": (0, 0, 0, 5)},
    "airbase": {"fighters": (65, 18, 20, 3), "bombers": (140, 120, 120, 3)},
    "battleship": {"attack": (10, 60, 20, 3)},
    "carrier": {"fighters": (45, 10, 20, 3), "bombers": (140, 120, 120, 3), "antisub": (5, 240, 60, 3)},
    "sub": {"passive": (5, 240, 20, 3), "active": (8, 20, 15, 3), "launch": (180, 20, 10, 1), "mirv": (180, 10, 10, 5)},
    "fighter": {"attack": (12, 40, 15, 5)},
    "bomber": {"naval": (20, 60, 30, 3), "launch": (25, 240, 120, 1)},
    "nuke": {"flight": (180, 0, 0, 5), "disarm": (0, 10, 0, 5), "split": (0, 1, 0, 5)},
}
FRESH: Mapping[str, dict[str, int | None]] = {          # What a unit has when it is placed
    "silo": {"life": 45, "nukes": 20, "fighters": None, "bombers": None, "radar": 10},
    "radar": {"life": 1, "nukes": None, "fighters": None, "bombers": None, "radar": 40},
    "airbase": {"life": 18, "nukes": 10, "fighters": 5, "bombers": 5, "radar": 15},
    "battleship": {"life": 3, "nukes": None, "fighters": None, "bombers": None, "radar": 10},
    "carrier": {"life": 3, "nukes": 6, "fighters": 5, "bombers": 2, "radar": 15},
    "sub": {"life": 8, "nukes": 10, "fighters": None, "bombers": None, "radar": 0},
}
USUAL_UNITS = {"silo": 6, "radar": 7, "airbase": 4, "battleship": 12, "carrier": 12, "sub": 12}
DEFCON_BEGINS = {4: 360, 3: 720, 2: 1200, 1: 1800}      # Game seconds

# ---------------------------------------------------------------------------------------------------------------------
# Holding an answer against its shape

_KINDS: Mapping[str, Callable[[Any], bool]] = {
    "int": lambda value: isinstance(value, int) and not isinstance(value, bool),
    "number": lambda value: isinstance(value, (int, float)) and not isinstance(value, bool),
    "text": lambda value: isinstance(value, str),
    "flag": lambda value: isinstance(value, bool),
    "list": lambda value: isinstance(value, list),
    "object": lambda value: isinstance(value, dict),
    "any": lambda value: True,
}


def drift(shape: Shape, data: Any, where: str) -> list[str]:
    """What is different from the table, one sentence for each difference. Nothing if all is as it was."""
    if not isinstance(data, dict):
        return [f"{where} is not an object any more, but {data!r:.80}"]
    found = []
    for name, words in shape.items():
        kind, *more = words.split()
        if name not in data:
            if "absent" not in more:
                found.append(f'{where}: the engine does not send "{name}" any more')
        elif data[name] is None:
            if "null" not in more and kind != "any":
                found.append(f'{where}: "{name}" is null now, it was always a value ({kind})')
        elif not _KINDS[kind](data[name]):
            found.append(f'{where}: "{name}" was {kind}, now it is {data[name]!r:.80}')
    for name in data:
        if name not in shape:
            found.append(f'{where}: "{name}" is new ({data[name]!r:.80}). Add it to tests/live/contract.py and to docs/AGENT_API_OBSERVED.md')
    return found


def drift_of_all(shape: Shape, entries: Iterable[Any], where: str) -> list[str]:
    """The same for a list, each difference once."""
    return list(dict.fromkeys(sentence for entry in entries for sentence in drift(shape, entry, where)))


def drift_of_units(units: Iterable[Mapping[str, Any]], where: str = "state.units", details: bool = False) -> list[str]:
    """Units have more fields when they can move or fly. `details`: answers of `unit`, which have the states, too."""
    found: dict[str, None] = {}
    for unit in units:
        kind = str(unit.get("type"))
        shape = {**UNIT, **UNIT_EXTRAS.get(kind, {}), **({"states": "list"} if details else {})}
        found.update(dict.fromkeys(drift(shape, unit, f"{where} ({kind})")))
    return list(found)


def drift_of_events(events: Iterable[Mapping[str, Any]]) -> list[str]:
    found: dict[str, None] = {}
    for event in events:
        kind = str(event.get("event"))
        found.update(dict.fromkeys(drift(EVENT, event, f"event {kind}")))
        if kind in EVENT_DATA:
            found.update(dict.fromkeys(drift(EVENT_DATA[kind], event.get("data"), f"event {kind}, data")))
        elif kind not in NEVER_SEEN:
            found[f"There is a new kind of event: {kind} {event.get('data')!r:.120}"] = None
    return list(found)


def drift_of_missile(missile: Mapping[str, Any], where: str, shape: Shape = MISSILE) -> list[str]:
    """An entry of `nukes`, or an answer of `impact`, with everything that is in it."""
    found = drift(shape, missile, where)
    if missile.get("target"):
        found += drift(MISSILE_TARGET, missile["target"], f"{where}.target")
    if missile.get("estimate"):
        found += drift(ESTIMATE, missile["estimate"], f"{where}.estimate")
        found += drift_of_all(ESTIMATE_PLACE, missile["estimate"].get("places") or [], f"{where}.estimate.places")
    return found


def nothing_drifted(found: list[str]) -> None:
    assert not found, "The engine speaks another agent API than build 5b did:\n  " + "\n  ".join(found)


# ---------------------------------------------------------------------------------------------------------------------
# Working with a client


def refusal(client: GameClient, method: str, /, **params: Any) -> ApiError:
    """The error that a request gets. Fails if it gets none."""
    try:
        answer = client.request(method, params or None)
    except ApiError as error:
        return error
    raise AssertionError(f"The engine accepts {method} {params} now and answers {answer!r:.200}. It was refused in build 5b.")


def refused_with(client: GameClient, code: str, method: str, /, **params: Any) -> str:
    """Fails unless the request is refused with this code. Returns the message."""
    error = refusal(client, method, **params)
    assert error.code == code, f"{method} {params} was refused with {code} in build 5b, now with {error.code}: {error.message}"
    return error.message


def eventually(condition: Callable[[], T | None], what: str, timeout: float = 10.0, pause: float = 0.05) -> T:
    """Orders take effect when the server sends them back. Waits until the condition gives something true, and returns that."""
    give_up = time.monotonic() + timeout
    while True:
        value = condition()
        if value:
            return value
        assert time.monotonic() < give_up, f"This did not happen within {timeout:g} seconds: {what}"
        time.sleep(pause)


def own_unit(client: GameClient, id: int) -> dict[str, Any] | None:
    return next((unit.raw for unit in client.state("units").units if unit.id == id), None)


def first_of(client: GameClient, kind: str) -> dict[str, Any]:
    """Our first unit of a type, as `state` lists it."""
    found = next((unit.raw for unit in client.state("units").units if unit.type == kind), None)
    assert found, f"there is no {kind}"
    return found


def place_some(client: GameClient, silos: int = 1, radars: int = 1, airbases: int = 1, ships: tuple[str, ...] = ("battleship", "carrier", "sub")) -> int:
    """Places a few buildings and one fleet where the game suggests, and waits until they are there. Returns the number of the fleet."""
    before = len(client.state("units").units)
    for kind, count in (("silo", silos), ("radar", radars), ("airbase", airbases)):
        if count:
            for spot in client.suggest_placement(kind, count):
                client.place(kind, spot.lon, spot.lat)
    fleet = -1
    if ships:
        spot = next(spot for spot in client.suggest_placement(ships[0], 12) if spot.max_ships is None or spot.max_ships >= len(ships))
        fleet = client.place_fleet(ships, spot.lon, spot.lat)
    wanted = before + silos + radars + airbases + len(ships)
    eventually(lambda: len(client.state("units").units) >= wanted, f"{wanted} units are placed")
    return fleet


def newest(client: GameClient) -> int:
    """Number of the latest event."""
    return int(client.request("events", {"limit": 1})["newest"])


def raw_events(client: GameClient, since: int, *kinds: str) -> list[dict[str, Any]]:
    """Events after a number, as the engine sent them."""
    answer = client.request("events", {"since": since, "limit": 2000})
    return [event for event in answer["events"] if not kinds or event["event"] in kinds]


def an_event(client: GameClient, since: int, kind: str, timeout: float = 10.0, **wanted: Any) -> dict[str, Any]:
    """Waits for an event of a kind whose data has these values, and returns it."""

    def found() -> dict[str, Any] | None:
        return next((event for event in raw_events(client, since, kind) if all(event["data"].get(name) == value for name, value in wanted.items())), None)

    return eventually(found, f"an event {kind} {wanted or ''}", timeout)


# ---------------------------------------------------------------------------------------------------------------------
# A second player


@pytest.fixture(scope="module")
def guest_info(client_info: launcher.ClientInfo) -> Iterator[launcher.ClientInfo]:
    """One more headless client, for tests that need somebody else in the match. Import it together with `guest`."""
    try:
        info = launcher.start(name="Guest", port=launcher.free_port(FIRST_PORT), eyes=False)
    except DefconError as error:
        pytest.skip(f"no second game client can be started here: {error.message}")
    try:
        yield info
    finally:
        launcher.stop(info)


def to_idle(client: GameClient) -> None:
    if client.status().phase != "idle":
        client.leave()
        client.wait_for_phase("idle", timeout=20.0)


def two_seats(host: GameClient, guest: GameClient, options: dict[str, Any] | None = None, territories: tuple[str, str] = ("europe", "russia"), speed: int = 1) -> int:
    """Hosts a match, lets the guest join, chooses territories and waits until the match runs for both. Returns its port.

    The options need about three seconds after `host` until the game knows them, see `test_contract_lobby.py`.
    """
    to_idle(host)
    to_idle(guest)
    port = host.host_game("Two seats", max_teams=2, options=options)
    host.wait_for_phase("lobby")
    guest.join("127.0.0.1", port)
    guest.wait_for_phase("lobby")
    for client, territory in ((host, territories[0]), (guest, territories[1])):
        client.set_territory(territory)
    if options:
        eventually(lambda: all(entry["value"] == options[entry["name"]] for entry in host.options() if entry["name"] in options), "the options of the match are set")
    eventually(lambda: sorted(name for seat in host.status().teams for name in seat.territories) == sorted(territories), "both have their territory")
    for client in (host, guest):
        client.ready()
    for client in (host, guest):
        client.wait_for_phase("playing", timeout=30.0)
        client.set_speed(speed)
    eventually(lambda: host.status().speed == speed, f"the match runs at speed {speed}")
    return port


def run_until(clients: Iterable[GameClient], defcon: int, timeout: float) -> None:
    """Lets the match run at 20x until a DEFCON level, then at speed 1."""
    clients = list(clients)
    for client in clients:
        client.set_speed(20)

    def reached() -> bool:
        status = clients[0].status()
        assert status.phase == "playing", f"the match is not running any more, the phase is {status.phase} ({status.error}). Does another program use the client of the tests?"
        return status.defcon <= defcon

    eventually(reached, f"DEFCON {defcon}", timeout, 0.2)
    for client in clients:
        client.set_speed(1)
    eventually(lambda: clients[0].status().speed == 1, "the match runs at speed 1")
