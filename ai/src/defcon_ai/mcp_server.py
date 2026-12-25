"""The `defcon-mcp` command: DEFCON as a handful of tools for any MCP client, such as Claude Desktop or Claude Code.

    defcon-mcp                      talks over standard input and output, the way MCP clients start their servers
    defcon-mcp --http 8765          streamable HTTP at http://127.0.0.1:8765/mcp, for clients that connect by URL

It plays in the game client that --api or DEFCON_API names. Without that it finds one that is free, or starts a headless one itself (launcher.connect_or_start).
So one can say "join my friend's match at 100.64.0.7 and play" and need nothing else. Nothing but the protocol goes to standard output.

The tools are the methods of `Toolbox` and of `MatchTools` below, described by their own annotations (see tooling.py).
"""

from __future__ import annotations

import argparse
import dataclasses
import hmac
import logging
import os
import sys
import threading
import time
from contextlib import contextmanager
from typing import TYPE_CHECKING, Annotated, Any, Callable, Iterator, Literal, Sequence

from . import __version__, doctrine, guide, session
from .alarm import AT_ONCE, BREATH, CAN_WAIT, COMMANDER, GAP, URGENT, WORDS, Alarm, in_words
from .client import parse_address
from .cockpit import GAME_TOOLS, LOOKING, MODES, Cockpit, Mode
from .doctor import how_to_install
from .errors import ApiError, DefconError, NotReachable
from .launcher import LaunchFailure
from .models import SPEEDS, Status, Waited
from .pace import Pace
from .player import brief
from .report import Reporter, clock
from .toolbox import plain
from .tooling import Doc, Outcome, Tool, ToolFailure, description, parameters, tools_of

if TYPE_CHECKING:
    from mcp.server.lowlevel import Server

log = logging.getLogger("defcon-mcp")

LONGEST_WAIT = 25.0                 # Real seconds: MCP clients give up on a tool that takes a minute
SLICE = 2.0                         # Real seconds. The game serves one `wait` after the other, so one that nobody wants any more must not hold up the next for long
USUAL_WAIT = 120.0                  # Game seconds, for somebody who plays by hand
COMMANDER_WAIT = 300.0              # The same for somebody who lets the rules play. What needs him ends it sooner
IDLE_WAIT = 900.0                   # The same while there is nothing to decide
ORDERS = ("place", "place_fleet", "set_state", "attack", "move", "land", "move_fleet", "clear_orders", "batch", "propose", "vote", "share_radar")     # What a game that stands still refuses
PATIENCE = 120.0                    # Real seconds for which the match stands still while a commander thinks. Then the rules fight on, whether he has said anything or not
TOKEN_VARIABLE = "DEFCON_MCP_TOKEN"

INSTRUCTIONS = """\
DEFCON is the 2006 strategy game about nuclear war, played here on a globe. You take a seat like a human player: you see only what your \
radar sees, and your orders are a player's orders. A match with other people in it runs in real time and does not wait for you. Against \
computer players only, it stands still while you think, and time passes when you call wait(). (If the rules play for you, it stands still for two minutes \
after your last call, and no longer.)

1. Get into a match with host_match or join_match, choose your seat with lobby, and say lobby(ready=true).
2. Then play in one of two ways, which you can mix and change at any time.
   By hand: wait() tells what is new, you decide and act with place, order, strike, diplomacy and chat, and you call wait() again.
   As commander: command() gives standing orders to the built-in rules, and autopilot(mode="full") lets them fight by them. wait() comes back at the turns of the \
war, you change the orders if that is better, and wait() again. What you want done by hand you still do with strike and order. This takes a tenth of the calls, and it \
is the way to play against people if you think slowly.

The first report of a match explains the short names (u57 your unit, f2 your fleet, e210 an enemy unit, c31 a city, t0 a team). Read the \
resources defcon://rules and defcon://strategy before your first match."""

PLAY = """\
Play a match of DEFCON with the defcon tools, to win.

{start}
{seat}Then say lobby(ready=true), and call wait() until the match begins.

Before the first move, read the resources defcon://rules and defcon://strategy. {way}

{style}Tell me in one or two sentences what you intend whenever your plan changes, and go on playing until the match is over. \
Then tell me how it went."""

WAYS = {
    "hand": "Then play in a loop: wait() tells you what is new, you decide and give orders, and you call wait() again. If other people play, the match does not stop while you think, so keep your "
            "turns short. Place everything in the first minutes, scout and fight at sea when DEFCON 3 comes, and have a plan for the moment DEFCON 1 arrives.",
    "command": "You are the commander and not the gunner. When the match has begun, give your standing orders with command(), and let the built-in rules fight by them with "
               'autopilot(mode="full"). wait() then comes back when something is worth a decision: ask yourself who is the danger and who is the prey, change the orders if that is better, and '
               "call wait() again. You have two minutes of real time for each thought, then the match runs on by the orders that are in force. Use strike() and order() only for what you want done "
               "otherwise than the rules do it.",
}

EXPLAIN = """\
Explain the situation of my DEFCON match to me, as a staff officer would brief a commander who has just come into the room.

Call situation(full=true){look}. Then tell me, in plain words and with the names of places rather than coordinates: where we stand \
(time, DEFCON, score), what threatens us right now and how long we have, what our own forces are doing, what the enemy seems to be up \
to, and what you would do in the next few minutes and why. {audience}Do not give any orders."""


