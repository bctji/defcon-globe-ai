"""What a player can do, a level above the agent API: a few actions with sensible defaults and short answers.

The MCP server, the autonomous player and the command line all use these. Docstrings and `Doc` notes are what language models read.
"""

from __future__ import annotations

import re
import time
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Annotated, Any, Callable, Iterable, Literal, Sequence

from . import geo
from .board import Board, missiles_left, reaches, ref
from .errors import ApiError
from .eyes import Eyes, text_map
from .models import AIRCRAFT, Fleet, Unit, UnitState
from .places import describe, region_name
from .report import Reporter, millions, plural, reach_text, seconds
from .resolver import Aim, Resolver, seas_near
from .tooling import Doc, Outcome, ToolFailure

NUCLEAR_STATES = {"silo": ("launch", "doomsday"), "sub": ("launch", "mirv")}
CHAT_LIMIT = 128                # What fits into the chat line of the game
BOMBER_REACH = 25.0             # From where a bomber fires its missile

Order = tuple[str, dict[str, Any]]


def who(units: Iterable[Unit]) -> str:
    """Short names of units: "u57, u58"."""
    return ", ".join(ref("u", unit.id) for unit in units)


def _claimed(unit: Unit) -> int | None:
    """Orders that wait minus what is in stock. A shot lowers both by one, so this only changes with new orders. None if there is no stock to count."""
    if unit.type in ("silo", "sub"):
        return unit.queue - (unit.nukes or 0) if unit.state == "launch" else None
    if unit.type in ("airbase", "carrier") and unit.state in ("fighters", "bombers"):
        return unit.queue - ((unit.fighters if unit.state == "fighters" else unit.bombers) or 0)
    return None


def where(things: Iterable[Unit | Fleet], kind: str) -> str:
    """Short names with positions."""
    return ", ".join(f"{ref(kind, thing.id)} {describe(thing.lon, thing.lat)}" for thing in things)


@dataclass
class Launcher:
    """Something that can fire missiles, while a strike is being planned."""

    unit: Unit
    state: str
    free: int                   # Missiles that no order has claimed yet
    ready_in: float
    reload: float
    range: float | None
    switches: bool              # Has to change its state first

    def time_to(self, aim: Aim) -> float:
        """Seconds until a missile that is ordered now comes down."""
        arc = geo.distance(self.unit.lon, self.unit.lat, aim.lon, aim.lat)
        if self.state == "bombers":
            return self.ready_in + max(0.0, arc - BOMBER_REACH) / geo.BOMBER_SPEED + geo.nuke_time(min(arc, BOMBER_REACH))
        return self.ready_in + geo.nuke_time(arc)


