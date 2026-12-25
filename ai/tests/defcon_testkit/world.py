"""The game as a tape knows it: what it would answer, at a moment when it stood still or in the middle of what was recorded.

    World.at("match", "defcon3_scouting")       stands still: every question gets the answer that the game gave then
    World.at(..., obliging=True)                the same, but every order is accepted: what is placed is there, units take on the state that they
                                                are told, orders wait in their queues, fleets sail. Nothing else comes of it, and no time passes.
                                                The match runs, because a game that stands still takes no orders. For seeing what is ordered.
                                                Like the game it says yes to a building five degrees from another one, and then it is not there.
                                                A fleet can go to every place beside one that it can reach
    World.suppose("sub", nukes=0)               the same moment, but as if all our units of a kind were otherwise. For what no match can promise to have
    World.during("tools", call)                 goes on: orders have to come as they were recorded, and time passes as it did then

What a program asks in its own words is worked out from what the tape has: some sections of `state` from the whole of it, `events` from
everything that happened until then, a short list of targets from a long one. Nothing is made up. A question that the tape has no
answer to raises `NotRecorded`, which is a failed test and not an error of the game: the code asks for something new, so a new
recording is needed (see record.py).
"""

from __future__ import annotations

import json
import re
import threading
import time
from typing import Any, Iterable, Mapping

from defcon_ai import geo
from defcon_ai.client import LOOKING, GameClient
from defcon_ai.errors import ApiError
from defcon_ai.models import BUILDINGS, Hello

from .tape import NOBODY, POLLS, Call, Exchange, Tape, tape

TIMELESS = ("hello", "help", "options", "measure")      # The same all the time, so any answer on the tape will do
ATLAS = "seas"                                          # Distances and speeds are the same in all recorded matches: this tape has those that others lack
MOST_EVENTS = 2000                                      # What the game remembers, and gives at once. Whoever comes late to a long match has missed its beginning
TOO_CLOSE = 5.0 + 1e-3                                  # Degrees. The game has accepted silos exactly 5 apart in one batch and forgotten the second. At 5.08 both have stood
BESIDE = 10.0                                           # Degrees
Answer = dict[str, Any]


class NotRecorded(AssertionError):
    """The tape has no answer to this."""