class Told:
    """What the model has been told of a match. Every report goes through here, so that a wait counts what has happened since the last one, and nothing twice."""

    def __init__(self, cockpit: Cockpit) -> None:
        self.cockpit = cockpit
        self.briefed = False                    # Whether it has had its first report
        self.seen: int | None = None            # Number of the last event before the last report
        self.at = 0.0                           # Game time of the last report
        self.alarm = Alarm(cockpit.board) if cockpit.connected else None

    def report(self, full: bool = False, briefing: bool = False) -> str:
        """What is new, everything, or everything with the list of all cities. The first report is always the longest."""
        with self.cockpit.lock:
            toolbox, board = self.cockpit.toolbox, self.cockpit.board
            if not self.briefed:
                self.cockpit.watch()            # Also in a match that was there before this server: opened at the window of the game, or left behind when the server was started anew
            if full and self.briefed and not briefing and board.refresh().phase in ("playing", "finished"):
                text = toolbox.reporter.full()
            else:
                text = toolbox.situation(full=briefing or not self.briefed).text
            self._remember()
            return text

    def brief(self) -> str:
        """The war on half a page, for somebody who commands: what the rules have in hand is left out. In the words that the local commander reads (player/brief.py)."""
        with self.cockpit.lock:
            board, since = self.cockpit.board, self.seen or 0
            board.refresh()
            happened, said, harm = brief.news(board, since), brief.chat(board, since), brief.losses(board, 0)
            odd = brief.contradictions(board, self.cockpit.autopilot.doctrine, harm)
            lines = [
                brief.headline(board),
                *brief.standing(board, harm),
                brief.incoming(board),
                brief.Arsenal.of(board).text(),
                f"NEWS: {'; '.join(happened)}." if happened else "",
                *(["CHAT, words of other players:", *(f"  {line}" for line in said)] if said else []),
                *(["YOUR STAFF POINTS OUT:", *(f"  {line}" for line in odd)] if odd else []),
            ]
            if not self.briefed:
                lines.append("Short names: t1 a team, c31 a city, e210 a building of an enemy. situation(full=true) lists them all, for orders that you give by hand.")
            self._remember()
            return "\n".join(line for line in lines if line)

    def _remember(self) -> None:
        board = self.cockpit.board
        self.briefed, self.at = True, board.time
        self.seen = max((event.seq for event in board.events), default=self.seen or 0)
        if self.alarm is not None:
            self.alarm.reported()

    def reasons(self, waited: Waited, wanted: Sequence[str], strict: bool = False) -> list[tuple[str, str]]:
        """Why this needs the model. `strict`: only the turns of the war do."""
        if self.alarm is None or self.alarm.board is not self.cockpit.board:
            self.alarm = Alarm(self.cockpit.board)
        self.alarm.strict = strict
        return self.alarm.reasons(waited.events, wanted)