class Toolbox:
    """`allow_early_nukes`: some states of silos and submarines may fire before DEFCON 1 in this version of the game. Nobody wants
    to play against that, so it is off unless somebody asks for it."""

    def __init__(self, board: Board, reporter: Reporter | None = None, allow_early_nukes: bool = False, confirm_for: float = 3.0) -> None:
        self.board = board
        self.client = board.client
        self.reporter = reporter or Reporter(board)
        self.resolver = Resolver(board)
        self.eyes = Eyes(board)
        self.pictures = True                        # False for whoever cannot see: `look` answers with a map of letters then
        self.allow_early_nukes = allow_early_nukes
        self.confirm_for = confirm_for
        self.touched: dict[int, float] = {}         # Units that got orders, and when (game time). Reflexes leave them alone for a while

    # -----------------------------------------------------------------------------------------------------------------
    # Common

    def _look(self) -> None:
        self.board.refresh()
        if self.board.status.phase != "playing":
            raise ToolFailure({"idle": "You are not in a match.", "lobby": "The match has not started yet.",
                               "finished": "The match is over."}.get(self.board.status.phase, f"Not possible in phase {self.board.status.phase}."))

    def _confirm(self, condition: Callable[[], bool]) -> bool:
        """Orders take effect when the server sends them back. Waits until the game shows it."""
        give_up = time.monotonic() + self.confirm_for
        while True:
            self.board.refresh()
            if condition():
                return True
            if time.monotonic() > give_up:
                return False
            time.sleep(0.05)

    def _touch(self, units: Sequence[Unit]) -> None:
        for unit in units:
            self.touched[unit.id] = self.board.time

    def _spare_friends(self, aim: Aim) -> None:
        if aim.team is not None and (aim.team == self.board.me or self.board.is_ally(aim.team)):
            owner = "you" if aim.team == self.board.me else "your ally"
            raise ToolFailure(f"{aim.label} belongs to {owner}.")

    def _refuse_early_nukes(self, unit_type: str, state: str) -> None:
        defcon = self.board.state.defcon
        if defcon > 1 and state in NUCLEAR_STATES.get(unit_type, ()) and not self.allow_early_nukes:
            raise ToolFailure(f"House rule: no nuclear launches before DEFCON 1. It is DEFCON {defcon}.")

    def _set_state(self, units: Sequence[Unit], state: str) -> tuple[list[Unit], Counter[str]]:
        """Brings units into a state. Returns those that are in it now, and why others are not."""
        problems: Counter[str] = Counter()
        waiting = []
        for unit in units:
            if unit.state != state:
                try:
                    self._refuse_early_nukes(unit.type, state)
                    self.client.set_state(unit.id, state)
                    waiting.append(unit.id)
                except (ApiError, ToolFailure) as error:
                    problems[error.message] += 1
        if waiting:
            self._confirm(lambda: all(unit is None or unit.state == state for unit in map(self.board.unit, waiting)))
        done = [unit for unit in (self.board.unit(unit.id) for unit in units) if unit and unit.state == state]
        silent = len(units) - len(done) - sum(problems.values())
        if silent > 0:
            problems["the game has not confirmed the new state yet, look again in a moment"] += silent
        self._touch(units)
        return done, problems

    def _give(self, orders: Sequence[Order]) -> tuple[int, Counter[str]]:
        """Sends orders. Returns how many were accepted and why others were not."""
        problems: Counter[str] = Counter()
        for error in self.client.batch(orders):
            if error:
                problems[error.message or error.code] += 1
        return len(orders) - sum(problems.values()), problems

    def _attack_with(self, shots: Sequence[tuple[Unit, Aim]]) -> tuple[Counter[str], Counter[str]]:
        """Gives attack orders and waits until the game shows them, so that nobody hands out the same missile twice.

        Returns how many orders were accepted for each target, and why others were not.
        """
        accepted: Counter[str] = Counter()
        problems: Counter[str] = Counter()
        added: Counter[int] = Counter()
        before = {unit.id: _claimed(unit) for unit, _ in shots}
        for (unit, aim), error in zip(shots, self.client.batch([("attack", {"id": unit.id, **aim.params()}) for unit, aim in shots])):
            if error:
                problems[error.message or error.code] += 1
            else:
                accepted[aim.label] += 1
                added[unit.id] += 1
        counted = [id for id in added if before[id] is not None]

        def visible() -> bool:
            now = {id: self.board.unit(id) for id in counted}
            return all(unit is None or (_claimed(unit) or 0) >= (before[id] or 0) + added[id] for id, unit in now.items())

        self._confirm(visible)
        self._touch([unit for unit, _ in shots])
        return accepted, problems

    @staticmethod
    def _complaints(problems: Counter[str]) -> str:
        return " ".join(("Refused: " if number == 1 else f"Refused {number} times: ") + message for message, number in problems.items())

    def _answer(self, done: str, problems: Counter[str]) -> Outcome:
        if not done and problems:
            raise ToolFailure(self._complaints(problems))
        return Outcome(" ".join(filter(None, [done, self._complaints(problems)])), trouble=bool(problems))

    # -----------------------------------------------------------------------------------------------------------------
    # Looking

    def situation(self, full: Annotated[bool, Doc("true for everything, false for what is new since the last report")] = False) -> Outcome:
        """Reports the situation: time and DEFCON, scores, incoming missiles with time to impact, your forces, known enemies, best targets, events, chat.

        Without `full` you get only what changed since your last report. Things have short names that all tools understand: c12 is a city, u57 your
        unit, f2 your fleet, e210 an enemy unit, t0 a team.
        """
        status = self.board.refresh()
        if status.phase not in ("playing", "finished"):
            raise ToolFailure(f"There is no match running, the phase is {status.phase}.")
        if full:
            return Outcome(self.reporter.briefing() + "\n\n" + self.reporter.full())
        return Outcome(self.reporter.changes())

    def options(
        self,
        unit: Annotated[str, Doc('One of your units, such as "u57"')],
        state: Annotated[str | None, Doc("Show the targets for this state instead of the present one")] = None,
        limit: Annotated[int, Doc("How many targets to list", 1, 40)] = 10,
    ) -> Outcome:
        """Tells what one unit can do: its states with range, times and stock, and its best targets with the game's own odds and flight times.

        Use it before you give a kind of unit its first order, or when an order was refused.
        """
        self._look()
        chosen = self.resolver.units([unit])[0]
        details = self.client.unit(chosen.id)
        lines = [f"{ref('u', details.id)} {details.type} at {describe(details.lon, details.lat)}, state {details.state}"
                 + (f", busy for {seconds(details.busy_for)}" if details.busy_for > 0 else ", ready") + (f", {details.queue} orders waiting" if details.queue else "")]
        for option in details.states:
            stock = "no limit" if option.left < 0 else f"{option.left} left"
            times = f"ready {seconds(option.prepare)} after switching, then every {seconds(option.reload)}"
            allowed = "" if option.allowed else f" - NOT NOW: {option.reason or 'not allowed'}"
            lines.append(f"  state {option.name}: {stock}, reaches {reach_text(option.range)}, {times}{allowed}")
        wanted = state or details.state
        try:
            targets = self.client.targets(details.id, wanted, limit)
        except ApiError as error:
            return Outcome("\n".join([*lines, f"Targets in state {wanted}: {error.message}"]), trouble=True)
        lines.append(f"Best targets in state {wanted}:" if targets else f"No targets in state {wanted}.")
        for target in targets:
            what = f"{target.name} {millions(target.population or 0)}" if target.type == "city" else f"{target.type} at {region_name(target.lon, target.lat)}"
            coming = f", {target.incoming} on the way" if target.incoming else ""
            lines.append(f"  {ref('e', target.id)} {what} of t{target.team}: {target.distance:.0f} degrees, {target.flight_time:.0f} s, {target.odds:.0f}% to hit{coming}")
        return Outcome("\n".join(lines))

    def look(
        self,
        at: Annotated[str | None, Doc('What to look at: a city, region or sea by name, something by its short name such as "u57" or "e210", or '
                                      '"longitude,latitude". Without it: your own territory')] = None,
        zoom: Annotated[float, Doc("1 shows the whole earth, 3 a continent, 8 a country", 1, 20)] = 1,
        view: Annotated[Literal["map", "globe"], Doc("map: the flat map, with all of the world in one picture. globe: the earth as a sphere, as the "
                                                     "players see it, which is truer near the poles")] = "map",
        layers: Annotated[list[Literal["radar", "orders", "nukes", "people", "territory"]] | None,
                          Doc("What to draw on top, like the buttons at the bottom of the game's screen. Without it: orders")] = None,
    ) -> Outcome:
        """Shows the map as a picture: your units and fleets with their names (u57, f2), enemies on your radar and where you last saw them (e210), cities
        (c4), missiles in flight, and a grid of longitude and latitude. Zoom in where it is crowded: from zoom 3 on every ship has its name.

        Use it for what a list cannot tell: gaps in your radar cover, which way fleets are heading, where an attack comes from. It shows what your seat
        sees and nothing more. If you cannot see pictures, or the game runs without graphics, you get the map as lines of letters instead.
        """
        status = self.board.refresh()
        if status.phase not in ("playing", "finished"):
            raise ToolFailure(f"There is no match running, the phase is {status.phase}.")
        lon, lat = self.resolver.place(at)[1:] if at else (None, None)
        if self.pictures:
            picture = self.eyes.look(lon, lat, zoom, view, layers)
            if picture:
                return Outcome(self.eyes.caption(picture), pictures=[picture])
        if lon is None:
            lon, lat = geo.middle([(city.lon, city.lat) for city in self.board.my_cities()] or [(0.0, 0.0)])
        why = f"{self.eyes.blind} Here is the map as text.\n" if self.pictures and self.eyes.blind else ""
        return Outcome(why + text_map(self.board, lon, lat, zoom))

    # -----------------------------------------------------------------------------------------------------------------
    # Building up

    def place(
        self,
        what: Annotated[Literal["silo", "radar", "airbase", "fleet"], Doc("What to place")],
        count: Annotated[int, Doc("How many. For fleets: how many of the same kind", 1, 40)] = 1,
        near: Annotated[str | None, Doc('Where, roughly: a city, a region or sea by name ("Norwegian Sea"), or "longitude,latitude". '
                                        'Several places take turns: "c16; c15; c14". Without it the game picks good spots that protect your cities')] = None,
        ships: Annotated[list[Literal["battleship", "carrier", "sub"]] | None, Doc("Only for fleets, and needed there: the 1 to 6 ships of one fleet")] = None,
    ) -> Outcome:
        """Places buildings on your land or fleets in your sea area. Only possible at DEFCON 5 and 4, whatever is not placed by DEFCON 3 is lost.

        The game looks for legal spots close to `near`: buildings need 5 degrees between them. Place everything in one go, with one call per kind.
        """
        self._look()
        spots: Sequence[tuple[float, float] | None] = self.resolver.places(near) if near else [None]
        if what == "fleet":
            return self._place_fleets(count, spots, ships or [])
        if ships:
            raise ToolFailure("ships is only for fleets.")
        return self._place_buildings(what, count, spots)

    def _left_to_place(self) -> dict[str, int]:
        me = self.board.state.me
        return me.units_left if me else {}

    def _remaining(self) -> str:
        left = ", ".join(f"{count} {type}" for type, count in self._left_to_place().items() if count)
        return f"Still to place: {left}." if left else "Everything is placed."

    def _place_buildings(self, what: str, count: int, spots: Sequence[tuple[float, float] | None]) -> Outcome:
        stock = self._left_to_place().get(what, 0)
        if not stock:
            raise ToolFailure(f"You have no {what} left to place. {self._remaining()}")
        before = {unit.id for unit in self.board.units(what)}
        goal, placed = min(count, stock), 0
        problems: Counter[str] = Counter()
        shares = Counter(index % len(spots) for index in range(goal))       # How many of them go to each of the places
        for index, share in shares.items():
            near, wanted = spots[index], placed + share
            for _ in range(5):
                free = self.client.suggest_placement(what, wanted - placed, near)
                if not free:
                    problems["there is no legal spot left" + (" near there" if near else "")] += 1
                    break
                accepted, trouble = self._give([("place", {"type": what, "lon": spot.lon, "lat": spot.lat}) for spot in free])
                if not accepted:
                    problems += trouble
                    break
                expected = placed + accepted
                self._confirm(lambda: stock - self._left_to_place().get(what, 0) >= expected)       # noqa: B023 - used at once
                placed = stock - self._left_to_place().get(what, 0)
                if placed >= wanted:
                    break
            else:
                problems += trouble
        def fresh() -> list[Unit]:
            return [unit for unit in self.board.units(what) if unit.id not in before]

        self._confirm(lambda: len(fresh()) >= placed)       # The game counts them down a moment before it shows them
        new = fresh()
        self._touch(new)
        done = f"Placed {len(new)} {what}: {where(new, 'u')}. {self._remaining()}" if new else f"Placed {placed} {what}. {self._remaining()}" if placed else ""
        if placed < goal:
            return self._answer(done, problems or Counter({"the game has not confirmed everything yet": 1}))
        short = f" You had only {stock}." if count > stock else ""
        return Outcome(done + short)

    def _place_fleets(self, count: int, spots: Sequence[tuple[float, float] | None], ships: Sequence[str]) -> Outcome:
        if not any(self._left_to_place().get(type) for type in ("battleship", "carrier", "sub")):
            raise ToolFailure(f"You have no ships left to place. {self._remaining()}")
        if not 1 <= len(ships) <= 6:
            raise ToolFailure('Say which 1 to 6 ships a fleet has, for example ships=["battleship","battleship","carrier"].')
        need = Counter(ships)
        placed: list[int] = []
        problems: Counter[str] = Counter()
        for index in range(count):
            near = spots[index % len(spots)]
            left = self._left_to_place()
            short = [f"{left.get(type, 0)} {type}" for type, number in need.items() if left.get(type, 0) < number]
            if short:
                problems[f"not enough ships, you have only {', '.join(short)} left"] += 1
                break
            fleet = None
            reason = "there is no free spot in your sea area" + (" near there" if near else "")
            for spot in self.client.suggest_placement(ships[0], 12, near):
                if spot.max_ships is not None and spot.max_ships < len(ships):
                    reason = f"there is only room for {plural(spot.max_ships, 'ship')} together"
                    continue
                try:
                    fleet = self.client.place_fleet(ships, spot.lon, spot.lat)
                    break
                except ApiError as error:
                    if error.code != "invalid_position":
                        raise
                    reason = error.message
            if fleet is None:
                problems[reason] += 1
                break
            self._confirm(lambda: self.board.fleet(fleet) is not None)
            placed.append(fleet)
        fleets = [fleet for fleet in map(self.board.fleet, placed) if fleet]
        what = ", ".join(f"{number} {type}" for type, number in need.items())
        done = f"Placed {plural(len(fleets), 'fleet')} of {what}: {where(fleets, 'f')}. {self._remaining()}" if fleets else ""
        return self._answer(done, problems)

    # -----------------------------------------------------------------------------------------------------------------
    # Nuclear strikes

    def strike(
        self,
        targets: Annotated[list[str], Doc('What to hit: cities or enemy buildings, by short name or city name, for example ["c31", "e210", "Moscow"]')],
        missiles_each: Annotated[int, Doc("Missiles per target. Every direct hit kills half of the people who are left, silos need several hits", 1, 10)] = 2,
        weapons: Annotated[Literal["auto", "silos", "subs", "bombers"], Doc("auto: submarines first, then silos")] = "auto",
        units: Annotated[list[str] | None, Doc('Fire only from these units, for example ["u57", "f3"]')] = None,
        all_out: Annotated[bool, Doc("true: use every silo if needed. Otherwise half of your silos keep defending, because a silo that launches cannot shoot "
                                     "down missiles")] = False,
    ) -> Outcome:
        """Launches nuclear missiles at cities or buildings. Needs DEFCON 1.

        Picks the units that hit soonest, switches them to launch mode and queues the shots. Everybody sees where silos and submarines launch from. Switching a
        silo back to defence takes minutes of game time, so strike with purpose: many missiles at once get through, single ones are shot down.
        """
        self._look()
        if self.board.state.defcon > 1:
            raise ToolFailure(f"Nuclear weapons need DEFCON 1, it is DEFCON {self.board.state.defcon}. Next change in {seconds(self.board.status.next_defcon_in)}.")
        aims, notes = self._strike_targets(targets)
        launchers = self._launchers(weapons, units, all_out)
        if not launchers:
            if weapons in ("auto", "silos") and not all_out and any(missiles_left(silo) for silo in self.board.units("silo")):
                raise ToolFailure("No unit can launch: everything that is left keeps defending. Use all_out=true to use it.")
            bombers = sum(max(0, min(base.bombers or 0, base.nukes or 0) - base.queue) for base in self.board.units("airbase", "carrier"))
            raise ToolFailure("No unit can launch: there are no missiles left of that kind." + (
                f' {plural(bombers, "bomber")} with nuclear missiles are still on the ground: use weapons="bombers" for targets within their reach.'
                if bombers and weapons != "bombers" else ""))
        plan = self._allocate(aims, missiles_each, launchers)
        shots: dict[int, list[Aim]] = defaultdict(list)
        for launcher, aim, _ in plan:
            shots[launcher.unit.id].append(aim)

        problems: Counter[str] = Counter()
        fired: Counter[str] = Counter()
        by_state: dict[str, list[Launcher]] = defaultdict(list)
        for launcher in launchers:
            if launcher.unit.id in shots:
                by_state[launcher.state].append(launcher)
        for state, group in by_state.items():
            ready, trouble = self._set_state([launcher.unit for launcher in group], state)
            accepted, refused = self._attack_with([(unit, aim) for unit in ready for aim in shots[unit.id]])
            problems += trouble + refused
            fired += accepted
        if not fired:
            raise ToolFailure(self._complaints(problems) or "Nothing was launched.")

        first = {aim.label: min(when for _, other, when in plan if other == aim) for aim in aims if any(other == aim for _, other, _ in plan)}
        hits = ", ".join(f"{label} {number} (first in {first.get(label, 0):.0f} s)" for label, number in fired.items())
        shooters = [launcher.unit for launcher in launchers if launcher.unit.id in shots]
        text = f"{plural(sum(fired.values()), 'missile')} ordered from {who(shooters)}: {hits}."
        wanted = len(aims) * missiles_each
        if sum(fired.values()) < wanted and not problems:
            held_back = weapons in ("auto", "silos") and not all_out and units is None and any(silo.state == "defend" and silo.nukes for silo in self.board.units("silo"))
            notes.append(f"You wanted {wanted}, but no more missiles were free" + (" without taking more silos out of defence (all_out=true would)." if held_back else "."))
        defending = sum(1 for silo in self.board.units("silo") if silo.state == "defend")
        notes.append(f"{defending} of {len(self.board.units('silo'))} silos defend.")
        return Outcome(" ".join([text, *notes, self._complaints(problems)]).strip(), trouble=bool(problems))

    def _strike_targets(self, names: Sequence[str]) -> tuple[list[Aim], list[str]]:
        aims: list[Aim] = []
        notes: list[str] = []
        for name in dict.fromkeys(part.strip() for name in names for part in name.split(",") if part.strip()):
            aim = self.resolver.target(name)
            self._spare_friends(aim)
            if aim.type not in ("city", "silo", "radar", "airbase"):
                raise ToolFailure(f"{aim.label} moves, a missile would miss it. Attack it with ships, submarines or aircraft (tool order).")
            city = self.board.city(aim.id) if aim.id is not None else None
            if city and city.population < 50000:
                notes.append(f"{aim.label} has nobody left and was skipped.")
            else:
                aims.append(aim)
        if not aims:
            raise ToolFailure(" ".join(notes) or "Name at least one target.")
        return aims, notes

    def _launchers(self, weapons: str, names: Sequence[str] | None, all_out: bool) -> list[Launcher]:
        board = self.board
        chosen = self.resolver.units(names) if names else board.state.units
        found: list[Launcher] = []
        for unit in chosen:
            state = "launch" if unit.type in ("silo", "sub") else "bombers" if unit.type in ("airbase", "carrier") else ""
            kind = {"silo": "silos", "sub": "subs"}.get(unit.type, "bombers")
            if not state or names is None and weapons not in ("auto", kind) or names is None and weapons == "auto" and kind == "bombers":
                continue
            mode = board.mode(unit.type, state) or UnitState(name=state, prepare=35, reload=30)
            free = missiles_left(unit) if state == "launch" else max(0, min(unit.bombers or 0, unit.nukes or 0) - unit.queue)
            if free <= 0:
                continue
            armed = unit.state == state
            ready = unit.busy_for + unit.queue * mode.reload if armed else mode.prepare
            found.append(Launcher(unit, state, free, ready, mode.reload, mode.range, not armed))
        if names is None:                           # Whoever names the units means it
            silos = [launcher for launcher in found if launcher.unit.type == "silo"]
            every = len(board.units("silo"))
            armed_now = sum(1 for silo in board.units("silo") if silo.state != "defend")
            may_switch = len(silos) if all_out else max(0, every // 2 - armed_now)
            switching = sorted((launcher for launcher in silos if launcher.switches), key=lambda launcher: -launcher.free)
            barred = {launcher.unit.id for launcher in switching[may_switch:]}
            found = [launcher for launcher in found if launcher.unit.id not in barred]
        return found

    @staticmethod
    def _allocate(aims: Sequence[Aim], missiles_each: int, launchers: list[Launcher]) -> list[tuple[Launcher, Aim, float]]:
        """Gives every missile to the launcher that hits soonest. Units that would have to switch first wait until others are busy for a while."""
        plan: list[tuple[Launcher, Aim, float]] = []
        used: set[int] = set()
        for _ in range(missiles_each):
            for aim in aims:
                able = [launcher for launcher in launchers
                        if launcher.free > 0 and reaches(launcher.range, geo.distance(launcher.unit.lon, launcher.unit.lat, aim.lon, aim.lat))]
                if not able:
                    continue

                def cost(launcher: Launcher) -> float:
                    fresh = launcher.switches and launcher.unit.id not in used
                    return launcher.time_to(aim) + (120.0 if fresh and launcher.unit.type == "silo" else 0.0)

                best = min(able, key=cost)
                plan.append((best, aim, best.time_to(aim)))
                used.add(best.unit.id)
                best.free -= 1
                best.ready_in += best.reload
        return plan

    # -----------------------------------------------------------------------------------------------------------------
    # Everything else that units do

    def order(
        self,
        units: Annotated[list[str], Doc('Your units or fleets: ["u57", "f3"], ["all silos"], ["idle airbases"]')],
        action: Annotated[Literal["set_state", "attack", "move", "land", "cancel"], Doc(
            "set_state: switch to `state`. attack: fire at `target`, or launch aircraft to `to`. move: sail or fly to `to`. land: aircraft return to a base. "
            "cancel: forget waiting orders")],
        state: Annotated[str | None, Doc("silo: launch, defend. airbase: fighters, bombers. carrier: fighters, bombers, antisub. sub: passive, active, launch, mirv. bomber: naval, "
                                         "launch. With attack: switch to this state first")] = None,
        target: Annotated[str | None, Doc('What to attack or where to land: "e230", "c31"')] = None,
        to: Annotated[str | None, Doc('Where to go or to send aircraft: a city, region or sea by name, or "longitude,latitude"')] = None,
        count: Annotated[int, Doc("attack: how many aircraft or shots per unit", 1, 10)] = 1,
    ) -> Outcome:
        """Gives an order to units or whole fleets: change state, sail, send fighters to scout, attack ships and aircraft, land.

        Scouting shows you where the enemy's silos are: order(units=["u70"], action="attack", state="fighters", to="Moscow"). Use strike for nuclear missiles from silos
        and submarines.
        """
        self._look()
        if action == "move":
            return self._move(units, to or target)
        chosen = self.resolver.units(units)
        if action == "set_state":
            if not state:
                raise ToolFailure("Say which state.")
            return self._change_state(chosen, state)
        if action == "land":
            return self._land(chosen, target or to)
        if action == "cancel":
            accepted, problems = self._give([("clear_orders", {"id": unit.id}) for unit in chosen])
            self._touch(chosen)
            return self._answer(f"{accepted} units forgot their waiting orders." if accepted else "", problems)
        return self._attack(chosen, state, target, to, count)

    def _change_state(self, units: Sequence[Unit], state: str) -> Outcome:
        able = [unit for unit in units if any(mode.name == state for mode in self.board.modes(unit.type)) or not self.board.modes(unit.type)]
        if not able:
            kinds = sorted({unit.type for unit in units})
            raise ToolFailure(" ".join(f"A {kind} has the states {', '.join(mode.name for mode in self.board.modes(kind))}." for kind in kinds))
        done, problems = self._set_state(able, state)
        text = ""
        if done:
            wait = max(unit.busy_for for unit in done)
            text = f"{who(done)} in state {state}" + (f", ready in {seconds(wait)}." if wait > 0 else ".")
        return self._answer(text, problems)

    def _move(self, names: Sequence[str], goal: str | None) -> Outcome:
        if not goal:
            raise ToolFailure("Say where to go with `to`.")
        name, lon, lat = self.resolver.place(goal)
        units = self.resolver.units(names)
        fleets = list(dict.fromkeys(unit.fleet for unit in units if unit.fleet is not None))
        planes = [unit for unit in units if unit.type in AIRCRAFT]
        if not fleets and not planes:
            raise ToolFailure("Only fleets and aircraft in the air can move.")
        problems: Counter[str] = Counter()
        done = []
        for id in fleets:
            check = self.client.can_move_fleet(id, lon, lat)
            if not check.get("ok"):
                problems[f"{ref('f', id)} cannot go there. {check.get('reason') or ''} Seas near there: {seas_near(lon, lat)}."] += 1
                continue
            try:
                self.client.move_fleet(id, lon, lat)
                there = describe(lon, lat) if name in describe(lon, lat) else f"{name} ({describe(lon, lat)})"
                done.append(f"{ref('f', id)} sails to {there}, {seconds(check.get('eta'))}")
            except ApiError as error:
                problems[error.message] += 1
        for plane in planes:
            try:
                self.client.move(plane.id, lon, lat)
                done.append(f"{ref('u', plane.id)} flies to {name}")
            except ApiError as error:
                problems[f"{ref('u', plane.id)}: {error.message}"] += 1
        self._touch(units)
        return self._answer("; ".join(done) + "." if done else "", problems)

    def _land(self, units: Sequence[Unit], home: str | None) -> Outcome:
        planes = [unit for unit in units if unit.type in AIRCRAFT]
        if not planes:
            raise ToolFailure("Only aircraft in the air can land.")
        base = self.resolver.units([home])[0] if home else None
        problems: Counter[str] = Counter()
        done = []
        for plane in planes:
            landed = self.land_somewhere(plane, base)
            if isinstance(landed, Unit):
                done.append(f"{ref('u', plane.id)} lands at {ref('u', landed.id)}")
            else:
                problems[landed] += 1
        self._touch(planes)
        return self._answer("; ".join(done) + "." if done else "", problems)

    def land_somewhere(self, plane: Unit, base: Unit | None = None) -> Unit | str:
        """Sends an aircraft home. Returns the base, or why it did not work."""
        bases = [base] if base else self.landing_pads(plane)
        reason = "there is no airbase or carrier with room"
        for pad in bases:
            try:
                self.client.land(plane.id, pad.id)
                return pad
            except ApiError as error:
                reason = error.message
        return reason

    def landing_pads(self, plane: Unit) -> list[Unit]:
        """Own airbases and carriers that have room, nearest first."""
        room = {"airbase": (10, 10), "carrier": (5, 2)}
        slot = AIRCRAFT.index(plane.type)
        pads = [pad for pad in self.board.units("airbase", "carrier") if ((pad.fighters, pad.bombers)[slot] or 0) < room[pad.type][slot]]
        return sorted(pads, key=lambda pad: geo.distance(plane.lon, plane.lat, pad.lon, pad.lat))

    def _attack(self, units: Sequence[Unit], state: str | None, target: str | None, to: str | None, count: int) -> Outcome:
        if not target and not to:
            raise ToolFailure("Say what to attack with `target`, or where to send aircraft with `to`.")
        if target:
            aim = self.resolver.target(target)
            self._spare_friends(aim)
        else:
            name, lon, lat = self.resolver.place(str(to))
            aim = Aim(None, None, "place", lon, lat, name)
        problems: Counter[str] = Counter()
        ready = list(units)
        if state:
            ready, problems = self._set_state([unit for unit in units if not self.board.modes(unit.type) or any(mode.name == state for mode in self.board.modes(unit.type))], state)
        for unit in ready:
            self._refuse_early_nukes(unit.type, unit.state)
        accepted, refused = self._attack_with([(unit, aim) for unit in ready for _ in range(count)])
        return self._answer(f"{plural(sum(accepted.values()), 'attack order')} on {aim.label} for {who(ready)}." if accepted else "", problems + refused)

    # -----------------------------------------------------------------------------------------------------------------
    # Other players

    def diplomacy(
        self,
        action: Annotated[Literal["ceasefire", "end_ceasefire", "share_radar", "stop_sharing_radar", "propose_alliance", "leave_alliance", "propose_kick", "vote_yes",
                                  "vote_no"], Doc("What to do")],
        team: Annotated[str | None, Doc('The other team, such as "t0"')] = None,
        vote: Annotated[int | None, Doc("Number of the open vote, for vote_yes and vote_no")] = None,
    ) -> Outcome:
        """Deals with other teams: ceasefire, radar sharing, joining or leaving an alliance, voting.

        A ceasefire only stops your own units, the other side has to agree in the same way. Allies win and lose separately, and may betray you.
        """
        self._look()
        if action.startswith("vote"):
            open_votes = [int(entry["vote"]) for entry in self.board.state.votes if entry.get("vote") is not None]
            if vote is None and len(open_votes) == 1:
                vote = open_votes[0]
            if vote is None:
                raise ToolFailure(f"Say which vote. Open votes: {', '.join(map(str, open_votes)) or 'none'}.")
            self.client.vote(vote, action.removeprefix("vote_"))
            return Outcome(f"You voted {action.removeprefix('vote_')} in vote {vote}.")
        if action == "leave_alliance":
            self.client.propose("leave")
            return Outcome("You asked to leave the alliance.")
        if not team:
            raise ToolFailure("Say which team.")
        other = self.resolver.team(team)
        if action in ("ceasefire", "end_ceasefire"):
            self.client.ceasefire(other, action == "ceasefire")
        elif action in ("share_radar", "stop_sharing_radar"):
            self.client.share_radar(other, action == "share_radar")
        else:
            self.client.propose("join" if action == "propose_alliance" else "kick", other)
        return Outcome(f"Done: {action.replace('_', ' ')} with t{other} {self.board.team_name(other)}.")

    def chat(
        self,
        text: Annotated[str, Doc("One or two short sentences, plain text")],
        to: Annotated[str, Doc('"all", "allies", or a team such as "t0" for a private message')] = "all",
    ) -> Outcome:
        """Says something to the other players in the game's chat: to everybody, to your allies, or to one team in private.

        Use it to negotiate, to threaten, to bluff, and to answer when somebody talks to you. Lines are short in this game: long ones are split, and
        what does not fit into three lines is dropped.
        """
        channel: str | int = {"all": "public", "public": "public", "allies": "alliance", "alliance": "alliance"}.get(to.strip().lower(), "")
        if channel == "":
            if self.board.status.phase in ("playing", "finished"):
                self.board.refresh()
            channel = self.resolver.team(to)
        parts = tidy_chat(text)
        if not parts:
            raise ToolFailure("There is nothing left to say after removing what the game cannot show.")
        for part in parts:
            self.client.chat(part, channel)
        return Outcome(f"Said to {to}: {' '.join(parts)}")

    def set_speed(self, speed: Annotated[int, Doc("0 paused, 1, 5, 10 or 20", 0, 20)]) -> Outcome:
        """Asks for a game speed. The match runs at the slowest speed that any human or program asks for.

        Ask for a slower one when things happen faster than you can answer them, and for a faster one when nothing happens. If humans play, the speed is theirs
        to choose.
        """
        self.client.set_speed(speed)
        time.sleep(0.2)
        status = self.board.refresh()
        slower = [f"{self.board.team_name(int(team))} wants {wish:g}x" for team, wish in status.speed_requests.items() if wish < speed and int(team) != self.board.me]
        return Outcome(f"You asked for {speed}x. The match runs at {status.speed:g}x." + (f" {', '.join(slower)}." if slower and status.speed < speed else ""))


def tidy_chat(text: str, limit: int = CHAT_LIMIT, most: int = 3) -> list[str]:
    """Splits a message into lines that the game can show.

    Percent signs are spelled out: the chat window of the original game uses messages as format strings, so that "50% sure" can crash the
    other players. A leading slash would be a command.
    """
    text = text.replace("%", " percent")
    text = "".join({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-", "\u2026": "..."}.get(letter, letter) for letter in text)
    text = "".join(letter for letter in unicodedata.normalize("NFKC", text) if letter.isspace() or "\x20" <= letter <= "\xff" and letter.isprintable())
    text = re.sub(r"\s+", " ", text).strip().lstrip("/").strip()
    parts: list[str] = []
    while text and len(parts) < most:
        if len(text) <= limit:
            parts.append(text)
            break
        cut = max(text.rfind(mark, 0, limit) + 1 for mark in (". ", "! ", "? ", ", ")) if len(parts) < most - 1 else 0
        if cut < limit // 3:
            cut = text.rfind(" ", 0, limit)
        cut = cut if cut > 0 else limit
        parts.append(text[:cut].strip())
        text = text[cut:].strip()
    return parts
