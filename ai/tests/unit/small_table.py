"""One match for several game clients, without a game: enough for language models and people to meet in a lobby, to talk, to give orders and to see the end.

Started as a program (`DEFCON_HEADLESS` names it) it behaves like a headless game client that is in no match. `host` opens a match in its process and `join` goes to the one at an
address. Everybody sees the same small world (small_game.py) with his own eyes. The match begins half a second after all are ready, and its time runs fast: DEFCON 1 comes after two seconds.
"""

from __future__ import annotations

import json
import socket
import socketserver
import sys
import threading
import time
from pathlib import Path
from typing import Any

if __name__ == "__main__":
    sys.path[:0] = [str(Path(__file__).parents[1]), str(Path(__file__).parents[2] / "src")]

from defcon_ai.errors import ApiError
from defcon_ai.models import State, Status
from unit.small_game import SmallGame

LANDS = ("europe", "africa", "russia", "north_america", "south_america", "south_asia")
Answer = dict[str, Any]


class Seat(SmallGame):
    """The small world, seen from any of its chairs."""

    def __init__(self, match: "Match", me: int, name: str, kind: str) -> None:
        super().__init__(defcon=2, time=match.begins, humans=True)
        self.match, self.me, self.name, self.kind, self.is_ready, self.lands = match, me, name, kind, kind == "cpu", [LANDS[me]]
        self.bonds: set[int] = set()
        self.course: Answer | None = None               # Where the fleet sails
        self.enemies = [enemy for enemy in self.enemies if enemy["team"] != me]

    def status(self) -> Status:
        match = self.match
        teams = [{"id": seat.me, "name": seat.name, "kind": "me" if seat is self else seat.kind, "alliance": seat.me, "ready": seat.is_ready, "territories": seat.lands, "score": 10 - seat.me} for seat in match.seats]
        inside = {"defcon": self.defcon, "next_defcon_in": self.soon, "speed": 20, "speeds_allowed": [1, 5, 10, 20]} if match.phase != "lobby" else {}
        return Status.read({"phase": match.phase, "team": self.me, "name": self.name, "time": self.time if match.phase != "lobby" else 0.0, "teams": teams, "spectators": [], **inside,
                            "winner": 0 if match.phase == "finished" else None, "connection": {"host": "127.0.0.1", "port": match.port, "hosting": self.me == 0}})

    def state(self, *sections: str) -> State:
        raw = dict(super().state(*sections).raw)
        alive = {seat.me: sum(city["population"] for city in raw["cities"] if city["team"] == seat.me) for seat in self.match.seats}
        raw["fleets"] = [{**fleet, "moving": self.course is not None, "target": self.course} for fleet in raw["fleets"]]
        raw["me"] = {**raw["me"], "team": self.me, "territories": self.lands, "population": alive[self.me], "population_start": alive[self.me]}
        raw["teams"] = [{"id": seat.me, "name": seat.name, "kind": seat.kind, "alliance": seat.me, "territories": seat.lands, "population": alive[seat.me], "we_ceasefire": seat.me in self.bonds}
                        for seat in self.match.seats if seat is not self]
        return State.read(raw)