class MatchTools:
    """What an MCP client needs besides the toolbox: getting into a match, letting time pass, and who plays in the meantime."""

    def __init__(self, cockpit: Cockpit, player: str | None = None, logbook: bool = False) -> None:
        self.cockpit = cockpit
        self.player = player
        self.logbook = logbook                  # Whether orders, and what is done by hand, are written down (see logbook.py)
        self.usual_mode: Mode = cockpit.mode    # What a match begins with
        self.pace = Pace(cockpit)
        self.told = Told(cockpit)
        self._wait_number = 0                   # Of the wait that counts. One that finds another number has been given up, or overtaken by the next
        self._go_on: threading.Timer | None = None

    def _new_match(self) -> None:
        self._forget_patience()
        self.told, self.pace = Told(self.cockpit), Pace(self.cockpit)
        self.cockpit.mode = self.usual_mode
        self.cockpit.take_notes()
        if self.logbook and self.cockpit.logbook is None and self.cockpit.connected:
            self.cockpit.keep_logbook()

    def heard(self) -> None:
        """The model has called a tool, whichever."""
        self._forget_patience()
        if self.cockpit.connected:
            self.cockpit.heard()

    def answered(self) -> None:
        """The model has its answer and thinks. If somebody plays for it, or shall strike for it when it falls silent, the match stands still for a while and no longer."""
        self._forget_patience()
        cockpit = self.cockpit
        if cockpit.connected:
            cockpit.heard()                     # Its silence begins now, and not when it called
        if self.pace.still and cockpit.connected and (cockpit.mode == "full" or cockpit.autopilot.doctrine.dead_hand == "armed"):
            timer = threading.Timer(PATIENCE, lambda: self._let_it_run(timer))
            timer.daemon = True
            self._go_on = timer
            timer.start()

    def _forget_patience(self) -> None:
        if self._go_on is not None:
            self._go_on.cancel()
            self._go_on = None

    def ordering(self, tool: Tool) -> Tool:
        """The same tool, for a match that stands still while the model thinks: the game takes orders only while it runs.

        Clients may call several tools at once. They take turns, so that the end of one does not stop the match under the next."""

        def call(**arguments: Any) -> Outcome:
            with self.cockpit.lock, self._running_for_orders():
                return tool.function(**arguments)

        return dataclasses.replace(tool, function=call)

    @contextmanager
    def _running_for_orders(self) -> Iterator[None]:
        """Lets the match run from the first order on that is given in here. A tool asks the game many things before that, and what it asks costs no time: twenty calls that only looked for
        a place to build, and were refused, once took a minute of the twelve in which one can build."""
        client = self.cockpit.client
        ask: Callable[..., Any] = client.request
        runs = False

        def request(method: str, params: dict[str, Any] | None = None, timeout: float | None = None) -> Any:
            nonlocal runs
            if method in ORDERS and not runs:
                runs = True
                self.pace.act()
            return ask(method, params, timeout)

        client.request = request                                # type: ignore[method-assign]
        try:
            yield
        finally:
            del client.request                                  # The method of its class is there again
            if self.pace.still:
                self.pace.think()

    def _lobby_text(self, status: Status, remarks: Sequence[str] = ()) -> str:
        ready = any(seat.kind == "me" and seat.ready for seat in status.teams)
        return "\n".join(["In the lobby:", session.describe_lobby(status), *remarks, "The match starts when every player is ready. "
                          + ("You are, so call wait()." if ready else "Say lobby(ready=true) when all are there, then call wait().")])

    def host_match(
        self,
        computer_players: Annotated[int, Doc("How many computer opponents to add", 0, 5)] = 1,
        territory: Annotated[str | None, Doc("The territory you want: north_america, south_america, europe, russia, south_asia or africa")] = None,
        player_name: Annotated[str | None, Doc("Your name in the match")] = None,
        match_name: Annotated[str | None, Doc("Name of the match, as other players see it in their list")] = None,
        password: Annotated[str | None, Doc("Only if the match shall be private: others need it to join")] = None,
    ) -> Outcome:
        """Opens a new match on this computer and takes a seat in it. Starts a game client in the background if none is running.

        The answer has the addresses at which friends can join. Nothing happens until every player is ready: say lobby(ready=true) when all are
        there, then call wait().
        """
        lands = [session.territory_name(territory)] if territory else []        # Before anything is opened
        try:
            _, port = self.cockpit.host(match_name, password, computer_players, {"SlowestSpeed": 0} if computer_players else None)     # May be paused
        except ApiError as error:
            raise ToolFailure("You are in a match already. Use leave_match first, or go on playing." if error.code == "wrong_phase" else error.message) from None
        self._new_match()
        remarks = self.cockpit.take_seat(player_name or self.player, lands)
        return Outcome(f"You host a match. {session.invitation(port, bool(password))}\n" + self._lobby_text(self.cockpit.client.status(), remarks))

    def join_match(
        self,
        address: Annotated[str | None, Doc('Where the match is: an address or host name, with ":port" behind it if the port is not 5010, for example '
                                           '"100.64.0.7" or "my-laptop:5011". Without it: list the matches on the local network')] = None,
        password: Annotated[str | None, Doc("If the match has one")] = None,
        player_name: Annotated[str | None, Doc("Your name in the match")] = None,
        territory: Annotated[str | None, Doc("The territory you want: north_america, south_america, europe, russia, south_asia or africa")] = None,
    ) -> Outcome:
        """Joins a match that somebody else hosts and takes a seat in it. Starts a game client in the background if none is running.

        Works over a local network, Tailscale, WireGuard or the internet, by address or host name. Afterwards: lobby(ready=true), then wait().
        """
        cockpit = self.cockpit
        if not address:
            games = cockpit.client.find_games(2.0)
            if not games:
                return Outcome("No match answers on the local network. Ask the host for the address, and for the port if it is not 5010.")
            lines = [f'  "{game.name}" at {game.host}:{game.port}, {game.teams} of {game.max_teams} players, '
                     f'{"running" if game.in_progress else "in the lobby"}{", with password" if game.password else ""}' for game in games]
            return Outcome("\n".join(["Matches on the local network:", *lines, "Join one with join_match(address=...)."]))
        lands = [session.territory_name(territory)] if territory else []
        try:
            status = cockpit.join(address, password)
        except ApiError as error:
            raise ToolFailure("You are in a match already. Use leave_match first, or go on playing." if error.code == "wrong_phase" else error.message) from None
        self._new_match()
        if status.spectator:
            return Outcome("This match is running already, so you can only watch it: you have no team and give no orders. situation() tells how it stands. To play, ask the host for a new "
                           "match, or use leave_match and host one.")
        remarks = cockpit.take_seat(player_name or self.player, lands)
        if status.phase == "playing":
            return Outcome("You joined a match that is running already. Call situation(full=true) to see where you stand.")
        return Outcome(f"You joined the match at {address}.\n" + self._lobby_text(cockpit.client.status(), remarks))

    def lobby(
        self,
        ready: Annotated[bool | None, Doc("true: you are ready to start. false: take it back")] = None,
        territory: Annotated[str | None, Doc("The territory you want: north_america, south_america, europe, russia, south_asia or africa")] = None,
        player_name: Annotated[str | None, Doc("Your name in the match")] = None,
        alliance: Annotated[int | None, Doc("Players with the same number are allies", 0, 5)] = None,
    ) -> Outcome:
        """Shows who is in the lobby and what they chose, and changes your own seat: territory, name, alliance, ready or not.

        Only before the match. The match starts when every player is ready.
        """
        cockpit = self.cockpit
        status = cockpit.client.status()
        if status.phase == "playing":
            return Outcome(f"The match is running: {clock(status.time)}, DEFCON {status.defcon}. Nothing can be changed in the lobby any more. Call wait() or situation().")
        if status.phase != "lobby":
            raise ToolFailure("You are not in a match. Use host_match or join_match first." if status.phase == "idle" else f"Not possible now, the phase is {status.phase}.")
        remarks = cockpit.take_seat(player_name, [territory] if territory else (), alliance, ready)
        return Outcome(self._lobby_text(cockpit.client.status(), remarks))

    def leave_match(self) -> Outcome:
        """Leaves the match for good. If you are the host, the match ends for everybody."""
        if self.cockpit.client.status().phase == "idle":
            return Outcome("You are not in a match.")
        try:
            self.cockpit.leave()
        except DefconError:                     # It is not ours to leave (launcher.py), so the reflexes go on looking after it
            self.cockpit.watch()
            raise
        self._new_match()
        return Outcome("You left the match.")

    def wait(
        self,
        seconds: Annotated[float | None, Doc("Game seconds to let pass at most. Without it 120 if you play by hand, 300 if the rules play for you, 900 while there is nothing to decide", 1, 3600)] = None,
        until: Annotated[list[Literal[tuple(WORDS)]] | None, Doc(f"Come back only for these. Without it, for all that needs you: {', '.join(URGENT)}. launch: an enemy fires from "  # type: ignore[valid-type]
                                                                 "a place that was quiet, city_hit: a city of yours, lost and sighted: ships and buildings, not aircraft")] = None,
    ) -> Outcome:
        """Lets time pass, says what ended it, and reports what is new. Comes back when something needs you, or when the game seconds are over.

        Call it whenever you have nothing more to do right now: this is how the match moves on for you. Against computer players only, it is the
        only time that passes at all, because the match stands still while you think. It never takes longer than 25 real seconds, which is 500 game seconds at speed 20:
        if nothing happened by then it says so, and you simply call it again. In the lobby it waits for the match to start. While the rules play for you (autopilot) it comes back
        only at the turns of the war, with a brief instead of the report.
        """
        cockpit = self.cockpit
        with cockpit.lock:
            self._wait_number += 1
            number = self._wait_number
        status = cockpit.client.status()
        if status.phase == "idle":
            raise ToolFailure("You are not in a match. Use host_match or join_match first.")
        if status.phase in ("lobby", "connecting"):
            status = self._wait_for_the_start(number)
            if status.phase != "playing":
                return Outcome("The match has not started yet.\n" + self._lobby_text(status) if status.phase == "lobby" else f"The phase is {status.phase}.")
        ended, strict = "", cockpit.mode == "full"
        found: list[tuple[str, str]] = []
        if status.phase == "playing" and self.told.briefed:
            with cockpit.lock:
                self.pace.go()
            strict = cockpit.mode == "full" or cockpit.toolbox.spent()
            ended, found = self._let_pass(number, status.time, seconds or self._usual_wait(), until, strict)
        with cockpit.lock:
            if self._wait_number != number:
                return Outcome("Another wait has taken the place of this one.")
            self.pace.think()
            commands, first = cockpit.mode == "full", not self.told.briefed
            cockpit.board.refresh()             # What is worth a decision is told with the numbers of the report below it
            moments = self._moments(strict)
            report = self.told.brief() if commands else self.told.report()
            done = cockpit.take_notes()
            if cockpit.board.status.phase == "finished":        # Everything becomes visible then, and nobody needs a list of it
                return Outcome(f"{cockpit.toolbox.result()}\n\nThe match is over. leave_match takes you out of it.")
        reasons = "; ".join(filter(None, [in_words(found), *(moment.why.rstrip(".") for moment in moments)]))
        parts = [f"The match has begun.{f' {reasons}.' if reasons else ''}{_worth(moments)}" if first else f"Woken by: {reasons}.{_worth(moments)}" if reasons else ended, report]
        if done and not commands:
            parts.append("Done for you meanwhile:\n" + "\n".join(f"  {text}" for text in done[-12:]))
        if cockpit.mode == "off":               # A player had switched them off for one order, and forgot it for nineteen minutes
            parts.append("Your reflexes are off: no silo goes back to defence and no aircraft lands by itself (autopilot).")
        return Outcome("\n\n".join(part for part in parts if part))

    def _usual_wait(self) -> float:
        """Game seconds to let pass if the model does not say how many. As far as the last report knew."""
        board = self.cockpit.board
        me, level = board.state.me, board.state.defcon
        if self.cockpit.toolbox.spent() or level >= 4 and me and not any(me.units_left.values()):
            return IDLE_WAIT
        if self.cockpit.mode == "full":
            return COMMANDER_WAIT if level == 1 else IDLE_WAIT      # Before that, the moments are what he waits for
        return USUAL_WAIT

    def _wait_for_the_start(self, number: int) -> Status:
        client, began = self.cockpit.client, time.monotonic()
        while True:
            left = LONGEST_WAIT - (time.monotonic() - began)
            status = client.status()
            if status.phase not in ("lobby", "connecting") or left <= 0 or self._wait_number != number:
                return status
            client.wait(until=["phase"], timeout_real=min(SLICE, left))

    def _moments(self, strict: bool) -> list[doctrine.Moment]:
        """What can be decided now and was not told yet, for somebody who commands."""
        found: list[doctrine.Moment] = []
        while strict and len(found) < 3 and (moment := self._next_moment()):
            self.cockpit.told(moment.name)
            found.append(moment)
        return found

    def _next_moment(self) -> doctrine.Moment | None:
        """What a commander has not heard of yet. That the dead hand counts is no news for somebody who waits here: he is there."""
        while (moment := self.cockpit.moment(mark=False)) and moment.name == "dead_hand_counts":
            self.cockpit.told(moment.name)
        return moment

    def _let_pass(self, number: int, now: float, seconds: float, until: Sequence[str] | None, strict: bool) -> tuple[str, list[tuple[str, str]]]:
        """Lets game time pass until something needs the model. Returns how it ended if nothing did, and what did. Both are empty if this wait has been given up meanwhile.

        The game wakes us for every event of a kind. Most of them need nobody (alarm.py), so we go back to sleep. `strict`: only the turns of the war need the model."""
        cockpit, told = self.cockpit, self.told
        words, wanted, gap = list(until or URGENT), until or (COMMANDER if strict else URGENT), BREATH if strict else GAP
        began, started, since = time.monotonic(), now, told.seen
        found: list[tuple[str, str]] = []
        while self._wait_number == number:
            cockpit.heard()                     # Whoever waits is there. A dead hand that strikes while its commander waits for news would be a sad story
            left_real = LONGEST_WAIT - (time.monotonic() - began)
            left = started + seconds - now
            moment = self._next_moment() if strict else None
            hurried = any(word not in CAN_WAIT for word, _ in found) or moment is not None and moment.name in AT_ONCE
            if hurried or (found or moment) and (until or now - told.at >= gap or left <= 0 or left_real <= 0):
                return "", found
            if left <= 0:
                return f"{seconds:g} game seconds have passed.", []
            if left_real <= 0:
                return f"{now - started:.0f} game seconds have passed. That is as long as one wait can take, so call wait() again.", []
            if found or moment:
                left = min(left, told.at + gap - now)
            waited = self._slice(max(left, 0.5), words, min(SLICE, left_real), since)
            now, since = waited.time or now, waited.last or since
            found += told.reasons(waited, wanted, strict and not until)
            if waited.reason == "phase" and not any(word == "finished" for word, _ in found):
                found.append(("finished", "the match has entered another phase"))
        return "", []

    def _slice(self, seconds: float, until: list[str], real: float, since: int | None) -> Waited:
        client = self.cockpit.client
        try:
            return client.wait(seconds, until, real, since)
        except ApiError as error:
            if error.code != "bad_params" or since is None:
                raise
            return client.wait(seconds, until, real)            # A game from before `since`

    def _let_it_run(self, timer: threading.Timer) -> None:
        """Nobody has said anything for a while."""
        try:
            with self.cockpit.lock:
                if timer is self._go_on:        # Else somebody has just called a tool, while we waited for the lock
                    self.pace.go()
        except DefconError:                     # The game is gone
            pass

    def give_up(self) -> None:
        """Whoever waited is not interested any more. The match stands still again, and what has happened meanwhile is told the next time."""
        with self.cockpit.lock:
            self._wait_number += 1
            if self.told.briefed and self.cockpit.connected:
                self.pace.think()
                self.answered()

    def situation(
        self,
        full: Annotated[bool, Doc("true for everything as it is now, false for what is new since the last report")] = False,
        briefing: Annotated[bool, Doc("true: also the teams and all cities with their short names and positions, as at the start")] = False,
    ) -> Outcome:
        """Reports the situation: time and DEFCON, scores, incoming missiles with time to impact, your forces, known enemies, best targets, events, chat.

        Without `full` you get only what changed since your last report. Things have short names that all tools understand: c12 is a city, u57 your
        unit, f2 your fleet, e210 an enemy unit, t0 a team.
        """
        return Outcome(self.told.report(full, briefing))

    def set_speed(self, speed: Annotated[int, Doc("0 paused, 1, 5, 10 or 20", 0, 20)]) -> Outcome:
        """Asks for a game speed. The match runs at the slowest speed that any human or program asks for.

        Against computer players only, this is the speed while you wait(): the match stands still while you think. Ask for a slower one when things
        happen faster than you can answer them, and for a faster one when nothing happens. If humans play, the speed is theirs to choose.
        """
        if not self.pace.still:
            if speed in SPEEDS[1:]:
                self.pace.usual = speed         # Also for the time when the match begins to stand still between the waits
            with self.cockpit.lock:
                return self.cockpit.toolbox.set_speed(speed)
        if speed not in SPEEDS[1:]:
            raise ToolFailure("The match stands still already while you think." if speed == 0 else f"The speed can be 1, 5, 10 or 20, not {speed}.")
        self.pace.usual = speed
        return Outcome(f"The match will run at {speed}x whenever you wait(). It stands still while you think.")

    def command(self, **orders: Any) -> Outcome:
        """Gives standing orders to the built-in rules, which fight by them at their own speed: whom to hit first, when to fire, what silos, submarines, ships and aircraft do.

        Name only what shall change, everything else stays as it is. Without any argument it tells all orders in force. They hold until you change them, but somebody has to carry them out:
        autopilot(mode="full") lets the rules play the match by them, from the first building on. What you want done by hand you still order yourself with strike and order, and the rules leave
        those units alone for ten minutes.
        """
        cockpit = self.cockpit
        with cockpit.lock:
            before = cockpit.autopilot.doctrine
            told = cockpit.command(orders, by="model") if orders else ""
            after = cockpit.autopilot.doctrine
            parts = [_in_force(after, before if orders else None, cockpit._name), told.removeprefix(after.describe(cockpit._name)).strip()]         # Names that are gone from the board
        if cockpit.mode != "full":
            parts.append('Nobody carries them out yet: autopilot(mode="full") lets the rules play by them.')
        return Outcome("\n".join(filter(None, parts)))

    def autopilot(
        self,
        mode: Annotated[Literal["reflexes", "full", "off"], Doc("; ".join(f"{name}: {text}" for name, text in MODES.items()))],
    ) -> Outcome:
        """Chooses who fights: you, or the built-in rules by your standing orders (see command). At the start it is `reflexes`.

        With `full` the rules also place everything, so switch it on when the match begins. Against computer players the match then runs until wait() finds something that is worth a decision, and
        stands still while you think: for two minutes of real time after your last call, then it runs on without you. The same holds in every mode while a dead hand is armed (command). It strikes
        for you if you stay silent for five minutes of the game while your land is hit, which are 15 seconds of real time at speed 20. A wait() that is running is no silence.
        """
        cockpit = self.cockpit
        with cockpit.lock:
            cockpit.mode = mode
        if cockpit.client.status().phase in ("lobby", "playing"):
            cockpit.watch()
        text = f"From now on {MODES[mode]}."
        if mode == "full":
            with cockpit.lock:
                self.pace.go()                  # Nobody has to think any more
            text += (f' The match runs on by itself now, at {self.pace.usual}x against computer players. wait() comes back at the moments that are worth a decision, and then the match stands still for two '
                     'minutes after your last call. command() changes the orders, and autopilot(mode="reflexes") gives you the controls back.')
        return Outcome(text)


