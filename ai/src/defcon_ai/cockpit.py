"""A seat in a match with everything that belongs to it: the game client, the board, the tools, and what acts by itself.

The MCP server and the autonomous player both sit in one. A language model takes many seconds to think, and the match waits for it only when
nobody else plays (see pace.py), so a thread keeps looking at the board meanwhile: reflexes send silos back to defence and aircraft home, and the autopilot plays the whole
match when it is asked to, or when the model cannot.
"""

from __future__ import annotations

import dataclasses
import functools
import threading
from collections import deque
from pathlib import Path
from typing import Any, Literal, Mapping, Sequence

from . import launcher, session
from .autopilot import Autopilot, Reflexes
from .board import Board
from .client import GameClient
from .doctrine import Doctrine, Moment, moment
from .errors import DefconError
from .logbook import Logbook, name_of
from .models import Status
from .toolbox import Toolbox
from .tooling import Outcome, Tool, ToolFailure, description, parameters

GAME_TOOLS = ("situation", "look", "options", "place", "order", "strike", "diplomacy", "chat", "set_speed")
LOOKING = ("situation", "look", "options")
Mode = Literal["off", "reflexes", "full"]
MODES: dict[str, str] = {
    "reflexes": "silos go back to defence when missiles come in, aircraft land before their fuel is gone, nothing stays unplaced at DEFCON 3",
    "full": "the built-in rules play the whole match, by the standing orders that are in force",
    "off": "nothing happens by itself",
}


def _changed(before: Doctrine, after: Doctrine) -> dict[str, Any]:
    """The orders that differ, with what they are now."""
    return {key: value for key, value in after.to_dict().items() if value != getattr(before, key)}


def _listed(names: Sequence[str]) -> str:
    """"e32", "e32 and c4", "e32, c4 and t1"."""
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