class World:
    """`answer` is what a connection to the game would hear. It can be used by several threads."""

    def __init__(self, source: Tape, exchanges: Iterable[Exchange], label: str, running: bool = False, obliging: bool = False) -> None:
        self.tape, self.label, self.running, self.obliging = source, label, running, obliging
        self.exchanges = list(exchanges)
        self.asked: list[tuple[str, dict[str, Any]]] = []
        self.missing: list[str] = []                    # What the tape had no answer to, for code that swallows every exception
        self._lock = threading.RLock()
        self._next = 0                                  # The first exchange that lies ahead, for a world that goes on
        self._latest: dict[str, Exchange] = {}          # The answers to status and state that hold now
        self._told: dict[tuple[str, int], dict[str, Any]] = {}          # What has changed in units and fleets by the orders to an obliging world
        self._built: dict[str, list[dict[str, Any]]] = {"units": [], "fleets": []}      # What was placed in it

    @classmethod
    def at(cls, source: str | Tape, moment: str, obliging: bool = False) -> "World":
        source = tape(source) if isinstance(source, str) else source
        return cls(source, source.during(moment), f"{source.about.get('title')}, {moment}", obliging=obliging)

    @classmethod
    def during(cls, source: str | Tape, call: Call) -> "World":
        source = tape(source) if isinstance(source, str) else source
        return cls(source, [exchange for exchange in source.exchanges if call.start < exchange.place < call.end], f"{source.about.get('title')}, call {call.number}", running=True)

    # -----------------------------------------------------------------------------------------------------------------

    def answer(self, method: str, params: Mapping[str, Any] | None = None) -> Answer:
        """{"result": ...} or {"error": {"code", "message"}}, as the game would send it."""
        given = {name: value for name, value in (params or {}).items() if value is not None}
        with self._lock:
            self.asked.append((method, given))
            if method == "events":
                return self._events(given)
            if method == "subscribe":
                return {"result": {}}
            return self._go_on(method, given) if self.running else self._stand_still(method, given)

    def result(self, method: str, **params: Any) -> Any:
        """The same for tests: only the answer, and a failed test if the game refused."""
        answer = self.answer(method, params)
        assert "error" not in answer, f"{self.label}: {method} was refused: {answer['error']}"
        return answer["result"]

    def orders(self) -> list[tuple[str, dict[str, Any]]]:
        """What was asked for so far that was not just a look."""
        return [(method, params) for method, params in self.asked if is_order(method)]

    def put_to_sea(self) -> "World":
        """All fleets are on their way already, so that nobody looks for a sea for them. For tests that are not about ships: only the tape of the
        seas knows where fleets can go."""
        for fleet in self._last("state").result["fleets"]:
            self._told["fleets", fleet["id"]] = {"moving": True}
        return self

    def suppose(self, what: str | int, **facts: Any) -> "World":
        """As if something was otherwise than on the tape: all our units of a type, or the city with this number. No two matches are the same, so a test that needs empty magazines, silos that are just
        firing or a city without people says so."""
        state = self._last("state").result
        things = [("units", unit["id"]) for unit in state["units"] if unit["type"] == what] or [("cities", city["id"]) for city in state["cities"] if city["id"] == what]
        assert things, f"{self.label} has no {what}"
        for thing in things:
            self._told.setdefault(thing, {}).update(facts)
        return self

    # -- Standing still

    def _stand_still(self, method: str, params: dict[str, Any]) -> Answer:
        if method == "status":
            answer = self._last("status").answer
            if self.obliging and answer["result"].get("phase") == "playing":
                answer["result"]["speed"] = answer["result"].get("speed") or 20
            return answer
        if method == "state":
            return self._as_told(_sections(self._last("state"), params))
        if method == "wait":                            # Nothing happens any more, however long one waits
            return {"result": {"reason": "timeout", "time": self._last("status").result.get("time") or 0.0, "events": [], "last": self._newest()}}
        if self.obliging and is_order(method):
            for order in params["orders"] if method == "batch" else [{"method": method, "params": params}]:
                self._carry_out(order["method"], order.get("params") or {})
            return {"result": {"results": [{} for _ in params["orders"]]} if method == "batch" else {}}
        return self._as_told(self._look_up(method, params, self.exchanges))

    def _carry_out(self, method: str, params: dict[str, Any]) -> None:
        if method == "set_state":                       # Orders belong to the state in which they were given
            self._told["units", params["id"]] = {"state": params["state"], "queue": 0}
        elif method == "clear_orders":
            self._told.setdefault(("units", params["id"]), {})["queue"] = 0
        elif method == "attack":
            told = self._told.setdefault(("units", params["id"]), {})
            told["queue"] = told.get("queue", next((unit["queue"] for unit in self._last("state").result["units"] if unit["id"] == params["id"]), 0)) + 1
        elif method == "move_fleet":
            self._told["fleets", params["fleet"]] = {"moving": True, "target": {"lon": params["lon"], "lat": params["lat"]}}
        elif method in ("place", "place_fleet"):
            state, where = self._last("state").result, {"lon": params["lon"], "lat": params["lat"]}
            number = 1 + max((unit["id"] for unit in [*state["units"], *state["enemies"], *self._built["units"]]), default=0)
            ships = params.get("ships")
            if not ships and self._occupied(where):
                return
            fleet = {"fleet": len(state["fleets"]) + len(self._built["fleets"])} if ships else {}
            units = [{"id": number + index, "type": type, **where, **fleet} for index, type in enumerate(ships or [params["type"]])]
            self._built["units"] += units
            if ships:
                self._built["fleets"].append({"id": fleet["fleet"], "units": [unit["id"] for unit in units], **where, "moving": False})

    def _occupied(self, where: Mapping[str, float]) -> bool:
        """Whether one of our buildings stands too near for another one."""
        return any(geo.distance(unit["lon"], unit["lat"], where["lon"], where["lat"]) <= TOO_CLOSE for unit in [*self._last("state").result["units"], *self._built["units"]] if unit["type"] in BUILDINGS)

    def _as_told(self, answer: Answer) -> Answer:
        """The answer to `state` or `unit`, with what has changed by our orders."""
        result = answer.get("result")
        if isinstance(result, dict):
            for section, things in self._built.items():
                if things and section in result:
                    result[section] += json.loads(json.dumps(things))
            for unit in self._built["units"] if result.get("me") else []:
                result["me"]["units_left"][unit["type"]] -= 1
            for (section, id), told in self._told.items():
                for thing in result.get(section) or ([result] if section == "units" and "units_left" not in result and result.get("id") == id else []):
                    if thing["id"] == id:
                        thing.update(told)
        return answer

    def _last(self, method: str) -> Exchange:
        found = [exchange for exchange in self.exchanges if exchange.method == method and not exchange.params]
        if not found:
            raise self._not_recorded(f"nobody asked for {method} here. {self._has()}")
        return found[-1]

    def _look_up(self, method: str, params: dict[str, Any], among: Iterable[Exchange]) -> Answer:
        same = [exchange for exchange in among if exchange.method == method]
        if method == "suggest_placement" and self._built["units"] and params.get("type") in BUILDINGS:          # Only what is still free, from the longest list that there is
            lists = [exchange for exchange in same if not exchange.refused and exchange.params.get("type") == params["type"] and _same(exchange.params.get("near"), params.get("near"))]
            if lists:
                answer = max(lists, key=lambda exchange: int(exchange.params.get("count", 1))).answer
                answer["result"]["places"] = [place for place in answer["result"]["places"] if not self._occupied(place)][:params.get("count", 1)]
                return answer
        for exchange in same:
            if _alike(exchange.params, params):
                return exchange.answer
        if method in TIMELESS:
            for exchange in [*same, *(exchange for source in (self.tape, *([tape(ATLAS)] if method == "measure" else [])) for exchange in source.exchanges if exchange.method == method)]:
                if not exchange.refused and _alike(exchange.params, params) or method == "hello":
                    return exchange.answer
        if method == "targets":                         # From a longer list, or from one for the state that the unit is in
            limit = params.get("limit", 10)
            for exchange in same:
                if not exchange.refused and exchange.params.get("id") == params.get("id") and exchange.params.get("limit", 0) >= limit:
                    answer = exchange.answer
                    if params.get("state", answer["result"]["state"]) == answer["result"]["state"] and ("state" in params or "state" not in exchange.params):
                        del answer["result"]["targets"][limit:]
                        return answer
        if method == "can_move_fleet" and self.obliging:
            beside = [exchange for exchange in same if not exchange.refused and exchange.params["fleet"] == params["fleet"]
                      and geo.distance(exchange.params["lon"], exchange.params["lat"], params["lon"], params["lat"]) < BESIDE and exchange.result["ok"]]
            if beside:
                return min(beside, key=lambda exchange: geo.distance(exchange.params["lon"], exchange.params["lat"], params["lon"], params["lat"])).answer
        name = "fleet" if method == "can_move_fleet" else "id"
        if name in params and params[name] not in self._known_ids():                # What the game says about a thing that is not there
            for exchange in same:
                if exchange.refused and exchange.params.get(name) == NOBODY[name]:
                    answer = exchange.answer
                    answer["error"]["message"] = re.sub(rf"\b{NOBODY[name]}\b", str(params[name]), answer["error"]["message"])
                    return answer
        recorded = "; ".join(json.dumps(exchange.params, ensure_ascii=False) for exchange in same[:12])
        raise self._not_recorded(f"the tape has no answer to {method} {json.dumps(params, ensure_ascii=False)}. " + (f"It has {method} for {recorded}." if same else self._has()))

    def _known_ids(self) -> set[int]:
        states = [exchange for exchange in self.exchanges if exchange.method == "state" and not exchange.params and not exchange.refused]
        return {thing["id"] for section in ("units", "fleets", "nukes") for thing in (states[-1].result.get(section) if states else None) or []}

    def _not_recorded(self, text: str) -> NotRecorded:
        self.missing.append(f"{self.label}: {text}")
        return NotRecorded(self.missing[-1])

    def _has(self) -> str:
        return f"The tape has: {', '.join(dict.fromkeys(exchange.method for exchange in self.exchanges))}."

    # -- Going on

    def _go_on(self, method: str, params: dict[str, Any]) -> Answer:
        """Looks at the board go forward through the tape, but never past an order that has not been given yet. An order has to be the next one."""
        if is_order(method):
            place = next((index for index in range(self._next, len(self.exchanges)) if is_order(self.exchanges[index].method)), None)
            order = self.exchanges[place] if place is not None else None
            if place is None or order is None or order.method != method or not _alike(order.params, params):
                raise self._not_recorded(f"the program orders {method} {json.dumps(params, ensure_ascii=False)}, but on the tape "
                                         + (f"it was {order.method} {json.dumps(order.params, ensure_ascii=False)}." if order else "nothing more was ordered.")
                                         + " If that is meant to be, the tape has to be made again: python -m defcon_testkit.record")
            self._next = place + 1
            return order.answer
        if method in POLLS:
            now = self._poll(method) or next((exchange for exchange in self.exchanges if exchange.method == method and not exchange.params), None)
            if now is None:                             # Nobody asked for all of it, but perhaps for these sections
                return self._look_up(method, params, self.exchanges)
            return _sections(now, params) if method == "state" else now.answer
        nearby = [*self.exchanges[self._next:], *self.exchanges[:self._next]]
        return self._look_up(method, params, [*nearby, *(exchange for exchange in self.tape.exchanges if exchange.method == method)])

    def _poll(self, method: str) -> Exchange | None:
        """The next answer of this kind, or the one from before if the next lies behind an order."""
        for index in range(self._next, len(self.exchanges)):
            exchange = self.exchanges[index]
            if is_order(exchange.method):
                break
            if exchange.method == method and (method == "events" or not exchange.params):
                self._next = index + 1
                self._latest[method] = exchange
                break
        return self._latest.get(method)

    # -- What happened

    def _newest(self) -> int:
        """Number of the last event that had happened by now."""
        if not self.exchanges:
            return 0
        return self.tape.newest(self.exchanges[max(0, self._next - 1) if self.running else -1].place)

    def _events(self, params: dict[str, Any]) -> Answer:
        since, limit = params.get("since", 0), params.get("limit", 100)
        for name, value, low, high in (("since", since, 0, 2147483647), ("limit", limit, 1, MOST_EVENTS)):
            if not low <= value <= high:
                return {"error": {"code": "bad_params", "message": f"The parameter '{name}' has to be between {low} and {high}."}}
        if self.running:
            self._poll("events")
        newest = self._newest()
        found = [event for event in self.tape.events if max(since, newest - MOST_EVENTS) < event["seq"] <= newest][:limit]
        return {"result": {"events": json.loads(json.dumps(found)), "last": found[-1]["seq"] if found else newest, "newest": newest}}