def _in_force(now: doctrine.Doctrine, before: doctrine.Doctrine | None, name_of: Callable[[str], str]) -> str:
    """The standing orders by name, value and meaning. `before`: the orders until now. Then those that are as the rules would do it anyway stand together with their values only,
    so that somebody who has ordered the same sees that it counts. None: nothing was changed, and everything is spelled out."""
    usual, values = doctrine.Doctrine().to_dict(), now.to_dict()

    def line(name: str, mark: str = "") -> str:
        value = values[name]
        if isinstance(value, list):
            return f"  {name}: {', '.join(map(name_of, value)) or 'nobody'}{mark}"
        return f"  {name}={value}{mark}: " + str(doctrine.WORDS[name][2][value]).removeprefix(f"{value}. ")

    if before is None:
        return "\n".join(["ORDERS IN FORCE", *(line(name, "" if values[name] == usual[name] else " (yours)") for name in values)])
    old = before.to_dict()
    lines = [line(name, " (new)") for name in values if values[name] != old[name]] + [line(name) for name in values if values[name] == old[name] != usual[name]]
    rest = [f"{name}={values[name]}" if values[name] else f"{name}: nobody" for name in values if values[name] == old[name] == usual[name]]
    return "\n".join(["ORDERS IN FORCE", *lines, *([f"  As the rules do it anyway: {', '.join(rest)}."] if rest else [])])