class Cockpit:
    """`address`: the game client to use (host:port). Without it: DEFCON_API, a client of ours that nobody plays in, the game with its window open
    at the usual port, or a headless client that is started here (launcher.connect_or_start). One seat for each client: a second program gets its own."""

    def __init__(self, address: str | None = None, may_start: bool = True, player: str | None = None, program: str = "defcon-ai",
                 allow_early_nukes: bool = False, fierceness: float = 0.5, mode: Mode = "reflexes", interval: float = 0.5) -> None:
        self.address, self.may_start, self.player, self.program = address, may_start, player, program
        self.allow_early_nukes, self.fierceness = allow_early_nukes, fierceness
        self.mode: Mode = mode
        self.doctrine: Doctrine | None = None       # The standing orders for the autopilot. None: what it plays by when nobody says anything
        self.logbook: Logbook | None = None         # Orders, what was done by hand and what the rules did. None until `keep_logbook`
        self._asked: set[str] = set()               # The moments of this match that a commander was told of already (doctrine.moment)
        self._orders: Doctrine | None = None        # What the autopilot played by when we last looked, to notice orders that it gave itself (the dead hand)
        self.interval = interval
        self.lock = threading.RLock()               # Whoever uses the toolbox holds it: a tool call, or the thread that keeps watch
        self.started: launcher.ClientInfo | None = None     # The headless client, if we started it
        self.notes: deque[tuple[float, str]] = deque(maxlen=200)     # What happened by itself: game time and a sentence
        self.trouble: str | None = None             # Why the watch could not look at the game the last time
        self._client: GameClient | None = None
        self._phase: str | None = None              # What the watch saw last, to notice a match that begins
        self._time = 0.0
        self._board: Board | None = None
        self._toolbox: Toolbox | None = None
        self._reflexes: Reflexes | None = None
        self._autopilot: Autopilot | None = None
        self._stop = threading.Event()
        self._watch: threading.Thread | None = None

    # -----------------------------------------------------------------------------------------------------------------
    # The game client

    def connect(self) -> GameClient:
        """Connects at the first use, and starts a headless client if there is none and we may."""
        with self.lock:
            if self._client is None:
                self._client, started = launcher.connect_or_start(self.address, self.program, self.may_start, self.player)
                self.started = started or self.started
                self._renew()
            return self._client

    def _renew(self) -> None:
        """A new match begins, so everything that remembers the last one is made anew: the board with its tracks and events, the reports
        that know what was told already, and the autopilot and the reflexes, which keep game times. A clock that starts at zero again
        would otherwise find nothing due for as long as the last match took."""
        assert self._client is not None
        pictures = self._toolbox.pictures if self._toolbox else True
        self._board = Board(self._client)
        self._toolbox = Toolbox(self._board, allow_early_nukes=self.allow_early_nukes)
        self._toolbox.pictures = pictures
        self._reflexes = Reflexes(self._toolbox)
        self._autopilot = Autopilot(self._toolbox, self.fierceness)
        self._asked = set()
        if self.logbook is not None:
            self.logbook.new_match()
        if self.doctrine is not None:
            # Orders stand until they are changed, also in the next match. But whom to hit first and whom to spare was said by the names of the last one
            if self.doctrine.first or self.doctrine.spare:
                self.doctrine = dataclasses.replace(self.doctrine, first=[], spare=[])
            self._autopilot.doctrine = self.doctrine
        self._orders = self._autopilot.doctrine

    @property
    def connected(self) -> bool:
        return self._client is not None

    @property
    def client(self) -> GameClient:
        return self.connect()

    @property
    def board(self) -> Board:
        self.connect()
        assert self._board is not None
        return self._board

    @property
    def toolbox(self) -> Toolbox:
        self.connect()
        assert self._toolbox is not None
        return self._toolbox

    @property
    def autopilot(self) -> Autopilot:
        self.connect()
        assert self._autopilot is not None
        return self._autopilot

    def close(self) -> None:
        """Lets go of the game. A headless client that was started here is stopped, with the match that it is in."""
        self.stop_watch()
        with self.lock:
            if self._client is not None:
                self._client.close()
                self._client = None
            if self.started is not None:
                launcher.stop(self.started)
                self.started = None

    def tools(self, names: Sequence[str] = GAME_TOOLS) -> list[Tool]:
        """Tools of the toolbox for a language model. They are described at once, but connect to the game only when one is used, and
        hold the lock meanwhile so that the reflexes do not act in the middle of an order."""

        def call(name: str, **arguments: Any) -> Outcome:
            with self.lock:
                self.heard()
                outcome: Outcome = getattr(self.toolbox, name)(**arguments)
                if name not in LOOKING:
                    self.note_hand(name, arguments, outcome.text)
                return outcome

        return [Tool(name, description(getattr(Toolbox, name)), parameters(getattr(Toolbox, name)), functools.partial(call, name), name in LOOKING) for name in names]

    # -----------------------------------------------------------------------------------------------------------------
    # Into a match and out of it

    def host(self, name: str | None = None, password: str | None = None, computer_players: int = 0, options: dict[str, Any] | None = None,
             max_teams: int | None = None) -> tuple[Status, int]:
        with self.lock:
            result = session.host(self.client, name, password, computer_players, options, max_teams)
            self._renew()
        self.watch()
        return result

    def join(self, address: str, password: str | None = None, timeout: float = 30.0) -> Status:
        with self.lock:
            status = session.join(self.client, address, password, timeout)
            self._renew()
        self.watch()
        return status

    def take_seat(self, name: str | None = None, territories: Sequence[str] = (), alliance: int | None = None, ready: bool | None = None) -> list[str]:
        with self.lock:
            return session.enter_lobby(self.client, name, territories, alliance, ready)

    def leave(self) -> None:
        watched = self._watch is not None and self._watch.is_alive()
        self.stop_watch()
        try:
            with self.lock:
                if self._client is None:
                    return
                if self.client.status().phase != "idle":
                    self.client.leave()
                    self.client.wait_for_phase("idle")
                self.notes.clear()
                # We know that this match is behind us, whatever the watch saw last. Otherwise the lobby of the next one, which somebody opens
                # in the window of the game, would look like a part of this one, and the rules would wait for as long as this one took
                self._phase, self._time = "idle", 0.0
        except DefconError:
            if watched:                 # The match is not ours to leave, or the game did not answer: it goes on, and so do the reflexes
                self.watch()
            raise

    # -----------------------------------------------------------------------------------------------------------------
    # What acts by itself

    def command(self, update: Mapping[str, Any], by: str = "commander") -> str:
        """Changes the standing orders that the autopilot plays by (see doctrine.py): only what `update` names. Returns the orders in force, in words.

        They hold in every mode, but only in mode `full` there is somebody who carries them out. Raises a ToolFailure that says what is wrong with an order.
        `by`: who gives the order, for the logbook.
        """
        with self.lock:
            board, autopilot = self.board, self.autopilot
            before = autopilot.doctrine                     # Not what was ordered last: the dead hand may have given orders of its own since
            orders = before.changed(update)
            gone = []
            if board.status.phase in ("playing", "finished"):
                for name in dict.fromkeys([*orders.first, *orders.spare]):
                    if self._name(name) != name:
                        continue
                    # Only a name that this order brings is a mistake. One that was right when it was given, a silo that our missiles have
                    # destroyed since, which is what it was named for, must not stand in the way of every later order
                    if name not in before.first and name not in before.spare:
                        raise ToolFailure(f"I know nothing called {name}. Use the short names of the report: teams such as t1, cities such as c31, buildings such as e210.")
                    gone.append(name)
            self.doctrine = autopilot.doctrine = self._orders = orders
            self.heard()
            if self.logbook is not None:
                self.logbook.order(board, _changed(before, orders), orders, by)
            text = orders.describe(self._name)
            if gone:
                text += (f"\n{_listed(gone)} {'is' if len(gone) == 1 else 'are'} not on the board any more (destroyed, or not seen again), so nothing is fired "
                         f"at {'it' if len(gone) == 1 else 'them'} and nothing is spared for {'it' if len(gone) == 1 else 'them'}.")
            return text

    def heard(self) -> None:
        """The commander is there: a model that calls a tool or answers a question, a person who types. That stops the clock of the dead hand, which
        strikes back when our land is hit and nothing is heard from the commander for five minutes of the game (doctrine.py). `command` and the tools
        of `tools` say it by themselves; whoever speaks with the commander in another way calls this."""
        with self.lock:
            if self._autopilot is not None and self._board is not None:
                self._autopilot.heard = self._board.time

    def _name(self, short: str) -> str:
        """A short name with what it stands for: "c31 Moscow", "t2 Red Star", "e210 silo". The short name alone if the board does not know it."""
        return name_of(self.board, short)

    def moment(self, mark: bool = True) -> Moment | None:
        """What is worth a commander's attention now and was not named before in this match: the start, DEFCON 3, the last minutes before DEFCON 1,
        the end of the first exchange, an enemy whose silos fire, the victory timer (see doctrine.moment). None if there is nothing new.

        `mark`: the moment counts as told. Without it the same one comes again, until `told` is called with its name."""
        with self.lock:
            found = moment(self.board, self._asked, self.autopilot.dead_hand_at)
            if found is not None and mark:
                self._asked.add(found.name)
            return found

    def told(self, name: str) -> None:
        """A commander has been told of the moment with this name, so it does not come again in this match."""
        with self.lock:
            self._asked.add(name)

    def keep_logbook(self, path: str | Path | None = None) -> Logbook:
        """From now on, orders, what is done by hand and what the rules do are written down (logbook.py). Without a path: in the folder `seats` of
        this package's home, one file for each game client, to which every match of the seat is added."""
        with self.lock:
            if path is None:
                path = launcher.home() / "seats" / f"logbook-{self.client.port}.jsonl"
            self.logbook = Logbook(path, self.started.replays if self.started else None)
            return self.logbook

    def note_hand(self, tool: str, arguments: Mapping[str, Any], text: str) -> None:
        """Writes into the logbook that somebody did something with a tool. `tools` does it for its own; whoever calls the toolbox directly says it here."""
        if self.logbook is not None and self._board is not None:
            self.logbook.hand(self._board, tool, arguments, text, self.doctrine)

    def tick(self) -> list[str]:
        """Looks at the board once and does what the mode allows. Returns what was done, and remembers it in `notes`."""
        with self.lock:
            board = self.board
            phase, before, earlier = board.refresh().phase, self._phase, self._time
            self._phase, self._time = phase, board.time
            # A match that was not entered through `host` or `join`: the person at the game's own window opened it. Never between the lobby and
            # the first minute, when whoever plays in this seat has the board in hand already
            entered = phase in ("lobby", "playing") and before in ("idle", "connecting", "finished") or phase == "lobby" and before == "playing"
            if entered or phase == "playing" and board.time < earlier - 5:
                self._renew()
                board = self.board
                board.refresh()
            if phase != "playing" or self.mode == "off" or board.status.speed == 0:     # Nobody can give orders in a match that stands still
                return []
            assert self._reflexes is not None and self._autopilot is not None
            autopilot, began = self._autopilot, board.time      # A step with many orders takes its time, and the board goes on meanwhile
            done = list(self._reflexes.run())
            if self.mode == "reflexes" and autopilot.dead_hand_due():
                # Whoever plays by hand in this seat is not there, so the rules take it. Their first act is the strike, and they keep the seat
                self.mode = "full"
                self.notes.append((began, "Nobody stopped the dead hand, so the built-in rules have taken the seat (autopilot mode full)."))
            if self.mode == "full":
                done += autopilot.step()
            self.notes.extend((began, text) for text in done)
            orders = autopilot.doctrine
            if orders != self._orders:                      # It gave itself orders: the dead hand has struck
                if self.logbook is not None and self._orders is not None:
                    self.logbook.order(board, _changed(self._orders, orders), orders, "dead hand", began)
                self._orders = orders
            if done and self.logbook is not None:
                self.logbook.acts(board, done, orders, began)
            return done

    def watch(self) -> None:
        """Starts the thread that calls `tick` again and again. It ends with `stop_watch`, `leave` or `close`."""
        with self.lock:
            if self._watch is not None and self._watch.is_alive():
                return
            self._stop = threading.Event()
            self._watch = threading.Thread(target=self._keep_watch, args=(self._stop,), name="defcon-watch", daemon=True)
            self._watch.start()

    def stop_watch(self) -> None:
        self._stop.set()
        watch, self._watch = self._watch, None
        if watch is not None and watch is not threading.current_thread():
            watch.join(timeout=10.0)

    def _keep_watch(self, stop: threading.Event) -> None:
        while not stop.wait(self.interval):
            try:
                self.tick()
                self.trouble = None
            except DefconError as error:            # The game is away. A tool call will tell the model, and we look again
                self.trouble = error.message
            except Exception as error:  # noqa: BLE001 - a mistake of ours must not end the watch without a word
                self.trouble = f"{type(error).__name__}: {error}"

    def take_notes(self) -> list[str]:
        """What happened by itself since the last call."""
        with self.lock:
            taken = [text for _, text in self.notes]
            self.notes.clear()
            return taken
