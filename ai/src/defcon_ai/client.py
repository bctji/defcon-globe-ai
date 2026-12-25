"""Client for the agent API of the game (docs/AGENT_API.md). Standard library only.

    with GameClient() as game:
        print(game.status().phase)
        for event in game.iter_events():
            print(event)

One client can be used by several threads. It keeps one connection, answers arrive on a thread of their own, and `wait` uses a
second connection so that it holds nobody up. When the connection breaks, the next request connects again. Requests that only
look are repeated, orders never are: whoever gave one hears `ConnectionLost` and can look whether it was carried out.
"""

from __future__ import annotations

import json
import os
import socket
import threading
import time
from collections import deque
from typing import Any, Callable, Iterator, Sequence

from .errors import ApiError, ConnectionLost, DefconError, NotReachable, RequestTimeout
from .models import Answer, Event, Hello, Impact, Listing, Log, Picture, Spot, State, Status, Target, UnitDetails, Waited

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 5030
PROTOCOL = 1

MAX_REQUEST = 1024 * 1024               # What the game accepts, bytes per line
MAX_ANSWER = 16 * 1024 * 1024
MAX_BATCH = 100                         # The game takes 200 orders at once

LOOKING = frozenset({"hello", "help", "options", "status", "state", "unit", "targets", "can_place", "suggest_placement", "can_move_fleet", "measure",
                     "coverage", "impact", "events", "subscribe", "find_games", "screenshot"})


def parse_address(text: str, default_port: int = DEFAULT_PORT) -> tuple[str, int]:
    """Splits "host", "host:port", "[v6]:port" or a bare v6 address."""
    text = text.strip()
    host, port = text, ""
    if text.startswith("["):
        host, _, rest = text[1:].partition("]")
        port = rest.removeprefix(":")
    elif text.count(":") == 1:
        host, _, port = text.partition(":")
    if not host:
        raise ValueError(f'"{text}" is not an address. Use HOST or HOST:PORT.')
    if port and not (port.isdigit() and 0 < int(port) < 65536):
        raise ValueError(f'"{port}" is not a port number.')
    return host, int(port) if port else default_port


class _Reply:
    def __init__(self) -> None:
        self.done = threading.Event()
        self.result: Any = None
        self.error: DefconError | None = None


class _Link:
    """One TCP connection: matches answers to requests and passes events on."""

    def __init__(self, host: str, port: int, connect_timeout: float, on_event: Callable[[Event], None],
                 on_lost: Callable[["_Link"], None]) -> None:
        try:
            self._socket = socket.create_connection((host, port), timeout=connect_timeout)
        except (OSError, UnicodeError) as error:        # Two dots in a row, or 64 letters without one: Python does not even ask for such a name
            why = "no computer can have that name" if isinstance(error, UnicodeError) else error.strerror or error
            raise NotReachable(f"No DEFCON client answers at {host}:{port} ({why}). Start one with: defcon client start") from error
        self._socket.settimeout(None)
        self._socket.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self._on_event = on_event
        self._on_lost = on_lost
        self._lock = threading.Lock()
        self._send_lock = threading.Lock()
        self._pending: dict[int, _Reply] = {}
        self._next_id = 0
        self.alive = True
        threading.Thread(target=self._read, name="defcon-api", daemon=True).start()

    def call(self, method: str, params: dict[str, Any] | None, timeout: float) -> Any:
        reply = _Reply()
        with self._lock:
            if not self.alive:
                raise ConnectionLost(f"The connection to the game is gone, {method} was not sent.")
            self._next_id += 1
            number = self._next_id
            self._pending[number] = reply
        try:
            request: dict[str, Any] = {"id": number, "method": method}
            if params:
                request["params"] = params
            line = json.dumps(request, separators=(",", ":"), allow_nan=False).encode("utf-8") + b"\n"
            if len(line) > MAX_REQUEST:
                raise ApiError(f"The request is {len(line)} bytes long, the game accepts {MAX_REQUEST}.", "bad_request")
            try:
                with self._send_lock:
                    self._socket.sendall(line)
            except OSError as error:
                self.close(f"The connection to the game broke: {error}")
            if not reply.done.wait(timeout):
                raise RequestTimeout(f"The game did not answer {method} within {timeout:g} seconds.")
        finally:
            with self._lock:
                self._pending.pop(number, None)
        if reply.error:
            raise reply.error
        return reply.result

    def close(self, why: str = "The connection was closed.") -> None:
        with self._lock:
            if not self.alive:
                return
            self.alive = False
            orphans = list(self._pending.values())
            self._pending.clear()
        try:
            self._socket.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self._socket.close()
        for reply in orphans:
            reply.error = ConnectionLost(why)
            reply.done.set()
        self._on_lost(self)

    def _read(self) -> None:
        why = "The game closed the connection."
        try:
            with self._socket.makefile("rb") as stream:
                while True:
                    line = stream.readline(MAX_ANSWER)
                    if not line:
                        break
                    if not line.endswith(b"\n") and len(line) >= MAX_ANSWER:
                        why = "The game sent an answer that is too long."
                        break
                    if line.strip():
                        self._handle(json.loads(line))
        except (OSError, ValueError) as error:          # JSON and UTF-8 errors are ValueErrors
            why = f"The connection to the game broke: {error}"
        except Exception as error:                      # Whatever it is, nobody must wait for a thread that is gone
            why = f"The game sent something that makes no sense: {error!r}"
        self.close(why)

    def _handle(self, message: Any) -> None:
        if not isinstance(message, dict):
            raise ValueError("the game sent something that is not a JSON object")
        if "event" in message:
            self._on_event(Event.read(message))
            return
        number = message.get("id")
        with self._lock:
            if number is None and message.get("error") is not None:
                number = min(self._pending, default=None)       # The game could not read a request, or has no room for one more program. It answers in turn, so this is for whoever waits longest
            reply = self._pending.pop(number, None) if isinstance(number, int) else None
        if reply is None:                               # The answer to a request that timed out
            return
        if message.get("error") is not None:
            reply.error = _refusal(message["error"])
        else:
            reply.result = message.get("result")
        reply.done.set()