def _worth(moments: Sequence[doctrine.Moment]) -> str:
    """What a commander can decide now."""
    orders = dict.fromkeys(order for moment in moments for order in moment.orders)
    return f" Worth deciding now with command: {', '.join(orders)}." if orders else ""


class _Orders(Tool):
    """The tool `command`. The doctrine checks its own words, and forgives more than a schema does."""

    def call(self, arguments: Any) -> Outcome:
        if not isinstance(arguments, (dict, type(None))):
            raise ToolFailure("The arguments must be a JSON object.")
        return self.function(**{name: value for name, value in (arguments or {}).items() if value is not None})


def all_tools(cockpit: Cockpit, player: str | None = None, match_tools: MatchTools | None = None) -> list[Tool]:
    """The tools of the server, in the order in which a model should read them."""
    own = match_tools or MatchTools(cockpit, player)
    game = {tool.name: tool if tool.name in LOOKING else own.ordering(tool) for tool in cockpit.tools([name for name in GAME_TOOLS if name != "set_speed"])}
    game["situation"] = dataclasses.replace(game["situation"], schema=parameters(own.situation), function=own.situation)
    usual = ", ".join(f"{name}={value}" for name, value in doctrine.Doctrine().to_dict().items() if value)
    command = _Orders("command", f"{description(own.command)}\n\nAt the start: {usual}.", doctrine.schema(), own.command)
    tools = [*tools_of(own, ["host_match", "join_match", "lobby", "wait"]), *game.values(), command, *tools_of(own, ["set_speed", "autopilot", "leave_match"])]
    return [dataclasses.replace(tool, function=_heard(own, tool.function)) for tool in tools]


