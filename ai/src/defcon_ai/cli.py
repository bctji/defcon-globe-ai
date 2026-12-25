"""The `defcon` command: play from a shell. Needs nothing but Python.

Every command takes --json and then prints one JSON value (or one per line for a stream) on standard output. Errors go to standard error, as
{"error": {"code": ..., "message": ...}} with --json. Exit codes: 0 fine, 1 refused or failed, 2 wrong usage, 3 no game client.
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, NoReturn, Sequence

from . import __version__, eyes, geo, launcher, session
from .autopilot import Autopilot, Reflexes
from .board import Board, city_ref, ref
from .client import GameClient
from .doctrine import WORDS, Doctrine
from .logbook import Logbook, name_of, sentences
from .errors import ApiError, DefconError, NotReachable
from .models import EVENT_NAMES, SPEEDS, Event, Record, Status, Unit
from .places import region_name
from .report import Reporter, clock, millions, quote, read_chat, seconds, summarise_events
from .toolbox import Toolbox
from .tooling import Outcome, ToolFailure, parameters
from .worldmap import VIEWS, draw, with_degrees

TEAM_COLOURS = eyes.TEAM_COLOURS


# ---------------------------------------------------------------------------------------------------------------------
# Printing


class Printer:
    def __init__(self, as_json: bool, colour: str) -> None:
        self.as_json = as_json
        wanted = {"always": True, "never": False}.get(colour)
        self.colour = not as_json and (wanted if wanted is not None else sys.stdout.isatty() and "NO_COLOR" not in os.environ and os.environ.get("TERM") != "dumb")
        if self.colour and os.name == "nt":
            os.system("")                                   # Switches the Windows console to ANSI colours

    def paint(self, text: str, code: str) -> str:
        return f"\033[{code}m{text}\033[0m" if self.colour else text

    def bold(self, text: str) -> str:
        return self.paint(text, "1")

    def dim(self, text: str) -> str:
        return self.paint(text, "2")

    def team(self, id: int | None, text: str) -> str:
        return self.paint(text, TEAM_COLOURS[id % len(TEAM_COLOURS)]) if id is not None and id >= 0 else text

    def data(self, value: Any) -> None:
        print(json.dumps(plain(value), ensure_ascii=False, separators=(",", ":") if self.as_json else None), flush=True)

    def result(self, value: Any, text: str) -> None:
        """One answer: the data for programs, the text for people."""
        if self.as_json:
            self.data(value)
        else:
            self.say(text)

    def say(self, text: str) -> None:
        """A line for a person. The commands that it advises are named the way they have to be typed on this computer: on Windows, in the folder of
        the game, the bare word `defcon` starts the game."""
        print(launcher.as_typed(text), flush=True)

    def table(self, rows: Sequence[Sequence[str]], header: Sequence[str]) -> None:
        widths = [max(len(_bare(row[column])) for row in [header, *rows]) for column in range(len(header))]
        print(self.dim("  ".join(title.ljust(width) for title, width in zip(header, widths)).rstrip()))
        for row in rows:
            print("  ".join(cell + " " * (width - len(_bare(cell))) for cell, width in zip(row, widths)).rstrip())


def _bare(text: str) -> str:
    return re.sub(r"\033\[[0-9;]*m", "", text)


def plain(value: Any) -> Any:
    """Turns our objects into what JSON knows. Answers of the game are passed on as they came."""
    if isinstance(value, Record):
        return value.raw or {field.name: plain(getattr(value, field.name)) for field in dataclasses.fields(value) if field.name != "raw"}
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {field.name: plain(getattr(value, field.name)) for field in dataclasses.fields(value)}
    if isinstance(value, dict):
        return {str(key): plain(entry) for key, entry in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [plain(entry) for entry in value]
    return value


# ---------------------------------------------------------------------------------------------------------------------
# Commands


class Commands:
    def __init__(self, arguments: argparse.Namespace, printer: Printer) -> None:
        self.arguments, self.out = arguments, printer
        self._client: GameClient | None = None

    @property
    def client(self) -> GameClient:
        if self._client is None:
            timeout = 10.0 if self.arguments.timeout is None else self.arguments.timeout
            self._client = GameClient.from_environment(self._address(), name="defcon command line", timeout=timeout)
            self._client.connect()
        return self._client

    def _address(self) -> str | None:
        """--api, DEFCON_API, or the only client that we started. Else the launcher decides: a client of ours that nobody plays in, or the game with
        its window open at the usual port."""
        if self.arguments.api or os.environ.get("DEFCON_API"):
            return str(self.arguments.api or os.environ["DEFCON_API"])
        clients = launcher.running()
        return f"127.0.0.1:{clients[0].port}" if len(clients) == 1 else None

    def close(self) -> None:
        if self._client:
            self._client.close()

    def _board(self) -> Board:
        board = Board(self.client)
        board.refresh()
        return board

    def _toolbox(self) -> Toolbox:
        return Toolbox(self._board(), allow_early_nukes=getattr(self.arguments, "early_nukes", False))

    def _need_match(self, board: Board) -> None:
        if board.status.phase not in ("playing", "finished"):
            raise ToolFailure(f"There is no match running, the phase is {board.status.phase}.")

    def _outcome(self, outcome: Outcome) -> int:
        self.out.result({"text": outcome.text, "trouble": outcome.trouble}, outcome.text)
        return 1 if outcome.trouble else 0

    # -- Session

    def status(self) -> int:
        status = self.client.status()
        self.out.result(status, self._status_text(status))
        return 0

    def _status_text(self, status: Status) -> str:
        out = self.out
        if status.phase == "idle":
            hint = "Host a match with: defcon host --ai 1 - or join one with: defcon join ADDRESS"
            return "Not in a match." + (f" The last one ended: {status.error}" if status.error else "") + "\n" + out.dim(hint)
        where = f" on {status.connection.host}:{status.connection.port}" if status.connection else ""
        if status.phase in ("connecting", "lobby"):
            # Whoever has said that he is ready is not told to say it
            waits = status.phase == "lobby" and not any(seat.ready for seat in status.teams if seat.id == status.team)
            return f"{out.bold(status.phase.capitalize())}{where}\n{session.describe_lobby(status)}" + (f"\n{out.dim('Start with: defcon ready')}" if waits else "")
        level = out.paint(f"DEFCON {status.defcon}", {5: "1;32", 4: "1;36", 3: "1;33", 2: "1;35", 1: "1;31"}.get(status.defcon, "1"))
        following = f", DEFCON {status.defcon - 1} in {seconds(status.next_defcon_in)}" if status.next_defcon_in else ""
        lines = [f"{out.bold(status.clock or clock(status.time))}  {level}{following}  speed {status.speed:g}x{where}" + ("" if status.phase == "playing" else out.bold("  FINISHED"))]
        if status.victory_timer is not None and status.phase == "playing":
            lines.append(f"The match ends in {seconds(status.victory_timer)}")
        if status.connection and not status.connection.in_sync:
            lines.append(out.paint("OUT OF SYNC with the server", "1;31"))
        for seat in sorted(status.teams, key=lambda seat: -seat.score):
            mark = " <- you" if seat.kind == "me" else " computer" if seat.kind == "cpu" else ""
            crown = " WINNER" if status.phase == "finished" and seat.id == status.winner else ""
            lines.append(f"  {out.team(seat.id, f't{seat.id} {seat.name:<20}')} {seat.score:>5g}  {', '.join(seat.territories)}{out.dim(mark)}{out.bold(crown)}")
        return "\n".join(lines)

    def host(self) -> int:
        a = self.arguments
        options = {}
        for option in a.option:
            name, equals, value = option.partition("=")
            if not equals:
                raise ToolFailure(f"{option} is not NAME=VALUE.")
            options[name] = _number(value)
        status, port = session.host(self.client, a.game_name, _password(a), a.ai, options or None, a.max_teams)
        return self._enter(status, {"port": port}, session.invitation(port, bool(_password(a))))

    def join(self) -> int:
        return self._enter(session.join(self.client, self.arguments.address, _password(self.arguments), self.arguments.wait), {}, "")

    def lobby(self) -> int:
        return self._enter(self.client.status(), {}, "")

    def ready(self) -> int:
        self.client.ready(not self.arguments.off)
        time.sleep(0.3)
        return self.status()

    def _enter(self, status: Status, extra: dict[str, Any], note: str) -> int:
        a = self.arguments
        remarks = session.enter_lobby(self.client, a.name, a.territory, a.alliance, True if a.ready else None)
        status = self.client.status()
        text = "\n".join(filter(None, [self._status_text(status), note, *remarks]))
        self.out.result({**extra, "status": status, "remarks": remarks}, text)
        return 1 if remarks else 0

    def leave(self) -> int:
        self._ask_who_plays("leave its match")
        self.client.leave()
        self.out.result({}, "You left the match.")
        return 0

    def _ask_who_plays(self, deed: str) -> None:
        """Refuses when another program plays at the game client and nobody has named that client: whoever forgets to say which one he means talks to
        the usual port, and would end a match that is not his."""
        port = self.client.port
        other = launcher.sitter(port)
        if other is not None and other.pid != os.getpid() and not (getattr(self.arguments, "api", None) or os.environ.get("DEFCON_API")):
            raise ToolFailure(f"{other} plays at the game client on port {port}. To {deed} all the same, name the client: --api 127.0.0.1:{port}")

    def games(self) -> int:
        games = self.client.find_games(self.arguments.seconds)
        if self.out.as_json:
            self.out.data({"games": games})
        elif not games:
            self.out.say("No match on the local network. Matches in a VPN do not show up here, join them by address: defcon join ADDRESS")
        else:
            self.out.table([[game.name, f"{game.host}:{game.port}", f"{game.teams}/{game.max_teams}", "running" if game.in_progress else "lobby", "password" if game.password else "",
                             game.version] for game in games], ["name", "address", "teams", "phase", "", "version"])
        return 0

    def speed(self) -> int:
        return self._outcome(self._toolbox().set_speed(speed=self.arguments.speed))

    # -- Looking

    def map(self) -> int:
        board = self._board()
        self._need_match(board)
        out, a = self.out, self.arguments
        me = board.me
        markers = eyes.markers(board)
        if out.as_json:
            out.data({"time": board.time, "defcon": board.state.defcon, "view": a.view, "markers": [{"lon": m.lon, "lat": m.lat, "symbol": m.symbol} for m in markers],
                      "lines": draw(markers, a.view, a.width)})
            return 0
        width = a.width or min(150, _terminal_width())
        print(f"{clock(board.time)}  DEFCON {board.state.defcon}  {a.view.replace('_', ' ')}")
        # With the latitude before every row and the longitudes above: without them nobody can read a position off the map
        print("\n".join(with_degrees(draw(markers, a.view, width - 5, out.colour), VIEWS[a.view], width - 5)))
        print(out.dim(eyes.LEGEND + " The numbers at the left are latitudes; above, every bar stands on the longitude that is written behind it."))
        if out.colour:
            print("  ".join(out.team(seat.id, f"{seat.name}{' (you)' if seat.id == me else ''}") for seat in board.status.teams))
        return 0

    def look(self) -> int:
        """A picture of what the seat sees, as a file."""
        tools, a, out = self._toolbox(), self.arguments, self.out
        self._need_match(tools.board)
        size = re.fullmatch(r"(\d+)[x,](\d+)", a.size.strip().lower()) if a.size else None
        if a.size and not size:
            raise ToolFailure("--size is WIDTHxHEIGHT, for example 1280x800.")
        width, height = (int(size[1]), int(size[2])) if size else eyes.SIZES[a.view]
        lon, lat = tools.resolver.place(" ".join(a.at).strip())[1:] if a.at else (None, None)
        picture = tools.eyes.look(lon, lat, a.zoom, a.view, a.layer or None, not a.no_marks, a.interface, width, height)
        if picture is None:
            raise ApiError(f"{tools.eyes.blind} `defcon map` draws the world as text.", "no_graphics")
        image = picture.image
        if a.out == "-":
            sys.stdout.buffer.write(image)
            sys.stdout.buffer.flush()
            return 0
        target = Path(a.out).expanduser()
        target.write_bytes(image)
        about = {name: value for name, value in plain(picture).items() if name != "data"} | {"file": str(target), "bytes": len(image),
                                                                                             "tokens": eyes.visual_tokens(picture.width, picture.height)}
        out.result(about, f"{target}: {tools.eyes.caption(picture)} About {about['tokens']} tokens for a model that looks at it.")
        return 0

    def units(self) -> int:
        board = self._board()
        self._need_match(board)
        units = [unit for unit in board.state.units if self.arguments.type in (None, unit.type)]
        if self.arguments.idle:
            units = [unit for unit in units if not unit.queue and unit.busy_for <= 0]
        if self.out.as_json:
            self.out.data({"units": units, "fleets": board.state.fleets if self.arguments.type is None else []})
            return 0
        if units:
            self.out.table([self._unit_row(unit) for unit in units], ["id", "type", "state", "ready", "load", "queue", "fleet", "where"])
        else:
            print("No such units.")
        for fleet in board.state.fleets if self.arguments.type is None else []:
            goal = f" -> {region_name(fleet.target['lon'], fleet.target['lat'], 'fleet')} in {seconds(fleet.eta)}" if fleet.moving and fleet.target else ""
            print(f"{ref('f', fleet.id)}: {len(fleet.units)} ships, {region_name(fleet.lon, fleet.lat, 'fleet')} {geo.format_position(fleet.lon, fleet.lat)}{goal}")
        return 0

    @staticmethod
    def _unit_row(unit: Unit) -> list[str]:
        load = []
        if unit.fighters is not None:
            load.append(f"{unit.fighters}f {unit.bombers}b")
        if unit.nukes is not None:
            load.append(f"{unit.nukes} nukes")
        if unit.fuel is not None:
            load.append(f"fuel {unit.fuel:.0f}")
        return [ref("u", unit.id), unit.type, unit.state, seconds(unit.busy_for) if unit.busy_for > 0 else "now", " ".join(load), str(unit.queue or ""),
                ref("f", unit.fleet) if unit.fleet is not None else "", f"{region_name(unit.lon, unit.lat, unit.type)} {geo.format_position(unit.lon, unit.lat)}"]

    def enemies(self) -> int:
        board = self._board()
        self._need_match(board)
        enemies = [enemy for enemy in board.state.enemies if self.arguments.type in (None, enemy.type)]
        if self.out.as_json:
            self.out.data({"enemies": enemies})
        elif enemies:
            self.out.table([[ref("e", enemy.id), enemy.type, self.out.team(enemy.team, board.team_name(enemy.team)), enemy.state or "",
                             "on radar" if enemy.visible else f"{enemy.seen_ago:.0f} s ago", f"{region_name(enemy.lon, enemy.lat, enemy.type)} {geo.format_position(enemy.lon, enemy.lat)}"]
                            for enemy in enemies], ["id", "type", "team", "state", "seen", "where"])
        else:
            self.out.say("Nothing found yet. Send fighters to look: defcon order u70 attack --state fighters --to Moscow")
        return 0

    def cities(self) -> int:
        board = self._board()
        self._need_match(board)
        cities = sorted(board.state.cities, key=lambda city: (city.team != board.me, city.team, -city.population))
        if self.arguments.team is not None:
            wanted = board.me if self.arguments.team.lower() in ("me", "mine") else Toolbox(board).resolver.team(self.arguments.team)
            cities = [city for city in cities if city.team == wanted]
        if self.out.as_json:
            self.out.data({"cities": cities})
        else:
            self.out.table([[city_ref(city.id), city.name, self.out.team(city.team, board.team_name(city.team)), millions(city.population),
                             f"{100 * city.population / city.population_start:.0f}%" if city.population_start else "", geo.format_position(city.lon, city.lat)]
                            for city in cities], ["id", "city", "team", "alive", "", "where"])
        return 0

    def targets(self) -> int:
        tools = self._toolbox()
        if self.out.as_json:
            unit = tools.resolver.units([self.arguments.unit])[0]
            self.out.data({"unit": self.client.unit(unit.id), "targets": self.client.targets(unit.id, self.arguments.state, self.arguments.limit)})
            return 0
        return self._outcome(tools.options(self.arguments.unit, self.arguments.state, self.arguments.limit))

    def report(self) -> int:
        board = self._board()
        self._need_match(board)
        reporter = Reporter(board)
        text = reporter.briefing() + "\n\n" + reporter.full()
        self.out.result({"text": text}, text)
        return 0

    # -- Acting

    def place(self) -> int:
        a = self.arguments
        if a.what != "fleet" and a.ships:
            raise ToolFailure("--ships is only for fleets.")
        ships = [ship.strip().rstrip("s") for ship in a.ships.split(",")] if a.ships else None
        return self._outcome(self._toolbox().place(what=a.what, count=a.count, near=a.near, ships=ships))

    def launch(self) -> int:
        a = self.arguments
        # By name: `missiles` came into the middle of the tool's list, and by position --weapons filled it. No strike from a shell worked
        return self._outcome(self._toolbox().strike(targets=a.targets, missiles_each=a.count, missiles=a.missiles, weapons=a.weapons,
                                                    units=[a.unit] if a.unit else None, all_out=a.all_out))

    def order(self) -> int:
        a = self.arguments
        return self._outcome(self._toolbox().order(units=a.units, action=a.action, state=a.state, target=a.target, to=a.to, count=a.count))

    def move(self) -> int:
        return self._outcome(self._toolbox().order(units=[self.arguments.unit], action="move", to=" ".join(self.arguments.to)))

    def chat(self) -> int:
        board = self._board()
        return self._outcome(Toolbox(board).chat(" ".join(self.arguments.text), self.arguments.to))

    def diplomacy(self) -> int:
        a = self.arguments
        return self._outcome(self._toolbox().diplomacy(action=a.action, team=a.team, vote=a.vote))

    # -- Following

    def watch(self) -> int:
        """Prints events as they happen."""
        client, out, wanted = self.client, self.out, set[str](self.arguments.only or ())
        board = Board(client)
        board.refresh()
        client.subscribe()
        if self.arguments.history:
            past, _ = client.events(0, 2000)
            for event in past[-self.arguments.history:]:
                self._show_event(event, board, wanted)
        if not out.as_json:
            print(out.dim("Watching. Ctrl+C ends this, the match goes on."))
        refreshed = time.monotonic()
        for event in client.iter_events():
            if event.event in ("phase", "alliance") or time.monotonic() - refreshed > 10:
                board.refresh()
                refreshed = time.monotonic()
            self._show_event(event, board, wanted)
            if event.event == "finished" and not self.arguments.follow:
                break
        return 0

    def _show_event(self, event: Event, board: Board, wanted: set[str]) -> None:
        if wanted and event.event not in wanted:
            return
        out = self.out
        if out.as_json:
            out.data(event)
            return
        data = event.data
        team = data.get("by", data.get("team", data.get("from")))
        if event.event == "chat":
            who, to, words = read_chat(event)
            text = f"{board.team_name(who) if who >= 0 else 'game'} to {to}: {quote(words)}"
        elif event.event == "launch":
            text = f"{board.team_name(int(data.get('team', -1)))} launches missiles from {region_name(float(data.get('lon', 0)), float(data.get('lat', 0)))}"
        elif event.event in ("phase", "speed"):
            text = f"{event.event} {data.get(event.event)}" + (f": {data['error']}" if data.get("error") else "")
        elif event.event in ("placed", "sighted") and "lon" in data:
            owner = "" if event.event == "placed" else f" of {board.team_name(int(data.get('team', -1)))}"
            text = f"{event.event} {data.get('type')}{owner} at {region_name(float(data['lon']), float(data['lat']), data.get('type'))}"
        else:
            text = "; ".join(summarise_events([event], board)) or f"{event.event} " + " ".join(f"{key}={value}" for key, value in data.items() if value is not None)
        print(f"{out.dim(clock(event.time))} {out.team(team if isinstance(team, int) else None, text)}", flush=True)

    def wait(self) -> int:
        waited = self.client.wait(self.arguments.seconds, self.arguments.until, self.arguments.timeout_real)
        self.out.result(waited, f"{waited.reason} at {clock(waited.time)}" + "".join(f"\n  {event.event} {json.dumps(event.data)}" for event in waited.events))
        return 0 if waited.reason != "timeout" else 1

    def autopilot(self) -> int:
        """Plays by rules until the match ends or somebody presses Ctrl+C. Follows the standing orders of this seat, which `defcon orders` changes
        from another window while it plays."""
        tools = self._toolbox()
        board, pilot, reflexes = tools.board, Autopilot(tools, self.arguments.fierceness), Reflexes(tools)
        self._need_match(board)
        port = self.client.port
        if not launcher.sit(port, "defcon autopilot"):
            raise ToolFailure(f"{launcher.sitter(port)} plays at the game client on port {port} already. Two players in one seat give each other's units orders: "
                              "stop that one first, or let it play.")
        try:
            return self._play(tools, board, pilot, reflexes)
        finally:
            launcher.stand_up(port)

    def _play(self, tools: Toolbox, board: Board, pilot: Autopilot, reflexes: Reflexes) -> int:
        given = self._orders()
        if given is not None:
            _known_names(board, given, Doctrine())          # spare=t9 for t2 must not be found out when t2 burns
        replays = next((info.replays for info in launcher.running() if info.port == self.client.port), None)
        # The logbook goes on in the match that runs: an autopilot that is started a second time in it must not begin the match anew in the file
        file, book = self._orders_file(), None if self.arguments.no_logbook else Logbook(self._seat_file("logbook", "jsonl"), replays, _match_mark(board)["match"])
        earlier = given is None and _typed_in_this_match(file, board)
        if earlier:                                         # Whoever typed "hold" before he started us must not see his missiles fly
            try:
                given = Doctrine.load(file)
            except ToolFailure:
                earlier = False
        if given is not None:
            pilot.doctrine = given
        orders = pilot.doctrine
        stamp = self._write_orders(orders, file, board, 0)
        shown = orders                                      # What the file says, as far as we know: what we wrote into it or read from it last
        alive = self._seat_file("autopilot", "alive")
        if not self.out.as_json:
            print(self.out.dim(launcher.as_typed("The autopilot plays. Ctrl+C takes the controls back. Its orders change with: defcon orders NAME=VALUE")))
            if earlier:
                print(self.out.dim(launcher.as_typed("The orders that were given earlier in this match hold. `defcon orders --clear` takes them back.")))
            print(self.out.dim(orders.describe(lambda short: name_of(board, short))))
        if book is not None and given is not None:
            book.order(board, {key: value for key, value in given.to_dict().items() if value != getattr(Doctrine(), key)}, given, "person")

        def tell(began: float, text: str, loud: bool = False, **more: Any) -> None:
            self.out.result({"time": began, "text": text, **more}, f"{self.out.dim(clock(began))} {self.out.bold(text) if loud else text}")

        try:
            while board.refresh().phase == "playing":
                _touch(alive)                               # So that `defcon orders` can say whether anybody follows
                began, before = board.time, stamp           # A step with many orders takes its time, and the board goes on meanwhile
                stamp, new = _orders_if_changed(file, stamp)
                if stamp != before:
                    # Somebody has typed `defcon orders`, with or without a change: the commander is there. If the dead hand has struck in his
                    # place, his own orders are in force again, and what he typed is laid on top of them, not on top of the dead hand's
                    told = pilot.back()
                    pilot.heard = began
                    if isinstance(new, str):
                        self.out.result({"time": began, "trouble": new}, f"{self.out.dim(clock(began))} {new} The earlier orders hold.")
                    typed = {key: value for key, value in new.to_dict().items() if value != getattr(shown, key)} if isinstance(new, Doctrine) else {}
                    if told:
                        mine = pilot.doctrine
                        if book is not None:
                            book.order(board, {key: value for key, value in mine.to_dict().items() if value != getattr(orders, key)}, mine, "person, back", began)
                            book.acts(board, told, mine, began)
                        orders = mine
                        for text in told:
                            tell(began, text, True)
                    wanted = orders.changed(typed) if typed else orders
                    if wanted != orders:
                        changed = {key: value for key, value in wanted.to_dict().items() if value != getattr(orders, key)}
                        pilot.doctrine = orders = wanted
                        if book is not None:
                            book.order(board, changed, orders, "person", began)
                        tell(began, "New orders. " + " ".join(sentences(board, orders, changed).values()), True, orders=orders.to_dict())
                    if isinstance(new, Doctrine):
                        shown = new
                    if shown != orders:                     # The file says what holds: his own orders again, with what he typed
                        stamp, shown = self._write_orders(orders, file, board, stamp), orders
                # In a match that stands still the game refuses every order, and the reflexes count refusals and give up
                done = [*reflexes.run(), *pilot.step()] if board.status.speed != 0 else []
                if pilot.doctrine != orders:                # It gave itself orders: the dead hand has struck. Whoever asks reads what holds now
                    changed = {key: value for key, value in pilot.doctrine.to_dict().items() if value != getattr(orders, key)}
                    orders = pilot.doctrine
                    if _orders_if_changed(file, stamp)[0] == stamp:
                        stamp, shown = self._write_orders(orders, file, board, stamp), orders
                    # Otherwise somebody typed while the strike was being ordered, which takes seconds. His file is not written over: the next
                    # look reads it, he is heard, and the strike is stopped as far as it has not left
                    if book is not None:
                        book.order(board, changed, orders, "dead hand", began)
                for text in done:
                    tell(began, text, text.startswith("DEAD HAND"))
                if book is not None:
                    book.acts(board, done, orders, began)
                time.sleep(0.5)
        finally:
            alive.unlink(missing_ok=True)                   # Also when somebody stops us with Ctrl+C, which is the usual way: nobody follows the orders any more
        return self.status()

    def _write_orders(self, orders: Doctrine, file: Path, board: Board, stamp: int) -> int:
        """Writes the orders into the file of the seat and returns its new stamp. Where nothing can be written (a full disk, a folder that may only
        be read) the autopilot plays on with the orders that it has, says so once, and the old stamp stays."""
        try:
            return _save_orders(orders, file, board)
        except OSError as error:
            if not getattr(self, "_told_of_file", False):
                self._told_of_file = True
                print(self.out.dim(launcher.as_typed(f"The orders cannot be written to {file} ({error.strerror or error}). The autopilot plays by them all the same; "
                                                     "`defcon orders` will not show them.")), file=sys.stderr)
            return stamp

    def _orders(self) -> Doctrine | None:
        """The standing orders that were asked for with --doctrine and --order. None if there were none: the autopilot then plays by its own."""
        a = self.arguments
        if not a.doctrine and not a.order:
            return None
        orders = Doctrine.load(a.doctrine) if a.doctrine else Doctrine.of_fierceness(a.fierceness)
        return orders.changed(_pairs(a.order, "--order "))

    def _seat_file(self, what: str, ending: str) -> Path:
        """Where this package keeps something about the seat at our game client: one file for each client, by its port."""
        return launcher.home() / "seats" / f"{what}-{self.client.port}.{ending}"

    def _orders_file(self) -> Path:
        return Path(self.arguments.file).expanduser() if getattr(self.arguments, "file", None) else self._seat_file("orders", "json")

    def orders(self) -> int:
        """Shows or changes the standing orders of this seat. An autopilot that plays in it follows within a second."""
        a = self.arguments
        if a.words:
            return self._words()
        update = _pairs(a.changes)
        Doctrine().changed(update)                          # A wrong word is answered before the game is asked anything
        file, board, own = self._orders_file(), self._board(), bool(getattr(a, "file", None))
        # The file of the seat may be of another match. What is shown is what an autopilot would begin with
        ours = file.exists() and (own or _typed_in_this_match(file, board))
        before = Doctrine.load(file) if ours else Doctrine()
        after = (Doctrine() if a.clear else before).changed(update)
        gone = _known_names(board, after, before)
        if after != before or not ours and a.changes:
            _save_orders(after, file, board)
        elif ours:
            os.utime(file)                                  # Nothing new, but somebody is there: that stops the clock of the dead hand
        follows = _age(self._seat_file("autopilot", "alive")) < 30
        text = after.describe(lambda short: name_of(board, short))
        if gone:
            text += f"\n{', '.join(gone)}: not on the board any more (destroyed, or not seen again), so nothing is fired there and nothing is spared for it."
        if not follows and not getattr(a, "file", None):
            text += "\n" + self.out.dim("No autopilot plays in this seat now. One that is started in this match takes these orders over: defcon autopilot")
        self.out.result({"orders": after.to_dict(), "file": str(file), "changed": after != before, "autopilot": follows}, text)
        return 0

    def _words(self) -> int:
        """The orders that there are, and what each word makes the autopilot do."""
        if self.out.as_json:
            self.out.data({name: {"about": about, "words": words} for name, (_, about, words) in WORDS.items()})
            return 0
        usual = Doctrine()
        for name, (_, about, words) in WORDS.items():
            print(f"{self.out.bold(name)}  {self.out.dim(about)}")
            for word, meaning in words.items():
                print(f"    {word.ljust(18)} {meaning.removeprefix(f'{word}. ')}{self.out.dim('  (as usual)') if getattr(usual, name) == word else ''}")
        print(f"{self.out.bold('first')}  {self.out.dim('whom and what to hit before everything else, in this order: first=t2,c31')}")
        print(f"{self.out.bold('spare')}  {self.out.dim('whom and what nothing is fired at: spare=t1    An empty value takes the order back: spare=')}")
        print(f"{self.out.bold('turn')}  {self.out.dim('whom we turn on, and when, whatever we have agreed with them: turn=' + chr(34) + 't1 t3 at 30:00' + chr(34) + '    Nobody is told before')}")
        return 0

    def api(self) -> int:
        """Any method of the agent API."""
        params: dict[str, Any] = {}
        for pair in self.arguments.params:
            name, equals, value = pair.partition("=")
            if not equals:
                raise ToolFailure(f"{pair} is not NAME=VALUE. Values are JSON, or text if they are not.")
            try:
                params[name] = json.loads(value)
            except ValueError:
                params[name] = value
        self.out.data(self.client.request(self.arguments.method, params or None))
        return 0

    def doctor(self) -> int:
        """Looks at this computer and says what works. Needs no game client: it tries to start one."""
        from . import doctor

        if self.arguments.mcp:
            config = doctor.mcp_config()
            self.out.result(config, json.dumps(config, indent=2))
            return 0
        findings = doctor.examine(start=not self.arguments.no_start)
        self.out.result([{"mark": finding.mark, "what": finding.what, "advice": finding.advice, **finding.data} for finding in findings], doctor.report(findings))
        return 1 if any(finding.mark == "bad" for finding in findings) else 0

    def replays(self) -> int:
        """The matches that were recorded, and whether a recording still plays the same war. Needs no game client that runs."""
        from . import replays

        a, out = self.arguments, self.out
        if a.action == "verify":
            try:
                verdict = replays.verify(replays.which(a.file, a.folder), a.program, a.data, a.timeout)
            except (replays.NoVerdict, replays.CinemaError) as error:       # 1 would say that the recording is bad
                text = out.paint(error.message, "31") if sys.stderr.isatty() else error.message
                print(json.dumps({"error": {"code": error.code, "message": error.message}}) if out.as_json else text, file=sys.stderr)
                return 2
            out.result(verdict, verdict.text)
            return verdict.code
        places = replays.folders(a.folder)
        found, trouble = replays.find(places)
        others = replays.elsewhere(places)
        if out.as_json:
            out.data({"folders": [str(folder) for folder in places], "replays": [replays.facts(recording) for recording in found], "unreadable": trouble,
                      "elsewhere": others})
            return 0
        width = _terminal_width() - 1 if sys.stdout.isatty() else None      # In a file, or for another program, every match is one line
        for number, folder in enumerate(dict.fromkeys(recording.file.parent for recording in found)):
            print(("\n" if number else "") + out.bold(str(folder)))
            out.table(replays.rows([recording for recording in found if recording.file.parent == folder], width), replays.COLUMNS)
        if not found:
            print(replays.nothing(places, trouble, bool(a.folder)))
        for note in [*(entry.why for entry in trouble), *(map(str, others) if not a.folder else ())]:
            print(out.dim(note))
        return 0

    # -- The headless client

    def client_command(self) -> int:
        a, out = self.arguments, self.out
        if a.action == "start":
            record = None if a.record is None else a.record or str(launcher.home() / "replays")
            extra = ["--port", str(a.match_port)] if a.match_port else []
            info = launcher.start(a.name, a.port, a.program, a.data, extra, eyes=a.eyes, record=record)
            if info.replays:
                from . import replays
                replays.remember(info.replays)
            with GameClient(port=info.port, timeout=5, token=os.environ.get("DEFCON_API_TOKEN")) as client:
                sees = bool(client.status().can_see)
            out.result({**plain(info), "can_see": sees}, f"The client runs, its API is on 127.0.0.1:{info.port} (process {info.pid}, log {info.log}). "
                       + ("It can take pictures (defcon look)." if sees else "It plays without pictures.")
                       + (f" Its matches are recorded in {info.replays}, complete once a match is left." if info.replays else ""))
            return 0
        clients = launcher.running()
        if a.action == "stop":
            chosen = [info for info in clients if a.port in (None, info.port)]
            if a.port is None and len(chosen) > 1 and not a.all:
                raise ToolFailure(f"There are {len(chosen)} clients. Say which with --port, or use --all.")
            stopped, left = [], []
            for info in chosen:
                try:
                    launcher.stop(info, force=a.port is not None)       # Whoever names a client means it. With --all, what somebody plays in is left alone
                    stopped.append(info.port)
                except launcher.InUse as busy:
                    left.append((info.port, busy.message))
            text = f"Stopped {', '.join(map(str, stopped))}." if stopped else "" if left else "No client is running that was started here."
            text += "".join(f"\nLeft alone: {port}. {why} To stop it all the same: defcon client stop --port {port}" for port, why in left)
            out.result({"stopped": stopped, "left": [port for port, _ in left]}, text.strip())
            return 1 if left and not stopped else 0
        if a.action == "log":
            chosen = [info for info in clients if a.port in (None, info.port)]
            if not chosen:
                raise ToolFailure("No client is running that was started here.")
            print(Path(chosen[-1].log).read_text(encoding="utf-8", errors="replace"), end="")
            return 0
        if a.action == "find":
            command = launcher.find_program(a.program)
            game = launcher.find_game()
            out.result({"command": command, "game": game}, " ".join(command) + (f"\nwith eyes: {' '.join(game)} {launcher.NO_WINDOW}" if game else ""))
            return 0
        rows = []
        for info in clients:
            with GameClient(port=info.port, timeout=5, token=os.environ.get("DEFCON_API_TOKEN")) as client:
                rows.append((info, client.status()))
        if out.as_json:
            out.data({"clients": [{**plain(info), "phase": status.phase, "played_by": plain(launcher.sitter(info.port))} for info, status in rows]})
        elif rows:
            out.table([[str(info.port), str(info.pid), status.phase, status.connection.host if status.connection else "", str(launcher.sitter(info.port) or "nobody"),
                        info.log] for info, status in rows], ["port", "process", "phase", "match", "played by", "log"])
        else:
            out.say("No client is running that was started here. Start one with: defcon client start")
        return 0


def _terminal_width() -> int:
    try:
        return os.get_terminal_size().columns
    except OSError:
        return 100


def _number(text: str) -> Any:
    try:
        return int(text)
    except ValueError:
        try:
            return float(text)
        except ValueError:
            return text


def _password(arguments: argparse.Namespace) -> str | None:
    """Passwords come from a prompt or the environment, so that they do not stay in the history of the shell."""
    if arguments.ask_password:
        import getpass
        return getpass.getpass("Password of the match: ")
    return os.environ.get("DEFCON_PASSWORD") or None


# ---------------------------------------------------------------------------------------------------------------------
# Arguments


ORDERS_KEEP = 6 * 3600.0            # Seconds for which orders that were typed without an autopilot wait for one. No match lasts longer
KEPT_EVENTS = 2000                  # What the game keeps of its past


def _pairs(pairs: Sequence[str], option: str = "") -> dict[str, Any]:
    """Orders as they are typed: release=hold first=t1,c31 spare= (an empty value takes a list back)."""
    update: dict[str, Any] = {}
    for pair in pairs:
        name, equals, value = pair.partition("=")
        if not equals:
            raise ToolFailure(f"{option}{pair} is not NAME=VALUE, such as release=when_attacked or first=t1,c31.")
        name = name.strip().lower()
        update[name] = [word for word in re.split(r"[\s,;]+", value) if word] if name in ("first", "spare") else value
    return update


def _known_names(board: Board, orders: Doctrine, before: Doctrine) -> list[str]:
    """Holds the names in `first` and `spare` against the match that runs. A name that these orders bring and that the board does not know is a
    mistake, and it is refused. A name that was in force before and whose target is gone since (a silo that our missiles have destroyed, which
    is what it was named for) must not stand in the way of every later order: these are returned."""
    gone = []
    if board.status.phase in ("playing", "finished"):
        for name in dict.fromkeys([*orders.first, *orders.spare]):
            if name_of(board, name) != name:
                continue
            if name not in before.first and name not in before.spare:
                raise ToolFailure(f"I know nothing called {name}. Use the short names of the report: teams such as t1, cities such as c31, buildings such as e210.")
            gone.append(name)
    return gone


def _save_orders(orders: Doctrine, file: Path, board: Board | None = None) -> int:
    """Writes the orders so that nobody ever reads half of them, and beside them a mark of the match that they were given in. Returns the time stamp of the file."""
    file.parent.mkdir(parents=True, exist_ok=True)
    draft = file.with_name(file.name + ".new")
    orders.save(draft)
    os.replace(draft, file)
    if board is not None:
        mark, earlier = _match_mark(board), _read_mark(file)
        if mark["match"] is None and earlier is not None and _same_match(earlier, mark):
            mark["match"] = earlier.get("match")            # Known since the match was young, and kept while its clock runs on
        try:
            _mark_file(file).write_text(json.dumps(mark) + "\n", encoding="utf-8")
        except OSError:
            pass                                            # Then an autopilot that starts later begins with its own orders, as before
    return file.stat().st_mtime_ns


def _mark_file(file: Path) -> Path:
    return file.with_name(file.name + ".match")


def _now() -> float:
    return datetime.datetime.now(datetime.timezone.utc).timestamp()


def _match_mark(board: Board) -> dict[str, Any]:
    """What tells one match from another: the number of the event with which it began. The game client counts its events for as long as it runs, and
    between two matches its phase is "idle" or "connecting", which is where the board draws the line as well. The number is the same from the lobby
    to the end. `match` is None in a long match: the game keeps 2,000 events, and then the first one is gone."""
    events, last = board.client.events(0, KEPT_EVENTS)
    began = max((event.seq for event in events if event.event == "phase" and event.data.get("phase") in ("idle", "connecting")), default=None)
    return {"match": began, "oldest": events[0].seq if events else 0, "last": last, "time": round(board.time, 1), "written": _now()}


def _read_mark(file: Path) -> dict[str, Any] | None:
    try:
        mark = json.loads(_mark_file(file).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return mark if isinstance(mark, dict) else None


def _same_match(mark: Mapping[str, Any], now: Mapping[str, Any]) -> bool:
    """Whether a mark that was written earlier is of the match that runs now."""
    try:
        age = float(now["written"]) - float(mark["written"])
        if not 0 <= age < ORDERS_KEEP or int(mark["last"]) > int(now["last"]):
            return False                                    # Long ago, or the game client was started anew since and counts from 1 again
        if now["match"] is not None and mark["match"] is not None:
            return bool(mark["match"] == now["match"])
        if mark["match"] is not None and int(now["oldest"]) <= int(mark["match"]):
            return False                                    # The game still keeps that event, and it is not the last of its kind: another match
        # A long match, whose beginning the game has forgotten. Then the clock must have gone on, and no faster than a game can run
        return float(now["time"]) >= float(mark["time"]) - 1 and float(now["time"]) - float(mark["time"]) <= 20 * age + 60
    except (KeyError, TypeError, ValueError):
        return False


def _typed_in_this_match(file: Path, board: Board) -> bool:
    """Whether the orders in the file were given in the match that runs now."""
    mark = _read_mark(file)
    return mark is not None and file.exists() and _same_match(mark, _match_mark(board))


def _touch(file: Path) -> None:
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        file.touch()
    except OSError:
        pass


def _age(file: Path) -> float:
    """Seconds since the file was written. Very many if it is not there."""
    try:
        return _now() - file.stat().st_mtime
    except OSError:
        return 1e9


def _orders_if_changed(file: Path, stamp: int) -> tuple[int, Doctrine | str | None]:
    """The orders in the file if it was written since `stamp`, a sentence if they cannot be read, None if nothing has changed. With the new stamp."""
    try:
        now = file.stat().st_mtime_ns
    except OSError:
        return stamp, None
    if now == stamp:
        return stamp, None
    try:
        return now, Doctrine.load(file)
    except ToolFailure as failure:
        return now, f"The orders in {file} cannot be read: {failure.message}"


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        self.exit(2, f"{self.prog}: {message}\n")

    def _match_arguments_partial(self, actions: Sequence[argparse.Action], arg_strings_pattern: str) -> list[int]:
        """Before Python 3.12.7 and 3.13.1, argparse gives up a word that may be left out when an option comes before it, and then refuses it: the 3 in
        `place silo --near Paris 3`. Later versions keep it open, and so does this."""
        counts = super()._match_arguments_partial(actions, arg_strings_pattern)
        while counts and not counts[-1] and arg_strings_pattern[sum(counts):][:1] == "O":
            counts.pop()
        return counts


def build_parser() -> argparse.ArgumentParser:
    common = _Parser(add_help=False)
    group = common.add_argument_group("for all commands")
    group.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="print JSON for programs")
    group.add_argument("--api", metavar="HOST:PORT", default=argparse.SUPPRESS, help="game client to talk to (default: DEFCON_API, or 127.0.0.1:5030)")
    group.add_argument("--timeout", type=float, metavar="S", default=argparse.SUPPRESS, help="seconds to wait for an answer (default 10, and for `replays verify` as long as the match needs)")
    group.add_argument("--colour", "--color", choices=("auto", "always", "never"), default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    parser = _Parser(prog="defcon", description="Play DEFCON from a shell. Start with: defcon client start. If something does not work: defcon doctor", parents=[common],
                     epilog="Things have short names: c12 is a city, u57 your unit, f2 your fleet, e210 an enemy unit, t0 a team. "
                            "Places can be cities, seas and regions by name, or longitude,latitude.")
    parser.add_argument("--version", action="version", version=f"defcon-ai {__version__}")
    commands = parser.add_subparsers(dest="command", metavar="COMMAND", required=True)

    def add(name: str, help: str, run: Callable[[Commands], int], *aliases: str) -> argparse.ArgumentParser:
        command = commands.add_parser(name, help=help, description=help[0].upper() + help[1:] + ".", parents=[common], aliases=aliases)
        command.set_defaults(run=run)
        return command

    def add_password(command: argparse.ArgumentParser) -> None:
        command.add_argument("--ask-password", action="store_true", help="ask for the password of the match (or set DEFCON_PASSWORD)")

    def add_seat(command: argparse.ArgumentParser) -> None:
        command.add_argument("--name", help="your name in the match")
        command.add_argument("--territory", action="append", default=[], metavar="NAME", help="north_america, south_america, europe, russia, south_asia or africa")
        command.add_argument("--alliance", type=int, choices=range(6), metavar="0-5", help="players with the same number are allies")
        command.add_argument("--ready", action="store_true", help="say that you are ready")

    c = add("client", "find, start and stop the headless game client", Commands.client_command)
    c.add_argument("action", nargs="?", default="list", choices=("list", "start", "stop", "log", "find"))
    c.add_argument("--port", type=int, help="port of its API")
    c.add_argument("--name", help="your name in matches")
    c.add_argument("--program", metavar="PATH", help="defcon-headless to use (or set DEFCON_HEADLESS), with --eyes the game itself (or set DEFCON_GAME)")
    c.add_argument("--eyes", action=argparse.BooleanOptionalAction, help="the game itself without a window, which can take pictures, or the headless "
                   "client, which cannot (default: the first where it is there and can draw)")
    c.add_argument("--data", metavar="DIR", help="folder of the game, with its data folder in it (or set DEFCON_DATA)")
    c.add_argument("--record", nargs="?", const="", metavar="DIR", help="keep a recording of every match in this folder (default: the folder replays of this "
                   "package's home), from which defcon-album draws the match afterwards. Never the folder of the game itself")
    c.add_argument("--match-port", type=int, metavar="N", help="the UDP port at which matches that this client hosts are played (default: 5010, or the next free one)")
    c.add_argument("--all", action="store_true", help="stop all of them, except those that another program plays in")

    c = add("doctor", "look at this computer: what works, what does not, and what to do about it", Commands.doctor)
    c.add_argument("--no-start", action="store_true", help="do not start the game client to try it")
    c.add_argument("--mcp", action="store_true", help="print the entry for the configuration of Claude Desktop or another MCP client, with full paths")

    add("status", "show the match, the time and the scores", Commands.status)
    c = add("host", "open a match on this computer", Commands.host)
    c.add_argument("--game-name", metavar="NAME", help="name of the match")
    c.add_argument("--ai", type=int, default=0, metavar="N", help="number of computer players")
    c.add_argument("--max-teams", type=int, metavar="N")
    c.add_argument("--option", action="append", default=[], metavar="NAME=VALUE", help="a game option from data/gameoptions.txt")
    add_password(c)
    add_seat(c)
    c = add("join", "join a match by address or host name", Commands.join)
    c.add_argument("address", metavar="HOST[:PORT]")
    c.add_argument("--wait", type=float, default=30, metavar="S", help="seconds to try (default 30)")
    add_password(c)
    add_seat(c)
    add_seat(add("lobby", "show the lobby, or change your seat in it", Commands.lobby))
    c = add("ready", "say that you are ready, the match starts when everybody is", Commands.ready)
    c.add_argument("--off", action="store_true", help="take it back")
    c = add("games", "find matches on the local network", Commands.games)
    c.add_argument("--seconds", type=float, default=2.0, help="how long to look")
    add("leave", "leave the match", Commands.leave)
    c = add("speed", "ask for a game speed, the slowest wish counts", Commands.speed)
    c.add_argument("speed", type=int, choices=SPEEDS)

    c = add("map", "draw a map", Commands.map)
    c.add_argument("view", nargs="?", default="world", choices=list(VIEWS), metavar="VIEW", help=", ".join(VIEWS))
    c.add_argument("--width", type=int, default=0, help="characters per line")
    c = add("look", "save a picture of what your seat sees (needs a game client with graphics)", Commands.look)
    c.add_argument("at", nargs="*", metavar="PLACE", help="what to look at: a city, a sea, u57, or longitude,latitude (default: your territory)")
    c.add_argument("--out", "-o", default="defcon.png", metavar="FILE", help='where to write the PNG, "-" for standard output (default defcon.png)')
    c.add_argument("--view", choices=("map", "globe"), default=eyes.VIEW, help="the flat map (default), or the globe")
    c.add_argument("--zoom", type=float, default=1.0, help="1 is the whole earth, up to 20")
    c.add_argument("--size", metavar="WxH", help="pixels, at most 2048 each (default: 1456x728 for the map, 1280x800 for the globe)")
    c.add_argument("--layer", action="append", choices=eyes.LAYERS, help="what to draw on top, can be given several times (default: orders)")
    c.add_argument("--no-marks", action="store_true", help="leave out the ids and the grid")
    c.add_argument("--interface", action="store_true", help="with the clock, the score and the messages")
    c = add("units", "list your units and fleets", Commands.units)
    c.add_argument("type", nargs="?", choices=("silo", "radar", "airbase", "battleship", "carrier", "sub", "fighter", "bomber"))
    c.add_argument("--idle", action="store_true", help="only those that wait for orders")
    c = add("enemies", "list the enemy units that you know of", Commands.enemies)
    c.add_argument("type", nargs="?")
    c = add("cities", "list cities and who is left", Commands.cities)
    c.add_argument("team", nargs="?", help='"me", a team such as t0, or its name')
    c = add("targets", "show what one unit can do and its best targets", Commands.targets)
    c.add_argument("unit", help='such as u57, or "silo" for the first one')
    c.add_argument("--state", help="targets for this state")
    c.add_argument("--limit", type=int, default=10)
    add("report", "print the situation the way language models get it", Commands.report)

    c = add("place", "place buildings or a fleet (DEFCON 5 and 4)", Commands.place)
    c.add_argument("what", choices=("silo", "radar", "airbase", "fleet"))
    c.add_argument("count", nargs="?", type=int, default=1)
    c.add_argument("--near", metavar="PLACE", help="without it the game picks good spots")
    c.add_argument("--ships", metavar="LIST", help="for fleets: battleship,carrier,sub (1 to 6)")
    c = add("strike", "launch nuclear missiles (DEFCON 1)", Commands.launch, "launch")
    c.add_argument("targets", nargs="+", metavar="TARGET", help='cities, enemy buildings, whole teams: Moscow, c31, e210, t1, "silos of t1". c31*5 asks for five hits there')
    c.add_argument("--count", type=int, metavar="N", help="hits per target (default: what destroys it, 2 for a city or an airbase, 5 for a silo, 1 for a radar)")
    c.add_argument("--missiles", type=int, metavar="N", help="instead of --count: so many missiles in all, each where it kills most")
    c.add_argument("--from", dest="unit", metavar="UNITS", help='fire from these: u57, f3, "2 silos"')
    # The words of the tool itself, so that the two cannot drift apart again: mirv and doomsday were missing here
    c.add_argument("--weapons", choices=tuple(parameters(Toolbox.strike)["properties"]["weapons"]["enum"]), default="auto",
                   help="mirv: the 10 extra missiles of every submarine, each of which splits over ten cities. doomsday: the 10 extra ones of every silo. "
                        "subs, silos, bombers: their ordinary missiles. auto (default): MIRVs where one covers several targets, then submarines, then silos")
    c.add_argument("--all-out", action="store_true", help="do not keep half of the silos in defence")
    c = add("order", "give other orders to units", Commands.order)
    c.add_argument("units", nargs="+", metavar="UNITS", help='u57, f3, "all silos"')
    c.add_argument("action", choices=("set_state", "attack", "move", "land", "cancel"))
    c.add_argument("--state", help="new state: launch, defend, fighters, bombers, ...")
    c.add_argument("--target", help="what to attack, or where to land")
    c.add_argument("--to", metavar="PLACE", help="where to go, or where to send aircraft")
    c.add_argument("--count", type=int, default=1, metavar="N", help="shots or aircraft per unit")
    c.add_argument("--early-nukes", action="store_true", help=argparse.SUPPRESS)
    c = add("move", "move a fleet or an aircraft", Commands.move)
    c.add_argument("unit", help="f3 or u91")
    c.add_argument("to", nargs="+", metavar="PLACE", help='"Norwegian Sea", or longitude,latitude')
    c = add("chat", "say something to the other players", Commands.chat)
    c.add_argument("text", nargs="+")
    c.add_argument("--to", default="all", help='"all", "allies" or a team')
    c = add("diplomacy", "ceasefires, radar sharing, alliances and votes", Commands.diplomacy)
    c.add_argument("action", choices=("ceasefire", "end_ceasefire", "share_radar", "stop_sharing_radar", "propose_alliance", "leave_alliance", "propose_kick", "vote_yes", "vote_no"))
    c.add_argument("team", nargs="?")
    c.add_argument("--vote", type=int)

    c = add("watch", "print events as they happen", Commands.watch)
    c.add_argument("--only", nargs="+", choices=EVENT_NAMES, metavar="EVENT", help=", ".join(EVENT_NAMES))
    c.add_argument("--history", type=int, default=0, metavar="N", help="start with the last N events")
    c.add_argument("--follow", action="store_true", help="go on after the end of the match")
    c = add("wait", "wait for game time or an event", Commands.wait)
    c.add_argument("seconds", nargs="?", type=float, help="game seconds")
    c.add_argument("--until", nargs="+", choices=EVENT_NAMES, metavar="EVENT")
    c.add_argument("--timeout-real", type=float, default=300, metavar="S", help="real seconds (default 300)")
    c = add("autopilot", "let the built-in rules play for you", Commands.autopilot)
    c.add_argument("--fierceness", type=float, default=0.5, help="0 waits to be attacked, 1 strikes at once")
    c.add_argument("--doctrine", metavar="FILE", help="standing orders from a JSON file, such as {\"release\": \"when_attacked\", \"first\": [\"t1\"]}")
    c.add_argument("--order", action="append", default=[], metavar="NAME=VALUE", help="one standing order, can be given several times: release, first, spare, aim, "
                   "mirv, doomsday, silos, submarines, fleets, fighters, bombers, ending. A wrong word is answered with the right ones")
    c.add_argument("--no-logbook", action="store_true", help="do not write down the orders and what the rules did under them")

    c = add("orders", "show or change the standing orders that the autopilot of this seat plays by", Commands.orders)
    c.add_argument("changes", nargs="*", metavar="NAME=VALUE", help="what to change, such as release=when_attacked first=t2,c31 silos=all_out. Nothing: show the orders")
    c.add_argument("--clear", action="store_true", help="back to what the rules think best, before the changes that are named")
    c.add_argument("--words", action="store_true", help="list the orders that there are and what each word makes the autopilot do")
    c.add_argument("--file", metavar="FILE", help="the file with the orders (default: the one of this seat, which `defcon autopilot` follows)")
    c = add("replays", "list the matches that were recorded, or play a recording again and compare", Commands.replays)
    own = r" (%APPDATA%\Defcon Globe\replays)" if os.name == "nt" else ""
    where = "\n".join(["", "",
                       "A game client that can take pictures records every match that it plays, the",
                       "headless one only after: defcon client start --record",
                       "The files are in",
                       f"    {launcher.home() / 'replays'}",
                       "or in the folder that --record DIR has named, or DEFCON_REPLAYS for a client",
                       "that can take pictures. The list looks into all of them.",
                       f"What you play yourself, in the window of the game, is in its own war archive{own}.",
                       "If there are matches in it, the list says so at its end. --folder shows them."])
    c.description, c.formatter_class = f"{c.description}{where}", argparse.RawDescriptionHelpFormatter
    c.add_argument("--folder", metavar="DIR", help="look only into this folder")        # The list is what it shows when nothing else is said
    actions = c.add_subparsers(dest="action", metavar="ACTION")
    c.set_defaults(action="list")
    c = actions.add_parser("list", parents=[common], help="every recorded match with its date, players, scores, winner and file, the latest first (default)",
                           description=f"List the matches that were recorded, the latest first.{where}", formatter_class=argparse.RawDescriptionHelpFormatter)
    c.add_argument("--folder", metavar="DIR", default=argparse.SUPPRESS, help="look only into this folder")
    c = actions.add_parser("verify", parents=[common], help="whether a recording is whole and still plays the same war in this version of the game",
                           description="Has defcon-headless play a recorded match again. Exit codes: 0 it is the same war to the last tick, 1 it is damaged, stops on "
                                       "the way or becomes another war, 2 that cannot be found out, and the text says why, 3 there is no defcon-headless. "
                                       "The program gets a minute, and a second for every 20 ticks of the match, or as long as --timeout says.")
    c.add_argument("file", metavar="FILE", help="a recording of the game (.dcrec): its path, or only its name if `defcon replays list` shows it")
    c.add_argument("--program", metavar="PATH", help="defcon-headless to use (or set DEFCON_HEADLESS)")
    c.add_argument("--data", metavar="DIR", help="folder of the game, with its data folder in it (or set DEFCON_DATA)")
    c = add("api", "call any method of the agent API", Commands.api)
    c.add_argument("method")
    c.add_argument("params", nargs="*", metavar="NAME=JSON")
    return parser


def _protect_positions(words: Iterable[str]) -> list[str]:
    """argparse takes "-21,44.5" for an option. A blank in front keeps it from that."""
    return [f" {word}" if re.match(r"-\d[\d.]*[,\s]", word) else word for word in words]


def main(words: Sequence[str] | None = None) -> int:
    launcher.take_every_letter()
    parser = build_parser()
    arguments = parser.parse_args(_protect_positions(sys.argv[1:] if words is None else words))
    for name, default in (("json", False), ("api", None), ("timeout", None), ("colour", "auto")):
        if not hasattr(arguments, name):
            setattr(arguments, name, default)
    printer = Printer(arguments.json, arguments.colour)
    commands = Commands(arguments, printer)
    try:
        return int(arguments.run(commands))
    except DefconError as error:
        code = 3 if isinstance(error, NotReachable) else 1
        if printer.as_json:
            print(json.dumps({"error": {"code": error.code, "message": error.message}}), file=sys.stderr)
        else:
            message = launcher.as_typed(error.message)
            print(printer.paint(message, "31") if sys.stderr.isatty() else message, file=sys.stderr)
            if isinstance(error, ApiError) and error.code == "unauthorised":
                print("Set DEFCON_API_TOKEN to the token of the client.", file=sys.stderr)
        return code
    except ValueError as error:                             # Such as a wrong --api
        print(error, file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print(file=sys.stderr)
        return 130
    except BrokenPipeError:                                 # defcon watch | head
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0
    finally:
        commands.close()


if __name__ == "__main__":
    sys.exit(main())