def is_order(method: str) -> bool:
    """Whether a request changes something. `wait` counts: what comes after it is another time."""
    return method not in LOOKING and method != "impact"


def _sections(exchange: Exchange, params: Mapping[str, Any]) -> Answer:
    """The answer to `state`, or only some of its sections."""
    answer = exchange.answer
    wanted = params.get("sections")
    if wanted is None or "result" not in answer:
        return answer
    everything = answer["result"]
    unknown = [name for name in wanted if name not in everything]
    if unknown:
        return {"error": {"code": "bad_params", "message": f"There is no such section. There are: {', '.join(name for name in everything if name not in ('time', 'defcon'))}."}}
    return {"result": {name: value for name, value in everything.items() if name in ("time", "defcon", *wanted)}}


def _alike(recorded: Mapping[str, Any], asked: Mapping[str, Any]) -> bool:
    """The same parameters, whatever the order of the names and the last digits of the numbers."""
    return set(recorded) == set(asked) and all(_same(recorded[name], asked[name]) for name in recorded)


def _same(a: Any, b: Any) -> bool:
    if isinstance(a, dict) and isinstance(b, dict):
        return _alike(a, b)
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(map(_same, a, b))
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool) and not isinstance(b, bool):
        return abs(a - b) < 1e-6
    return bool(a == b)