def _heard(own: MatchTools, function: Callable[..., Outcome]) -> Callable[..., Outcome]:
    def call(**arguments: Any) -> Outcome:
        own.heard()
        try:
            return function(**arguments)
        finally:
            own.answered()

    return call


def build_server(cockpit: Cockpit, player: str | None = None, logbook: bool = False) -> "Server[Any]":
    """An MCP server (the low-level one of the SDK, because the tools bring their own schemas and checks). `logbook`: writes down who ordered what."""
    import anyio
    import mcp.types as types
    from mcp import MCPError
    from mcp.server.lowlevel import Server

    match_tools = MatchTools(cockpit, player, logbook)
    tools = {tool.name: tool for tool in all_tools(cockpit, player, match_tools)}
    listed = [types.Tool(name=tool.name, description=tool.description, input_schema=tool.schema,
                         annotations=types.ToolAnnotations(title=tool.name.replace("_", " ").capitalize(), read_only_hint=tool.read_only,
                                                           open_world_hint=tool.name in ("host_match", "join_match", "chat")))
              for tool in tools.values()]

    def text(words: str, failed: bool = False) -> types.CallToolResult:
        return types.CallToolResult(content=[types.TextContent(type="text", text=words)], is_error=failed)

    async def list_tools(context: Any, params: Any) -> types.ListToolsResult:
        return types.ListToolsResult(tools=listed)

    async def call_tool(context: Any, params: types.CallToolRequestParams) -> types.CallToolResult:
        tool = tools.get(params.name)
        if tool is None:
            return text(f"There is no tool {params.name}. Tools: {', '.join(tools)}.", failed=True)
        try:
            outcome = await anyio.to_thread.run_sync(tool.call, params.arguments or {}, abandon_on_cancel=True)
        except anyio.get_cancelled_exc_class():         # The person has interrupted the model. The thread goes on, and must not get into the way of what comes next
            if params.name == "wait":
                with anyio.CancelScope(shield=True):
                    await anyio.to_thread.run_sync(match_tools.give_up)
            raise
        except (NotReachable, LaunchFailure) as error:
            return text(f"{error.message} Only the person at this computer can set that right, so tell them what it says.", failed=True)
        except DefconError as error:
            return text(plain(error.message), failed=True)
        except Exception as error:  # noqa: BLE001 - the model should hear about it, and the person at the terminal too
            log.exception("Tool %s failed", params.name)
            return text(f"The tool failed, which is a mistake in defcon-mcp: {type(error).__name__}: {error}", failed=True)
        content: list[Any] = [types.TextContent(type="text", text=outcome.text)]
        content += [types.ImageContent(type="image", data=picture.data, mime_type=picture.media_type) for picture in outcome.pictures]
        return types.CallToolResult(content=content, is_error=False)

    resources = {
        "defcon://rules": ("rules", "The rules of DEFCON that matter to a player: the clock, the units, seeing, missiles, points.", guide.rules),
        "defcon://strategy": ("strategy", "How to play DEFCON well, and how to work with these tools.", guide.strategy),
        "defcon://situation": ("situation", "The full report of the match that is running, as the tool situation(full=true) gives it.", lambda: _situation(cockpit)),
    }

    async def list_resources(context: Any, params: Any) -> types.ListResourcesResult:
        return types.ListResourcesResult(resources=[types.Resource(name=name, uri=uri, description=about, mime_type="text/markdown" if name != "situation" else "text/plain")
                                                    for uri, (name, about, _) in resources.items()])

    async def read_resource(context: Any, params: types.ReadResourceRequestParams) -> types.ReadResourceResult:
        uri = str(params.uri)
        if uri not in resources:
            raise MCPError(types.INVALID_PARAMS, f"There is no resource {uri}. Resources: {', '.join(resources)}.")
        name, _, read = resources[uri]
        words = await anyio.to_thread.run_sync(read)
        return types.ReadResourceResult(contents=[types.TextResourceContents(uri=uri, mime_type="text/markdown" if name != "situation" else "text/plain", text=words)])

    prompts = [
        types.Prompt(name="play_match", title="Play a match", description="Host or join a match of DEFCON and play it to the end.", arguments=[
            types.PromptArgument(name="address", description="Join the match at this address. Without it, a new match against the computer is opened.", required=False),
            types.PromptArgument(name="computer_players", description='How many computer players a new match has: "1" to "5" (default "2")', required=False),
            types.PromptArgument(name="territory", description="north_america, south_america, europe, russia, south_asia or africa", required=False),
            types.PromptArgument(name="way", description="hand: the model gives every order itself (default). command: it gives standing orders, and the built-in rules fight by them", required=False),
            types.PromptArgument(name="style", description="How to play and talk, for example: a polite diplomat who betrays late", required=False)]),
        types.Prompt(name="explain_situation", title="Explain the situation", description="A briefing on the match that is running, in plain words. No orders are given.",
                     arguments=[types.PromptArgument(name="audience", description="Whom to explain it to, for example: somebody who has never played", required=False)]),
    ]

    async def list_prompts(context: Any, params: Any) -> types.ListPromptsResult:
        return types.ListPromptsResult(prompts=prompts)

    async def get_prompt(context: Any, params: types.GetPromptRequestParams) -> types.GetPromptResult:
        given = {name: value.strip() for name, value in (params.arguments or {}).items() if value and value.strip()}
        if params.name == "play_match":
            number = given.get("computer_players", "2")
            if number not in ("1", "2", "3", "4", "5"):
                raise MCPError(types.INVALID_PARAMS, "computer_players is a number from 1 to 5.")
            way = {"commander": "command", "by hand": "hand"}.get(given.get("way", "hand").lower(), given.get("way", "hand").lower())
            if way not in WAYS:
                raise MCPError(types.INVALID_PARAMS, f"way is {' or '.join(WAYS)}.")
            start = f'Join the match at {given["address"]} with join_match.' if "address" in given else f"Open a match with host_match(computer_players={number})."
            seat = f'Take {given["territory"]} as your territory. ' if "territory" in given else ""
            style = (f'Play and chat in this style: {given["style"]}. ' if "style" in given
                     else "Use the chat now and then: it is a game, and the others enjoy an opponent who talks. " if "address" in given else "")
            words = PLAY.format(start=start, seat=seat, way=WAYS[way], style=style)
        elif params.name == "explain_situation":
            audience = f'Explain it for {given["audience"]}. ' if "audience" in given else ""
            words = EXPLAIN.format(look=", and look() if you can see pictures", audience=audience)
        else:
            raise MCPError(types.INVALID_PARAMS, f"There is no prompt {params.name}. Prompts: play_match, explain_situation.")
        return types.GetPromptResult(description=next(prompt.description for prompt in prompts if prompt.name == params.name),
                                     messages=[types.PromptMessage(role="user", content=types.TextContent(type="text", text=words))])

    return Server("defcon", version=__version__, title="DEFCON", description="Play the strategy game DEFCON: host or join matches, command your forces, talk to the others.",
                  instructions=INSTRUCTIONS, on_list_tools=list_tools, on_call_tool=call_tool, on_list_resources=list_resources, on_read_resource=read_resource,
                  on_list_prompts=list_prompts, on_get_prompt=get_prompt)


