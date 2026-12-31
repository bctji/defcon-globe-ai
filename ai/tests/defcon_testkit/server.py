"""A small server that speaks the agent API from a tape, and misbehaves when it is told to. For testing `GameClient` itself.

    with TapeServer(World.at("match", "defcon3_scouting")) as game, GameClient(port=game.port) as client:
        client.status()
        game.trouble("unit", Trouble.HALF)              # the next answer to `unit` breaks off in the middle, and the connection with it
        game.happen(3)                                  # three more events of the tape happen now, and are pushed to whoever subscribed
        game.restart()                                  # the game client is started anew: connections break, events count from 1 again

What happens is decided by the test, step by step, and never by the clock: nothing is pushed and nothing breaks by itself.

Like the game it serves the requests of one connection one after the other. A `wait` holds up everything that comes behind it on the same
connection, a `status` as well as the next `wait` (tried with the real game, build 5b).
"""

from __future__ import annotations

import enum
import json
import socket
import threading
import time
from collections import defaultdict, deque
from typing import Any, Callable, Mapping, Sequence

from .world import MOST_EVENTS, Answer, NotRecorded, World


class Trouble(enum.Enum):
    """What can go wrong with one answer."""

    DROP = "the connection breaks instead of an answer"
    HALF = "the answer breaks off in the middle, and the connection with it"
    SILENCE = "there is no answer at all, and the connection stays open"
    LATE = "the answer comes when the test says so (`let_go`)"
    GARBAGE = "a line that is not JSON"
    LIST = "a line that is JSON, but not an object"
    BINARY = "a line that is not even text"
    ENDLESS = "an answer that never comes to an end"
    TWICE = "the same answer two times"
    STRANGER = "before the answer comes one to a question that nobody asked"
    TEXT_ERROR = "an error that is only a text, without a code"
    BARE_ERROR = "an error without code and message"
    CRUMBS = "the answer comes in small pieces"