# ---------------------------------------------------------------------------------------------------------------------
# A client without a connection


class _WorldLink:
    """Takes the place of a connection in a `GameClient`."""

    def __init__(self, world: World) -> None:
        self.world = world
        self.alive = True

    def call(self, method: str, params: Mapping[str, Any] | None, timeout: float) -> Any:
        answer = self.world.answer(method, params)
        if "error" in answer:
            raise ApiError(str(answer["error"].get("message")), str(answer["error"].get("code")))
        return answer["result"]

    def close(self, why: str = "") -> None:
        self.alive = False


class RecordedClient(GameClient):
    """A `GameClient` that has a world where others have a connection. Everything above the connection is the real thing."""

    def __init__(self, world: World) -> None:
        super().__init__(name="playback")
        self.world = world
        self.server = Hello.read(world.tape.about.get("game") or {})
        self._link = _WorldLink(world)                  # type: ignore[assignment]
        self._waiter = self                             # `wait` has a connection of its own, which would be the same world

    def go_to(self, world: World) -> None:
        """From now on it is another time, as if the client had been away meanwhile."""
        self.world = world
        self._link = _WorldLink(world)                  # type: ignore[assignment]


class Clock:
    """Takes the place of the module `time`: nobody really waits, and time passes all the same."""

    def __init__(self) -> None:
        self.now = 1000.0

    def monotonic(self) -> float:
        self.now += 0.001
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds

    def __getattr__(self, name: str) -> Any:
        return getattr(time, name)