class Match:
    """The match itself. It lives in the process that has opened it."""

    def __init__(self, seconds: float) -> None:
        self.begins, self.ends, self.pace = 1700.0, 1700.0 + 50.0 * seconds, 50.0
        self.phase, self.port = "lobby", 0
        self.seats: list[Seat] = []
        self.talk: list[tuple[int, Any, str]] = []
        self._all_ready: float | None = None
        self._began = 0.0
        self._lock = threading.RLock()
        match = self

        class Handler(socketserver.StreamRequestHandler):
            def handle(self) -> None:
                for line in self.rfile:
                    asked = json.loads(line)
                    self.wfile.write(json.dumps(match.answer(asked["seat"], asked["method"], asked["params"])).encode() + b"\n")

        class Server(socketserver.ThreadingTCPServer):
            daemon_threads, allow_reuse_address = True, True

        self.server = Server(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, args=(0.05,), daemon=True).start()

    def sit(self, name: str, kind: str = "human") -> Answer:
        if len(self.seats) >= len(LANDS) or self.phase != "lobby":
            return {"error": {"code": "not_permitted", "message": "There is no seat."}}
        self.seats.append(Seat(self, len(self.seats), name, kind))
        return {"result": len(self.seats) - 1}

    def _go_on(self) -> None:
        """What the clock has brought since somebody looked last."""
        now = time.monotonic()
        if self.phase == "lobby":
            ready = len(self.seats) > 1 and all(seat.is_ready for seat in self.seats)
            self._all_ready = (self._all_ready or now) if ready else None
            if self._all_ready and now - self._all_ready > 0.5:
                self.phase, self._began = "playing", now
                self._all("phase", phase="playing")
        if self.phase != "playing":
            return
        clock = self.begins + (now - self._began) * self.pace
        for seat in self.seats:
            before, seat.time = seat.defcon, min(clock, self.ends)
            seat.defcon, seat.soon = (2, 1800.0 - clock) if clock < 1800.0 else (1, None)
            if seat.defcon != before:
                seat.happen("defcon", level=1)
        if clock >= self.ends:
            self.phase = "finished"
            self._all("phase", phase="finished")

    def _all(self, event: str, **data: Any) -> None:
        for seat in self.seats:
            seat.happen(event, **data)

    def answer(self, number: int | None, method: str, params: Answer) -> Answer:
        with self._lock:
            if method == "sit":
                return self.sit(str(params["name"]))
            self._go_on()
            seat = self.seats[number or 0]
            try:
                known = getattr(self, f"_{method}", None)
                return {"result": known(seat, params) if known else self._other(seat, method, params)}
            except ApiError as error:
                return {"error": {"code": error.code, "message": error.message}}

    # What the game does, method by method

    def _status(self, seat: Seat, _: Answer) -> Any:
        return seat.status().raw

    def _state(self, seat: Seat, _: Answer) -> Any:
        return seat.state().raw

    def _events(self, seat: Seat, params: Answer) -> Any:
        found, last = seat.events(int(params.get("since", 0)), int(params.get("limit", 100)))
        return {"events": [{"event": event.event, "seq": event.seq, "time": event.time, "data": event.data} for event in found], "last": last}

    def _options(self, *_: Any) -> Any:
        return {"options": []}

    def _set_name(self, seat: Seat, params: Answer) -> None:
        seat.name = params["name"]

    def _set_territory(self, seat: Seat, params: Answer) -> None:
        seat.lands = [*seat.lands, params["territory"]] if params["on"] else [land for land in seat.lands if land != params["territory"]]

    def _ready(self, seat: Seat, params: Answer) -> None:
        seat.is_ready = params["on"]

    def _leave(self, seat: Seat, _: Answer) -> None:
        """The computer takes over."""
        seat.kind = "cpu"

    def _add_ai(self, _: Seat, params: Answer) -> None:
        for _ in range(params["count"]):
            self.sit(f"Player {len(self.seats)}", "cpu")

    def _chat(self, seat: Seat, params: Answer) -> None:
        """Nobody gets an event for what he says himself."""
        self.talk.append((seat.me, params["to"], params["text"]))
        for other in self.seats:
            if other is not seat and params["to"] in ("public", other.me):
                other.happen("chat", **{"from": seat.me, "name": seat.name, "to": "public" if params["to"] == "public" else "private", "text": params["text"]})

    def _ceasefire(self, seat: Seat, params: Answer) -> None:
        (seat.bonds.add if params["on"] else seat.bonds.discard)(params["team"])

    def _unit(self, seat: Seat, params: Answer) -> Any:
        return seat.unit(params["id"]).raw

    def _batch(self, seat: Seat, params: Answer) -> Any:
        return {"results": [self.answer(seat.me, order["method"], order["params"]) for order in params["orders"]]}

    def _can_move_fleet(self, *_: Any) -> Any:
        return {"ok": True, "distance": 5.0, "eta": 500.0}

    def _move_fleet(self, seat: Seat, params: Answer) -> Any:
        seat.course = {"lon": params["lon"], "lat": params["lat"]}      # Whoever orders something waits until it is so
        return {"distance": 5.0, "eta": 500.0}

    def _targets(self, *_: Any) -> Any:
        return {"targets": []}

    def _other(self, seat: Seat, method: str, params: Answer) -> Any:
        if method in ("set_state", "attack"):
            getattr(seat, method)(**params)
        elif method not in ("move", "land", "clear_orders", "set_speed", "share_radar", "propose", "vote", "place", "place_fleet"):
            raise ApiError(f"This game does not know {method}.", "unknown_method")
        return {}


