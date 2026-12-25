"""Aircraft and guns once more: who goes where when there are several of each, which base still has room, whose fuel does not last, and what the answer says of it."""

from __future__ import annotations

import copy
import re
from typing import Any

import pytest

from defcon_ai import geo
from defcon_ai.autopilot import Reflexes
from defcon_ai.board import Board
from defcon_ai.client import GameClient
from defcon_ai.errors import ApiError
from defcon_ai.models import BUILDINGS
from defcon_ai.places import describe
from defcon_ai.toolbox import Toolbox
from defcon_ai.tooling import ToolFailure
from defcon_testkit import defect

# What the game says of each state: how far it reaches in degrees, seconds to switch to it, seconds from one shot to the next
STATES: dict[str, dict[str, tuple[int, int, int]]] = {
    "airbase": {"fighters": (65, 18, 20), "bombers": (140, 120, 120)},
    "carrier": {"fighters": (45, 10, 20), "bombers": (140, 120, 120), "antisub": (5, 240, 60)},
    "silo": {"launch": (180, 35, 30), "defend": (30, 340, 60), "doomsday": (180, 1, 1)},
    "sub": {"passive": (5, 240, 20), "active": (8, 20, 15), "launch": (180, 20, 10), "mirv": (180, 10, 10)},
    "battleship": {"attack": (10, 60, 20)}, "fighter": {"attack": (12, 40, 15)}, "bomber": {"naval": (20, 60, 30), "launch": (25, 240, 120)}}
FRESH: dict[str, dict[str, Any]] = {
    "airbase": {"state": "fighters", "fighters": 5, "bombers": 5, "nukes": 10}, "carrier": {"state": "fighters", "fighters": 5, "bombers": 2, "nukes": 6},
    "silo": {"state": "defend", "nukes": 20}, "sub": {"state": "passive", "nukes": 10}, "battleship": {"state": "attack"},
    "fighter": {"state": "attack", "fuel": 45.0}, "bomber": {"state": "naval", "fuel": 150.0, "nukes": 0}}
ROOM = {"airbase": {"fighter": 10, "bomber": 10}, "carrier": {"fighter": 5, "bomber": 2}}
LOOKS = ("status", "state", "events", "measure", "unit")