def _refusal(error: Any) -> ApiError:
    details = error if isinstance(error, dict) else {}
    return ApiError(str(details.get("message") or error), str(details.get("code") or "internal"))


class GameClient:
    """Typed access to every method of the agent API."""

    def __init__(self, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT, token: str | None = None, name: str = "defcon-ai",
                 timeout: float = 10.0, connect_timeout: float = 5.0, reconnect_for: float = 15.0) -> None:
        """`reconnect_for`: how many seconds a request tries to get a broken connection back before it gives up."""
        self.host, self.port = host, port
        self.name = name
        self.timeout, self.connect_timeout, self.reconnect_for = timeout, connect_timeout, reconnect_for
        self.server: Hello | None = None
        self._token = token
        self._lock = threading.RLock()
        self._link: _Link | None = None
        self._opening: _Link | None = None      # One that waits for the greeting of the game, with the lock in hand
        self._was_connected = False
        self._closed = False
        self._waiter: GameClient | None = None

        self._subscribed = False
        self._last_seq = 0
        self._last_event: Event | None = None
        self._catching_up = False
        self._held: list[Event] = []
        self._events: deque[Event] = deque(maxlen=5000)
        self._news = threading.Condition()

    @classmethod
    def from_environment(cls, address: str | None = None, **options: Any) -> "GameClient":
        """Uses DEFCON_API (host:port) and DEFCON_API_TOKEN where nothing else is given."""
        host, port = parse_address(address or os.environ.get("DEFCON_API") or f"{DEFAULT_HOST}:{DEFAULT_PORT}")
        options.setdefault("token", os.environ.get("DEFCON_API_TOKEN") or None)
        return cls(host, port, **options)

    # -----------------------------------------------------------------------------------------------------------------
    # Connection

    def __enter__(self) -> "GameClient":
        self.connect()
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    @property
    def connected(self) -> bool:
        link = self._link
        return link is not None and link.alive

    def connect(self) -> Hello:
        """Connects now and does not try for long. Without it, the first request connects."""
        self._ready_link(patience=0.0)
        assert self.server is not None
        return self.server

    def close(self) -> None:
        self._closed = True             # First, so that a thread that is busy connecting again lets go of the lock
        opening = self._opening
        if opening:
            opening.close()
        with self._lock:
            link, self._link = self._link, None
            waiter, self._waiter = self._waiter, None
        if link:
            link.close()
        if waiter:
            waiter.close()
        with self._news:
            self._news.notify_all()

    def _ready_link(self, patience: float | None = None) -> _Link:
        """The live connection, or a new one."""
        with self._lock:
            if self._link and self._link.alive:
                return self._link
            if patience is None:
                patience = self.reconnect_for if self._was_connected else 0.0
            give_up = time.monotonic() + patience
            pause = 0.1
            while True:
                if self._closed:
                    raise ConnectionLost("This client was closed.")
                try:
                    return self._open()
                except (NotReachable, ConnectionLost, RequestTimeout) as error:
                    if time.monotonic() + pause > give_up:
                        raise error
                    time.sleep(pause)
                    pause = min(pause * 2, 2.0)

    def _open(self) -> _Link:
        link = self._opening = _Link(self.host, self.port, self.connect_timeout, self._take_event, self._link_lost)
        try:
            if self._closed:                    # Looked at after `_opening` is set, and set before `close` looks at that: one of the two sees the other
                raise ConnectionLost("This client was closed.")
            params = {"client": self.name}
            if self._token:
                params["token"] = self._token
            self.server = Hello.read(link.call("hello", params, self.timeout) or {})
            if self.server.protocol != PROTOCOL:
                raise ApiError(f"The game speaks version {self.server.protocol} of the agent API, this program version {PROTOCOL}. "
                               "Update the older one.", "protocol_mismatch")
            self._link = link
            self._was_connected = True
            if self._subscribed:
                self._catch_up(link)
        except DefconError:
            link.close()
            raise
        finally:
            self._opening = None
        return link

    def _link_lost(self, link: _Link) -> None:
        """Somebody who only listens for events makes no request that would connect again, so do it for them."""
        if self._subscribed and not self._closed and link is self._link:
            threading.Thread(target=self._come_back, name="defcon-api-reconnect", daemon=True).start()

    def _come_back(self) -> None:
        try:
            self._ready_link(patience=self.reconnect_for)
        except DefconError:
            with self._news:
                self._news.notify_all()

    def request(self, method: str, params: dict[str, Any] | None = None, timeout: float | None = None) -> Any:
        """Calls any method, also ones that this class does not know. Raises a `DefconError` when it fails."""
        repeat = method in LOOKING
        while True:
            link = self._ready_link()
            try:
                return link.call(method, params, self.timeout if timeout is None else timeout)
            except ConnectionLost:
                if not repeat:
                    raise
                repeat = False

    def _order(self, method: str, **params: Any) -> Any:
        return self.request(method, {key: value for key, value in params.items() if value is not None})

    # -----------------------------------------------------------------------------------------------------------------
    # Events

    def subscribe(self, on: bool = True) -> None:
        """Has events pushed to this connection from now on. They survive a broken connection without a gap."""
        with self._lock:
            link = self._ready_link()
            if on and not self._subscribed:
                try:
                    past = self._fetch_events(link, 0)
                except ConnectionLost:                  # It only looks, so once more like any other question
                    link = self._ready_link()
                    past = self._fetch_events(link, 0)
                self._last_event = past[-1] if past else None
                self._last_seq = past[-1].seq if past else 0
                self._subscribed = True
                try:
                    self._catch_up(link)
                except ConnectionLost:
                    self._ready_link()                  # Whoever is subscribed catches up on every new connection
            elif not on and self._subscribed:
                self._subscribed = False
                link.call("subscribe", {"on": False}, self.timeout)

    def _fetch_events(self, link: _Link, since: int, limit: int = 500) -> list[Event]:
        """Everything after `since`. Does not rely on `last`, which could mean the last one there is or the last one returned."""
        found: list[Event] = []
        while True:
            answer = link.call("events", {"since": since, "limit": limit}, self.timeout) or {}
            batch = [event for event in map(Event.read, answer.get("events") or []) if event.seq > since]
            if not batch:
                return found
            found += batch
            since = batch[-1].seq

    def _catch_up(self, link: _Link) -> None:
        """Subscribes and fetches what happened since the last event. Events that are pushed meanwhile are held back until those that came before them are
        handed over."""
        with self._news:
            self._catching_up = True
        try:
            link.call("subscribe", {"on": True}, self.timeout)
            if self._last_event and not self._still_there(link, self._last_event):
                self._last_event, self._last_seq = None, 0
            missed = self._fetch_events(link, self._last_seq)
            with self._news:
                while missed or self._held:
                    waiting, self._held = [*missed, *self._held], []
                    missed = []
                    for event in sorted(waiting, key=lambda event: event.seq):
                        self._hand_over(event)
        finally:
            with self._news:
                self._held, self._catching_up = [], False

    def _still_there(self, link: _Link, event: Event) -> bool:
        """False if the game client was started anew, so that it numbers its events from the beginning again."""
        answer = link.call("events", {"since": event.seq - 1, "limit": 1}, self.timeout) or {}
        found = [Event.read(entry) for entry in answer.get("events") or []]
        return bool(found) and (found[0].seq > event.seq or found[0] == event)

    def _take_event(self, event: Event) -> None:
        with self._news:
            if self._catching_up:
                self._held.append(event)
            else:
                self._hand_over(event)

    def _hand_over(self, event: Event) -> None:
        """Only for whoever holds `_news`."""
        if event.seq > self._last_seq or not event.seq:
            if event.seq:
                self._last_event, self._last_seq = event, event.seq
            self._events.append(event)
            self._news.notify_all()

    def next_event(self, timeout: float | None = None) -> Event | None:
        """The next pushed event, None after `timeout` seconds without one. Without a timeout it raises when the game is gone for good."""
        if not self._subscribed:
            self.subscribe()
        until = None if timeout is None else time.monotonic() + timeout
        while True:
            with self._news:
                if not self._events and not self._closed:
                    left = 1.0 if until is None else until - time.monotonic()
                    if left <= 0:
                        return None
                    self._news.wait(min(left, 1.0))
                if self._events:
                    return self._events.popleft()
                if self._closed:
                    return None
            if until is None and not self.connected:
                self._listen_again()

    def iter_events(self) -> Iterator[Event]:
        """Events for ever. Ends when this client is closed, raises when the game is gone for good."""
        while True:
            event = self.next_event(timeout=1.0)
            if event:
                yield event
            elif self._closed:
                return
            elif not self.connected:
                self._listen_again()

    def _listen_again(self) -> None:
        """Looks for a game that is away. That somebody closes this client meanwhile is no error for whoever listens."""
        try:
            self._ready_link()
        except DefconError:
            if not self._closed:
                raise

    def log(self, since: int = 0, limit: int = 100) -> Log:
        """What happened after event number `since`. The game remembers 2,000 events, also of earlier matches."""
        return Log.read(self.request("events", {"since": since, "limit": limit}) or {})

    def events(self, since: int = 0, limit: int = 100) -> tuple[list[Event], int]:
        """The same without the number of the newest one: the events, and the number of the last one of them."""
        log = self.log(since, limit)
        return log.events, log.last

    def wait(self, seconds: float | None = None, until: Sequence[str] | None = None, timeout_real: float = 30.0, since: int | None = None) -> Waited:
        """Waits for game time to pass or for one of the events. Uses a connection of its own.

        `since`: number of an event. Those that came after it count too, so that nothing is missed between two calls.
        """
        with self._lock:
            if self._closed:
                raise ConnectionLost("This client was closed.")
            if self._waiter is None:
                self._waiter = GameClient(self.host, self.port, self._token, f"{self.name} (waiting)", self.timeout,
                                          self.connect_timeout, self.reconnect_for)
            waiter = self._waiter
        params: dict[str, Any] = {"timeout_real": timeout_real}
        if seconds is not None:
            params["seconds"] = seconds
        if until:
            params["until"] = list(until)
        if since is not None:
            params["since"] = since
        return Waited.read(waiter.request("wait", params, timeout=timeout_real + self.timeout) or {})

    # -----------------------------------------------------------------------------------------------------------------
    # Session

    def status(self) -> Status:
        return Status.read(self.request("status") or {})

    def host_game(self, name: str | None = None, password: str | None = None, max_teams: int | None = None,
                  options: dict[str, Any] | None = None, lan: bool | None = None) -> int:
        """Starts a match and returns its port."""
        return int((self._order("host", name=name, password=password, max_teams=max_teams, options=options, lan=lan) or {}).get("port") or 0)

    def join(self, host: str, port: int | None = None, password: str | None = None) -> None:
        """Starts to join. Watch `status().phase`, or use `wait_for_phase`. Who joins a match that is running only watches, unless he was in it before."""
        self._order("join", host=host, port=port, password=password)

    def leave(self) -> None:
        self._order("leave")

    def quit(self) -> None:
        """Ends the game client."""
        self._order("quit")

    def find_games(self, seconds: float = 2.0) -> list[Listing]:
        answer = self.request("find_games", {"seconds": seconds}, timeout=seconds + self.timeout) or {}
        return [Listing.read(game) for game in answer.get("games") or []]

    def wait_for_phase(self, *phases: str, timeout: float = 30.0) -> Status:
        """Polls until the client is in one of the phases, and has its seat. Raises when joining failed or it takes too long."""
        started = time.monotonic()
        was_connecting = False
        while True:
            status = self.status()
            has_seat = status.team is not None or status.spectator or status.phase in ("idle", "connecting")
            if status.phase in phases and has_seat:         # The lobby opens a moment before we get a team
                return status
            waited = time.monotonic() - started
            was_connecting = was_connecting or status.phase == "connecting"
            # Right after `join` the client can still be idle, with the error of an earlier attempt
            if status.phase == "idle" and (was_connecting or (status.error and waited > 2.0)):
                raise ApiError(status.error or "The connection to the match was lost.", "not_connected")
            if waited > timeout:
                raise RequestTimeout(f"Still in phase {status.phase} after {timeout:g} seconds, waited for {' or '.join(phases)}.")
            time.sleep(0.2)

    def set_name(self, name: str) -> None:
        self._order("set_name", name=name)

    def options(self) -> list[dict[str, Any]]:
        """Options of the match: `name`, `value`, `min`, `max`, `default`, `choices` and `editable`."""
        return list((self.request("options") or {}).get("options") or [])

    def set_option(self, name: str, value: Any) -> None:
        self._order("set_option", name=name, value=value)

    def add_ai(self, count: int = 1) -> None:
        self._order("add_ai", count=count)

    def remove_ai(self, team: int) -> None:
        self._order("remove_ai", team=team)

    def set_territory(self, territory: str, on: bool = True) -> None:
        self._order("set_territory", territory=territory, on=on)

    def set_alliance(self, alliance: int) -> None:
        self._order("set_alliance", alliance=alliance)

    def ready(self, on: bool = True) -> None:
        self._order("ready", on=on)

    # -----------------------------------------------------------------------------------------------------------------
    # Looking

    def state(self, *sections: str) -> State:
        """What our side knows. All sections (me, teams, units, fleets, allies, enemies, nukes, cities, votes, threats) if none is named."""
        return State.read(self.request("state", {"sections": list(sections)} if sections else None) or {})

    def unit(self, id: int) -> UnitDetails:
        return UnitDetails.read(self.request("unit", {"id": id}) or {})

    def targets(self, id: int, state: str | None = None, limit: int | None = None) -> list[Target]:
        """What a unit can attack, best first."""
        answer = self._order("targets", id=id, state=state, limit=limit) or {}
        return [Target.read(target) for target in answer.get("targets") or []]

    def can_place(self, type: str, lon: float, lat: float) -> tuple[bool, str]:
        answer = self.request("can_place", {"type": type, "lon": lon, "lat": lat}) or {}
        return bool(answer.get("ok")), str(answer.get("reason") or "")

    def suggest_placement(self, type: str, count: int = 1, near: tuple[float, float] | None = None) -> list[Spot]:
        params: dict[str, Any] = {"type": type, "count": count}
        if near:
            params["near"] = {"lon": near[0], "lat": near[1]}
        return [Spot.read(spot) for spot in (self.request("suggest_placement", params) or {}).get("places") or []]

    def can_move_fleet(self, fleet: int, lon: float, lat: float) -> dict[str, Any]:
        """`ok`, `distance`, `eta` and `reason`."""
        return dict(self.request("can_move_fleet", {"fleet": fleet, "lon": lon, "lat": lat}) or {})

    def measure(self, start: tuple[float, float], end: tuple[float, float]) -> dict[str, Any]:
        """`distance`, `km`, `bearing`, and times for missiles, aircraft and ships. `ship_time` is None if ships cannot get there."""
        return dict(self.request("measure", {"from": {"lon": start[0], "lat": start[1]}, "to": {"lon": end[0], "lat": end[1]}}) or {})

    def coverage(self, lon: float, lat: float) -> dict[str, Any]:
        """`radar`, `silos` and `enemy_silos_known`."""
        return dict(self.request("coverage", {"lon": lon, "lat": lat}) or {})

    def impact(self, id: int) -> Impact:
        """One missile, ours or foreign: where and when it comes down, how sure that is, and the way ahead of it."""
        return Impact.read(self.request("impact", {"id": id}) or {})

    def screenshot(self, view: str | None = None, lon: float | None = None, lat: float | None = None, zoom: float | None = None,
                   width: int | None = None, height: int | None = None, marks: bool | None = None, layers: Sequence[str] | None = None,
                   interface: bool | None = None, timeout: float | None = None) -> Picture:
        """A picture of what this seat sees. Raises an `ApiError` with the code `no_graphics` if the client cannot draw."""
        params = {"view": view, "lon": lon, "lat": lat, "zoom": zoom, "width": width, "height": height, "marks": marks,
                  "layers": list(layers) if layers is not None else None, "interface": interface}
        answer = self.request("screenshot", {name: value for name, value in params.items() if value is not None},
                              timeout=max(self.timeout, 30.0) if timeout is None else timeout)
        return Picture.read(answer or {})

    # -----------------------------------------------------------------------------------------------------------------
    # Acting. An order that the game carries out can still come with a warning

    def _give(self, method: str, **params: Any) -> Answer:
        return Answer.read(self._order(method, **params) or {})

    def place(self, type: str, lon: float, lat: float) -> Answer:
        return self._give("place", type=type, lon=lon, lat=lat)

    def place_fleet(self, ships: Sequence[str], lon: float, lat: float) -> int:
        """Returns the id of the new fleet."""
        return int((self._order("place_fleet", ships=list(ships), lon=lon, lat=lat) or {}).get("fleet", -1))

    def set_state(self, id: int, state: str) -> Answer:
        return self._give("set_state", id=id, state=state)

    def attack(self, id: int, target: int | None = None, lon: float | None = None, lat: float | None = None) -> Answer:
        return self._give("attack", id=id, target=target, lon=lon, lat=lat)

    def move(self, id: int, lon: float, lat: float) -> Answer:
        return self._give("move", id=id, lon=lon, lat=lat)

    def land(self, id: int, target: int) -> Answer:
        return self._give("land", id=id, target=target)

    def move_fleet(self, fleet: int, lon: float, lat: float) -> Answer:
        return self._give("move_fleet", fleet=fleet, lon=lon, lat=lat)

    def clear_orders(self, id: int, last: bool | None = None) -> None:
        self._order("clear_orders", id=id, last=last)

    def set_speed(self, speed: int) -> None:
        self._order("set_speed", speed=speed)

    def chat(self, text: str, to: str | int = "public") -> Answer:
        return self._give("chat", text=text, to=to)

    def ceasefire(self, team: int, on: bool = True) -> None:
        self._order("ceasefire", team=team, on=on)

    def share_radar(self, team: int, on: bool = True) -> None:
        self._order("share_radar", team=team, on=on)

    def propose(self, what: str, team: int | None = None) -> None:
        self._order("propose", what=what, team=team)

    def vote(self, vote: int, answer: str) -> None:
        self._order("vote", vote=vote, answer=answer)

    def give(self, orders: Sequence[tuple[str, dict[str, Any]]]) -> list[Answer]:
        """Gives many orders at once: method and parameters of each. Returns what the game says to each, with `error` where it refuses. The others are carried
        out all the same."""
        answers: list[Answer] = []
        for start in range(0, len(orders), MAX_BATCH):
            part = [{"method": method, "params": params} for method, params in orders[start:start + MAX_BATCH]]
            for result in (self.request("batch", {"orders": part}) or {}).get("results") or []:
                entry = result if isinstance(result, dict) else {}
                answer = Answer.read(entry.get("result") or {})
                answer.error = _refusal(entry["error"]) if entry.get("error") is not None else None
                answers.append(answer)
            missing = min(start + MAX_BATCH, len(orders)) - len(answers)
            answers += [Answer(error=ApiError("The game gave no answer to this order.", "internal")) for _ in range(missing)]
        return answers

    def batch(self, orders: Sequence[tuple[str, dict[str, Any]]]) -> list[DefconError | None]:
        """The same for whoever only asks whether they are on their way: None, or why an order was refused."""
        return [answer.error for answer in self.give(orders)]