def _situation(cockpit: Cockpit) -> str:
    if not cockpit.connected:
        return "You are not in a match. Use host_match or join_match."
    try:
        with cockpit.lock:
            board = cockpit.board
            if board.refresh().phase not in ("playing", "finished"):
                return f"There is no match running, the phase is {board.status.phase}."
            reporter = Reporter(board)          # One of its own: the model would never hear of what somebody else has read here
            return f"{reporter.briefing()}\n\n{reporter.full()}"
    except DefconError as error:
        return error.message


class _Guard:
    """Lets only those in who know the token. For a server that listens on more than this computer."""

    def __init__(self, app: Any, token: str) -> None:
        self.app, self.expected = app, f"Bearer {token}".encode()

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] == "http" and not hmac.compare_digest(dict(scope["headers"]).get(b"authorization", b""), self.expected):
            await send({"type": "http.response.start", "status": 401, "headers": [(b"www-authenticate", b"Bearer"), (b"content-type", b"text/plain")]})
            await send({"type": "http.response.body", "body": b"Send the token of this server as Authorization: Bearer.\n"})
            return
        await self.app(scope, receive, send)


async def _serve_stdio(server: "Server[Any]") -> None:
    from mcp.server.stdio import stdio_server

    async with stdio_server() as (reading, writing):
        await server.run(reading, writing, server.create_initialization_options())


