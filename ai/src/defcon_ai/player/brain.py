"""The player: a language model in the seat, for one match.

Up to three things run side by side. The cockpit's watch looks at the board twice a second and does what cannot wait (see cockpit.py). With a staff (`Settings.staff`) that is
everything: the built-in rules play by the standing orders that the model gives with the tool `command`, and leave alone whatever it orders by hand. This module's loop gives
the model one turn after the other: a report, the model's orders, and a pause until something happens or time has passed. And a part of the model talks with the others in the
chat (voice.py), knows what this one intends, and wakes it when something was said that matters.

The match never waits for the model. Its orders are checked against the game as it is when they arrive, not as it was when the model began to think.

When the model cannot play, the autopilot takes the whole seat: for a while if the model is away (no network, too many requests), and for
the rest of the match if nothing will change (the budget is used up, the key is refused). The match is played to its end in either case.
"""

from __future__ import annotations

import dataclasses
import re
import threading
import time
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Annotated, Any, ContextManager, Iterator, Literal, Mapping

from .. import doctrine
from ..alarm import URGENT, WORDS, Alarm
from ..cockpit import Cockpit, Mode
from ..errors import ApiError, ConnectionLost, DefconError, NotReachable, RequestTimeout
from ..eyes import visual_tokens
from ..models import Picture, Status
from ..pace import Pace
from ..report import clock, plural
from ..tooling import Doc, Outcome, Tool, ToolFailure, tools_of
from . import brief, persona
from .budget import Budget, Usage, estimate_tokens
from .journal import Journal
from .memory import MemoryTools, happenings
from .model import Message, Model, ModelFailure, Reply, ToolCall, ToolResult

if TYPE_CHECKING:
    from .voice import Voice

MODEL_TOOLS = ("situation", "look", "options", "place", "order", "strike", "diplomacy", "chat")
QUIET = {5: 60.0, 4: 60.0, 3: 120.0, 2: 120.0, 1: 90.0}        # Game seconds between turns when nothing happens, by DEFCON
ORDERS = ("place", "order", "strike", "command", "diplomacy", "chat")          # A turn without any of these changed nothing
STAFF_ORDERS = {"release": "hold", "dead_hand": "armed"}      # What a staff goes by until the model says otherwise: no nuclear weapon without its word, unless it falls silent
LAST_CALL = 120.0                                             # Game seconds before the dead hand would strike at which the model is asked at the latest
PLAN_LIMIT = 1500                                             # Characters
FOR_ITSELF = ("plan", "note", "recall", "wait")               # Tools that change nothing in the game
PAST, EARLIER, NOTEBOOK = 2400, 300, 250                      # Tokens at most: for the notebook and the course in a new conversation, for earlier matches, for the notebook in a reminder
LEAST_PAST = 200                                              # And at least, however small the window is: the newest notes
# What is left out of the instructions, one after the other, until they fit into the window of the server. The rest of the window is for the reports and the answers
IN_SHORT = ("", "without the advice how to play well", "without that advice and with the rules in short", "without that advice, and with the rules and the tools in short")
ROOM, LEAST = 2500, 1500                                      # Tokens that a new conversation should have besides its instructions, for a report in the middle of the war and an answer, and those
                                                              # without which nobody can play
PLENTY = 60_000                                               # A model that holds so many tokens is told everything about talk and deals, too. All services do, and few servers at home
AWAY = (ConnectionLost, NotReachable, RequestTimeout)         # The game client does not answer, which can pass
PULSE = 3.0                                                   # Real seconds between two signs of life of a model that is at work on its answer
KNOCK = 5.0                                                   # Real seconds between two looks whether a server at home is back
REMINDER = "You have given no orders. Words alone move nothing: call a tool, or call `wait` to end your turn."


@dataclass
class Settings:
    name: str = "Claude"
    personality: str = persona.DEFAULT
    chat: bool = True
    speed: int | None = 20              # What we ask for while playing: the match runs at the slowest wish, so 20 leaves the pace to the others
    think_speed: int | None = None      # What we ask for while the model thinks, 0 to have the match stand still. Only without other humans
    eyes_every: int = 4                 # A picture with every so many reports, 0 for none
    context_limit: int = 60000          # Tokens after which a new conversation is begun
    turn_timeout: float = 120.0         # Real seconds for one answer of the model
    min_gap: float = 3.0                # Real seconds between two turns at least
    min_game_gap: float = 20.0          # And game seconds: at speed 1 a war has an event every few seconds
    max_rounds: int = 8                 # Answers of the model in one turn
    retry_first: float = 20.0           # Real seconds until a model that is away is asked again. Doubles up to `retry_longest`
    retry_longest: float = 300.0
    linger: float = 6.0                 # Real seconds to stay after the end, for the last words
    longest_turn: float = 3600.0        # A model that is too slow gets more and more time for an answer, up to this, if the match waits for it
    server_patience: float = 120.0      # Real seconds that a match which stands still waits for a server at home that is just starting
    game_patience: float = 60.0         # Real seconds that the game client may be gone or stand still before we give up the match
    picture: tuple[int, int] | None = None                    # For a commander: width and height of his pictures. None: as the package takes them
    orders: dict[str, Any] = field(default_factory=dict)      # For a commander, or for a staff: standing orders that somebody gives before the model takes command
    staff: bool = False                 # The built-in rules play by the model's standing orders, and it has a tool for them
    knows: Mapping[str, str] | None = None                    # What the others are, by their names in the match (persona.seats). None: the game does not say
    own: str = ""                       # What somebody wants this player to know or to be, in words of their own. It stands before everything else
    stay: float = 20.0                  # Real seconds of silence in the chat after which a player who talks gets up from the table when the match is over
    longest_stay: float = 180.0
    refresh: float = 20.0               # Game minutes after which a commander reads his own course again, and a full player who it is, what holds now and what it noted. 0: never
    keep: int = 4                       # The last answers of the model that a conversation keeps word for word when it has grown too long and begins anew
    sliding: bool = False               # Begin anew at every turn, with the last `keep` answers behind what the model's own record makes of all others
    hands_over: bool = False            # Come back from `play` in the middle of the match when the window is too small, for a commander to take the seat