class Client:
    """What a game client answers to its program: by itself as long as it is in no match, and what the match says after that."""

    def __init__(self, name: str, seconds: float = 9.0) -> None:
        self.name, self.seconds = name, seconds
        self.match: Match | None = None
        self.seat: int | None = None
        self.gone = threading.Event()
        self._line: Any = None
        self._lock = threading.Lock()

    def _ask(self, method: str, params: Answer) -> Answer:
        with self._lock:
            self._line.write(json.dumps({"seat": self.seat, "method": method, "params": params}) + "\n")
            self._line.flush()
            line = self._line.readline()
        if not line:
            self._line = None
            return {"result": {"phase": "idle", "error": "The host has ended the game"}} if method == "status" else {"error": {"code": "not_connected", "message": "You are not in a match."}}
        return dict(json.loads(line))

    def _enter(self, port: int) -> Answer:
        self._line = socket.create_connection(("127.0.0.1", port), timeout=10).makefile("rw", encoding="utf-8")
        answer = self._ask("sit", {"name": self.name})
        self.seat = answer.get("result")
        return {"result": {"port": port}} if self.seat is not None else answer

    def answer(self, method: str, params: Answer) -> Answer:
        if method == "quit":
            self.gone.set()
            return {"result": {}}
        if method == "host":
            self.match = Match(self.seconds)
            return self._enter(self.match.port)
        if method == "join":
            return self._enter(int(params["port"]))
        if self._line is None:
            if method == "status":
                return {"result": {"phase": "idle"}}
            return {"result": {"events": [], "last": 0}} if method == "events" else {"result": {"options": []}} if method == "options" else {"result": {}} if method == "leave" else \
                {"error": {"code": "not_connected", "message": "You are not in a match."}}
        if method == "leave":
            self._ask("leave", {})
            self._line = None
            return {"result": {}}
        if method != "wait":
            return self._ask(method, params)
        began, since = time.monotonic(), int(params.get("since") or self._ask("events", {"since": 0, "limit": 1})["result"]["last"])
        while True:                                 # Not in the match, where it would hold up everybody
            found, status = self._ask("events", {"since": since, "limit": 200}).get("result", {}), self._ask("status", {})["result"]
            news = [event for event in found.get("events", []) if event["event"] in (params.get("until") or ())]
            over = time.monotonic() - began >= min(float(params.get("timeout_real", 30.0)), 1.0)
            if news or over or status["phase"] != "playing":
                return {"result": {"reason": "event" if news else "timeout", "time": status.get("time", 0.0), "events": found.get("events", []), "last": found.get("last", since)}}
            time.sleep(0.05)


def main() -> None:
    from defcon_testkit.server import TapeServer
    from defcon_testkit.world import World

    words = sys.argv
    client = Client(words[words.index("--name") + 1] if "--name" in words else "Player")
    game = TapeServer(World.at("lobby", "idle"), port=int(words[words.index("--api-port") + 1]))
    for method in ("status", "state", "events", "wait", "host", "join", "leave", "quit", "options", "set_name", "set_territory", "set_alliance", "ready", "add_ai", "chat", "unit", "targets", "can_move_fleet",
                   "set_state", "attack", "move", "land", "move_fleet", "clear_orders", "set_speed", "ceasefire", "share_radar", "propose", "vote", "batch", "place", "place_fleet", "can_place",
                   "suggest_placement", "measure", "coverage", "impact", "screenshot"):
        game.answers[method] = lambda params, method=method: client.answer(method, params)       # type: ignore[misc]
    print("ready with", words[1:], flush=True)
    client.gone.wait(120)
    time.sleep(0.1)
    game.close()


if __name__ == "__main__":
    main()