async def _serve_http(server: "Server[Any]", host: str, port: int, token: str | None) -> None:
    import uvicorn

    app: Any = server.streamable_http_app(host=host)
    if token:
        app = _Guard(app, token)
    print(f"defcon-mcp listens at http://{host}:{port}/mcp{' (with a token)' if token else ''}", file=sys.stderr, flush=True)
    await uvicorn.Server(uvicorn.Config(app, host=host, port=port, log_level="warning")).serve()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="defcon-mcp", description="DEFCON as tools for any MCP client. Without options it talks over standard input and output.")
    parser.add_argument("--http", metavar="[HOST:]PORT", help=f"serve streamable HTTP instead, at /mcp. Any host but this computer needs a token in {TOKEN_VARIABLE}")
    parser.add_argument("--api", metavar="HOST:PORT", help="game client to play in (default: DEFCON_API, then one that was started here and is free, then the game with its window open, then a new headless one)")
    parser.add_argument("--no-start", action="store_true", help="never start a headless game client")
    parser.add_argument("--name", help="your name in matches, unless a tool call says otherwise")
    parser.add_argument("--autopilot", choices=list(MODES), default="reflexes", help="what happens by itself at the start (default: reflexes)")
    parser.add_argument("--early-nukes", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--version", action="version", version=f"defcon-ai {__version__}")
    return parser


def main(words: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(words)
    logging.basicConfig(stream=sys.stderr, level=logging.WARNING, format="defcon-mcp: %(message)s")
    try:
        import anyio
        from mcp.server.lowlevel import Server  # noqa: F401
    except ImportError:
        print(f"defcon-mcp needs the MCP SDK in version 2. To install it: {how_to_install('mcp')}", file=sys.stderr)
        return 2
    mode: Mode = arguments.autopilot
    cockpit = Cockpit(arguments.api, may_start=not arguments.no_start, player=arguments.name, program="defcon-mcp", allow_early_nukes=arguments.early_nukes, mode=mode)
    server = build_server(cockpit, arguments.name, logbook=True)
    try:
        if arguments.http:
            try:
                host, port = parse_address(arguments.http if ":" in arguments.http else f"127.0.0.1:{arguments.http}")
            except ValueError as error:
                print(f"--http: {error}", file=sys.stderr)
                return 2
            token = os.environ.get(TOKEN_VARIABLE) or None
            if host not in ("127.0.0.1", "localhost", "::1") and not token:
                print(f"Serving on {host} lets other computers play your game, so it needs a token: set {TOKEN_VARIABLE}, and give it to your MCP client as "
                      "the header Authorization: Bearer.", file=sys.stderr)
                return 2
            anyio.run(_serve_http, server, host, port, token)
        else:
            anyio.run(_serve_stdio, server)
    except KeyboardInterrupt:
        pass
    finally:
        cockpit.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
