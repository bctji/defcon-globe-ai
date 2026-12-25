"""One moment of a match, made by hand, that takes orders: states switch at once, attacks go into the queue, words go into the chat, and the fleet is under way
to where it was sent last. No time passes unless a test says so. Enough for a player that sits in it to be asked, to answer, and to have its orders carried out."""

from __future__ import annotations

import copy
from typing import Any

from defcon_ai.board import Board
from defcon_ai.cockpit import Cockpit
from defcon_ai.errors import ApiError
from defcon_ai.models import Event, State, Status, Target, UnitDetails, Waited
from defcon_ai.toolbox import Toolbox

STATES: dict[str, list[dict[str, Any]]] = {
    "silo": [{"name": "launch", "left": 20, "range": 180, "prepare": 60, "reload": 30}, {"name": "defend", "left": -1, "range": 30, "prepare": 120, "reload": 10}],
    "sub": [{"name": "passive", "left": -1, "range": 0}, {"name": "active", "left": -1, "range": 5}, {"name": "launch", "left": 5, "range": 45, "prepare": 20, "reload": 10}],
    "airbase": [{"name": "fighters", "left": 5, "range": 45, "prepare": 30, "reload": 30}, {"name": "bombers", "left": 5, "range": 140, "prepare": 30, "reload": 30}],
}
CITIES = [(0, "London", 0, 0.0, 52.0, 9.9), (1, "Paris", 0, 2.0, 49.0, 11.9), (25, "Moscow", 2, 38.0, 56.0, 31.6), (26, "Saint Petersburg", 2, 30.0, 60.0, 13.7), (27, "Omsk", 2, 73.0, 55.0, 3.0),
          (66, "Cairo", 1, 31.0, 30.0, 15.4), (67, "Lagos", 1, 3.0, 6.0, 10.3), (68, "Durban", 1, 31.0, -30.0, 2.4)]