def in_short(tool: Tool) -> Tool:
    """The same tool with the first sentence of everything that is said about it."""
    def first(text: str) -> str:
        return re.split(r"(?<=[.!?])\s+(?=[A-Z\"'`])", " ".join(text.split()), maxsplit=1)[0]

    def cut(part: Any) -> Any:
        if isinstance(part, dict):
            return {name: first(value) if name == "description" and isinstance(value, str) else cut(value) for name, value in part.items()}
        return [cut(entry) for entry in part] if isinstance(part, list) else part

    return dataclasses.replace(tool, description=first(tool.description), schema=cut(tool.schema))


class Player:
    mode: Mode = "reflexes"                         # What the seat does by itself while the model plays

    def __init__(self, cockpit: Cockpit, model: Model | None, budget: Budget, journal: Journal, settings: Settings | None = None, voice: "Voice | None" = None) -> None:
        """`model` None: the autopilot plays the whole match. `voice`: the part of the player that talks in the chat. Whoever made it starts and stops it."""
        self.cockpit, self.model, self.budget, self.journal, self.voice = cockpit, model, budget, journal, voice
        self.settings = settings or Settings()
        self.turn = 0
        self.plan_text = ""
        self.gone: str | None = None if model else "no model was asked for"     # Why the model will not play again in this match
        self.away_until: float | None = None        # When to ask a model again that is away, on the monotonic clock
        self.tools: dict[str, Tool] = {}
        self._retry = self.settings.retry_first
        self._pending: list[ToolResult] = []        # Answers to tool calls that the model has not had yet
        self._meanwhile: list[str] = []             # What happened by itself since the model's last report
        self._reported: list[str] = []              # The part of it that is in the report on its way to the model
        self._fresh = True                          # The next message starts a new conversation
        self._why_fresh = ""
        self._wish: tuple[float | None, list[str] | None] = (None, None)
        self._seq: int | None = None
        self._turn_ended = 0.0
        self._last_output = 600
        self._refusals = 0
        self.pace = Pace(cockpit, self.settings.speed)
        self._slowed = False
        self._blind_told = False
        self._missed = False                        # The model did not get its last report, so the next one has to be complete
        self._undelivered = Message()               # What was being sent when the model failed
        self._caches = True                         # Whether the model reads the earlier conversation from a cache, as far as we know
        self._turn_time = 0.0                       # Game time of the last turn
        self._idle = 0                              # Turns in a row in which the model gave no orders
        self._patience = self.settings.turn_timeout     # Real seconds for the next answer
        self.too_small: str | None = None           # Why not even a new conversation fits into the window of the server. The match is still on
        self._window: int | None = None             # What the server holds at most, as far as its refusals have shown
        self._brevity = 0                           # How much is left out of the instructions, see IN_SHORT
        self._shown: list[Tool] = []                # The tools as the model knows them
        self._no_room = ""                          # Why it cannot play with all of them, if the window is too small for that
        self._waited = 0.0                          # Real seconds that we have waited for a server at home to come back, while the match stood still
        self._called = False                        # The model has called a tool in this turn
        self._alarm: Alarm | None = None            # Knows which events are worth a turn
        self._talked = 0                            # Turns in a row in which it called none at all
        self._game_gone: float | None = None        # Since when the game client does not answer, on the monotonic clock
        self._voiced: list[str] = []                # What the voice did, in the report on its way to the model
        self._turning: doctrine.Moment | None = None                # The turn of the war that this report speaks of
        self._undecided = True                      # The staff holds the nuclear weapons only because nobody has decided yet
        self.memory = journal.memory                # The place of its own that this player has, if he has one (memory.py)
        self._happened = self.memory.heard_until if self.memory else 0          # The last event of the game that was written down
        self._refreshed_at: float | None = None     # Game time at which the model has read its own course the last time
        self._reminded_to = 0                       # The last record of the memory that a reminder has told of
        self._refreshed_before: tuple[float | None, int] = (None, 0)            # Both before the message that is on its way to it
        self._keeps = True                          # A new conversation may go on with the end of the one before
        self._carried = 0                           # Tokens of that end in the present conversation
        self._owed: list[str] = []                  # What the first message of a conversation brought from the memory, until it has arrived
        self._expected = 0                          # Tokens of the first message of a conversation with everything before it, as we have guessed them
        self._measure = 1.0                         # What the model has counted for each token that we guess. Our guess is a careful one
        self._goes_on = self.memory is not None and self.memory.begun           # The model has played this match before
        self._before = (self.memory.orders(), self.memory.orders(own=True)) if self.memory and self._goes_on else ({}, {})       # The standing orders of then
        if self.memory:                             # Perhaps he was here before, and only the program was started again
            self.plan_text = self.memory.last_plan
            for when, text in self.memory.about_others() if voice else ():
                voice.notes.add(when, text)         # type: ignore[union-attr]

    # -----------------------------------------------------------------------------------------------------------------
    # The tools that are the player's own

    def plan(self, text: Annotated[str, Doc("Your plan in a few sentences: what you intend, why, and what you must not forget")]) -> Outcome:
        """Writes down your plan, replacing the one before. It is what you go by when the older part of the conversation is dropped.

        Put in what you would need to go on after forgetting everything else: your intention and the reason for it, what you agreed with other
        players, what you learned about the enemy, what you are waiting for. Update it when your plan changes, not every turn.
        """
        self.plan_text = " ".join(text.split())[:PLAN_LIMIT]
        if not self.plan_text:
            raise ToolFailure("The plan is empty.")
        self.journal.write("plan", *self._now(), text=self.plan_text)
        return Outcome("Noted.")

    def wait(
        self,
        seconds: Annotated[float | None, Doc("Game seconds until your next turn if nothing happens. Without it: one to two minutes, and up to eight when you had nothing to do for a while", 10, 900)] = None,
        until: Annotated[list[Literal[tuple(WORDS)]] | None, Doc(f"Come back only for these. Without it, for all that needs you: {', '.join(URGENT)}. launch: an enemy fires from "  # type: ignore[valid-type]
                                                                 "a place that was quiet. city_hit: one of yours. lost: a ship or a building of yours")] = None,
    ) -> Outcome:
        """Ends your turn. You get the next report when one of the events happens, or when the game seconds are over.

        Call it as the last tool of every turn, together with your orders. While you wait the match goes on, your units carry out their orders, and
        your reflexes look after them. When there is nothing for you to do, wait long: the events bring you back at once anyway.
        """
        self._wish = (seconds, list(until) if until else None)
        return Outcome("Time has passed. The report follows.")

    def command(self, **orders: Any) -> Outcome:
        """Gives standing orders to your staff, the built-in rules, which act by them every second: whom to hit first, when to fire, what silos, submarines, ships and aircraft do.

        Name only what shall change. Everything else stays as it is, and holds until you change it. What you want done by hand you order yourself with strike, order and place: the
        staff leaves those units alone for ten minutes.
        """
        text = self.cockpit.command(orders, by="model")
        if orders.get("release") is not None:
            self._undecided = False
        return Outcome(text)

    # -----------------------------------------------------------------------------------------------------------------
    # The match

    def play(self) -> Status:
        """Plays the match that the cockpit is in until it is over. Returns how it ended."""
        cockpit, settings = self.cockpit, self.settings
        self.tools = {tool.name: tool for tool in self._make_tools()}
        if self.voice:
            self.voice.intends = self._intent
            if not self.voice.beside:
                self.voice.at_work = self._works_on_a_line
            self.voice.keep(self.journal)
        cockpit.mode = "full" if self.gone else self.mode
        cockpit.watch()
        status = cockpit.board.refresh()
        self._ask_speed(settings.speed)
        if self.gone:
            self.journal.write("switch", *self._now(), to="autopilot", why=f"The autopilot plays this match: {self.gone}.")
        try:
            while status.phase == "playing":
                try:
                    if self._model_can_play():
                        self._take_turn()
                        if self.too_small and settings.hands_over:
                            return cockpit.board.status
                    self._pause()
                    self._game_gone = None
                except AWAY as error:
                    self._bear(error)
                status = cockpit.board.status
            if status.phase == "finished":
                self._last_words(status)
            else:
                self.journal.write("end", text=f"The match is over for us, but not finished: {status.error or 'the host has ended it, or the connection to him was lost'}.")
        finally:
            self._ask_speed(settings.speed, quietly=True)
        return cockpit.board.status

    def _bear(self, error: DefconError) -> None:
        """The game client does not answer. It may be busy, or come back: a host who leaves too early ends the match for everybody."""
        now = time.monotonic()
        if self._game_gone is None:
            self._game_gone = now
            self.journal.write("note", *self._now(), text=f"The game client does not answer: {error.message} We wait for it.")
        if now - self._game_gone > self.settings.game_patience:
            raise error
        time.sleep(1.0)
        try:
            self.cockpit.board.refresh()
        except AWAY:
            pass

    def _make_tools(self) -> list[Tool]:
        tools = self.cockpit.tools(MODEL_TOOLS if self.settings.chat else [name for name in MODEL_TOOLS if name != "chat"])
        if self.settings.staff and self.model is not None:
            orders = {**STAFF_ORDERS, **self.settings.orders}
            self._undecided = "release" not in self.settings.orders
            self.journal.write("orders", *self._now(), text=self.cockpit.command(orders, by="leadership"), changed=orders, by="leadership")
            self._take_up_orders()
            tools.append(doctrine.orders_tool(self.command))
        remember = MemoryTools(self.memory, lambda text: self.journal.write("noted", *self._now(), text=text)).tools() if self.memory else []
        return [*tools, *tools_of(self, ["plan"]), *remember, *tools_of(self, ["wait"])]

    def _take_up_orders(self) -> None:
        """After a new start in the same match the standing orders of before hold again. The game knows nothing of them, and a model that has ordered to wait must not find its missiles in the air."""
        before, own = self._before
        if not before:
            return
        # A silo that he wanted hit first may be gone by now. Its name must not take the other orders down with it, least of all the one that holds the missiles
        orders = {name: [short for short in (value if isinstance(value, list) else re.split(r"[\s,;]+", str(value))) if self.cockpit._name(short) != short] if name in ("first", "spare") else value
                  for name, value in before.items()}
        try:
            given, text = orders, self.cockpit.command(orders, by="memory")
        except ToolFailure:                                 # One of them makes no sense any more. Each by itself, so that the others hold
            given, text = {}, ""
            for name, value in orders.items():
                try:
                    text, given = self.cockpit.command({name: value}, by="memory"), {**given, name: value}
                except ToolFailure as error:
                    self.journal.write("note", *self._now(), text=f"An order of before could not be given again ({name}): {error.message}")
        if given:
            self.journal.write("orders", *self._now(), text=text, changed=given, by="memory")
        self._undecided = self._undecided and "release" not in own

    def _intent(self) -> list[str]:
        """What this part of the player is up to, for the part that talks."""
        cockpit = self.cockpit
        away = "You cannot play at the moment. The built-in rules play for you." if self.gone or self.away_until is not None else ""
        orders = " ".join(cockpit.autopilot.doctrine.sentences(cockpit._name).values()) if cockpit.mode == "full" else ""
        return [away, self.plan_text, f"The orders of your staff: {orders}" if orders else ""]

    def _now(self) -> tuple[float | None, int | None]:
        board = self.cockpit.board
        return (board.time, board.state.defcon) if board.status.phase in ("playing", "finished") else (None, None)

    def _model_can_play(self) -> bool:
        if self.gone or self.model is None:
            return False
        return self.away_until is None or time.monotonic() >= self.away_until

    def _take_turn(self) -> None:
        """One turn of the model, and what to do when it fails."""
        assert self.model is not None
        self._think(True)
        message = self._compose()
        self._called = False
        try:
            while True:
                try:
                    self._converse(message)
                    break
                except ModelFailure as failure:
                    if failure.usage is not None:
                        self.budget.add(failure.usage)          # An answer that broke off is paid for as far as it went
                    if not self._more_time(failure):
                        raise
                    message = self._undelivered
        except ModelFailure as failure:
            self._model_failed(failure)
            self._pending = self._undelivered.results       # Still owed to the model. A new conversation needs them if it goes on with the end of this one, and forgets them otherwise
            self._refreshed_at, self._reminded_to = self._refreshed_before
            if self._undelivered.text:                      # The report did not arrive, so the next one has to say it all again
                self._missed = True
                self._meanwhile = [*self._reported, *self._meanwhile]
            if self.voice and (self._undelivered.text or self._fresh):      # Or it did, and the model will not remember it
                self.voice.give_back(self._voiced)
                self._voiced = []
        else:
            if self.away_until is not None or self.cockpit.mode != self.mode and not self._talked:
                self.journal.write("switch", *self._now(), to="model", why="The model is back and plays again.")
            self.away_until, self._retry, self._refusals, self._waited, self._owed = None, self.settings.retry_first, 0, 0.0, []
            if self.settings.staff and self.mode != "full":
                self.mode = "full"                  # Not before the first turn is over: what the model wants to place itself, it can
                self.journal.write("switch", *self._now(), to="model", why="The staff goes to work. From now on the built-in rules play by the model's standing orders.")
            self.cockpit.mode = "full" if self._talked >= 2 else self.mode
            self.cockpit.heard()                    # Also by a turn that ordered nothing: the model is there
            if self._turning:
                self.cockpit.told(self._turning.name)
        finally:
            self._think(False)
            self._turn_ended, self._turn_time = time.monotonic(), self.cockpit.board.time

    def _model_failed(self, failure: ModelFailure) -> None:
        if failure.kind == "window":
            if self._shorten(failure):
                return
            self.too_small = failure.message
            if self.settings.hands_over:
                return
            failure = ModelFailure(failure.message, "gone")
        self.cockpit.mode = "full"
        if failure.kind in ("key", "gone"):
            self.gone = failure.message
            self.journal.write("switch", *self._now(), to="autopilot", why=f"{failure.message} The autopilot plays the rest of the match.")
            self._let_go()
            return
        if failure.kind == "rejected":
            self._refusals += 1
            if self._refusals >= 3:
                self.gone = failure.message
                self.journal.write("switch", *self._now(), to="autopilot", why=f"{failure.message} That was the third time in a row: the autopilot plays the rest of the match.")
                self._let_go()
                return
            self._fresh, self._why_fresh, self._keeps = True, "the model's last answer could not be used", False      # A new conversation may help, if nothing of the old one is in it
        wait = self._retry if failure.retry_after is None else failure.retry_after
        self.away_until = time.monotonic() + wait
        self.journal.write("switch", *self._now(), to="autopilot", why=f"{failure.message} The autopilot plays, the model is asked again in {wait:.0f} s.")
        if failure.retry_after is None:
            self._retry = min(self._retry * 2, self.settings.retry_longest)

    def _works_on_a_line(self) -> ContextManager[None]:
        """The only server works on a line for the chat, so the model is there and not silent, and nobody has to strike in its place. That is not true of one that talks and cannot
        command any more."""
        return nullcontext() if self.gone or self.away_until is not None else self._at_work()

    def _let_go(self) -> None:
        """The model will not come back. Its last orders stand, but nuclear weapons that only waited for its word would wait for ever."""
        if self.settings.staff and self._undecided and self.cockpit.autopilot.doctrine.release == "hold":
            self.journal.write("orders", *self._now(), text=self.cockpit.command({"release": "at_once"}, by="player"), changed={"release": "at_once"}, by="player")

    @contextmanager
    def _at_work(self) -> Iterator[None]:
        """While a server works on a question, the model behind it is there: it thinks. The seat hears so every few seconds, which keeps the dead hand still. That one is for a
        model whose server has died, or whose answer does not come in its time. The first sign comes after a second, so a server that refuses at once gives none.

        It is no word of his, though. At the start of a match the rules wait with building until the commander has said something, and that they shall go on doing."""
        over = threading.Event()

        def beat() -> None:
            pause = min(1.0, PULSE)
            while not over.wait(pause):
                pause = PULSE
                try:
                    rules = self.cockpit.autopilot
                    if rules.heard is not None or rules.dead_hand_at is not None or rules.dead_hand_fired is not None:
                        self.cockpit.heard()
                except DefconError:                     # The game is away. The next sign may reach it
                    pass

        signs = threading.Thread(target=beat, name="defcon-player-at-work", daemon=True)
        signs.start()
        try:
            yield
        finally:
            over.set()
            signs.join(timeout=10.0)

    def _more_time(self, failure: ModelFailure) -> bool:
        """As long as nobody but us has to wait: a slow model is asked again at once, with more time, and a server at home that does not answer may be
        starting, so it is asked every few seconds for a while. The match stands still meanwhile."""
        if not self.pace.still:
            return False
        if failure.kind == "away" and not failure.slow and getattr(self.model, "at_home", False) and self._waited < self.settings.server_patience:
            if not self._waited:
                self.journal.write("note", *self._now(), text=f"{failure.message} The match stands still, so we wait for the server for up to {self.settings.server_patience:.0f} seconds.")
            self._waited += KNOCK
            time.sleep(KNOCK)
            return True
        if not failure.slow or self._patience >= self.settings.longest_turn:
            return False
        self._patience = min(self._patience * 3, self.settings.longest_turn)
        self.journal.write("note", *self._now(), text=f"{failure.message} The match stands still, so the model gets {self._patience:.0f} seconds from now on.")
        return True

    def _shorten(self, failure: ModelFailure) -> bool:
        """The server holds less than we thought: shorter conversations from now on, beginning at once, and if it was a new one that did not fit, shorter instructions. False if nothing more can
        be left out."""
        assert self.model is not None
        grown = self.model.context()
        if not grown and not self._carried and self._brevity == len(IN_SHORT) - 1:
            return False
        self._window = min(filter(None, (self._window, failure.window or grown or None)), default=None)
        if not grown:                               # It fits better without the end of the one before, and if that was not in it, without a part of the instructions, or without the next one
            self._brevity += 0 if self._carried else 1
            self._keeps = False
            self._fresh, self._why_fresh = True, "the last one did not fit into the window of the server"
            self.away_until, self._wish = None, (0.0, None)
            return True
        self.settings.context_limit = min(self.settings.context_limit, int(0.7 * (failure.window or grown)))
        self._fresh, self._why_fresh = True, f"the server holds no more than {failure.window or grown:,} tokens"
        self.away_until = None
        self._wish = (0.0, None)
        self.journal.write("note", *self._now(), text=f"{failure.message} Conversations are kept below {self.settings.context_limit:,} tokens from now on.")
        return True

    # -----------------------------------------------------------------------------------------------------------------
    # Talking to the model

    def _compose(self) -> Message:
        """The next message to the model: what it is still owed, what is new, and a picture now and then."""
        assert self.model is not None
        cockpit, settings = self.cockpit, self.settings
        toolbox = cockpit.toolbox
        toolbox.pictures = self.model.sees and settings.eyes_every > 0
        if not self._fresh and self.model.context() > settings.context_limit:
            self._fresh, self._why_fresh = True, f"the conversation had grown to {self.model.context():,} tokens"
        if not self._fresh and getattr(self.model, "cut", False):
            settings.context_limit = min(settings.context_limit, int(0.7 * (getattr(self.model, "window", None) or self.model.context())))
            self._fresh, self._why_fresh = True, "the server had dropped its beginning"
        slides = settings.sliding and self.turn > 0 and not self._fresh
        self.turn += 1
        parts: list[str] = []
        self._fresh = self._fresh or slides
        begins = self._fresh or self._missed and not self.model.context()       # Also when its first message has not arrived
        self._refreshed_before = self._refreshed_at, self._reminded_to
        if self.memory:
            self.plan_text = self.memory.last_plan or self.plan_text        # A person may have changed it in the notebook
        with cockpit.lock:
            picture = self._picture() if toolbox.pictures and (self.turn - 1) % settings.eyes_every == 0 else None
            if self._fresh:
                system, situation = self._instructions(toolbox.pictures and toolbox.eyes.can_see()), toolbox.situation(full=True).text
                self._owed, kept = self._begin(system, situation)
                if self.turn == 1:
                    self.journal.write("system", *self._now(), text=system, tools=list(self.tools))
                    if self._goes_on:
                        parts.append("You are in the middle of this match: you have played it until now, and were interrupted. This is the full situation, and below it stands what your own record says.")
                else:
                    if not slides:
                        self.journal.write("new_conversation", *self._now(), text=f"A new conversation begins, because {self._why_fresh}."
                                           + (f" The last {plural(kept, 'answer')} of the model {'is' if kept == 1 else 'are'} in it word for word." if kept else ""))
                    parts.append("The older part of this conversation was dropped to keep it short. This is the full situation again." if not kept else
                                 "This is the full situation again.")
                parts.append(situation)
                if self.plan_text:
                    parts.append(f"YOUR PLAN, as you wrote it down\n  {self.plan_text}")
                if self.voice and self.voice.memory() and self.turn > 1 and not self.memory:       # With a memory they are in the notebook
                    parts.append("\n".join(["WHAT YOU HAVE NOTED ABOUT THE OTHERS", *(f"  {note}" for note in self.voice.memory())]))
                parts += self._owed
                self._fresh = False
            else:
                parts.append(toolbox.situation(full=self._missed).text)
                if self._missed and self.plan_text:         # What failed may have been the message that had it
                    parts.append(f"YOUR PLAN, as you wrote it down\n  {self.plan_text}")
                parts += self._owed if self._missed else []
            self._missed = False
        self._gather()
        self._reported, self._meanwhile = self._meanwhile, []
        if self._reported:
            more = [f"  ({len(self._reported) - 15} earlier things are left out)"] if len(self._reported) > 15 else []
            parts.append("\n".join(["DONE FOR YOU MEANWHILE", *more, *(f"  {text}" for text in self._reported[-15:])]))
        self._voiced = self.voice.take() if self.voice else []
        if self._voiced:
            parts.append("\n".join(["YOUR VOICE IN THE CHAT, since your last report", *(f"  {text}" for text in self._voiced)]))
        if self.settings.staff:
            parts += self._for_the_staff(begins)
        if picture:
            parts.append(toolbox.eyes.caption(picture))
        if begins:                                          # All that a reminder would say is in it
            self._refreshed_at = cockpit.board.time
        elif settings.refresh and cockpit.board.time - (self._refreshed_at or 0.0) >= 60 * settings.refresh:
            parts.append(self._reminder())                  # At the end, and it stays there: a server that has the beginning of the conversation in its cache loses nothing
        results, self._pending = self._pending, []
        return Message(results, "\n\n".join(parts), [picture] if picture else [])

    def _begin(self, system: str, situation: str) -> tuple[list[str], int]:
        """Begins a new conversation. A model has no state but its window, so what stands in it is put together afresh: the premise at the head, then what its own record makes of all that is
        left out, then its last answers word for word with what followed them, and what is new at the end. Returns what of it has to go into the first message, because no earlier
        exchange could be kept that it would have to stand before, and how many answers were kept."""
        assert self.model is not None
        settings, tools = self.settings, self._shown
        base = estimate_tokens(system) + estimate_tokens(situation) + sum(estimate_tokens(tool.description) + estimate_tokens(str(tool.schema)) for tool in tools)
        limit = int(settings.context_limit / self._measure)
        room = max(0, limit - base) // (2 if settings.sliding else 3)       # A part for the past, one for the last exchanges, and one for what is still to come before all this begins again
        past, kept, self._carried = self._remembered(max(LEAST_PAST, min(PAST, room))), 0, 0
        go_on = getattr(self.model, "begin_again", None)
        if go_on and self._keeps and self.turn > 1 and settings.keep:
            head = "\n\n".join(["The older part of this conversation was dropped to keep it short. " + (
                "This is what your own record says about it. Below it stand your last answers and what followed them, word for word." if past else
                "Below stand your last answers and what followed them, word for word."), *past])
            kept, length = go_on(system, tools, head, settings.keep, min(room, limit // 5), [result.call.id for result in self._pending])
            self._carried = length + estimate_tokens(head) if kept else 0
        self._keeps = True
        if kept:
            return [], kept
        self.model.begin(system, tools)
        self._pending = []
        return past, 0

    def _remembered(self, most: int) -> list[str]:
        """The notebook and the course of the match so far, in at most so many tokens. At the beginning of a match: what the notebook says about earlier ones."""
        if self.memory is None:
            return []
        if self.turn == 1 and not self._goes_on:
            return list(filter(None, [self.memory.earlier(min(most, EARLIER))]))
        notes = self.memory.notes(2 * most // 5 if most > LEAST_PAST else most)
        return list(filter(None, [notes, self.memory.course(most - estimate_tokens(notes))]))

    def _reminder(self) -> str:
        """Who the model is, what holds now, what it wanted and noted, and what it has done wrong, for a conversation in which all that is far away."""
        settings, board, memory = self.settings, self.cockpit.board, self.memory
        self._refreshed_at = board.time
        mistakes = memory.mistakes(self._reminded_to) if memory else []
        self._reminded_to = memory.position if memory else 0
        return "\n".join(filter(None, [
            "A REMINDER, because this conversation has grown long", persona.reminder(settings.name, settings.personality, board.state.defcon),
            f"HOW IT STANDS at {brief.headline(board).removeprefix('BRIEF at ')} {brief.standing(board, {}, 0)[0] if board.state.me else ''}".rstrip(),
            f"YOUR PLAN: {self.plan_text}" if self.plan_text else "",
            memory.notes(NOTEBOOK) if memory else "",
            *(["WHAT DID NOT WORK since you were reminded last, and how it is done right", *(f"- {mistake}" for mistake in mistakes)] if mistakes else [])]))

    def _instructions(self, sees: bool) -> str:
        """What a new conversation begins with, and the tools that belong to it (`_shown`), in a length that leaves room in the window of the server. They have grown with every improvement, each time
        by a little, until one evening a model that holds 7,000 tokens had nothing left to play with. So whoever holds little is told less, by rule."""
        window, before = min(filter(None, (self._window, getattr(self.model, "window", None))), default=None), self._brevity
        while True:
            system, self._shown = self._system(sees), [in_short(tool) if self._brevity > 2 else tool for tool in self.tools.values()]
            needed = estimate_tokens(system) + sum(estimate_tokens(tool.description) + estimate_tokens(str(tool.schema)) for tool in self._shown) + ROOM
            if not window or needed <= window or self._brevity == len(IN_SHORT) - 1:
                break
            self._brevity += 1
        self._no_room = "" if not window or needed - ROOM + LEAST <= window else \
            f"The server holds {window:,} tokens, and all tools with their instructions need about {needed - ROOM + LEAST:,}, also in their shortest form."
        if not self._no_room and (self._brevity != before or self._brevity and self.turn == 1):
            self.journal.write("note", *self._now(), text=f"The server holds {f'{window:,} tokens' if window else 'little'}, so the model gets its instructions {IN_SHORT[self._brevity]}.")
        return system

    def _system(self, sees: bool) -> str:
        settings, status = self.settings, self.cockpit.board.status
        window = min(filter(None, (self._window, getattr(self.model, "window", None))), default=0 if getattr(self.model, "at_home", False) else PLENTY)
        return persona.system_prompt(settings.name, settings.personality, settings.chat, sees, self.pace.still, model=self.model.name if self.model else "", table=persona.seats(status, settings.knows),
                                     staff=settings.staff, voice=self.voice is not None and self.voice.off is None, own=settings.own, brevity=self._brevity, memory=self.memory is not None,
                                     deals=window >= PLENTY and bool(status.other_humans or status.spectators))

    def _for_the_staff(self, begins: bool) -> list[str]:
        """The standing orders where the model may have lost sight of them, as at the beginning of a conversation, and what is worth one now."""
        cockpit = self.cockpit
        orders = cockpit.autopilot.doctrine
        parts = []
        if begins:
            parts.append(orders.describe(cockpit._name))
        elif orders.release == "hold" and cockpit.board.state.defcon <= 2:
            parts.append("Your staff holds back all nuclear weapons until you change that (command, release).")
        self._turning = cockpit.moment(mark=False)
        if self._turning:
            parts.append(f"WORTH AN ORDER NOW: {self._turning.why} See command: {', '.join(self._turning.orders)}.")
        return parts

    def _picture(self) -> Picture | None:
        eyes = self.cockpit.toolbox.eyes
        try:
            picture = eyes.look()
        except DefconError as error:
            self.journal.write("note", *self._now(), text=f"No picture this time: {error.message}")
            return None
        if picture is None and not self._blind_told:
            self._blind_told = True
            self.journal.write("note", *self._now(), text=f"{eyes.blind} The model gets text instead of pictures.")
        return picture

    def _converse(self, message: Message) -> None:
        """Sends the message and carries out what the model asks for, until it waits or has nothing more to say."""
        assert self.model is not None
        settings = self.settings
        self._wish = (None, None)
        self._idle += 1
        for _ in range(settings.max_rounds):
            self._undelivered = message
            self._account(message)
            if self.pace.still:
                self.pace.think()                           # Again, after the orders in between
            began, level = self._now()
            with self._at_work():
                reply = self.model.send(message, self._patience)
            self._undelivered = Message()
            self._heard(reply)
            if any(call.name in ORDERS for call in reply.calls):
                self._idle = 0
            if reply.stop == "refusal":
                raise ModelFailure("The model declined to answer.", "rejected")
            if reply.stop == "length":
                raise ModelFailure("The model's answer was cut off before it was complete.", "rejected")
            if not reply.calls:
                if self._called or not getattr(self.model, "at_home", False):
                    return
                if message.text == REMINDER:                # Reminded once, and still nothing but words
                    self._talked += 1
                    if self._talked == 2:
                        self.journal.write("switch", *self._now(), to="autopilot", why="The model only talks and calls no tool. The autopilot plays until it does.")
                    return
                message = Message([], REMINDER)
                continue
            self._called, self._talked = True, 0
            if any(call.name not in FOR_ITSELF for call in reply.calls):
                self.pace.act()
            news = self._news(began, level) if any(call.name in ORDERS for call in reply.calls) else ""
            results = [self._carry_out(call) for call in reply.calls]
            if news:
                results[0].text = f"{news}\n\n{results[0].text}"
            if any(call.name == "wait" and not result.failed for call, result in zip(reply.calls, results)):
                self._pending = results
                return
            message = Message(results)
        self._pending = message.results
        self.journal.write("note", *self._now(), text=f"The model did not end its turn after {settings.max_rounds} answers, so the turn was ended for it.")

    def _news(self, began: float | None, level: int | None) -> str:
        """What a model that thought for long has to know before it reads how its orders went: they met another situation than the one it saw."""
        self._gather()
        time_now, level_now = self._now()
        done, self._meanwhile = self._meanwhile, []
        if not done and level_now == level or began is None or time_now is None:
            self._meanwhile = done
            return ""
        self._reported = [*self._reported, *done]
        begun = f", and DEFCON {level_now} has begun" if level_now != level else ""
        return "\n".join([f"WHILE YOU WERE THINKING {time_now - began:.0f} game seconds went by{begun}.", *(f"  {text}" for text in done[-15:])])

    def _account(self, message: Message) -> None:
        """Asks the budget whether the next call may be made, and counts the pictures in it."""
        assert self.model is not None
        if self._no_room and self.settings.hands_over and not self.model.context():
            raise ModelFailure(self._no_room, "window")
        pictures = [*message.pictures, *(picture for result in message.results for picture in result.pictures)]
        seen = sum(visual_tokens(picture.width, picture.height) for picture in pictures) if self.model.sees else 0
        new = estimate_tokens(message.text) + sum(estimate_tokens(result.text) + 20 for result in message.results) + seen
        before = self.model.context()
        if not before:
            new += estimate_tokens(self._system(self.model.sees)) + self._carried
            new += sum(estimate_tokens(tool.description) + estimate_tokens(str(tool.schema)) for tool in self._shown or self.tools.values())
        self._expected = 0 if before else new
        refusal = self.budget.refusal(Usage(before + new, self._last_output, cached=before if self._caches else 0, stored=new if self._caches else 0))
        if refusal:
            raise ModelFailure(f"The model stops here: {refusal}.", "gone")
        if self.model.sees:
            self.budget.pictures += len(pictures)
            self.budget.picture_tokens += seen
        if message.text or pictures:
            self.journal.write("saw", *self._now(), turn=self.turn, text=message.text, results=len(message.results),
                               pictures=[self.journal.picture(picture, visual_tokens(picture.width, picture.height)) for picture in pictures])

    def _heard(self, reply: Reply) -> None:
        assert self.model is not None
        self.budget.add(reply.usage)
        if self._expected and reply.usage.input and not reply.usage.estimated:
            self._measure, self._expected = max(0.6, min(1.2, reply.usage.input / self._expected)), 0
        self._last_output = max(200, reply.usage.output)
        self._caches = reply.usage.cached > 0 or reply.usage.stored > 0 or self.budget.calls == 1
        for remark in getattr(self.model, "remarks", []):
            self.journal.write("note", *self._now(), text=remark)
        if getattr(self.model, "remarks", None):
            self.model.remarks.clear()                      # type: ignore[attr-defined]
        if not self.model.sees:
            self.cockpit.toolbox.pictures = False
        self.journal.write("reply", *self._now(), text=reply.text, thoughts=reply.thoughts, stop=reply.stop, served_by=reply.served_by,
                           calls=[{"id": call.id, "name": call.name, "arguments": call.arguments} for call in reply.calls])
        self.journal.write("usage", *self._now(), line=self.budget.line(reply.usage), seconds=round(reply.seconds, 1), input=reply.usage.input,
                           output=reply.usage.output, cached=reply.usage.cached, stored=reply.usage.stored, cost=self.budget.cost)

    def _carry_out(self, call: ToolCall) -> ToolResult:
        """Runs one tool call against the game as it is now. Whatever goes wrong becomes an answer that the model can act on."""
        tool = self.tools.get(call.name)
        pictures: list[Picture] = []
        try:
            if tool is None:
                raise ToolFailure(f"There is no tool {call.name}. Tools: {', '.join(self.tools)}.")
            if call.broken:
                raise ToolFailure(f"{call.broken} Call {call.name} again with its arguments as one JSON object.")
            outcome = tool.call(call.arguments)
            text, failed, pictures = outcome.text, False, outcome.pictures
        except DefconError as error:
            text, failed = error.message, True
        except Exception as error:  # noqa: BLE001 - a mistake of ours must not end the match
            text, failed = f"The tool failed, which is not your mistake: {type(error).__name__}: {error}", True
        if call.name not in ("plan", "note", "wait") or failed:
            self.journal.write("did", *self._now(), tool=call.name, arguments=call.arguments, result=text, failed=failed)
        return ToolResult(call, text, failed, pictures)

    # -----------------------------------------------------------------------------------------------------------------
    # Between the turns

    def _think(self, thinking: bool) -> None:
        """Slows the match down or stops it while the model thinks, if that was asked for and no other human has to wait for it."""
        wanted = self.settings.think_speed
        if wanted is None:
            return
        status = self.cockpit.board.status
        if thinking and status.other_humans:
            if not self._slowed:
                self._slowed = True
                self.journal.write("note", *self._now(), text="Other people play in this match, so it is not slowed down while the model thinks.")
            return
        if self.pace.still and not thinking:
            self.pace.go()
        elif not status.other_humans and not (wanted == 0 and thinking and self.pace.think()):
            slowest = min(status.speeds_allowed, default=1)             # The options of this match may not allow a pause
            self._ask_speed(max(wanted, slowest) if thinking else self.settings.speed, quietly=True)

    def _ask_speed(self, speed: int | None, quietly: bool = False) -> None:
        if speed is None:
            return
        try:
            self.cockpit.client.set_speed(speed)
        except DefconError as error:
            if not quietly:
                self.journal.write("note", *self._now(), text=f"The speed stays as it is: {error.message}")

    def _gather(self) -> None:
        """Writes down what happened by itself, for the log now and for the model's next report."""
        who = "reflex" if self.cockpit.mode != "full" else "autopilot" if self.mode != "full" else "staff"
        with self.cockpit.lock:
            taken = list(self.cockpit.notes)            # With the time at which each thing was done, which may be minutes ago if the model has been thinking
            self.cockpit.notes.clear()
            events = self.cockpit.board.events
            happened = happenings(self.cockpit.board, self._happened) if events and events[-1].seq > self._happened else []
            self._happened = max(self._happened, events[-1].seq) if events else self._happened
        for record in happened:                         # What the others said and the turning points, each by itself: the reports tell them among many other things
            self.journal.write(defcon=self._now()[1], **record)
        for when, text in taken:
            self.journal.write("by_itself", when, self._now()[1], who=who, text=text)
            self._meanwhile.append(text)

    def _pause(self) -> None:
        """Lets the match run until the model's next turn is due: an event that needs it, the time it asked for, or the moment to try a
        model again that was away. Without a model it lasts until the match is over."""
        cockpit, settings, voice = self.cockpit, self.settings, self.voice
        board = cockpit.board
        seconds, until = self._wish
        words = until or [word for word in URGENT if word != "chat" or voice is None or voice.off]       # The voice hears what is said, and says when it matters
        # A model that has had nothing to do for a while is asked less often, unless it says itself how long to wait. Events wake it all the same
        quiet = seconds if seconds is not None else QUIET.get(board.state.defcon, 90.0) * min(4, 1 + self._idle // 2)
        began = board.time
        due = False
        while True:
            self._gather()
            if cockpit.trouble and not cockpit.client.connected:
                raise DefconError(f"The game client is gone: {cockpit.trouble}", "connection_lost")
            if board.status.phase != "playing":
                return
            if voice and not voice.beside:
                voice.step()                                    # A server at home does one thing at a time
            if self.gone or self.model is None:
                time.sleep(0.5)
                continue
            if self.away_until is not None:
                if time.monotonic() >= self.away_until:
                    return
                time.sleep(0.5)
                continue
            left = quiet - (board.time - began)
            if left <= 0 or voice and voice.wakes() or settings.staff and self._staff_asks():
                due = True
            try:
                waited = cockpit.client.wait(max(left, 1.0), words, 1.0, self._seq)
            except ApiError as error:
                if error.code in ("wrong_phase", "not_connected"):      # The match has just ended
                    board.refresh()
                    continue
                if error.code != "bad_params" or self._seq is None:
                    raise
                waited = cockpit.client.wait(max(left, 1.0), words, 1.0)       # A game from before `since`
                time.sleep(0.2)
            self._game_gone = None                              # It answers, so what was before is forgotten: only one long silence counts, not two short ones
            self._seq = waited.last or self._seq
            if self._alarm is None or self._alarm.board is not board:
                self._alarm = Alarm(board)
            due = due or waited.reason in ("time", "phase") or bool(self._alarm.reasons(waited.events, words))
            rested = time.monotonic() - self._turn_ended >= settings.min_gap and board.time - self._turn_time >= settings.min_game_gap
            if due and (rested or waited.reason == "phase"):
                self._gather()
                return

    def _staff_asks(self) -> bool:
        """Whether there is something that the staff cannot decide: a turn of the war, or a dead hand that would strike soon because nobody has been heard for long."""
        cockpit = self.cockpit
        with cockpit.lock:
            at = cockpit.autopilot.dead_hand_at
            return cockpit.moment(mark=False) is not None if at is None else at - cockpit.board.time <= LAST_CALL

    def _last_words(self, status: Status) -> None:
        """The match is over: tell the model, let it say goodbye, and write down the result."""
        cockpit = self.cockpit
        self._gather()
        scores = sorted(status.teams, key=lambda seat: -seat.score)
        mine = next((seat for seat in status.teams if seat.kind == "me"), None)
        if status.draw or status.winner is None:
            verdict = "Nobody has won."
        else:
            verdict = "You have won." if mine and status.winner == mine.id else f"{next((seat.name for seat in status.teams if seat.id == status.winner), 'Somebody else')} has won."
        table = ", ".join(f"{seat.name} {seat.score:g}" for seat in scores)
        if self.voice and not self.voice.off and (status.other_humans or status.spectators):
            self.voice.happened("end", f"THE MATCH IS OVER. {verdict} Final scores: {table}. Say a last word to the others.")
            self._stay(self.voice)
        elif self._model_can_play() and self.settings.chat and not self._fresh:
            try:
                self._farewell(status, verdict, table)
            except ModelFailure as failure:
                self.journal.write("note", *self._now(), text=f"No last words: {failure.message}")
            time.sleep(self.settings.linger)
        self.journal.write("end", *self._now(), text=f"The match is over after {clock(status.time)} of game time. {verdict.replace('You have', f'{self.settings.name} has')}\n"
                           f"Scores: {table}\n{self.budget.line()}", winner=status.winner, draw=status.draw,
                           scores={seat.name: seat.score for seat in status.teams}, tokens=self.budget.spent.total, cost=self.budget.cost)

    def _stay(self, voice: "Voice") -> None:
        """Stays at the table as long as people talk, but not for ever. Programs among themselves need no time to find their words."""
        began = time.monotonic()
        while voice.quiet_for() < self.settings.stay * (1.0 if voice.people() else 0.25) and time.monotonic() - began < self.settings.longest_stay:
            try:
                self.cockpit.board.refresh()
            except DefconError:                             # The host has gone, and the game with him
                return
            status = self.cockpit.board.status
            if not (status.other_humans or status.spectators):                      # Everybody has left, and nobody would hear it
                return
            if not voice.beside:
                voice.step()
            time.sleep(0.25)

    def _farewell(self, status: Status, verdict: str, table: str) -> None:
        assert self.model is not None
        with self.cockpit.lock:
            news = self.cockpit.toolbox.situation().text
        results, self._pending = self._pending, []
        message = Message(results, f"{news}\n\nTHE MATCH IS OVER. {verdict} Final scores: {table}.\nSay a last word in the chat if you like. There is nothing else left to do.")
        self._account(message)
        reply = self.model.send(message, self._patience)
        self._heard(reply)
        for call in reply.calls:
            if call.name == "chat":
                self._carry_out(call)