class TapeServer:
    def __init__(self, world: World, token: str | None = None, port: int = 0, events: Sequence[dict[str, Any]] | None = None) -> None:
        """`events`: what has happened and will happen in the game. Without it, what the tape has: everything up to the moment has happened
        already, and the rest is waiting for `happen`."""
        self.token = token
        self.seen: list[tuple[int, str, dict[str, Any]]] = []       # Who asked for what: number of the connection, method, parameters
        self.greeted: list[str] = []                                # The names under which connections introduced themselves
        self.answers: dict[str, Callable[[dict[str, Any]], Answer]] = {}        # Answers of the test's own, by method
        self.shuffle = False                                        # Several answers that wait are sent in the wrong order
        self._lock = threading.RLock()
        self._news = threading.Condition(self._lock)
        self._past: list[dict[str, Any]] = []
        self._future: deque[dict[str, Any]] = deque()
        self.show(world, events)
        self._troubles: dict[str, deque[Trouble]] = defaultdict(deque)
        self._held: list[Callable[[], None]] = []
        self._links: dict[int, _Connection] = {}
        self._count = 0
        self._listener: socket.socket | None = None
        self.port = port
        self.open()

    def show(self, world: World, events: Sequence[dict[str, Any]] | None = None) -> None:
        """Answers from this world from now on. One that goes on has its own events, and the server only passes on what it says."""
        everything = list(world.tape.events if events is None else events)
        known = world.answer("events", {"since": 0, "limit": 1})["result"]["newest"] if events is None and not world.running else 0
        world.asked.clear()
        with self._lock:
            self.world = world
            self._past = [event for event in everything if event["seq"] <= known]
            self._future = deque(event for event in everything if event["seq"] > known)

    # -----------------------------------------------------------------------------------------------------------------
    # Being there, or not

    def __enter__(self) -> "TapeServer":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    @property
    def address(self) -> str:
        return f"127.0.0.1:{self.port}"

    @property
    def connections(self) -> int:
        with self._lock:
            return len(self._links)

    def open(self) -> None:
        """Listens, at the same port as before."""
        self._listener = self._listener or self._at_our_port()
        self._listener.listen(16)
        self._door = threading.Thread(target=self._accept, args=(self._listener,), name="tape-server", daemon=True)
        self._door.start()

    def _at_our_port(self) -> socket.socket:
        """Does not listen yet, so whoever comes is refused. But nobody else gets the port."""
        place = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        place.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        place.bind(("127.0.0.1", self.port))
        self.port = int(place.getsockname()[1])
        return place

    def refuse(self, for_good: bool = False) -> None:
        """Does not listen any more. Connections that are there go on. Unless it is for good the port stays ours: other tests that run at the same time would soon have it, and answer there."""
        listener, self._listener = self._listener, None
        if listener:
            try:
                listener.shutdown(socket.SHUT_RDWR)             # Wakes the thread that waits in accept
            except OSError:
                pass
            listener.close()
            self._door.join(5.0)                                # As long as it waits there, the port is not free on Windows
        if not for_good:
            self._listener = self._at_our_port()

    def cut(self) -> None:
        """Breaks all connections. Who connects again is welcome."""
        with self._lock:
            links = list(self._links.values())
        for link in links:
            link.hang_up()

    def close(self) -> None:
        self.refuse(for_good=True)
        with self._news:
            self._held.clear()
            self._news.notify_all()
        self.cut()

    def restart(self, events: Sequence[dict[str, Any]] = ()) -> None:
        """The game client was started anew: it knows nothing of what happened before, and `events` are still to come."""
        with self._news:
            self._past.clear()
            self._future = deque(events)
            self._news.notify_all()
        self.cut()

    # -----------------------------------------------------------------------------------------------------------------
    # What happens

    def happen(self, count: int = 1) -> list[dict[str, Any]]:
        """The next events of the tape happen now. Returns them."""
        with self._news:
            events = [self._future.popleft() for _ in range(min(count, len(self._future)))]
            self._past += events
            for link in self._links.values():
                if link.subscribed:
                    for event in events:
                        link.send(event)
            self._news.notify_all()
        return events

    def broadcast(self, line: bytes) -> None:
        """Sends something to everybody who is connected, whatever it is."""
        with self._lock:
            links = list(self._links.values())
        for link in links:
            link.send_bytes(line)

    def happened(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._past)

    def trouble(self, method: str, *troubles: Trouble) -> None:
        """What will go wrong with the next requests of this method, one after the other. After that all is well again."""
        with self._lock:
            self._troubles[method].extend(troubles)

    def hold_until(self, condition: Callable[[], bool], longest: float) -> bool:
        """For answers of the test's own that come only when something else has been asked for. Returns whether it came true in time."""
        with self._news:
            return self._news.wait_for(condition, longest)

    def let_go(self) -> None:
        """Sends the answers that were held back."""
        with self._lock:
            held, self._held = self._held, []
        for send in held:
            send()

    def asked(self, method: str) -> list[dict[str, Any]]:
        with self._lock:
            return [params for _, name, params in self.seen if name == method]

    def wait_until_asked(self, method: str, times: int = 1, timeout: float = 5.0) -> None:
        """Comes back when a method was asked for so many times. For tests that have to do something while a request is on its way."""
        with self._news:
            if not self._news.wait_for(lambda: sum(name == method for _, name, _ in self.seen) >= times, timeout):
                raise AssertionError(f"Nobody has asked for {method} within {timeout:g} seconds.")

    # -----------------------------------------------------------------------------------------------------------------

    def _accept(self, listener: socket.socket) -> None:
        while True:
            try:
                there, _ = listener.accept()
            except OSError:
                return
            with self._lock:
                self._count += 1
                link = _Connection(self, there, self._count)
                self._links[link.number] = link
            threading.Thread(target=link.serve, name=f"tape-server-{link.number}", daemon=True).start()

    def _gone(self, link: "_Connection") -> None:
        with self._news:
            self._links.pop(link.number, None)
            self._news.notify_all()

    def _answer(self, link: "_Connection", method: str, params: dict[str, Any]) -> Answer:
        with self._news:
            self.seen.append((link.number, method, params))
            self._news.notify_all()
            if method == "hello":
                self.greeted.append(str(params.get("client")))
                if self.token is not None and params.get("token") != self.token:
                    return {"error": {"code": "unauthorised", "message": "This client wants a token. Send it as 'token' with hello."}}
            if method in self.answers:
                return self.answers[method](params)
            if method == "subscribe":
                link.subscribed = bool(params.get("on", True))
                return {"result": {}}
            if method == "events" and not self.world.running:
                return self._events(params)
        if method == "wait" and not self.world.running:
            return self._wait(params)
        try:
            return self.world.answer(method, params)
        except NotRecorded as error:
            return {"error": {"code": "not_recorded", "message": str(error)}}

    def _events(self, params: Mapping[str, Any]) -> Answer:
        since, limit = int(params.get("since", 0)), int(params.get("limit", 100))
        newest = self._past[-1]["seq"] if self._past else 0
        found = [event for event in self._past if event["seq"] > max(since, newest - MOST_EVENTS)][:limit]
        return {"result": {"events": found, "last": found[-1]["seq"] if found else newest, "newest": newest}}

    def _wait(self, params: Mapping[str, Any]) -> Answer:
        """Waits for an event as the game does. Game time does not pass here, so `seconds` are never over."""
        with self._news:
            newest = self._past[-1]["seq"] if self._past else 0
            since = int(params.get("since", newest))
            until = params.get("until") or ()

            def news() -> list[dict[str, Any]]:
                return [event for event in self._past if event["seq"] > since]

            came = self._news.wait_for(lambda: any(event["event"] in until for event in news()) or self._listener is None, float(params.get("timeout_real", 30.0)))
            events = news()
            time_now = self._past[-1]["time"] if self._past else 0.0
            return {"result": {"reason": "event" if came else "timeout", "time": time_now, "events": events, "last": events[-1]["seq"] if events else newest}}