class SmallGame:
    host, port, connected, timeout = "127.0.0.1", 0, True, 10.0

    def __init__(self, defcon: int = 1, time: float = 1900.0, humans: bool = False) -> None:
        self.orders: list[tuple[str, dict[str, Any]]] = []
        self.happened: list[Event] = []
        self.phase, self.time, self.defcon, self.speed, self.timer = "playing", time, defcon, 20.0, None
        self.soon: float | None = None if defcon == 1 else 300.0        # Seconds until the next DEFCON
        self.scores = {0: 0, 1: 0, 2: 0}
        self.people = {100000 + id: int(alive * 1e6) for id, _, _, _, _, alive in CITIES}
        kind = "human" if humans else "cpu"
        self.teams = [{"id": 1, "name": "Red", "kind": kind, "alliance": 1, "territories": ["africa"]}, {"id": 2, "name": "Blue", "kind": kind, "alliance": 2, "territories": ["russia"]}]
        self.units = [{"id": 1 + index, "type": "silo", "lon": 5.0 + 3 * index, "lat": 50.0, "state": "defend", "nukes": 20, "queue": 0, "life": 25} for index in range(4)]
        self.units += [{"id": 11 + index, "type": "sub", "lon": 20.0, "lat": 58.0, "state": "passive", "nukes": 5, "queue": 0, "life": 3, "fleet": 1} for index in range(2)]
        self.units += [{"id": 21, "type": "airbase", "lon": 12.0, "lat": 48.0, "state": "fighters", "fighters": 5, "bombers": 4, "nukes": 8, "queue": 0, "life": 15}]
        self.enemies = [{"id": 201, "type": "silo", "team": 2, "lon": 40.0, "lat": 55.0, "visible": True, "state": "defend"}, {"id": 202, "type": "silo", "team": 1, "lon": 20.0, "lat": 5.0, "visible": True, "state": "launch"}]
        self.nukes: list[dict[str, Any]] = []
        self.votes: list[dict[str, Any]] = []
        self.threats: dict[str, Any] | None = None
        self.units_left: dict[str, int] = {}
        self.course: dict[str, float] | None = None                     # Where the fleet is going. Without it the toolbox waits three real seconds to see it sail, and tells it again

    # What a test makes happen

    def happen(self, event: str, **data: Any) -> None:
        self.happened.append(Event(event=event, seq=len(self.happened) + 1, time=self.time, data=data))

    def hit(self, city: int, deaths: float, by: int) -> None:
        id, name, team, *_ = next(entry for entry in CITIES if entry[0] == city)
        self.people[100000 + id] -= int(deaths * 1e6)
        self.happen("city_hit", id=100000 + id, city=name, team=team, deaths=int(deaths * 1e6), left=self.people[100000 + id], by=by)

    # Looking

    def status(self) -> Status:
        seats = [{"id": 0, "name": "Qwen", "kind": "me", "territories": ["europe"], "score": self.scores[0]}, *({**team, "score": self.scores[team["id"]]} for team in self.teams)]
        return Status.read({"phase": self.phase, "team": 0, "name": "Qwen", "time": self.time, "defcon": self.defcon, "next_defcon_in": self.soon, "speed": self.speed,
                            "speeds_allowed": [0, 1, 5, 10, 20], "teams": seats, "victory_timer": self.timer, "winner": 0 if self.phase == "finished" else None})

    def state(self, *_: str) -> State:
        cities = [{"id": 100000 + id, "name": name, "team": team, "lon": lon, "lat": lat, "population": self.people[100000 + id], "population_start": int(alive * 1e6)} for id, name, team, lon, lat, alive in CITIES]
        alive = {team: sum(city["population"] for city in cities if city["team"] == team) for team in (0, 1, 2)}
        value: dict[str, Any] = {
            "time": self.time, "defcon": self.defcon, "cities": cities, "units": self.units, "enemies": self.enemies, "nukes": self.nukes, "votes": self.votes,
            "fleets": [{"id": 1, "lon": 20.0, "lat": 58.0, "units": [11, 12], "moving": self.course is not None, "target": self.course}],
            "me": {"team": 0, "territories": ["europe"], "units_left": self.units_left, "population": alive[0], "population_start": 21_800_000},
            "teams": [{**team, "score": self.scores[team["id"]], "population": alive[team["id"]], "ally": team.get("ally", False), "we_ceasefire": team.get("we_ceasefire", False)} for team in self.teams]}
        if self.threats is not None:
            value["threats"] = self.threats
        return State.read(copy.deepcopy(value))

    def events(self, since: int = 0, limit: int = 100) -> tuple[list[Event], int]:
        return [event for event in self.happened if event.seq > since][:limit], len(self.happened)

    def unit(self, id: int) -> UnitDetails:
        unit = self._unit(id)
        return UnitDetails.read({**unit, "states": STATES.get(unit["type"], [])})

    def targets(self, id: int, state: str | None = None, limit: int | None = None) -> list[Target]:
        return []

    def options(self) -> list[dict[str, Any]]:
        return []

    def can_move_fleet(self, fleet: int, lon: float, lat: float) -> dict[str, Any]:
        return {"ok": True, "eta": 500.0}

    def wait(self, *_: Any, **__: Any) -> Waited:
        self.time += 30.0
        return Waited(reason="timeout", time=self.time, last=len(self.happened))

    # Acting

    def _unit(self, id: int) -> dict[str, Any]:
        unit = next((unit for unit in self.units if unit["id"] == id), None)
        if unit is None:
            raise ApiError("There is no such unit.", "no_such_unit")
        return unit

    def set_state(self, id: int, state: str) -> None:
        self._unit(id)["state"] = state
        self.orders.append(("set_state", {"id": id, "state": state}))

    def attack(self, id: int, **target: Any) -> None:
        self._unit(id)["queue"] += 1
        self.orders.append(("attack", {"id": id, **target}))

    def move_fleet(self, fleet: int, lon: float, lat: float) -> None:
        self.course = {"lon": lon, "lat": lat}
        self.orders.append(("move_fleet", {"fleet": fleet, "lon": lon, "lat": lat}))

    def set_speed(self, speed: int) -> None:
        self.speed = float(speed)

    def batch(self, orders: Any) -> list[Any]:
        results: list[Any] = []
        for method, parameters in orders:
            try:
                getattr(self, method)(**parameters)
                results.append(None)
            except ApiError as error:
                results.append(error)
        return results

    def request(self, method: str, parameters: dict[str, Any] | None = None) -> Any:
        """The answer as it comes from the game. The toolbox gives its orders like this, because it wants to hear more than whether they were refused."""
        if method != "batch":
            return getattr(self, method)(**(parameters or {}))
        results: list[dict[str, Any]] = []
        for order in (parameters or {})["orders"]:
            try:
                answer = getattr(self, order["method"])(**order["params"])
                results.append({"result": answer if isinstance(answer, dict) else {}})
            except ApiError as error:
                results.append({"error": {"code": error.code, "message": error.message}})
        return {"results": results}

    def __getattr__(self, name: str) -> Any:
        """Any other order is just written down: chat, ceasefire, propose, vote."""
        if name.startswith("_"):
            raise AttributeError(name)
        return lambda *arguments, **parameters: self.orders.append((name, {**dict(enumerate(arguments)), **parameters}))

    # What a test wants to know

    def given(self, kind: str) -> list[dict[str, Any]]:
        return [parameters for name, parameters in self.orders if name == kind]

    def missiles(self) -> list[dict[str, Any]]:
        """Attack orders on something. Scouts are sent to a place."""
        return [order for order in self.given("attack") if order.get("target") is not None]


def seat(game: SmallGame) -> Cockpit:
    """A cockpit in this match. Nobody keeps watch, so nothing happens by itself."""
    cockpit = Cockpit("127.0.0.1:1", may_start=False, mode="off")
    cockpit._client = game                              # type: ignore[assignment]
    cockpit._board = Board(game)                        # type: ignore[arg-type]
    cockpit._toolbox = Toolbox(cockpit._board, confirm_for=0.0)
    cockpit._board.refresh()
    cockpit.watch = lambda: None                        # type: ignore[method-assign]
    return cockpit