class Sky(GameClient):
    """The real client on a match made by hand. What the game would say is worked out by docs/AGENT_API_OBSERVED.md, in its own words where a tape has them. Everything is on
    the equator unless a test says otherwise, so the longitude is the way to fly, and the cities of the enemy are called after theirs. `Home` is ours."""

    def __init__(self, defcon: int = 3) -> None:
        super().__init__(name="made by hand")
        self.time, self.defcon = 1000.0, defcon
        self.units: dict[int, dict[str, Any]] = {}
        self.fleets: dict[int, dict[str, Any]] = {}
        self.enemies: list[dict[str, Any]] = []
        self.cities = [{"id": 100001, "name": "Home", "team": 0, "lon": -20.0, "lat": 0.0, "population": 9_000_000}]
        for number in (8, 10, 20, 30, 40, 60, 80):
            self.cities.append({"id": 100000 + number, "name": f"City {number}", "team": 1, "lon": float(number), "lat": 0.0, "population": 5_000_000})
        self.fallen: set[int] = set()               # Destroyed since the board has looked
        self.odds: dict[int, int] = {}
        self.tells = True                           # Whether the answer to an attack says that the fleet sails after its target
        self.orders: list[tuple[str, dict[str, Any]]] = []

    def add(self, id: int, type: str, lon: float, lat: float = 0.0, **more: Any) -> "Sky":
        self.units[id] = {"id": id, "type": type, "lon": lon, "lat": lat, "queue": 0, **FRESH[type], **more}
        if "fleet" in more:
            self.fleets.setdefault(more["fleet"], {"id": more["fleet"], "lon": lon, "lat": lat, "units": [], "moving": False, "target": None})["units"].append(id)
        return self

    def given(self, method: str) -> list[dict[str, Any]]:
        return [params for name, params in self.orders if name == method]

    def request(self, method: str, params: dict[str, Any] | None = None, timeout: float | None = None) -> Any:
        if method == "batch":
            return {"results": [self._entry(order["method"], order["params"]) for order in (params or {})["orders"]]}
        answer = getattr(self, f"on_{method}")(**(params or {}))
        if method not in LOOKS:
            self.orders.append((method, dict(params or {})))
        return copy.deepcopy(answer)

    def _entry(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        try:
            return {"result": self.request(method, params)}
        except ApiError as error:
            return {"error": {"code": error.code, "message": error.message}}

    # Looking

    def on_status(self) -> dict[str, Any]:
        return {"phase": "playing", "team": 0, "time": self.time, "defcon": self.defcon, "speed": 20, "teams": [{"id": 0, "kind": "me"}, {"id": 1, "kind": "human"}]}

    def on_state(self) -> dict[str, Any]:
        return {"time": self.time, "defcon": self.defcon, "me": {"team": 0}, "teams": [{"id": 1, "name": "Red", "kind": "human"}], "units": list(self.units.values()),
                "fleets": list(self.fleets.values()), "enemies": self.enemies, "cities": self.cities, "nukes": []}

    def on_events(self, since: int = 0, limit: int = 100) -> dict[str, Any]:
        return {"events": [], "last": 0, "newest": 0}

    def on_measure(self, **_: Any) -> dict[str, Any]:
        return {"distance": 179.0, "nuke_time": 1406, "bomber_time": 3580, "fighter_time": 1790, "ship_distance": 179.0, "ship_time": 5967}

    def on_unit(self, id: int) -> dict[str, Any]:
        unit = self._unit(id)
        left = {"fighters": unit.get("fighters"), "bombers": unit.get("bombers"), "launch": unit.get("nukes"), "mirv": 10, "doomsday": 10}
        return {**unit, "states": [{"name": name, "range": reach, "prepare": prepare, "reload": reload, "left": left[name] if left.get(name) is not None else -1}
                                   for name, (reach, prepare, reload) in STATES[unit["type"]].items()]}

    def _unit(self, id: int) -> dict[str, Any]:
        if id not in self.units or id in self.fallen:
            raise ApiError(f"There is no unit {id}. Your units are in 'units' in state. It may have been destroyed or have landed.", "no_such_unit")
        return self.units[id]

    # Orders

    def on_set_state(self, id: int, state: str) -> dict[str, Any]:
        unit = self._unit(id)
        unit.update(state=state, queue=0)
        return {"ready_in": STATES[unit["type"]][state][1]}

    def on_move(self, id: int, lon: float, lat: float) -> dict[str, Any]:
        unit = self._unit(id)
        unit.update(destination={"lon": lon, "lat": lat}, landing=None)
        return self._flight(unit, lon, lat)

    def on_land(self, id: int, target: int) -> dict[str, Any]:
        plane, base = self._unit(id), self._unit(target)
        if base["type"] not in ROOM:
            raise ApiError(f"Aircraft can only land on an airbase or a carrier, and unit {target} is a {base['type']}.", "invalid_target")
        plane.update(landing=target, destination={"lon": base["lon"], "lat": base["lat"]})
        answer = self._flight(plane, base["lon"], base["lat"])
        if base[f"{plane['type']}s"] >= ROOM[base["type"]][plane["type"]]:
            answer.setdefault("warning", "There is no room on it now. The aircraft will go on to the nearest place that has some.")
        return answer

    @staticmethod
    def _flight(plane: dict[str, Any], lon: float, lat: float) -> dict[str, Any]:
        way = geo.distance(plane["lon"], plane["lat"], lon, lat)
        lost = {"warning": f"It has fuel for {plane['fuel']:.1f} degrees and this is {way:.1f} away: it will be lost on the way."} if way > plane["fuel"] else {}
        return {"flight_time": round(way / (0.1 if plane["type"] == "fighter" else 0.05)), **lost}

    def on_attack(self, id: int, target: int | None = None, lon: float = 0.0, lat: float = 0.0) -> dict[str, Any]:
        unit, thing = self._unit(id), next((thing for thing in [*self.cities, *self.enemies] if thing["id"] == target), None)
        lon, lat = (thing["lon"], thing["lat"]) if thing else (lon, lat)
        name, state, way = f"{unit['type'].capitalize()} {id}", unit["state"], geo.distance(unit["lon"], unit["lat"], lon, lat)
        reach, fixed = STATES[unit["type"]][state][0], thing is not None and thing.get("type", "city") in ("city", *BUILDINGS)
        if fixed and state in ("fighters", "attack", "active", "passive") or thing is None and unit["type"] in ("battleship", "fighter"):
            raise ApiError(f"{name} is in state '{state}' and can only shoot at ships and aircraft that it can see, by 'target'.", "invalid_target")
        if state in ("fighters", "bombers"):
            if way > reach:
                raise ApiError(f"That is {way:.1f} degrees away. {name} reaches {reach} in state '{state}'.", "out_of_range")
            if unit[state] <= unit["queue"]:
                raise ApiError(f"{name} has no {state} left that no order has claimed.", "none_left")
            unit["queue"] += 1
            if fixed:                               # As if a bomber could fire at once
                return {"flight_time": round(max(0.0, way - 25.0) / 0.05 + geo.nuke_time(min(way, 25.0)))}
            return {"flight_time": round(way / (0.1 if state == "fighters" else 0.05))}
        if unit["type"] == "battleship":
            if way > reach:
                self.fleets[unit["fleet"]].update(moving=True, target={"lon": lon, "lat": lat})
            return {"odds": self.odds.get(id, 20), **({"pursuing": way > reach} if self.tells else {})}
        unit["queue"] += 1
        return {"launch_in": 0, "flight_time": round(geo.nuke_time(way))}


@pytest.fixture(autouse=True)
def _usual_speeds(monkeypatch: pytest.MonkeyPatch) -> None:
    """The board sets them to what `measure` says. After the test they are again what they were."""
    for name in ("NUKE_SPEED", "SHIP_SPEED", "SUB_SPEED", "BOMBER_SPEED", "FIGHTER_SPEED"):
        monkeypatch.setattr(geo, name, getattr(geo, name))


def seat(game: Sky) -> Toolbox:
    tools = Toolbox(Board(game), confirm_for=0.0)
    tools.board.refresh()
    return tools


def read(game: Sky, units: list[str], action: Any, **more: Any) -> tuple[str, bool]:
    """What the model reads, and whether it hears that something went wrong."""
    try:
        outcome = seat(game).order(units, action, **more)
    except ToolFailure as error:
        return error.message, True
    return outcome.text, outcome.trouble


def landed(game: Sky) -> list[tuple[int, int]]:
    return [(order["id"], order["target"]) for order in game.given("land")]


CARRIER = {"id": 9, "type": "carrier", "team": 1, "lon": 35.0, "lat": 0.0, "visible": True}


# ---------------------------------------------------------------------------------------------------------------------
# Who goes where


def test_of_five_aircraft_for_two_places_all_five_fly() -> None:
    game = Sky().add(1, "airbase", 0.0)
    for id, lon in enumerate((2.0, 4.0, 6.0, 9.0, 15.0), 40):
        game.add(id, "bomber", lon)
    text, _ = read(game, ["all bombers"], "move", to="City 10; City 20")
    assert text == "u43, u42, u40 fly to City 10; u44, u41 fly to City 20."
    assert [(order["id"], order["lon"]) for order in game.given("move")] == [(43, 10.0), (42, 10.0), (40, 10.0), (44, 20.0), (41, 20.0)]


def test_without_a_count_every_place_gets_an_aircraft() -> None:
    """One airbase has aircraft enough for three places, and nobody has to do the sum."""
    game = Sky().add(1, "airbase", 0.0)
    text, wrong = read(game, ["u1"], "attack", state="fighters", to="City 10; City 20; City 30")
    assert sorted(order["lon"] for order in game.given("attack")) == [10.0, 20.0, 30.0] and "Nobody is left" not in text and not wrong


def test_whoever_is_near_one_of_several_goals_is_not_left_alone_for_the_other() -> None:
    """u40 is right at City 20, and 60 degrees from City 80. Left alone is only u42, who is far from both."""
    game = Sky().add(1, "airbase", 0.0).add(40, "bomber", 20.0).add(41, "bomber", 50.0).add(42, "bomber", -90.0)
    text, _ = read(game, ["all bombers"], "move", to="City 20; City 80")
    assert {order["id"] for order in game.given("move")} == {40, 41} and "Left alone, because they are far from there: u42 (110 degrees)." in text


def test_whoever_is_named_goes_however_the_names_are_written() -> None:
    """Many models write all names into one text."""
    game = Sky().add(1, "airbase", 0.0).add(40, "bomber", 20.0).add(42, "bomber", -90.0)
    text, _ = read(game, ["u40, u42"], "move", to="City 20")
    assert [order["id"] for order in game.given("move")] == [40, 42] and "Left alone" not in text


@defect("toolbox.py:1319-1344", "the tool knows how many aircraft each base has, and does not look. The nearest base gets more places "
                                "than it has fighters, the game refuses what is too much, and another base that has enough of them sends "
                                "a second one to a place that has one already. City 20 gets nobody, and the answer does not say so")
def test_a_base_gets_no_more_places_than_it_has_aircraft() -> None:
    game = Sky().add(1, "airbase", 0.0, fighters=1).add(2, "airbase", 0.0, 10.0)
    read(game, ["u1", "u2"], "attack", state="fighters", to="City 10; City 20; 5,-5")
    assert sorted((order["lon"], order["lat"]) for order in game.given("attack")) == [(5.0, -5.0), (10.0, 0.0), (20.0, 0.0)]


@defect("toolbox.py:1329-1343", "`Nobody is left for ...` is only said when the count is used up. When it is the aircraft that "
                                "are used up, the answer has the refusal of the game, and none of the places that nobody flies to")
def test_places_that_get_nobody_because_the_base_is_empty_are_named() -> None:
    game = Sky().add(1, "airbase", 0.0, fighters=1)
    text, wrong = read(game, ["u1"], "attack", state="fighters", to="City 10; City 20; City 30")
    assert text.startswith("Fighters to City 10: 1 from u1") and wrong
    assert "City 20" in text and "City 30" in text


@defect("toolbox.py:1083-1093", "places for which there is no aircraft are passed over. Whoever sends one bomber "
                                "to three places reads that it flies to the first, and nothing of the other two")
def test_places_for_which_there_is_no_aircraft_in_the_air_are_named() -> None:
    """From a base the answer says it: `Nobody is left for City 30.`"""
    game = Sky().add(1, "airbase", 0.0).add(40, "bomber", 5.0)
    text, _ = read(game, ["u40"], "move", to="City 10; City 20; City 30")
    assert "u40 flies to City 10" in text and len(game.given("move")) == 1
    assert "City 20" in text and "City 30" in text


# ---------------------------------------------------------------------------------------------------------------------
# Whether the fuel lasts


def test_a_carrier_near_the_goal_is_a_way_home() -> None:
    """40 degrees out of the 45 that a fighter flies. A carrier three degrees behind the goal takes it in."""
    for carrier in (True, False):
        game = Sky().add(1, "airbase", 0.0).add(50, "fighter", 20.0, fuel=25.0)
        if carrier:
            game.add(2, "carrier", 43.0, fleet=1)
        started, _ = read(game, ["u1"], "attack", state="fighters", to="City 40")
        flying, _ = read(game, ["u50"], "move", to="City 40")
        assert started == f"Fighters to City 40: 1 from u1 (40 degrees, 400 s{'' if carrier else ', no fuel to come back'})."
        assert flying == "u50 flies to City 40." + ("" if carrier else " No fuel for the way back: u50 (fuel for 25 degrees, 20 to fly).")
    nowhere_to_go = Sky().add(50, "fighter", 20.0, fuel=45.0)
    assert "No fuel for the way back: u50 (fuel for 45 degrees, 20 to fly)." in read(nowhere_to_go, ["u50"], "move", to="City 40")[0]


@defect("toolbox.py:1085-1087", "`towards` is only understood by aircraft on the ground. One in the air is sent all the way and falls "
                                "into the sea, although the description of `to` promises both the same: as far as their fuel lasts")
def test_an_aircraft_in_the_air_flies_towards_a_place_as_far_as_its_fuel_lasts() -> None:
    game = Sky().add(1, "airbase", 0.0).add(40, "bomber", 5.0, fuel=60.0)
    read(game, ["u40"], "move", to="towards 100,0")
    assert [order["id"] for order in game.given("move")] == [40]
    assert 50.0 < game.given("move")[0]["lon"] - 5.0 <= 60.0


@defect("toolbox.py:1351-1354", "`towards` means as far as the fuel lasts, and that is 149 degrees for a bomber. The game lets it go no farther than 140 "
                                "from its base, and refuses the order: from South America towards somebody in South Asia, 149 degrees away, no bomber starts", at="== [1]")
def test_bombers_fly_towards_the_other_side_of_the_earth_as_far_as_the_game_lets_them() -> None:
    game = Sky().add(1, "airbase", 0.0)
    read(game, ["u1"], "attack", state="bombers", to="towards 170,0")
    assert [order["id"] for order in game.given("attack")] == [1]
    assert 130.0 < game.given("attack")[0]["lon"] <= 140.0


@defect("toolbox.py:1390-1395", "a bomber does not fly to the city, it fires its missile 25 degrees before it and turns round there. The answer counts "
                                "the whole way twice, and says of bombers for everything between 75 and 99 degrees away that they do not come back")
def test_a_bomber_that_fires_from_afar_has_the_fuel_to_come_back() -> None:
    """80 degrees: 55 out and 55 back, of the 150 for which it has fuel. (docs/AGENT_API_OBSERVED.md, section 9)"""
    game = Sky(defcon=1).add(1, "airbase", 0.0, state="bombers")
    text, _ = read(game, ["u1"], "attack", target="City 80")
    assert text.startswith("Bombers to c80 City 80: 1 from u1 (80 degrees, ")
    assert "no fuel" not in text


@pytest.mark.parametrize("city, told, taken", [(8, 63, 260), (20, 157, 304), (30, 296, 382)])
@defect("toolbox.py:1367-1368", "the flight time is handed on as the game gives it, and the game forgets that a bomber cannot fire in its first 240 seconds. `options` "
                                "and `strike` know it. Whoever sends a bomber at a city 8 degrees away reads that it hits after one minute, and it takes more than four")
def test_a_bomber_needs_four_minutes_before_it_can_fire(city: int, told: int, taken: int) -> None:
    """`taken` was measured on the engine (docs/AGENT_API_OBSERVED.md, section 9)."""
    game = Sky(defcon=1).add(1, "airbase", 0.0, state="bombers")
    text, _ = read(game, ["u1"], "attack", target=f"City {city}")
    found = re.search(rf"^Bombers to c{city} City {city}: 1 from u1 \({city} degrees, (\d+) s", text)
    assert found
    assert int(found[1]) != told and abs(int(found[1]) - taken) < 15


# ---------------------------------------------------------------------------------------------------------------------
# Landing


def test_whoever_finds_no_room_is_told_of() -> None:
    game = Sky().add(1, "airbase", 0.0, fighters=9)
    for id in (50, 51, 52):
        game.add(id, "fighter", 3.0 + id / 100)
    text, wrong = read(game, ["all fighters"], "land")
    assert text.startswith("u50 lands at u1. Refused for u51, u52: there is no airbase or carrier with room") and wrong
    assert landed(game) == [(50, 1)]


def test_the_last_place_of_a_base_is_given_away_once() -> None:
    """The game shows only later who flies there, so those that were just sent have to be counted."""
    game = Sky().add(1, "airbase", 0.0, fighters=9).add(2, "airbase", 0.0, 20.0)
    for id in (50, 51, 52):
        game.add(id, "fighter", 3.0)
    read(game, ["all fighters"], "land")
    assert landed(game) == [(50, 1), (51, 2), (52, 2)]


@defect("toolbox.py:1239", "with every aircraft that looks for room those of the other type are forgotten, although they are on their way. As soon as "
                           "a bomber stands between two fighters in the list, the second fighter is sent to the place that the first one has taken")
def test_a_bomber_between_two_fighters_does_not_make_their_base_larger() -> None:
    game = Sky().add(1, "airbase", 0.0, fighters=9).add(2, "airbase", 0.0, 20.0).add(50, "fighter", 3.0).add(51, "bomber", 3.0).add(52, "fighter", 3.0)
    read(game, ["all aircraft"], "land")
    assert landed(game)[:2] == [(50, 1), (51, 1)]
    assert landed(game)[2] == (52, 2)


@pytest.mark.parametrize("who", ["the player", "the reflexes"])
@defect("toolbox.py:1239-1240", "an aircraft that was on its way to another base counts there and not where we have just sent it, until the board looks "
                                "again. So all that turn round get the same place: in the recorded match five bombers go to a carrier that has room for two")
def test_aircraft_that_are_sent_to_another_base_take_their_places_there(who: str) -> None:
    """Both fly to u3, which is full. u1 is near and has one place, u2 is farther away and has five."""
    game = Sky().add(1, "airbase", 0.0, fighters=9).add(2, "airbase", 0.0, 20.0).add(3, "airbase", 0.0, -30.0, fighters=10)
    for id in (50, 51):
        game.add(id, "fighter", 3.0, fuel=29.0, landing=3)
    if who == "the player":
        read(game, ["all fighters"], "land")
    else:
        assert Reflexes(seat(game)).run() == ["no room where they were going to land: u50, u51 sent to other bases"]
    assert landed(game)[0] == (50, 1)
    assert landed(game)[1:] == [(51, 2)]


@defect("toolbox.py:1087, 1239", "whoever was sent to a base keeps his place there when he is sent somewhere else. While the reflexes are off, "
                                 "which ask for him at every look, the next fighter flies to another base although there is room, or is refused")
def test_whoever_is_sent_elsewhere_gives_his_place_back() -> None:
    game = Sky().add(1, "airbase", 0.0, fighters=9).add(2, "airbase", 0.0, 20.0).add(50, "fighter", 3.0).add(51, "fighter", 4.0)
    tools = seat(game)
    tools.order(["u50"], "land")
    tools.order(["u50"], "move", to="City 20")
    tools.order(["u51"], "land")
    assert landed(game)[0] == (50, 1)
    assert landed(game)[1] == (51, 1)


def test_if_all_bases_that_were_named_are_full_the_nearest_is_taken() -> None:
    """The game sends the aircraft on from there."""
    game = Sky().add(1, "airbase", 0.0, fighters=10).add(2, "airbase", 40.0, fighters=10).add(3, "airbase", 5.0).add(50, "fighter", 3.0)
    read(game, ["u50"], "land", target="u2, u1")
    assert landed(game) == [(50, 1)]


@defect("toolbox.py:1229-1231", "the client drops what the game says to the order, and the tool knows it, too, "
                                "and is silent: `u50 lands at u1`. It does not, it flies on to somewhere else")
def test_an_aircraft_that_is_sent_to_a_full_base_does_not_land_there() -> None:
    game = Sky().add(1, "airbase", 0.0, fighters=10).add(2, "airbase", 0.0, 15.0).add(50, "fighter", 3.0)
    text, _ = read(game, ["u50"], "land", target="u1")
    assert landed(game) == [(50, 1)] and "no room" in game.on_land(50, 1)["warning"], "the game has said it"
    assert re.search(r"no room|full", text)


@defect("toolbox.py:1229-1231", "the client drops the warning of the game, and nobody holds the fuel against the way, as "
                                "`move` does. A fighter with fuel for 4 degrees that is 30 degrees from home `lands at u1`")
def test_whoever_does_not_get_home_is_said_to_be_lost() -> None:
    game = Sky().add(1, "airbase", 0.0).add(50, "fighter", 30.0, fuel=4.0)
    text, _ = read(game, ["u50"], "land")
    assert landed(game) == [(50, 1)] and "lost on the way" in game.on_land(50, 1)["warning"], "the game has said it"
    assert re.search(r"[Ll]ost on the way|fuel for 4 degrees", text)


def test_when_a_base_has_just_been_destroyed_the_next_one_is_tried() -> None:
    game = Sky().add(1, "airbase", 0.0).add(2, "airbase", 0.0, 15.0).add(50, "fighter", 3.0)
    game.fallen.add(1)
    assert read(game, ["u50"], "land") == ("u50 lands at u2.", False)
    game.fallen.add(2)
    text, wrong = read(game, ["u50"], "land")
    assert "There is no unit 2. It may have been destroyed or have landed." in text and wrong


@defect("toolbox.py:1206", 'the descriptions name "c31", and a city, region or sea, as where one can land. Whoever writes what the '
                           'report says of the base, "at Britain", hears: I do not understand the units "britain"', raises=ToolFailure, at='"land", to=')
def test_a_place_to_land_can_be_named_like_every_other_place() -> None:
    game = Sky().add(1, "airbase", 0.0).add(2, "airbase", 22.0).add(50, "fighter", 9.0)
    seat(game).order(["u50"], "land", to="City 20")
    assert landed(game) == [(50, 2)]


# ---------------------------------------------------------------------------------------------------------------------
# Attacking


def test_no_missile_is_fired_before_defcon_1_from_a_unit_that_is_ready_for_it() -> None:
    """Somebody else has brought the submarine into that state, and the game itself would let it fire."""
    game = Sky(defcon=2).add(11, "sub", 0.0, state="mirv", fleet=1)
    text, wrong = read(game, ["u11"], "attack", target="City 10")
    assert text.startswith("No nuclear weapons before DEFCON 1, and it is DEFCON 2.") and wrong and game.orders == []


def test_missiles_that_are_ordered_one_by_one_are_shared_out_and_told() -> None:
    """Ships that shoot follow one target with their whole fleet. Submarines that launch stay where they are, and each has as many shots as were asked for."""
    game = Sky(defcon=1).add(11, "sub", 0.0, state="launch", fleet=1).add(12, "sub", 1.0, state="launch", fleet=1)
    text, wrong = read(game, ["f1"], "attack", target="c20, c30", count=2)
    assert sorted((order["id"], order["target"]) for order in game.given("attack")) == [(11, 100020), (11, 100030), (12, 100020), (12, 100030)]
    # A missile takes 7.854 s for a degree. u12 is 19 degrees from the one and 29 from the other, and needs 10 s from its first shot to its second
    assert text == "4 missiles ordered from u12, u11: c20 City 20 2 (first in 149 s), c30 City 30 2 (first in 238 s)." and not wrong


@pytest.mark.parametrize("goal", [{"to": "Home"}, {"target": "-20,0.5"}], ids=["by its name", "by its position"])
@defect("toolbox.py:1272-1275", "only what has an owner is held against friends and ourselves. A city that is named with `to`, or a position, has none, "
                                "so that order(attack) fires a nuclear missile at our own city, and says when it comes down. `strike` refuses the same")
def test_no_missile_is_ordered_at_our_own_city(goal: dict[str, str]) -> None:
    game = Sky(defcon=1).add(5, "silo", 0.0)
    with pytest.raises(ToolFailure, match="is beside Home, a city of yours or of your ally"):
        seat(game).strike(["-20,0.5"])
    read(game, ["u5"], "attack", state="launch", **goal)
    assert game.given("attack") == []


@pytest.mark.parametrize("units, state", [(["u5"], "fighters"), (["all airbases"], "launch"), (["u1"], "fighter")])
@defect("toolbox.py:1278-1303", "units that do not have the state are left out, and if nobody is left the answer is an empty text, without a refusal: no aircraft "
                                "has started, and the model that wrote `fighter` for `fighters` believes that all is well. `set_state` says which states there are")
def test_a_state_that_nobody_has_is_not_passed_over_in_silence(units: list[str], state: str) -> None:
    game = Sky().add(1, "airbase", 0.0).add(5, "silo", 3.0)
    assert re.search(r"has the states", read(game, units, "set_state", state=state)[0])
    text, wrong = read(game, units, "attack", state=state, to="City 20")
    assert game.orders == []
    assert text and wrong


@defect("toolbox.py:1278-1279", "of the units that were named only those that have the state get the order, and nobody hears of the "
                                "others. Whoever sends an airbase and a fighter that is in the air already waits for two and gets one")
def test_whoever_was_named_and_cannot_do_it_is_mentioned() -> None:
    game = Sky().add(1, "airbase", 0.0).add(50, "fighter", 3.0)
    text, _ = read(game, ["u1", "u50"], "attack", state="fighters", to="City 20")
    assert text.startswith("Fighters to City 20: 1 from u1 ") and len(game.given("attack")) == 1
    assert "u50" in text


@defect("toolbox.py:1278-1282", "the base is switched before anybody has looked whether its aircraft get there. The order is refused, and "
                                "the bombers that waited for their turn are gone all the same, and need two minutes to be ready again")
def test_an_order_that_is_refused_changes_nothing() -> None:
    game = Sky().add(1, "airbase", 0.0, state="bombers", queue=2)
    text, wrong = read(game, ["u1"], "attack", state="fighters", to="City 60")
    assert "City 60 is 60 degrees from u1, and a fighter has fuel for 45: it would be lost on the way." in text and wrong
    assert game.orders == [] and game.units[1]["queue"] == 2


def test_the_chances_of_all_ships_are_told_and_nobody_sails_who_is_near_enough() -> None:
    game = Sky().add(30, "battleship", 28.0, fleet=2).add(31, "battleship", 31.0, fleet=2)
    game.enemies, game.odds = [CARRIER], {30: 10, 31: 30}
    assert read(game, ["f2"], "attack", target="e9") == ("u30, u31 attack e9 carrier, 10-30% to hit with each shot. They go on until it is sunk or out of sight.", False)


@defect("toolbox.py:1342-1343", "a fleet follows one target whatever the count is (line 1319), and all the same the "
                                "answer recommends a higher one. Whoever follows the advice gets the same answer again")
def test_a_higher_count_is_only_recommended_where_it_helps() -> None:
    game = Sky().add(30, "battleship", 28.0, fleet=2)
    game.enemies = [CARRIER, {**CARRIER, "id": 8, "type": "battleship", "lon": 20.0}]
    for count in (None, 10):
        text, _ = read(game, ["f2"], "attack", target="e9, e8", count=count)
        assert "Nobody is left for e8 battleship." in text and {order["target"] for order in game.given("attack")} == {9}
    assert "a higher count" not in text


def test_a_fleet_that_leaves_its_place_for_a_target_is_told_of() -> None:
    """The game sends the whole fleet after what one of its ships attacks. If its answer says so, that is told once, and if it does not, the course of the fleet does."""
    there, before = describe(35.0, 0.0, "fleet"), describe(-10.0, 0.0, "fleet")
    attacks = "u30 attacks e9 carrier, 20% to hit with each shot. It goes on until it is sunk or out of sight."
    game = Sky().add(30, "battleship", 0.0, fleet=3)
    game.enemies = [CARRIER]
    assert read(game, ["u30"], "attack", target="e9") == (f"{attacks} It is out of reach, so f3 sails there with all ships.", False)
    game.tells = False
    game.fleets[3].update(moving=False, target=None)
    assert f"f3 sails to {there} now, after what it attacks. Order it back if you do not want that." in read(game, ["u30"], "attack", target="e9")[0]
    game.fleets[3].update(moving=True, target={"lon": -10.0, "lat": 0.0})
    assert f"f3 sails to {there} now and not to {before} any more, after what it attacks." in read(game, ["u30"], "attack", target="e9")[0]