class _Connection:
    def __init__(self, server: TapeServer, there: socket.socket, number: int) -> None:
        self.server, self.there, self.number = server, there, number
        self.subscribed = False
        self._sending = threading.Lock()
        self._waiting: list[bytes] = []
        there.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

    def serve(self) -> None:
        try:
            with self.there.makefile("rb") as stream:
                for line in stream:
                    self._handle(line)
        except (OSError, ValueError):
            pass
        self.hang_up()
        self.server._gone(self)

    def _handle(self, line: bytes) -> None:
        request = json.loads(line)
        method, params = str(request.get("method")), dict(request.get("params") or {})
        with self.server._lock:
            waiting = self.server._troubles.get(method)
            trouble = waiting.popleft() if waiting else None
        if self.server.shuffle:
            threading.Thread(target=self._reply, args=(request.get("id"), method, params, trouble), daemon=True).start()
        else:
            self._reply(request.get("id"), method, params, trouble)

    def _reply(self, id: Any, method: str, params: dict[str, Any], trouble: Trouble | None) -> None:
        with self.server._lock:
            answer = self.server._answer(self, method, params)
            if trouble is Trouble.LATE:                         # In one step: whoever has waited until this was asked may let it go at once
                self.server._held.append(lambda: self.send({"id": id, **answer}))
                return
        line = json.dumps({"id": id, **answer}).encode("utf-8") + b"\n"
        if trouble is None:
            self._mix(line) if self.server.shuffle else self.send_bytes(line)
        elif trouble is Trouble.DROP:
            self.hang_up()
        elif trouble is Trouble.HALF:
            self.send_bytes(line[:len(line) // 2])
            self.hang_up()
        elif trouble is Trouble.TWICE:
            self.send_bytes(line + line)
        elif trouble is Trouble.STRANGER:
            self.send_bytes(json.dumps({"id": 987654321, "result": {"phase": "nonsense"}}).encode() + b"\n" + line)
        elif trouble is Trouble.CRUMBS:
            for start in range(0, len(line), max(1, len(line) // 50)):
                self.send_bytes(line[start:start + max(1, len(line) // 50)])
        elif trouble is Trouble.TEXT_ERROR:
            self.send({"id": id, "error": "it did not work"})
        elif trouble is Trouble.BARE_ERROR:
            self.send({"id": id, "error": {}})
        elif trouble is Trouble.GARBAGE:
            self.send_bytes(b"HTTP/1.1 400 Bad Request\r\n")
        elif trouble is Trouble.LIST:
            self.send_bytes(b"[1, 2, 3]\n")
        elif trouble is Trouble.BINARY:
            self.send_bytes(b"\xff\xfe\x00\x01{}\n")
        elif trouble is Trouble.ENDLESS:
            self._never_end()

    def _never_end(self) -> None:
        crumb = b"x" * 65536
        self.send_bytes(b'{"id": 1, "result": "')
        while self.send_bytes(crumb):
            pass

    def _mix(self, line: bytes) -> None:
        """Holds an answer back until there is another one, or a moment has passed, and sends the later one first."""
        with self._sending:
            self._waiting.append(line)
            alone = len(self._waiting) < 3
        if alone:
            time.sleep(0.002)
        with self._sending:
            lines, self._waiting = self._waiting[::-1], []
        for entry in lines:
            self.send_bytes(entry)

    def send(self, message: Mapping[str, Any]) -> bool:
        return self.send_bytes(json.dumps(message).encode("utf-8") + b"\n")

    def send_bytes(self, data: bytes) -> bool:
        with self._sending:
            try:
                self.there.sendall(data)
                return True
            except OSError:
                return False

    def hang_up(self) -> None:
        try:
            self.there.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.there.close()
