"""What a player can do, a level above the agent API: a few actions with sensible defaults and short answers.

The MCP server, the autonomous player and the command line all use these. Docstrings and `Doc` notes are what language models read.
"""

from __future__ import annotations

import base64
import math
import re
import time
import unicodedata
from collections import Counter, deque
from typing import Annotated, Any, Callable, Iterable, Literal, NamedTuple, Sequence

from . import geo, ground
from .arsenal import EXTRA, HITS_NEEDED, WARHEADS, Magazine, spread
from .board import Board, parse_ref, reaches, ref
from .camera import Camera, Cannot
from .client import MAX_BATCH, GameClient
from .errors import ApiError, DefconError
from .eyes import Eyes, text_map
from .models import AIRCRAFT, BUILDINGS, SHIPS, City, Enemy, Event, Fleet, Picture, Seat, Team, Unit, UnitDetails, UnitState
from .places import CLOSED_SEAS, SEAS, describe, parse_position, region_name
from .report import Reporter, clock, millions, plural, quote, read_chat, reach_text, seconds
from .resolver import Aim, Resolver, Wish, around, by_distance
from .gunnery import BLAST, MISSILE_REACH, Blast, Launcher, Plan, Shot
from .tooling import Doc, Outcome, ToolFailure

NUCLEAR_STATES = {"silo": ("launch", "doomsday"), "sub": ("launch", "mirv")}
CHAT_LIMIT = 120                # Letters of one line. The game splits longer ones wherever that is
BOMBER_REACH = MISSILE_REACH    # From where a bomber fires its missile
NOBODY_LEFT = 50000             # Fewer people than this are not worth a missile
MIRV_PAYS = 4                   # So many of the hits that are wanted make one MIRV better than single missiles
AIRCRAFT_OF = {"fighters": "fighter", "bombers": "bomber"}     # What a base launches in each state
FUEL = {"fighter": 45.0, "bomber": 150.0}       # How far they fly in all, in degrees. The game says it only of those in the air: `unit` gives 65 for the fighters of an airbase
SPEED = {"fighter": geo.FIGHTER_SPEED, "bomber": geo.BOMBER_SPEED}
MOST_NAMED = 15                 # Cities that a tool lists by name
MOST_SUGGESTIONS = 20           # What the game gives at once
BETWEEN_BUILDINGS = 5.05        # Degrees that the game wants between two of them. It says 5, takes orders for exactly that, and then drops them
ROOM_FOR_BUILDINGS = 5.0        # How far from where it was wanted a building may go without asking, in degrees
ROOM_FOR_FLEETS = 9.0           # The same for fleets, when they are placed and when they sail
NOT_THERE = 1.5                 # From how far on the tools say that something is not where it was wanted
STEPS = {4: 360.0, 3: 480.0, 2: 600.0}                 # Seconds that a DEFCON level lasts
ROOM = {"airbase": (10, 10), "carrier": (5, 2)}         # For fighters and bombers
CROWDED = "Buildings keep 5 degrees between them."
CROWDED_SEA = "Fleets keep away from each other."
BETWEEN_FLEETS = 8.0            # Degrees between two fleets of ours: a formation is six wide, and one missile sinks every ship within two degrees
MOST_TRIES = 80                 # How many points we try for one fleet
DETOUR = 1.3                    # So many times the straight way, and we look for a better one
BLAST_OF_A_NUKE = 2.0           # Degrees within which a hit hurts
WORTH_A_QUESTION = 3e5          # So many of our own people may die of a strike before we ask whether it was meant so
LAST_MINUTE = 60.0              # Before DEFCON 1: submarines and silos may get ready for it
CROWDING = (BETWEEN_FLEETS, 6.0, 4.0)       # What we make do with when there is no more room
FAR = 40.0                      # An aircraft in the air that is farther from its goal than this is left alone, unless it was named itself
TOO_NEAR = 5.0                  # Between fleets: nearer than this, ships of both can be hit by one missile
MOST_QUESTIONS = 250            # That one order asks the game about places. Each takes five thousandths of a second, and the reflexes wait meanwhile
WEAPONS = {                     # The units that have each of them, and the state in which they fire it
    "mirv": {"sub": "mirv"}, "subs": {"sub": "launch"}, "doomsday": {"silo": "doomsday"}, "silos": {"silo": "launch"},
    "bombers": {"airbase": "bombers", "carrier": "bombers", "bomber": "launch"}}

ABOUT_STATES = {                # What the numbers of a state do not tell
    ("silo", "defend"): ". Shoots at missiles and aircraft, one shot in four hits",
    ("silo", "doomsday"): ". Extra missiles, the same as the others, but out within seconds",
    ("sub", "mirv"): f". Extra missiles, each splits half-way into {WARHEADS} warheads for the cities around its target",
    ("sub", "passive"): ". Hidden", ("sub", "active"): ". Sonar: finds ships and submarines, and is found",
    ("carrier", "antisub"): ". Depth charges",
}

Order = tuple[str, dict[str, Any]]


def who(units: Iterable[Unit]) -> str:
    """Short names of units: "u57, u58"."""
    return ", ".join(ref("u", unit.id) for unit in units)


# The game speaks to programmers. This is what a player has no use for, and what things are called here
_JARGON = ((r"\b(silo|sub|airbase|carrier|battleship|fighter|bomber|radar) (\d+)\b", r"\1 u\2"),
           (r" Try suggest_placement\.| Your units are in 'units' in state\.| See (?:'[a-z]+'(?: and '[a-z]+')? in (?:state|status)|me\.units_left in state)(?:, or targets)?\.", ""),
           (r", see (?:targets|speed_requests in status)", ""),
           (r"Ship \d+ would be at lon -?[\d.]+, lat -?[\d.]+: ", ""),
           # It says so and does not do so. A missile that was ordered after the ceasefire hit Moscow, and the ceasefire was in force before and after it (engine, runs/tools/after/truce.txt)
           (r"You have a cease ?fire with this team\. Your order breaks it\.", "You have a ceasefire with this team. The order is carried out all the same, and the ceasefire stays: your other units go on "
            "holding their fire."),
           (r"Use move to look for it at lon (-?[\d.]+), lat (-?[\d.]+)\.", r'Send ships or aircraft to "\1,\2" to look for it.'))


def plain(message: str) -> str:
    """A message of the game in the words of the tools."""
    for pattern, words in _JARGON:
        message = re.sub(pattern, words, message, flags=re.IGNORECASE)
    early = re.search(r"that is in (\d+) seconds\. This one would arrive in (\d+) seconds", message)       # A bomber that is sent before DEFCON 1
    if early and "can be ordered now" not in message:       # Nine orders in a row were refused, because the target was as near as the last ones
        left = int(early[1])
        message += f" Only what is at least {MISSILE_REACH + left * geo.BOMBER_SPEED:.0f} degrees away can be ordered now. For this one, send it in {left - int(early[2])} s."
    if "do not see that sub" in message:
        message += " Submarines in state active and carriers in state antisub look for it, and attack it by themselves when they find it."
    return message


class Remarks:
    """What a tool has to tell besides what it did: why orders were refused, and what the game said about others. Everything only once."""

    def __init__(self) -> None:
        self.notes: list[str] = []
        self._refused: dict[str, tuple[str, list[str]]] = {}       # By the reason without its numbers: as it was given first, and for whom

    def note(self, text: str) -> None:
        if text and text not in self.notes:
            self.notes.append(text)

    def refuse(self, reason: str, whom: str = "") -> None:
        words = plain(reason)
        # Different numbers do not make another reason, but c2 is another city than c3, and 44N 39E another place than 64N 31E. Whose unit it was stands in `whom`
        self._refused.setdefault(re.sub(r"\bu\d+\b|(?<![A-Za-z\d.])\d+(?:\.\d+)?(?![\dNSEW])", "#", words), (words, []))[1].append(whom)

    @property
    def refusals(self) -> str:
        return " ".join(self._tell(words, list(dict.fromkeys(filter(None, whom))), len(whom)) for words, whom in self._refused.values())

    @staticmethod
    def _tell(words: str, whom: list[str], times: int) -> str:
        if len(whom) > 1:
            return f"Refused for {', '.join(whom[:6])}{f' and {len(whom) - 6} more' if len(whom) > 6 else ''}: {words}"
        return ("Refused: " if times == 1 else f"Refused {times} times: ") + words


def _astray(far: float, wish: Wish | None, why: str, remarks: Remarks) -> str:
    """Says that something is not where it was wanted, and why. That our own things stand there is said once for all."""
    if wish is None or wish.towards or far < NOT_THERE:
        return ""
    if why in (CROWDED, CROWDED_SEA):
        remarks.note(why)
        why = ""
    return f" ({far:.0f} degrees from {wish.label}{'. ' if why else ''}{why.rstrip('.')})"


def _apart(lon: float, lat: float, others: Iterable[tuple[float, float]]) -> float:
    """Degrees to the nearest of these places."""
    return min((geo.distance(lon, lat, *other) for other in others), default=180.0)


class _Water:
    """Where fleets fit around one place, for all that are sent there with one order. The game is asked about each point once for every size of fleet, and not without end."""

    def __init__(self, client: GameClient, name: str, lon: float, lat: float, reach: float, literal: bool) -> None:
        """`literal`: somebody gave the position in numbers, and means it. Fleets that are sent to a sea by its name keep apart from each other."""
        self.client, self.name, self.lon, self.lat, self.reach, self.literal = client, name, lon, lat, reach, literal
        self.taken: list[tuple[str, float, float]] = []             # Where our other fleets are, or are going
        self.why = ""                                               # Why ships do not fit there
        self.seas = ""                                              # Where they could go instead
        self.close: list[str] = []                                  # Pairs of fleets that will be near each other
        self._spots = list(around(lon, lat, reach))
        self._fits: dict[tuple[int, int], bool] = {}
        self._ways: dict[tuple[int, float, float], dict[str, Any]] = {}
        self._asked = 0

    def spot_for(self, fleet: Fleet) -> tuple[float, float, float] | None:
        """The nearest point where the fleet fits, with the distance: not among our other ships, as long as there is room beside them."""
        others = [(lon, lat) for _, lon, lat in self.taken]
        for gap in (0.0,) if self.literal else CROWDING:
            for index, (far, lon, lat) in enumerate(self._spots):
                if (self.literal or _apart(lon, lat, others) >= gap) and self._fit(fleet, index):
                    return far, lon, lat
        return None

    def _fit(self, fleet: Fleet, index: int) -> bool:
        key = (len(fleet.units), index)
        if key not in self._fits:
            if self._asked >= MOST_QUESTIONS:
                return False
            self._asked += 1
            _, lon, lat = self._spots[index]
            answer = self.client.can_move_fleet(fleet.id, lon, lat)
            self._fits[key], self._ways[fleet.id, lon, lat] = bool(answer.get("ok")), answer
            if index == 0 and not answer.get("ok"):
                self.why = plain(str(answer.get("reason") or "")).rstrip(".")
        return self._fits[key]

    def way(self, fleet: Fleet, lon: float, lat: float) -> dict[str, Any]:
        """How far it is for this fleet, and how long it takes."""
        return self._ways.get((fleet.id, lon, lat)) or self.client.can_move_fleet(fleet.id, lon, lat)

    def fits_there(self, fleet: Fleet) -> bool:
        """Whether there would be room at the place itself, if nobody else was there."""
        return self._fit(fleet, 0)

    def fits_anywhere(self, fleet: Fleet) -> bool:
        return any(fits for (size, _), fits in self._fits.items() if size == len(fleet.units))


class Flight(NamedTuple):
    """The way of an aircraft from its base to a target, in degrees."""

    plane: str
    way: float
    fuel: float
    returns: bool


def a(word: str) -> str:
    return f"{'an' if word[0] in 'aeiou' else 'a'} {word}"


def where(things: Iterable[Unit | Fleet], kind: str) -> str:
    """Short names with positions."""
    return ", ".join(f"{ref(kind, thing.id)} {describe(thing.lon, thing.lat, getattr(thing, 'type', 'fleet'))}" for thing in things)


class Toolbox:
    """`allow_early_nukes`: some states of silos and submarines may fire before DEFCON 1 in this version of the game. Nobody wants
    to play against that, so it is off unless somebody asks for it."""

    def __init__(self, board: Board, reporter: Reporter | None = None, allow_early_nukes: bool = False, confirm_for: float = 3.0) -> None:
        self.board = board
        self.client = board.client
        self.reporter = reporter or Reporter(board)
        self.resolver = Resolver(board)
        self.said: list[tuple[float, float, str, str]] = []     # What we have said in the chat: when, after which event, to whom, and the words. The game does not tell us to whom it went
        self._warned: dict[int, float] = {}         # Teams: when we said that a ceasefire would destroy our missiles in the air
        self._spared: dict[int, float] = {}         # Targets beside something of ours: when we left them out and said why
        self.eyes = Eyes(board)
        self.camera = Camera(board, self.resolver)
        self.pictures = True                        # False for whoever cannot see: `look` answers with a map of letters then
        self.allow_early_nukes = allow_early_nukes
        self.confirm_for = confirm_for
        self.touched: dict[int, float] = {}         # Units that got orders, and when (game time). Reflexes leave them alone for a while
        self._homeward: dict[int, int] = {}         # Aircraft that we have sent to a base, until the game says so itself
        self._ways: dict[int, list[Wish]] = {}      # Fleets that sail to several places, one after the other: where they are going, and the places after that
        self._unplaced: dict[str, int] = {}         # What was still to be placed when we looked last. The game forgets it when DEFCON 3 begins
        self._given: dict[int, deque[Aim]] = {}     # What each unit was told to fire at, the latest last. The game says only how many of its orders wait
        self._ruled: set[int] = set()               # Units that got their last orders to fire from the rules, and not through a tool
        self.truces: dict[int, bool] = {}           # Teams with whom we have set a ceasefire, and whether the game has shown it since
        self.on_chat: Callable[[str, str], None] | None = None      # Is told what was said and to whom. The game tells nobody what he has said himself

    # -----------------------------------------------------------------------------------------------------------------
    # Common

    def _look(self) -> None:
        phase = self.board.refresh().phase
        if phase != "playing":
            raise ToolFailure({"idle": "You are not in a match.", "lobby": "The match has not started yet.",
                               "finished": "The match is over."}.get(phase, f"Not possible in phase {phase}."))

    def shown(self, condition: Callable[[], bool]) -> bool:
        """Waits a moment for the game to show what was ordered."""
        return self._confirm(condition)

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
            raise ToolFailure(f"{aim.label} belongs to {owner}." + ("" if owner == "you" else " Leave the alliance first if you mean it (diplomacy)."))

    def _spare_ourselves(self, aim: Aim) -> None:
        """A missile at a bare position hits whatever is there, also what is ours. Nobody means that. (Ships of ours are another matter, see `_cost`.)"""
        ours: list[City | Unit] = [*self.board.units(*BUILDINGS), *(city for city in self.board.state.cities if city.team == self.board.me or self.board.is_ally(city.team))]
        for thing in ours:
            if geo.distance(aim.lon, aim.lat, thing.lon, thing.lat) <= BLAST_OF_A_NUKE:
                raise ToolFailure(f"{aim.label} is beside {f'{thing.name}, a city of yours or of your ally' if isinstance(thing, City) else f'your own {thing.type} u{thing.id}'}, and a missile hits everything within "
                                  "two degrees.")

    def _cost(self, aim: Aim, hits: int) -> tuple[float, str]:
        """What so many hits there do to ourselves, because a hit hurts everything within two degrees: how many of our people they kill, and the sentence for it. Units of ours count, too:
        infinitely many people, so that somebody has to say it twice. Nothing if nothing of ours is near."""
        dead, parts = 0.0, []
        for city in self.board.state.cities:
            far = geo.distance(aim.lon, aim.lat, city.lon, city.lat)
            if far < BLAST_OF_A_NUKE and city.population >= NOBODY_LEFT and (city.team == self.board.me or self.board.is_ally(city.team)):
                kills = city.population * (1.0 - (1.0 - 0.5 * (1.0 - far / BLAST_OF_A_NUKE)) ** hits)          # Half of the people right below, and nobody two degrees away
                dead += kills
                parts.append(f"{ref('c', city.id)} {city.name} ({far:.1f} degrees, about {millions(kills)} dead)")
        for unit in self.board.units(*BUILDINGS, *SHIPS):
            if (far := geo.distance(aim.lon, aim.lat, unit.lon, unit.lat)) < BLAST_OF_A_NUKE:
                dead, fleet = math.inf, f" of {ref('f', unit.fleet)}" if unit.fleet is not None else ""
                parts.append(f"{ref('u', unit.id)} {unit.type}{fleet} ({far:.1f} degrees)")
        return dead, f"{aim.label} is within two degrees of your own {', '.join(parts)}" if parts else ""

    def _refuse_early_nukes(self, unit_type: str, state: str, prepare: bool = False) -> None:
        """`prepare`: only to be ready when DEFCON 1 begins. Nothing flies before."""
        defcon, soon = self.board.state.defcon, self.board.status.next_defcon_in
        if prepare and defcon == 2 and soon is not None and soon <= LAST_MINUTE:
            return
        if defcon > 1 and state in NUCLEAR_STATES.get(unit_type, ()) and not self.allow_early_nukes:
            raise ToolFailure(f"No nuclear weapons before DEFCON 1, and it is DEFCON {defcon}."
                              + (" The game itself would let these fly from the first minute on. The tools do not, because that is no match any more." if state in EXTRA.values() else ""))

    def _send(self, orders: Sequence[Order]) -> list[dict[str, Any] | ApiError]:
        """Gives orders. For each what the game says to it, or why it refused."""
        answers: list[dict[str, Any] | ApiError] = []
        for start in range(0, len(orders), MAX_BATCH):
            part = [{"method": method, "params": params} for method, params in orders[start:start + MAX_BATCH]]
            results = (self.client.request("batch", {"orders": part}) or {}).get("results") or []
            for index in range(len(part)):
                result: dict[str, Any] = results[index] if index < len(results) else {"error": "The game gave no answer to this order."}
                error = result.get("error")
                if error:
                    details = error if isinstance(error, dict) else {"message": error}
                    answers.append(ApiError(str(details.get("message") or details.get("code")), str(details.get("code") or "internal")))
                else:
                    answers.append(result.get("result") or {})
        return answers

    def _give(self, orders: Sequence[Order], remarks: Remarks) -> int:
        """Sends orders of any kind. Returns how many were accepted."""
        accepted = 0
        for (_, params), answer in zip(orders, self._send(orders)):
            if isinstance(answer, ApiError):
                remarks.refuse(answer.message, ref("u", params["id"]) if "id" in params else "")
            else:
                accepted += 1
                remarks.note(plain(answer.get("warning") or ""))
        return accepted

    def _set_state(self, units: Sequence[Unit], state: str, remarks: Remarks) -> list[Unit]:
        """Brings units into a state. Returns those that are in it now."""
        changed = []
        for unit in units:
            if unit.state != state:
                try:
                    self._refuse_early_nukes(unit.type, state, prepare=True)
                    self.client.set_state(unit.id, state)
                    changed.append(unit)
                except (ApiError, ToolFailure) as error:
                    remarks.refuse(error.message, ref("u", unit.id))
        if changed:
            self._confirm(lambda: all(now is None or now.state == state for now in (self.board.unit(unit.id) for unit in changed)))
        done = [now for now in (self.board.unit(unit.id) for unit in units) if now and now.state == state]
        for unit in changed:
            if not any(now.id == unit.id for now in done):
                remarks.refuse("the game has not confirmed the new state yet, look again in a moment", ref("u", unit.id))
        for whose, forgotten in (("What the rules had ordered there is dropped with it", [unit for unit in changed if unit.queue and unit.id in self._ruled]),
                                 ("With its state a unit loses the orders that wait", [unit for unit in changed if unit.queue and unit.id not in self._ruled])):
            if forgotten:
                remarks.note(f"{whose}: {', '.join(f'u{unit.id} {unit.queue}' for unit in forgotten)}.")
        risen = [unit for unit in changed if unit.type == "sub" and state in NUCLEAR_STATES["sub"] and unit.state not in NUCLEAR_STATES["sub"]]
        if risen:
            fleets = " and ".join(ref("f", id) for id in sorted({unit.fleet for unit in risen if unit.fleet is not None}))
            several = " and " in fleets
            remarks.note(f"{who(risen)} came up: radar can see {'it' if len(risen) == 1 else 'them'} now, and {fleets or 'their fleet'} {'have' if several else 'has'} stopped. If {'they are' if several else 'it is'} told to sail on, "
                         "the submarines dive and fire no more.")
        self._touch([unit for unit in units if unit in changed or any(now.id == unit.id for now in done)])       # A refused order takes nobody away from the rules
        return done

    def _free(self, unit: Unit) -> int | None:
        """Missiles or aircraft that no order has claimed, for the state that the unit is in. None if it does not count any.

        Only new orders change this: a shot takes one off the stock and one off what waits."""
        if unit.type in EXTRA:
            magazine = self.board.magazine(unit)
            return {"launch": magazine.launch, EXTRA[unit.type]: magazine.extra}.get(unit.state)
        if unit.type in ("airbase", "carrier") and unit.state in ("fighters", "bombers"):
            return ((unit.fighters if unit.state == "fighters" else unit.bombers) or 0) - unit.queue
        return None

    def _fire(self, shots: Sequence[tuple[Unit, Aim]], remarks: Remarks) -> list[dict[str, Any] | None]:
        """Gives attack orders and waits until the game shows them, so that nobody hands out the same missile twice.

        For each what the game says to it, None if it was refused."""
        free = {unit.id: self._free(unit) for unit, _ in shots}
        added: Counter[int] = Counter()
        answers: list[dict[str, Any] | None] = []
        several = len({aim.label for _, aim in shots}) > 1
        self._ruled -= set(free)
        for (unit, aim), answer in zip(shots, self._send([("attack", {"id": unit.id, **aim.params()}) for unit, aim in shots])):
            if isinstance(answer, ApiError):
                remarks.refuse(answer.message, ref("u", unit.id) + (f" at {aim.label}" if several else ""))
                answers.append(None)
            else:
                remarks.note(plain(answer.get("warning") or ""))
                added[unit.id] += 1
                self._given.setdefault(unit.id, deque(maxlen=50)).append(aim)
                answers.append(answer)

        def visible() -> bool:
            for id, number in added.items():
                before, unit = free[id], self.board.unit(id)
                now = self._free(unit) if unit and before is not None else None
                if before is not None and now is not None and now > max(0, before - number):
                    return False
            return True

        self._confirm(visible)
        self._touch([unit for (unit, _), answer in zip(shots, answers) if answer is not None])
        return answers

    def waiting(self, unit: Unit) -> list[Aim]:
        """What the orders are aimed at that a unit has not carried out yet, as far as they were given or told here."""
        return list(self._given.get(unit.id, ()))[-unit.queue:] if unit.queue else []

    def gave(self, unit: int, target: int, lon: float, lat: float) -> None:
        """The rules plan a salvo as a whole and order it past `strike` (autopilot.py), and say here what they have ordered. Without that `options` took the targets of a salvo that was
        long over for those of the next one: somebody believed that his silos would fire at the dead once more, and cancelled what the rules had aimed well."""
        try:
            aim = self.resolver.target(str(target)) if target >= 0 else self.resolver.at(lon, lat, geo.format_position(lon, lat))
        except ToolFailure:                         # It has just been destroyed
            aim = self.resolver.at(lon, lat, geo.format_position(lon, lat))
        self._given.setdefault(unit, deque(maxlen=50)).append(aim)
        self._ruled.add(unit)

    @staticmethod
    def _answer(done: str, remarks: Remarks) -> Outcome:
        """What the model hears. A refusal if nothing was done."""
        if not done and remarks.refusals:
            raise ToolFailure(" ".join([*remarks.notes, remarks.refusals]))
        return Outcome(" ".join(filter(None, [done, *remarks.notes, remarks.refusals])), trouble=bool(remarks.refusals))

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
            return Outcome("\n\n".join(filter(None, [self.reporter.briefing(), self.waters(), self.reporter.full()])))
        return Outcome(self.reporter.changes())

    def result(self) -> str:
        """How a match has ended: who won, what everybody killed and lost, and what was never fired."""
        board, status = self.board, self.board.status
        if status.draw or not isinstance(status.winner, int):
            lines = ["THE MATCH IS OVER: nobody has won."]
        else:
            lines = [f"THE MATCH IS OVER: {'you have won' if status.winner == board.me else f't{status.winner} {board.team_name(status.winner)} has won'}."]
        teams = [Team.read(team) for team in board.state.raw.get("teams") or []]
        for team in sorted(teams, key=lambda team: -team.score):
            name = "you" if team.id == board.me else f"t{team.id} {team.name}{' (computer)' if team.kind == 'cpu' else ''}"
            unused = team.raw.get("nukes") if team.id != board.me else None         # Of ours we know both magazines, and tell them below
            lines.append(f"  {name}: {team.score:g} points. Killed {millions(team.kills)}, lost {millions(team.deaths)}, {millions(team.population)} alive"
                         + (f", {unused} missiles never fired" if unused else "") + ".")
        if any(self.board.stocks(type) != Magazine() for type in EXTRA):
            lines.append(f"  {self._stock().replace('Left to fire', 'You never fired')}")
        return "\n".join(lines)

    def options(
        self,
        unit: Annotated[str, Doc('One of your units, such as "u57", or a fleet: then one ship of each kind')],
        state: Annotated[str | None, Doc("Show the targets for this state instead of the present one")] = None,
        limit: Annotated[int, Doc("How many targets to list", 1, 40)] = 10,
    ) -> Outcome:
        """Tells what one unit can do: how far it sees, its states with stock, reach and times, what it has orders for, and its best targets.

        Use it before you give a kind of unit its first order, or when an order was refused. For a submarine in state mirv it tells how many people one missile kills with its ten warheads.
        """
        self._look()
        kinds: dict[str, Unit] = {}
        for one in self.resolver.units([unit]):
            kinds.setdefault(one.type, one)
        chosen = list(kinds.values()) if len({one.fleet for one in kinds.values()}) == 1 and None not in {one.fleet for one in kinds.values()} else list(kinds.values())[:1]
        texts, trouble = [], False
        for one in chosen:
            text, wrong = self._options_of(one, state if any(mode.name == state for mode in self.board.modes(one.type)) or len(chosen) == 1 else None, limit)
            texts.append(text)
            trouble = trouble or wrong
        return Outcome("\n\n".join(texts), trouble=trouble)

    def _options_of(self, unit: Unit, state: str | None, limit: int) -> tuple[str, bool]:
        details = self.client.unit(unit.id)
        busy = f", busy for {seconds(details.busy_for)}" if details.busy_for > 0 else ", ready"
        fuel = f", fuel for {details.fuel:.0f} degrees" if details.fuel is not None else ""
        lines = [f"{ref('u', details.id)} {details.type} at {describe(details.lon, details.lat, details.type)}, state {details.state}{busy}{fuel}" + (f", sees {details.radar:g} degrees around" if details.radar else "")]
        if details.queue:
            waits = Counter(aim.label for aim in self.waiting(details))
            lines.append(f"  {plural(details.queue, 'order')} waiting" + (f": {', '.join(f'{label} {number}' for label, number in waits.items())}" if waits else ""))
        if details.type == "radar":                 # It has one state, and nothing to decide
            return "\n".join(lines), False
        lines += [self._state_text(details, option) for option in details.states]
        wanted = state or details.state
        try:
            targets = self.client.targets(details.id, wanted, 40 if wanted == "mirv" else limit)
        except ApiError as error:
            return "\n".join([*lines, f"Targets in state {wanted}: {plain(error.message)}"]), True
        plan = Plan([], self._foreign_cities(), self._coming())
        if wanted == "mirv":                        # The game does not think of the other nine warheads
            targets = sorted(targets, key=lambda target: -plan.kills(Aim(target.id, target.team, target.type, target.lon, target.lat, "")))[:limit]
        reach = min((option.range for option in details.states if option.name == wanted and option.range is not None), default=180.0)
        lines.append(f"Best targets in state {wanted}:" if targets else f"No targets in state {wanted}.")
        for target in targets:
            what = f"{target.name} {millions(target.population or 0)}" if target.type == "city" else f"{target.type} at {region_name(target.lon, target.lat, target.type)}"
            coming = f", {plan.hits[target.id]} on the way" if plan.hits[target.id] else ""
            time = target.flight_time
            if wanted == "bombers" and target.type in ("city", *BUILDINGS):         # The game forgets that a bomber has to arm its missile
                time = Launcher(details, "bombers", wanted, 1, 0.0, 0.0).time_to(target.lon, target.lat)
            if wanted == "mirv":
                aim = Aim(target.id, target.team, target.type, target.lon, target.lat, "")
                odds = f"its warheads kill {millions(plan.kills(aim))} in all, there and at {' '.join(dict.fromkeys(ref('c', city.id) for city in plan.falls(aim) if city.id != target.id and city.population >= NOBODY_LEFT))}"
            elif target.type in ("city", *BUILDINGS) and wanted != "defend":
                odds = f"{target.odds:.0f}% to get through alone" if target.odds < 99 else "no defence known there"
            else:
                odds = f"{target.odds:.0f}% to hit" + (", out of reach" if details.type in SHIPS and wanted not in AIRCRAFT_OF and target.distance > reach else "")
            guns = details.type in SHIPS and wanted not in AIRCRAFT_OF and wanted not in NUCLEAR_STATES.get(details.type, ())
            when = "at once" if guns and target.distance <= reach else f"{time:.0f} s to get there" if guns else f"{time:.0f} s"
            lines.append(f"  {ref('e', target.id)} {what} of t{target.team}: {target.distance:.0f} degrees, {when}, {odds}{coming}")
        if wanted == "mirv" and targets:
            lines.append('Those that hit the same cities halve the same people again. strike(["t1"], weapons="mirv", missiles=10) shares them out by itself.')
        truce = [f"t{team.id}" for team in self.board.state.teams if team.we_ceasefire and not team.ally]
        if truce and targets:
            lines.append(f"{' and '.join(truce)} {'is' if len(truce) == 1 else 'are'} left out, because you have a ceasefire there.")
        if any("out of reach" in line for line in lines):
            lines.append("An order to attack what is out of reach makes the whole fleet sail there.")
        if any(target.odds < 95 and target.type in ("city", *BUILDINGS) for target in targets) and wanted in ("launch", "doomsday", "bombers"):
            lines.append("The chance is that of one missile alone. Every silo that defends there has one shot a minute, so many at once get through.")
        return "\n".join(lines), False

    def _state_text(self, unit: UnitDetails, option: UnitState) -> str:
        """One state of a unit: "state launch: 20 left, reaches everywhere, first after 35 s, then every 30 s"."""
        reach, plane = option.range, AIRCRAFT_OF.get(option.name) if unit.type in ("airbase", "carrier") else None
        if plane == "fighter" and reach is not None:
            reach = min(reach, FUEL[plane])         # An airbase says 65. They fall into the sea after 45
        parts = [f"  state {option.name}: {'' if option.left < 0 else f'{option.left} left, '}{'flies' if plane else 'reaches'} {reach_text(reach)}"
                 + (", half of that if it shall come back" if plane == "fighter" else f", fires its missile from {MISSILE_REACH:.0f}" if plane == "bomber" else "")]
        parts.append(f"first {seconds(option.prepare)} after switching, then every {seconds(option.reload)}")
        text = ", ".join(parts) + ABOUT_STATES.get((unit.type, option.name), "")
        level = 1 if option.name in NUCLEAR_STATES.get(unit.type, ()) and not self.allow_early_nukes else option.defcon
        if self.board.state.defcon > level:         # The game calls the state that a unit is in allowed, whatever DEFCON says
            when = self._until(level)
            return f"{text} - NOT NOW: from DEFCON {level} on{f', in {when:.0f} s' if when is not None else ''}"
        return text if option.allowed else f"{text} - NOT NOW: {plain(option.reason or 'not allowed')}"

    def _until(self, level: int) -> float | None:
        """Seconds until a DEFCON level begins. The game tells only the next one, and the steps after that are the usual ones."""
        now, soon = self.board.state.defcon, self.board.status.next_defcon_in
        return None if soon is None or level >= now else soon + sum(STEPS[step] for step in range(level + 1, now))

    def look(
        self,
        at: Annotated[str | None, Doc('What to look at: a city, region or sea, a short name such as "u57" or "e210", or "longitude,latitude". Without it: your territory')] = None,
        zoom: Annotated[float | None, Doc("1 the whole earth, 3 a continent, 8 a country", 1, 20)] = None,
        view: Annotated[Literal["map", "globe", "camera"], Doc("map: flat, all of the world. globe: truer near the poles. camera: from where you `stand`")] = "map",
        layers: Annotated[list[Literal["radar", "orders", "nukes", "people", "territory"]] | None, Doc("What to draw on top. Without it: orders")] = None,
        stand: Annotated[str | None, Doc('camera: a place, "pole", or "missile" for behind one that flies at `at`. It looks at `at`, also "west", "sea" or "down". "Paris; London" are two pictures')] = None,
        height: Annotated[str | None, Doc('camera: low, aircraft, high, satellite, space or "300 km"')] = None,
        move: Annotated[str | None, Doc('camera: from where it stood last: "right 30", "up 10; closer", "back"')] = None,
    ) -> Outcome:
        """Shows the map as a picture: your units and fleets with their names (u57, f2), enemies on your radar and where you last saw them (e210), cities (c4), missiles, and a grid. From zoom 3 on every
        ship has its name.

        Use it for what a list cannot tell: gaps in your radar cover, where an attack comes from, who lies among whose ships. It shows what your seat sees and nothing more. Without graphics you get
        the map as lines of letters.

        With view="camera" you stand where you want on the globe, behind the missiles that fly at a city, or low over your coast: look(view="camera", stand="Lisbon", at="sea", height="low"). That
        takes seconds, and the picture can be half a minute old.
        """
        return self.looking(at, zoom, view, layers, stand, height, move)()

    def looking(self, at: str | None = None, zoom: float | None = None, view: str = "map", layers: Sequence[str] | None = None, stand: str | None = None, height: str | None = None,
                move: str | None = None) -> Callable[[], Outcome]:
        """`look` in two steps. What comes back shows the picture. With the camera that takes seconds, and whoever holds a lock for the board can let go of it before."""
        if view == "camera" or stand or height or move:
            return self._camera(at, zoom, stand, height, move)
        outcome = self._look_down(at, zoom, view, layers)
        return lambda: outcome

    def _camera(self, at: str | None, zoom: float | None, stand: str | None, height: str | None, move: str | None) -> Callable[[], Outcome]:
        status = self.board.refresh()
        if status.phase not in ("playing", "finished"):
            raise ToolFailure(f"There is no match running, the phase is {status.phase}.")

        def instead(why: str) -> Outcome:
            """The same place from straight above, which can always be had."""
            place = next((name for name in (part.strip() for text in (at, stand) for part in (text or "").split(";")) if name and self._is_place(name)), None)
            shown = self._look_down(place, zoom, "globe", None)
            return Outcome(f"{why} Here is the globe from straight above instead.\n{shown.text}", pictures=shown.pictures)

        views = self.camera.aim(at, stand, height, move)
        if not self.pictures:
            outcome = instead("Pictures are no use to you, so the camera stays where it is.")
            return lambda: outcome
        try:
            film = self.camera.film(views)
        except Cannot as error:
            outcome = instead(error.message)
            return lambda: outcome

        def show() -> Outcome:
            try:
                shots = film()
            except DefconError as error:
                return instead(error.message)
            except OSError as error:                # The disk is full, or somebody has taken the recording away
                return instead(f"The camera could not film: {error.strerror or error}.")
            return Outcome(shots.text, pictures=[Picture(format="png", data=base64.b64encode(shot.image).decode(), view="camera", time=shot.time, seconds_real=shot.seconds) for shot in shots.glances])

        return show

    def _is_place(self, name: str) -> bool:
        try:
            return bool(self.resolver.place(name))
        except ToolFailure:
            return False

    def _look_down(self, at: str | None, zoom: float | None, view: str, layers: Sequence[str] | None) -> Outcome:
        status = self.board.refresh()
        if status.phase not in ("playing", "finished"):
            raise ToolFailure(f"There is no match running, the phase is {status.phase}.")
        cities = [(city.lon, city.lat) for city in self.board.my_cities()]
        lon, lat = self.resolver.place(at)[1:] if at else geo.middle(cities) if cities and zoom != 1 else (None, None)
        if zoom is None:
            zoom = 3.0 if at or lon is None else max(1.0, min(4.0, 125.0 / (max(geo.distance(lon, lat or 0.0, *city) for city in cities) + 10.0)))
            zoom = round(2 * zoom) / 2 if lon is not None else 1.0
        if self.pictures:
            picture = self.eyes.look(lon, lat, zoom, view, layers)
            if picture:
                return Outcome(self.eyes.caption(picture), pictures=[picture])
        if lon is None:
            lon, lat = geo.middle(cities or [(0.0, 0.0)])
        why = f"{self.eyes.blind} Here is the map as text.\n" if self.pictures and self.eyes.blind else ""
        if layers:
            why += "Layers are for pictures only.\n"
        return Outcome(why + text_map(self.board, lon, lat, zoom))

    # -----------------------------------------------------------------------------------------------------------------
    # Building up

    def place(
        self,
        what: Annotated[Literal["silo", "radar", "airbase", "fleet"], Doc("What to place")],
        count: Annotated[int | None, Doc("How many. For fleets: how many of the same kind. Without it one, or one for each place", 1, 40)] = None,
        near: Annotated[str | None, Doc('Where: a city, a region or sea by name ("Norwegian Sea"), or a position: "69N 33E" as in the reports, or "longitude,latitude". Several places take turns: "c16; c15; c14". '
                                        '"towards Moscow" means as near to it as you may. Without it the game picks good spots that protect your cities')] = None,
        ships: Annotated[list[Literal["battleship", "carrier", "sub"]] | None, Doc("Only for fleets, and needed there: the 1 to 6 ships of one fleet")] = None,
    ) -> Outcome:
        """Places buildings on your land or fleets in your own waters. Only possible at DEFCON 5 and 4, whatever is not placed by DEFCON 3 is lost, and nothing can be moved or taken back.

        Buildings need 5 degrees between them and to your ships, so place them before the fleets. If there is no room where you want something, it goes to the nearest legal spot within a few
        degrees, and the answer says so; if there is none, it says where there is room. Place everything in one go, with one call per kind.
        """
        self._look()
        if self.board.state.defcon < 4:
            lost = ", ".join(f"{count} {type}" for type, count in self._unplaced.items())
            raise ToolFailure(f"Nothing can be placed any more since DEFCON 3 began.{f' What was left then is lost: {lost}.' if lost else ''}")
        wishes: Sequence[Wish | None] = self.resolver.wishes(near) if near else [None]
        count = count or len(wishes)
        if what == "fleet":
            return self._place_fleets(count, wishes, ships or [])
        if ships:
            raise ToolFailure("ships is only for fleets.")
        return self._place_buildings(what, count, wishes)

    def _left_to_place(self) -> dict[str, int]:
        me = self.board.state.me
        return me.units_left if me else {}

    def _remaining(self) -> str:
        left = {type: count for type, count in self._left_to_place().items() if count}
        if self.board.state.defcon >= 4:
            self._unplaced = left
        if not left:
            return "Everything is placed."
        text = f"Still to place: {', '.join(f'{count} {type}' for type, count in left.items())}."
        return text

    def waters(self) -> str:
        """Where our fleets can start, and where no ship ever gets. Nothing when all of them are placed."""
        left = self._left_to_place()
        ship = next((type for type in SHIPS if left.get(type)), None)
        if ship is None or self.board.state.defcon < 4:
            return ""
        seas = ground.waters(self._lands())
        if not seas:
            return ""
        middle = geo.middle(ground.spots(self._lands(), afloat=False))
        closed = [sea.name for sea in by_distance(*middle, CLOSED_SEAS) if geo.distance(*middle, sea.lon, sea.lat) < 45]
        return f"Your fleets start in your own waters: {', '.join(seas)}." + (f" No ship can enter: {', '.join(closed)}." if closed else "")

    def _lands(self) -> list[str]:
        """Our territories."""
        return self.board.state.me.territories if self.board.state.me else []

    def _ground(self, type: str, wish: Wish) -> list[tuple[float, float]]:
        """Where our own land is, or our own water for ships: a point every three degrees, the nearest to a place first."""
        return sorted(ground.spots(self._lands(), type in SHIPS), key=lambda spot: geo.distance(spot[0], spot[1], wish.lon, wish.lat))

    @staticmethod
    def _closed(name: str) -> str:
        """What to say of a sea that no ship can enter. Nothing if it is another one."""
        return f"No ship can enter the {name}." if name in {sea.name for sea in CLOSED_SEAS} else ""

    def _place_buildings(self, what: str, count: int, wishes: Sequence[Wish | None]) -> Outcome:
        stock = self._left_to_place().get(what, 0)
        if not stock:
            raise ToolFailure(f"You have no {what} left to place. {self._remaining()}")
        goal, remarks = min(count, stock), Remarks()
        missing = Counter(wishes[index % len(wishes)] for index in range(goal))         # Still to be placed for each wish
        many = {wish: number > 1 for wish, number in missing.items()}
        told: list[str] = []
        new: list[Unit] = []
        dropped: list[tuple[float, float]] = []
        homeless: list[tuple[Wish | None, str]] = []            # What found no place, and why
        for _ in range(goal + 3):                   # In rounds, one or more for each wish, because the next ones must not be too near to those
            chosen: list[tuple[Wish | None, tuple[float, float], str]] = []
            for wish in [wish for wish, number in missing.items() if number > 0]:
                taken = [*(spot for _, spot, _ in chosen), *dropped]
                if wish is None:                    # The game knows what stands already
                    found = [(spot, "") for spot in self._suggested(what, wish, taken, missing[wish])]
                    why = "There is no legal spot left."
                elif wish.towards:                  # The game puts first what it thinks good, be it on the other side of the country
                    found = [(spot, "") for spot in self._nearest(what, wish, taken, missing[wish])]
                    why = "There is no legal spot left."
                else:
                    taken += [(unit.lon, unit.lat) for unit in self.board.units(*BUILDINGS)]
                    reach = ROOM_FOR_BUILDINGS * (2 if many[wish] else 1)
                    spot, far, why = self._room_near(what, wish, taken, reach)
                    found = [(spot, _astray(far, wish, why, remarks))] if spot else []
                    why = f"There is no legal spot for {a(what)} within {reach:.0f} degrees of {wish.label}. {why}"
                if not found:
                    homeless.append((wish, why))
                    missing[wish] = 0
                chosen += [(wish, spot, astray) for spot, astray in found]
            if not chosen:
                break
            known = {unit.id for unit in self.board.units(what)}
            self._give([("place", {"type": what, "lon": lon, "lat": lat}) for _, (lon, lat), _ in chosen], remarks)

            def standing(spot: tuple[float, float]) -> Unit | None:
                return next((unit for unit in self.board.units(what) if unit.id not in known and geo.distance(unit.lon, unit.lat, *spot) < 0.5), None)       # noqa: B023 - used at once

            self._confirm(lambda: all(standing(spot) for _, spot, _ in chosen))         # noqa: B023 - used at once
            for wish, spot, astray in chosen:       # The game can accept an order and drop it later without a word, so only what stands counts
                unit = standing(spot)
                if unit is None:
                    dropped.append(spot)
                    continue
                new.append(unit)
                missing[wish] -= 1
                told.append(f"{ref('u', unit.id)} {describe(unit.lon, unit.lat, what)}{astray}")
        for wish, why in homeless:                  # Where there is room is asked when all others stand, or it is told of a place that one of them has just taken
            remarks.refuse(f"{why} {self._elsewhere(what, 1, wish, [*((unit.lon, unit.lat) for unit in self.board.units(*BUILDINGS)), *dropped])}" if wish else why)
        if len(new) < goal and not remarks.refusals:
            remarks.refuse(f"The game accepted {plural(goal - len(new), 'order')} more and did not carry them out. Look again in a moment.")
        self._touch(new)
        done = f"Placed {len(new)} {what}: {', '.join(told)}. {self._remaining()}" if new else ""
        if done and count > stock:
            done += f" You had only {stock}."
        return self._answer(done, remarks)

    def _suggested(self, type: str, wish: Wish | None, taken: Sequence[tuple[float, float]] = (), number: int = MOST_SUGGESTIONS) -> list[tuple[float, float]]:
        """Spots that the game itself thinks good for a building, in its order. It gives twenty at most."""
        found: list[tuple[float, float]] = []
        for spot in self.client.suggest_placement(type, min(number, MOST_SUGGESTIONS), (wish.lon, wish.lat) if wish else None):
            if all(geo.distance(spot.lon, spot.lat, *other) > BETWEEN_BUILDINGS for other in [*taken, *found]):
                found.append((spot.lon, spot.lat))
        return found

    def _nearest(self, what: str, wish: Wish, taken: Sequence[tuple[float, float]], number: int) -> list[tuple[float, float]]:
        """The legal spots for buildings that are nearest to a place, however far that is."""
        standing, found = [*taken, *((unit.lon, unit.lat) for unit in self.board.units(*BUILDINGS))], list[tuple[float, float]]()
        for spot in self._ground(what, wish):
            if all(geo.distance(*spot, *other) > BETWEEN_BUILDINGS for other in [*standing, *found]) and self.client.can_place(what, *spot)[0]:
                found.append(spot)
                if len(found) == number:
                    break
        return found or self._suggested(what, wish, taken, number)

    def _room_near(self, what: str, wish: Wish, taken: Sequence[tuple[float, float]], reach: float) -> tuple[tuple[float, float] | None, float, str]:
        """The legal spot for a building that is nearest to where it is wanted, how far that is from there, and why it cannot be there itself."""
        def free(lon: float, lat: float) -> bool:
            return all(geo.distance(lon, lat, *other) > BETWEEN_BUILDINGS for other in taken)

        why = CROWDED
        if free(wish.lon, wish.lat):
            ok, reason = self.client.can_place(what, wish.lon, wish.lat)
            if ok:
                return (wish.lon, wish.lat), 0.0, ""
            why = plain(reason)
        # Rings can miss a small patch of land, and the game's suggestions the nearest spot. So both, and no ring farther out than the nearest suggestion
        spots = sorted((geo.distance(lon, lat, wish.lon, wish.lat), lon, lat) for lon, lat in self._suggested(what, wish, taken))
        nearest = min([reach, *(far for far, _, _ in spots)])
        for far, lon, lat in around(wish.lon, wish.lat, nearest):
            if far and free(lon, lat) and self.client.can_place(what, lon, lat)[0]:
                return (lon, lat), far, why
        return ((spots[0][1], spots[0][2]), spots[0][0], why) if spots and spots[0][0] <= reach else (None, 0.0, why)

    def _elsewhere(self, type: str, ships: int, wish: Wish, taken: Sequence[tuple[float, float]] = ()) -> str:
        """Where there is room instead: the nearest spot in each of the nearest regions."""
        own = [spot for spot in self._ground(type, wish) if all(geo.distance(*spot, *other) > BETWEEN_BUILDINGS for other in taken)]
        near = own[0] if own else (wish.lon, wish.lat)              # The game puts good spots first, and looks only around the place that it is asked for
        spots = [(spot.lon, spot.lat) for spot in self.client.suggest_placement(type, MOST_SUGGESTIONS, near)
                 if (spot.max_ships is None or spot.max_ships >= ships) and all(geo.distance(spot.lon, spot.lat, *other) > BETWEEN_BUILDINGS for other in taken)]
        known = set(spots)
        names: dict[str, str] = {}
        for lon, lat in sorted([*spots, *(own if ships == 1 else [])], key=lambda spot: geo.distance(spot[0], spot[1], wish.lon, wish.lat)):
            if (name := region_name(lon, lat, type)) not in names and ((lon, lat) in known or self.client.can_place(type, lon, lat)[0]):
                names[name] = f"{describe(lon, lat, type)} ({geo.distance(lon, lat, wish.lon, wish.lat):.0f} degrees away)"
                if len(names) == 4:
                    break
        return f"There is room at {', '.join(names.values())}." if names else "There is no room anywhere."

    def _place_fleets(self, count: int, wishes: Sequence[Wish | None], ships: Sequence[str]) -> Outcome:
        if not any(self._left_to_place().get(type) for type in SHIPS):
            raise ToolFailure(f"You have no ships left to place. {self._remaining()}")
        if not 1 <= len(ships) <= 6:
            raise ToolFailure('Say which 1 to 6 ships a fleet has, for example ships=["battleship","battleship","carrier"].')
        need, remarks = Counter(ships), Remarks()
        told: list[str] = []
        used: set[Wish | None] = set()
        for index in range(count):
            wish = wishes[index % len(wishes)]
            if wish in used and wish and wish.exact:                        # Several at one point want to be near it, and not in one another's way
                wish = Wish(wish.label, wish.lon, wish.lat)
            used.add(wish)
            left = self._left_to_place()
            short = [f"{left.get(type, 0)} {type}" for type, number in need.items() if left.get(type, 0) < number]
            if short:
                remarks.refuse(f"Not enough ships: you have only {', '.join(short)} left.")
                break
            id, far, why = self._place_fleet(ships, wish)
            if id is None:
                remarks.refuse(why)
                break
            self._confirm(lambda: self.board.fleet(id) is not None)         # noqa: B023 - used at once
            fleet = self.board.fleet(id)
            told.append(f"{ref('f', id)} {describe(fleet.lon, fleet.lat, 'fleet') if fleet else ''}{_astray(far, wish, why, remarks)}")
        what = ", ".join(f"{number} {type}" for type, number in need.items())
        return self._answer(f"Placed {plural(len(told), 'fleet')} of {what}: {', '.join(told)}. {self._remaining()}" if told else "", remarks)

    def _place_fleet(self, ships: Sequence[str], wish: Wish | None) -> tuple[int | None, float, str]:
        """Places one fleet as near to the wish as its formation fits, and beside other fleets of ours rather than among them. Its id, how far that is from the wish, and why it is not there."""
        why = ""
        fleets = [(fleet.lon, fleet.lat) for fleet in self.board.state.fleets]

        def detour(lon: float, lat: float) -> float:
            """How far a spot is from the wish, and some more if another fleet lies beside it: rather a few degrees farther away, but not in another ocean."""
            gap = _apart(lon, lat, fleets)
            return (geo.distance(lon, lat, wish.lon, wish.lat) if wish else 0.0) + (10.0 if gap < BETWEEN_FLEETS else 0.0) + (20.0 if gap < CROWDING[-1] else 0.0)

        if wish is not None and wish.towards:
            for lon, lat in sorted(self._ground(ships[0], wish), key=lambda spot: detour(*spot))[:MOST_TRIES]:
                id, why = self._try_fleet(ships, lon, lat)
                if id is not None:
                    return id, 0.0, ""
        if wish is None or wish.towards:
            spots = self.client.suggest_placement(ships[0], 12, (wish.lon, wish.lat) if wish else None)
            for spot in sorted(spots, key=lambda spot: detour(spot.lon, spot.lat)) if wish else spots:
                if spot.max_ships is not None and spot.max_ships < len(ships):
                    why = f"There is only room for {plural(spot.max_ships, 'ship')} together."
                    continue
                id, reason = self._try_fleet(ships, spot.lon, spot.lat)
                if id is not None:
                    return id, 0.0, ""
                why = reason
            return None, 0.0, why or "There is no free spot in your own waters."
        id, reason = self._try_fleet(ships, wish.lon, wish.lat) if wish.exact or _apart(wish.lon, wish.lat, fleets) >= BETWEEN_FLEETS else (None, CROWDED_SEA)
        if id is not None:
            return id, 0.0, ""
        reach = ROOM_FOR_BUILDINGS if wish.exact else ROOM_FOR_FLEETS           # Whoever says it in numbers has a reason, and nothing can be taken back
        rooms = [spot for spot in self.client.suggest_placement(ships[0], MOST_SUGGESTIONS, (wish.lon, wish.lat)) if spot.max_ships is None or spot.max_ships >= len(ships)]
        beside = [*around(wish.lon, wish.lat, reach), *((far, spot.lon, spot.lat) for spot in rooms if (far := geo.distance(spot.lon, spot.lat, wish.lon, wish.lat)) <= reach)]
        tried: set[tuple[float, float]] = set()
        for gap in (0.0,) if wish.exact else CROWDING:              # Rather farther away than among the ships of another fleet
            for far, lon, lat in sorted(beside):
                if (lon, lat) not in tried and _apart(lon, lat, fleets) >= gap:
                    tried.add((lon, lat))
                    id, _ = self._try_fleet(ships, lon, lat)
                    if id is not None:
                        return id, far, reason
        return None, 0.0, f"There is no room for a fleet of {len(ships)} within {reach:.0f} degrees of {wish.label}. {self._closed(wish.label) or reason} {self._elsewhere(ships[0], len(ships), wish)}"

    def _try_fleet(self, ships: Sequence[str], lon: float, lat: float) -> tuple[int | None, str]:
        """The id of the new fleet, or why it cannot be there."""
        try:
            return self.client.place_fleet(ships, lon, lat), ""
        except ApiError as error:
            if error.code != "invalid_position":
                raise
            return None, plain(error.message)

    # -----------------------------------------------------------------------------------------------------------------
    # Nuclear strikes

    def strike(
        self,
        targets: Annotated[list[str], Doc('What to hit: cities and enemy buildings such as ["c31", "Moscow", "e210"], "t1" for all cities of a team, "silos of t1" for those that you '
                                          'know, "subs of t1" while they fire, or a position "56N 38E". "c31*5" asks for five hits there')],
        missiles_each: Annotated[int | None, Doc("Hits per target: missiles, or warheads of MIRVs. Every hit kills half of the people who are left. Without it: 2 for a city, 5 for a silo, "
                                                 "2 for an airbase, 1 for a radar, which destroys them. For a whole team it is the average, and large cities get more", 1, 10)] = None,
        *,                                      # By name only: a new word in the middle once took the place of the next in every strike from the command line
        missiles: Annotated[int | None, Doc("Instead of hits per target: fire so many missiles in all, each where it kills most. Good for an opening salvo", 1, 300)] = None,
        weapons: Annotated[Literal["auto", "mirv", "subs", "doomsday", "silos", "bombers"], Doc(
            "mirv: 10 extra missiles in every submarine, each of which splits over the ten cities around its target. doomsday: 10 extra ones in every silo, fired one per second. subs, silos: "
            "their ordinary missiles. auto: MIRVs where one covers several of your targets, then submarines, then silos")] = "auto",
        units: Annotated[list[str] | None, Doc('Fire only from these units, for example ["u57", "f3"]')] = None,
        all_out: Annotated[bool, Doc("true: use every silo if needed. Otherwise half of your silos keep defending, because a silo that launches cannot shoot "
                                     "down missiles")] = False,
    ) -> Outcome:
        """Launches nuclear missiles at cities or buildings. Needs DEFCON 1.

        Picks the units that hit soonest, switches them and queues the shots. The answer says who fires, what is hit and when, and what is left. Everybody sees where silos and submarines launch
        from. A silo needs 35 s to its first ordinary missile and 340 s back to defence, where it goes by itself when missiles come in and it has nothing left to fire. Many missiles at once get
        through, single ones are shot down.
        """
        self._look()
        defcon = self.board.state.defcon
        if defcon > 1 and not (weapons == "bombers" and defcon == 2):       # A bomber may start before, if it does not arrive before. The game looks after that
            raise ToolFailure(f"Nuclear weapons need DEFCON 1, it is DEFCON {defcon}. Next change in {seconds(self.board.status.next_defcon_in)}.")
        remarks = Remarks()
        coming = self._coming()
        need, aims = self._wanted(targets, 10 if missiles else missiles_each, coming, remarks)
        chosen = self._named(units, remarks) if units else None
        launchers = self._launchers(weapons, chosen, all_out, remarks)
        if not launchers:
            raise ToolFailure(" ".join(remarks.notes) if chosen and remarks.notes else self._nobody_fires(weapons, chosen, all_out))
        if not aims:                                # An answer and no failure: there is nothing to do better
            return Outcome(" ".join(["Nothing was fired.", *remarks.notes]) if remarks.notes else
                           "Nothing was fired. Everything there that is worth a missile has enough on the way. To fire all the same, name cities and how many hits: \"c31*3\".")
        plan = Plan(launchers, self._foreign_cities(), coming, self._foreign_buildings())
        plan.until = self.board.status.victory_timer
        wanted = missiles or sum(need.values())
        if missiles:
            kinds = ("mirv", "subs", "doomsday", "silos") if weapons == "auto" else (weapons,)
            quiet = self._quiet(plan, aims.values(), aims.values()) if "mirv" in kinds else list(aims.values())
            if not quiet and weapons == "mirv":
                raise ToolFailure("Every MIRV that you aim there also hits somebody with whom you have a ceasefire. Use the other weapons, or end the ceasefire first (diplomacy).")
            plan.spend(quiet or list(aims.values()), missiles, NOBODY_LEFT, *(kinds if quiet else kinds[1:]))
            need = Counter()
        else:
            self._allocate(plan, need, aims, weapons)
        if not plan.shots:
            return self._nothing_to_hit(plan, launchers, aims.values())
        shots = self._launch(plan, remarks)
        if not shots:
            raise ToolFailure(" ".join([*remarks.notes, remarks.refusals]).strip() or "Nothing was launched.")
        missing = sum(need.values())
        if missiles and len(shots) < missiles:
            remarks.note(f"You wanted {missiles} missiles. {'No more were free, or' if not plan.free(weapons) else 'More'} would hit hardly anybody{'' if plan.until is None else ', or come too late'}.")
        if units:
            idle = [unit for unit in {launcher.unit.id: launcher.unit for launcher in launchers}.values() if unit.id not in {shot.unit.id for shot in shots}]
            if idle:
                remarks.note(f"{who(idle)} {'has' if len(idle) == 1 else 'have'} nothing to do: the others bring all that you asked for sooner. {'Ask for more missiles' if missiles else 'Ask for more hits, or for a number of `missiles`'} to let all fire.")
        if missing:
            held_back = weapons in ("auto", "silos", "doomsday") and not all_out and units is None and any(silo.state == "defend" and silo.nukes for silo in self.board.units("silo"))
            remarks.note(f"You wanted {plural(wanted, 'hit')}. For {missing} of them no more missiles were free{'' if plan.until is None else ' that arrive before the match ends'}" + (" without taking more silos out of defence (all_out=true would)." if held_back else "."))
        silos = self.board.units("silo")
        remarks.note(f"{sum(silo.state == 'defend' for silo in silos)} of {len(silos)} silos defend. {self._stock()}")
        return self._answer(self._tell(shots, plan), remarks)

    # -- What to hit

    def _wanted(self, names: Sequence[str], each: int | None, coming: Counter[int], remarks: Remarks) -> tuple[Counter[int], dict[int, Aim]]:
        """How many hits each target shall get, and where the targets are."""
        need: Counter[int] = Counter()
        aims: dict[int, Aim] = {}
        empty: list[str] = []
        gone = 0                                            # Cities of a whole team in which nobody worth a missile lives any more
        served: list[str] = []
        beside: list[str] = []
        afloat: list[tuple[Enemy, int]] = []                # Submarines that have come up, and lie still until they have fired
        for text in names:
            for group in self.resolver.targets(text):
                hits = self._share(group.aims, each or 2, coming) if group.team and group.kind == "city" else [group.hits or each or HITS_NEEDED.get(aim.type, 2) for aim in group.aims]
                for aim, number in zip(group.aims, hits):
                    self._spare_friends(aim)
                    if aim.type == "place":
                        self._spare_ourselves(aim)
                        number = group.hits or each or 1
                    elif aim.type == "sub" and (sub := self.board.enemy(aim.id or 0)) and sub.visible and sub.state in NUCLEAR_STATES["sub"]:
                        afloat.append((sub, group.hits or each or 2))
                        continue
                    elif aim.type != "city" and aim.type not in BUILDINGS or aim.id is None:
                        raise ToolFailure(f"{aim.label} moves, a missile would miss it. Attack it with ships, submarines or aircraft (tool order)."
                                          + (" Only while it fires it lies still, and then you can strike it." if aim.type == "sub" else ""))
                    if aim.id is None:
                        continue
                    city, waits = self.board.city(aim.id), coming[aim.id]
                    if city and city.population < NOBODY_LEFT:
                        empty += [] if group.team else [aim.label]
                        gone += group.team is not None
                        continue
                    if not city and group.team:
                        number -= waits
                    enough = city.population * 0.5 ** waits < NOBODY_LEFT if city else waits >= HITS_NEEDED.get(aim.type, 11)
                    if enough and not group.team and not group.hits:
                        served.append(f"{aim.label} ({f'{millions(city.population)} left, ' if city else ''}{waits} warheads)")
                    elif number > 0:
                        need[aim.id] = max(need[aim.id], number)
                        aims[aim.id] = aim
        for aim, number in self._above(afloat):
            need[aim.id or 0], aims[aim.id or 0] = number, aim
        for id, aim in list(aims.items()):
            dead, why = self._cost(aim, need[id])
            if dead >= WORTH_A_QUESTION and self._spared.get(id, -1e9) < self.board.time - 300:
                self._spared[id] = self.board.time
                beside.append(why)
                del need[id], aims[id]
        if not need and not names:
            raise ToolFailure("Name at least one target.")
        if gone and not need:
            remarks.note(f"Nobody worth a missile is left there: in {'the one city' if gone == 1 else f'each of the {gone} cities'} live fewer than {NOBODY_LEFT / 1000:.0f},000 people.")
        if empty:
            remarks.note(f"Skipped, because nobody is left there: {', '.join(dict.fromkeys(empty))}.")
        if served:
            remarks.note(f'Skipped, because enough of your warheads are on the way: {", ".join(dict.fromkeys(served))}. A number of hits fires all the same: "c31*2".')
        if beside:
            remarks.note(f"Left out: {'; '.join(beside)}. Name it once more to fire at it all the same.")
        return need, aims

    def _above(self, subs: Sequence[tuple[Enemy, int]]) -> list[tuple[Aim, int]]:
        """Where to aim at submarines that lie still: at as few places as will do, because a hit sinks everything within two degrees. Eight missiles once sank six of them before they had
        fired half of what they had."""
        left, found = list(subs), list[tuple[Aim, int]]()
        while left:
            spots = [(a.lon, a.lat) for a, _ in left] + [geo.between(a.lon, a.lat, b.lon, b.lat, 0.5) for a, _ in left for b, _ in left if a.id < b.id]
            reached = [[(sub, number) for sub, number in left if geo.distance(*spot, sub.lon, sub.lat) < BLAST] for spot in spots]
            best = max(range(len(spots)), key=lambda index: len(reached[index]))
            names = ", ".join(ref("e", sub.id) for sub, _ in reached[best])
            found.append((self.resolver.at(*spots[best], f"{plural(len(reached[best]), 'sub')} at {geo.format_position(*spots[best])} ({names})"), max(number for _, number in reached[best])))
            left = [entry for entry in left if entry not in reached[best]]
        return found

    def _share(self, aims: Sequence[Aim], each: int, coming: Counter[int]) -> list[int]:
        """Hits for the cities of a team, `each` on average: as many more for a city as it takes to bring it down to the size of the others, so that every missile kills as many as it can."""
        people = [city.population if (city := self.board.city(aim.id or 0)) else 0 for aim in aims]
        middle = sorted(people)[len(people) // 2] or 1
        return [min(10, round(each + math.log2(number / middle))) - coming[aim.id or 0] if number >= NOBODY_LEFT else 0 for aim, number in zip(aims, people)]

    def _quiet(self, plan: Plan, aims: Iterable[Aim], named: Iterable[Aim]) -> list[Aim]:
        """Targets for MIRVs whose warheads hit nobody with whom we have a ceasefire. A MIRV does not know of it. Whoever was named as a target is none of those."""
        truce = {team.id for team in self.board.state.teams if team.we_ceasefire} - {aim.team for aim in named}
        return [aim for aim in aims if not any(city.team in truce for city in plan.falls(aim))]

    def _foreign_cities(self) -> list[City]:
        """Where the warheads of our MIRVs can go: cities of everybody but ourselves and our allies."""
        return [city for city in self.board.state.cities if city.team != self.board.me and not self.board.is_ally(city.team)]

    def _foreign_buildings(self) -> list[Enemy]:
        """Buildings of enemies that we know of, and that a missile can hit."""
        return [enemy for enemy in self.board.state.enemies if enemy.type in BUILDINGS]

    def _coming(self) -> Counter[int]:
        """Warheads of ours that are on the way to each city and building, or wait for their turn, with what they hit besides."""
        count = Counter(self.board.on_the_way())
        foreign = self._foreign_cities()
        for missile in self.board.state.nukes:
            if missile.mine and missile.raw.get("mirv") and isinstance(missile.target, dict):
                count.update(city.id for city in spread(float(missile.target["lon"]), float(missile.target["lat"]), foreign))
        for unit in self.board.units("silo", "sub"):
            for aim in self.waiting(unit):
                count.update([aim.id] if aim.id is not None else [])
                count.update(city.id for city in spread(aim.lon, aim.lat, foreign)) if unit.state == "mirv" else None
        return Blast(self._foreign_buildings(), foreign).all(count)

    # -- Who fires

    def _launcher(self, unit: Unit, weapon: str) -> Launcher:
        state = WEAPONS[weapon][unit.type]
        armed = unit.state == state
        mode = self.board.mode(unit.type, state) or UnitState(name=state, prepare=35, reload=30)
        ready = unit.busy_for + unit.queue * mode.reload if armed else mode.prepare
        if unit.type in EXTRA:
            magazine = self.board.magazine(unit)
            hidden = unit.state == "defend" if unit.type == "silo" else unit.state not in NUCLEAR_STATES["sub"]
            return Launcher(unit, weapon, state, magazine.launch if state == "launch" else magazine.extra, ready, mode.reload, mode.range, hidden)
        if unit.type == "bomber":                   # In the air already
            return Launcher(unit, weapon, state, (unit.nukes or 0) - unit.queue, ready, mode.reload, (unit.fuel or 0.0) + MISSILE_REACH)
        return Launcher(unit, weapon, state, min(unit.bombers or 0, unit.nukes or 0) - (unit.queue if armed else 0), ready, mode.reload, mode.range)

    def _launchers(self, weapons: str, chosen: Sequence[Unit] | None, all_out: bool, remarks: Remarks) -> list[Launcher]:
        """Everything that may fire in this strike. Bombers only if they are asked for, as a weapon or by name, and of the silos that defend only some."""
        board = self.board
        found: list[Launcher] = []
        for unit in chosen if chosen else board.state.units:
            for weapon, states in WEAPONS.items():
                state = states.get(unit.type)
                yields = weapons == weapon and unit.id in self._ruled           # Whoever asks for this weapon outranks the rules. They plan anew what they had ordered
                if state and (weapons == weapon or weapons == "auto" and (weapon != "bombers" or chosen)) and (chosen or unit.state == state or not unit.queue or yields):  # Orders that wait are lost
                    found.append(self._launcher(unit, weapon))
        found = [launcher for launcher in found if launcher.free > 0]
        torn = {launcher.unit.id: launcher.unit for launcher in found if launcher.unit.queue and launcher.unit.state != launcher.state and launcher.unit.state in NUCLEAR_STATES.get(launcher.unit.type, ())
                and not (weapons != "auto" and launcher.unit.id in self._ruled)}
        if torn:                                    # Two submarines once threw four MIRVs away for four ordinary missiles
            found = [launcher for launcher in found if launcher.unit.id not in torn or launcher.state == launcher.unit.state]
            if left_out := [unit for id, unit in torn.items() if id not in {launcher.unit.id for launcher in found}]:
                busy = ", ".join(f"{ref('u', unit.id)} ({unit.queue} in state {unit.state})" for unit in left_out)
                remarks.note(f"Left out, because they still have to fire what you ordered before, and another state would throw that away: {busy}. Ask again when they are done, or cancel it first.")
        if chosen is None and not all_out:          # Whoever names the units means it
            silos = board.units("silo")
            free = Counter({launcher.unit.id: 0 for launcher in found if launcher.unit.type == "silo" and launcher.fresh})
            for launcher in found:
                if launcher.unit.id in free:
                    free[launcher.unit.id] += launcher.free
            may_leave = max(0, len(silos) // 2 - sum(silo.state != "defend" for silo in silos))
            barred = {id for id, _ in free.most_common()[may_leave:]}
            found = [launcher for launcher in found if launcher.unit.id not in barred]
        return found

    def _nothing_to_hit(self, plan: Plan, launchers: Sequence[Launcher], aims: Iterable[Aim]) -> Outcome:
        """Why nobody fires although there is something to fire with. That enough is on the way is an answer and no failure: there is nothing to do better."""
        aims = list(aims)
        if plan.until is not None and not any(plan.in_time(launcher, aim) for launcher in launchers for aim in aims):      # Bombers were sent on ways of 2,113 seconds when 1,260 were left
            raise ToolFailure(f"The match ends in {seconds(plan.until)}, and nothing that these units have comes down there before that.")
        if not any(reaches(launcher.range, geo.distance(launcher.unit.lon, launcher.unit.lat, aim.lon, aim.lat)) for launcher in launchers for aim in aims):
            raise ToolFailure("None of these units reaches a target. Bombers fly 140 degrees at most, silos and submarines reach everything.")
        left = sum(city.population for aim in aims if (city := self.board.city(aim.id or 0)) and aim.type == "city")
        return Outcome(f"Nothing was fired. One more missile would hit hardly anybody there: what is on the way already is enough{f' for the {millions(left)} who are left' if left else ''}. "
                       'To fire all the same, name cities and how many hits: "c31*3".')

    def _nobody_fires(self, weapons: str, units: Sequence[Unit] | None, all_out: bool) -> str:
        """Why there is nothing to fire with, and what there is instead."""
        if units:
            armed = [unit for unit in units if any(unit.type in states for states in WEAPONS.values())]
            if not armed:
                kinds = " or ".join(a(kind) for kind in sorted({unit.type for unit in units}))
                return f"There are no nuclear missiles on {kinds}. Silos, submarines, airbases, carriers and bombers have them."
            return f"{who(armed)} cannot launch{'' if weapons == 'auto' else f' with weapons={weapons}'}: there are no missiles left of that kind. {self._stock()}"
        busy = [unit for unit in self.board.state.units for weapon, states in WEAPONS.items()
                if weapons in (weapon, "auto") and weapon != "bombers" and unit.type in states and unit.queue and unit.state != states[unit.type] and self._launcher(unit, weapon).free > 0]
        if busy:                                    # It said "there are no missiles left of that kind", and in the next sentence that there were sixty
            return (f"Those that have missiles left{'' if weapons == 'auto' else ' of that kind'} still have to fire what you ordered before, and another state would throw that away: "
                    f"{', '.join(f'u{unit.id} ({unit.queue} in state {unit.state})' for unit in {unit.id: unit for unit in busy}.values())}. Ask again when they are done, or cancel it first (tool order).")
        silos = [self.board.magazine(silo) for silo in self.board.units("silo")]
        held = {"auto": any(silo.launch or silo.extra for silo in silos), "silos": any(silo.launch for silo in silos), "doomsday": any(silo.extra for silo in silos)}
        if held.get(weapons) and not all_out:
            return "No unit can launch: everything that is left keeps defending. Use all_out=true to use it."
        bombers = sum(max(0, min(base.bombers or 0, base.nukes or 0) - (base.queue if base.state == "bombers" else 0)) for base in self.board.units("airbase", "carrier"))
        hint = f' {plural(bombers, "bomber")} with nuclear missiles are still on the ground: use weapons="bombers" for targets within their reach.' if bombers and weapons != "bombers" else ""
        return f"No unit can launch: there are no missiles left of that kind. {self._stock()}{hint}"

    def spent(self) -> bool:
        """Whether all our nuclear weapons are gone: from silos, submarines and airfields. Never before DEFCON 1, when there may be nothing yet."""
        bombers = self.board.units("bomber")
        return (self.board.state.defcon == 1
                and not any(bomber.nukes for bomber in bombers)
                and not any(base.nukes and (base.bombers or bombers) for base in self.board.units("airbase", "carrier"))         # Those in the air come back for more
                and not any(self.board.stocks(type) != Magazine() for type in EXTRA))

    def _stock(self) -> str:
        """What silos and submarines have left, without what waits."""
        parts = []
        for type, place, extra in (("sub", "on submarines", "MIRVs"), ("silo", "in silos", "doomsday missiles")):
            if self.board.units(type):
                left = self.board.stocks(type)
                parts.append(f"{plural(left.launch, 'missile')}{f' and {left.extra} {extra if left.extra > 1 else extra[:-1]}' if left.extra else ''} {place}")
        return f"Left to fire: {', '.join(parts)}." if parts else ""

    # -- Doing it

    def _allocate(self, plan: Plan, need: Counter[int], aims: dict[int, Aim], weapons: str) -> None:
        """Lets the plan fire until every target has its hits. What is left in `need` afterwards could not be had."""
        auto, cities, quiet = weapons == "auto", dict(aims), list(aims.values())
        if any(launcher.weapon == "mirv" for launcher in plan.launchers):       # They can be aimed at any city, to hit those that are wanted
            cities |= {city.id: Aim(city.id, city.team, "city", city.lon, city.lat, f"{ref('c', city.id)} {city.name}") for city in self.board.enemy_cities() if city.population >= NOBODY_LEFT}
            quiet = self._quiet(plan, cities.values(), aims.values())
            plan.cover(need, quiet, MIRV_PAYS if auto else 1)
        for weapon in ("subs", ("doomsday", "silos"), "bombers") if auto else (weapons,):
            plan.fill(need, list(aims.values()), *([weapon] if isinstance(weapon, str) else weapon))
        plan.cover(need, quiet if auto else cities.values(), 1)                 # Better a MIRV for one of them than nothing

    def _launch(self, plan: Plan, remarks: Remarks) -> list[Shot]:
        """Turns a plan into orders. Returns the shots that the game accepted."""
        accepted: list[Shot] = []
        for state in dict.fromkeys(shot.state for shot in plan.shots):
            shots = [shot for shot in plan.shots if shot.state == state]
            ready = {unit.id: unit for unit in self._set_state(list({shot.unit.id: shot.unit for shot in shots}.values()), state, remarks)}
            shots = [shot for shot in shots if shot.unit.id in ready]
            answers = self._fire([(ready[shot.unit.id], shot.aim) for shot in shots], remarks) if shots else []
            accepted += [shot for shot, answer in zip(shots, answers) if answer is not None]
        return accepted

    def _tell(self, shots: Sequence[Shot], plan: Plan) -> str:
        """Who fires what at whom, and what comes down where and when."""
        parts = []
        for weapon in dict.fromkeys(shot.weapon for shot in shots):
            group, kind = [shot for shot in shots if shot.weapon == weapon], {"mirv": "MIRV", "doomsday": "doomsday missile"}.get(weapon, "missile")
            first: dict[str, float] = {}
            for shot in group:
                first[shot.aim.label] = min(first.get(shot.aim.label, math.inf), shot.lands[0][1])
            aimed = Counter(shot.aim.label for shot in group)
            shooters = who({shot.unit.id: shot.unit for shot in group}.values())
            if weapon == "mirv":
                parts.append(f"{plural(len(group), kind)} ordered from {shooters}, aimed at {', '.join(f'{label} {number}' for label, number in aimed.items())}. {self._tell_warheads(group, plan)}")
            else:
                parts.append(f"{plural(len(group), kind)} ordered from {shooters}: {', '.join(f'{label} {number} (first in {first[label]:.0f} s)' for label, number in aimed.items())}.")
        besides: Counter[int] = Counter()
        for shot in shots:
            for id, _ in shot.lands:
                besides.update(plan.blast.beside(id))
        if besides:
            hurt = ", ".join(f"{ref('e', id)} {plan.kinds[id]} {number}" for id, number in besides.items())
            parts.append(f"Buildings within two degrees of a hit are hit as well: {hurt}.")
        return " ".join(parts)

    def _tell_warheads(self, shots: Sequence[Shot], plan: Plan) -> str:
        """What the warheads of MIRVs hit. The largest cities by name."""
        hits = Counter(id for shot in shots for id, _ in shot.lands if id is not None)
        times = [when for shot in shots for _, when in shot.lands]
        alive = sorted((city for id in hits if (city := plan.cities.get(id)) and city.population >= NOBODY_LEFT), key=lambda city: -city.population)
        shown = alive if len(alive) <= MOST_NAMED + 1 else alive[:MOST_NAMED]
        named = ", ".join(f"{ref('c', city.id)} {city.name} {hits[city.id]}" for city in shown) + (f" and {len(alive) - len(shown)} smaller ones" if len(alive) > len(shown) else "")
        text = f"{'It' if len(shots) == 1 else 'Each'} splits half-way into {WARHEADS} warheads, which come down in {min(times):.0f} to {max(times):.0f} s: {named}."
        wasted = sum(number for id, number in hits.items() if id in plan.cities and plan.cities[id].population < NOBODY_LEFT)
        truce = sorted({city.team for city in alive if (team := self.board.team(city.team)) and team.we_ceasefire})
        if wasted:
            text += f" {wasted} of them fall where nobody is left."
        if truce:
            text += f" Some hit {' and '.join(f't{id}' for id in truce)}, with whom you have a ceasefire: a MIRV does not know of it."
        return text

    # -----------------------------------------------------------------------------------------------------------------
    # Everything else that units do

    def order(
        self,
        units: Annotated[list[str], Doc('Your units or fleets: ["u57", "f3"], ["all silos"], ["idle airbases"]')],
        action: Annotated[Literal["set_state", "attack", "move", "land", "cancel"], Doc(
            "set_state: switch to `state`. attack: fire at `target`, or launch aircraft to `to`. move: sail or fly to `to`. land: aircraft return to a base. "
            "cancel: forget waiting orders, and a fleet stops")],
        *,
        state: Annotated[str | None, Doc("silo: defend, launch, doomsday. airbase: fighters, bombers. carrier: fighters, bombers, antisub. sub: passive, active, launch, mirv. bomber: naval, "
                                         "launch. In doomsday and mirv a silo or submarine fires its 10 extra missiles. With attack: switch to this state first")] = None,
        target: Annotated[str | None, Doc('What to attack or where to land: "e230", "c31". Several, "e230, e231", are shared out among the units')] = None,
        to: Annotated[str | None, Doc('Where to go or to send aircraft: a city, region or sea by name, or a position: "69N 33E" or "longitude,latitude". Aircraft also "towards t1", which is as far as their fuel '
                                      'lasts, and to several places: "Moscow; Omsk". Fleets sail to several one after the other')] = None,
        count: Annotated[int | None, Doc("attack: how many aircraft or missiles from each unit. Without it one, or as many as there are places. Ships go on firing by themselves", 1, 10)] = None,
    ) -> Outcome:
        """Gives an order to units or whole fleets: change state, sail, send fighters to scout, attack ships and aircraft, land.

        Scouting shows you where the enemy's silos are: order(units=["u70"], action="attack", state="fighters", to="Moscow"). Use strike for nuclear missiles from silos
        and submarines.
        """
        self._look()
        remarks = Remarks()
        chosen = self._named(units, remarks)
        if action == "move":
            return self._move(units, chosen, to or target, remarks)
        if action == "set_state":
            if not state:
                raise ToolFailure("Say which state.")
            return self._change_state(chosen, state, remarks)
        if action == "land":
            return self._land(chosen, target or to, remarks)
        if action == "cancel":
            accepted = self._give([("clear_orders", {"id": unit.id}) for unit in chosen], remarks)
            self._touch(chosen if accepted else [])
            done = [f"{plural(accepted, 'unit')} forgot {'its' if accepted == 1 else 'their'} waiting orders."] if accepted else []
            for fleet in map(self.board.fleet, dict.fromkeys(unit.fleet for unit in chosen if unit.fleet is not None)):
                self._ways.pop(fleet.id if fleet else -1, None)
                if fleet and fleet.moving:
                    text = self._sail(fleet, _Water(self.client, "where it is", fleet.lon, fleet.lat, ROOM_FOR_FLEETS, literal=False), remarks)
                    done += [f"{ref('f', fleet.id)} stops: {text}."] if text else []
            return self._answer(" ".join(done), remarks)
        return self._attack(units, chosen, state, target, to, count, remarks)

    def _named(self, names: Sequence[str], remarks: Remarks) -> list[Unit]:
        """Our units by their names. If some are gone, the others do what is wanted all the same: in a battle a second call comes too late."""
        gone: list[str] = []
        units = self.resolver.units(names, gone)
        if gone:
            remarks.note(f"Not there any more: {', '.join(gone)}.")
        return units

    def _change_state(self, units: Sequence[Unit], state: str, remarks: Remarks) -> Outcome:
        able = [unit for unit in units if any(mode.name == state for mode in self.board.modes(unit.type)) or not self.board.modes(unit.type)]
        if not able:
            kinds = sorted({unit.type for unit in units})
            raise ToolFailure(" ".join(f"A {kind} has the states {', '.join(mode.name for mode in self.board.modes(kind))}." for kind in kinds))
        done = self._set_state(able, state, remarks)
        waits: dict[int, list[Unit]] = {}
        for unit in done:
            waits.setdefault(round(unit.busy_for), []).append(unit)
        parts = [f"{who(group)}{f' ready in {wait} s' if wait > 0 else ' ready'}" for wait, group in sorted(waits.items())]
        return self._answer(f"In state {state}: {', '.join(parts)}." if done else "", remarks)

    def _move(self, names: Sequence[str], units: Sequence[Unit], goal: str | None, remarks: Remarks) -> Outcome:
        if not goal:
            raise ToolFailure("Say where to go with `to`.")
        places = self.resolver.wishes(goal)
        name, lon, lat = places[0].label, places[0].lon, places[0].lat
        joined = self.board.fleet(reference[1]) if (reference := parse_ref(goal)) and reference[0] == "f" else None
        if joined and joined.moving and joined.target:          # Whoever wants to join a fleet goes where it is going
            lon, lat = joined.target["lon"], joined.target["lat"]
        units = self._at_hand(units, names, places, remarks)
        fleets = [fleet for fleet in map(self.board.fleet, dict.fromkeys(unit.fleet for unit in units if unit.fleet is not None)) if fleet]
        planes = [unit for unit in units if unit.type in AIRCRAFT]
        if not fleets and not planes:
            raise ToolFailure("Only fleets and aircraft in the air can move.")
        sea = next((sea for sea in SEAS if sea.name == name), None)
        water = _Water(self.client, name, lon, lat, max(ROOM_FOR_FLEETS, sea.size) if sea else ROOM_FOR_FLEETS, literal=places[0].exact)
        ordered = {fleet.id for fleet in fleets}
        for other in self.board.state.fleets:       # Those that got the same order make room for each other as they go
            if other.id not in ordered:
                water.taken.append((ref("f", other.id), *((other.target["lon"], other.target["lat"]) if other.moving and other.target else (other.lon, other.lat))))
        done, moved = [], list[Unit]()
        for fleet in fleets:
            self._ways.pop(fleet.id, None)
            text = self._sail(fleet, water, remarks)
            moved += self.resolver.fleet_units(fleet) if text else []
            if text and len(places) > 1:
                self._ways[fleet.id] = list(places)
                text += f", and from there on by itself to {', then to '.join(place.label for place in places[1:])}"
            done += [text] if text else []
        if water.close:
            danger = "One missile sinks every ship within two degrees." if self.board.state.defcon == 1 else "That is good in a battle. From DEFCON 1 on, one missile sinks every ship within two degrees."
            remarks.note(f"Close together will be {', '.join(water.close)}. {danger}")
        for place, group in (self._share_places(planes, places) if planes else {}).items():
            flying = []
            for plane in group:
                try:
                    self.client.move(plane.id, place.lon, place.lat)
                    flying.append(plane)
                except ApiError as error:
                    remarks.refuse(error.message, ref("u", plane.id))
            moved += flying
            if flying:
                done.append(f"{who(flying)} {'flies' if len(flying) == 1 else 'fly'} to {place.label}")
                self._warn_of_fuel(flying, place.lon, place.lat, remarks)
        self._touch([unit for unit in units if any(one.id == unit.id for one in moved)])
        return self._answer("; ".join(done) + "." if done else "", remarks)

    def sail_on(self) -> list[str]:
        """Sends fleets that have reached one place of their way on to the next. For whoever looks at the match all the time (autopilot.Reflexes). Returns what it did."""
        done = []
        for id, places in list(self._ways.items()):
            fleet = self.board.fleet(id)
            if fleet is None or not fleet.moving and geo.distance(fleet.lon, fleet.lat, places[0].lon, places[0].lat) > ROOM_FOR_FLEETS:
                del self._ways[id]                  # Sunk, or stopped on its way: its submarines have come up, or somebody has ordered something else
            elif not fleet.moving:
                self._ways[id] = places = places[1:]
                if len(places) == 1:
                    del self._ways[id]
                remarks = Remarks()
                text = self._sail(fleet, _Water(self.client, places[0].label, places[0].lon, places[0].lat, ROOM_FOR_FLEETS, places[0].exact), remarks)
                done.append(" ".join(filter(None, [f"{text}." if text else "", *remarks.notes, remarks.refusals])))
        return done

    @staticmethod
    def _share_places(planes: Sequence[Unit], places: Sequence[Wish]) -> dict[Wish, list[Unit]]:
        """Which aircraft goes where: every place gets the nearest one that is left, in turns."""
        if len(places) == 1:
            return {places[0]: list(planes)}
        shared: dict[Wish, list[Unit]] = {place: [] for place in places}
        left = list(planes)
        while left:
            for place in places:
                if left:
                    plane = min(left, key=lambda plane: geo.distance(plane.lon, plane.lat, place.lon, place.lat))         # noqa: B023 - used at once
                    left.remove(plane)
                    shared[place].append(plane)
        return shared

    def _warn_of_fuel(self, planes: Sequence[Unit], lon: float, lat: float, remarks: Remarks) -> None:
        """Says which aircraft do not get there, and which do not come back."""
        home = min((geo.distance(pad.lon, pad.lat, lon, lat) for pad in self.board.units("airbase", "carrier")), default=math.inf)
        short: list[str] = []
        last: list[str] = []
        for plane in planes:
            way = geo.distance(plane.lon, plane.lat, lon, lat)
            if plane.fuel is not None and plane.fuel < way + home:
                (short if plane.fuel < way else last).append(f"{ref('u', plane.id)} (fuel for {plane.fuel:.0f} degrees, {way:.0f} to fly)")
        if short:
            remarks.note(f"Lost on the way: {', '.join(short)}.")
        if last:
            remarks.note(f"No fuel for the way back: {', '.join(last)}.")

    def _sail(self, fleet: Fleet, water: _Water, remarks: Remarks) -> str:
        """Sends a fleet as near to a place as its formation fits. Returns what it does, nothing if it cannot."""
        name = ref("f", fleet.id)
        spot = water.spot_for(fleet)
        if spot is None and water.fits_anywhere(fleet):
            remarks.refuse(f"There is no water left around {water.name} that is not full of your own ships, so they stay where they are.", name)
            return ""
        if spot is None:
            water.seas = water.seas or self._seas_within_reach(fleet, water.lon, water.lat)
            remarks.refuse(f"{self._closed(water.name) or f'No fleet of this size can go there, nor within {water.reach:.0f} degrees of it. {water.why}.'} {water.seas}", name)
            return ""
        far, lon, lat = spot
        try:
            way = water.way(fleet, lon, lat)
            self.client.move_fleet(fleet.id, lon, lat)
        except ApiError as error:
            remarks.refuse(error.message, name)
            return ""
        near = [f"{other} ({gap:.0f} degrees)" for other, x, y in water.taken if (gap := geo.distance(lon, lat, x, y)) < TOO_NEAR]
        water.close += [f"{name} and {other}" for other in near]
        water.taken.append((name, lon, lat))
        firing = [ship for ship in self.resolver.fleet_units(fleet) if ship.state in NUCLEAR_STATES.get(ship.type, ())]
        if firing:
            remarks.note(f"{who(firing)} {'dives' if len(firing) == 1 else 'dive'} and {'fires' if len(firing) == 1 else 'fire'} no more.")
        def sails() -> bool:
            now = self.board.fleet(fleet.id)
            return now is None or geo.distance(now.lon, now.lat, lon, lat) < 0.5 or now.moving and geo.distance(*(self._course(now) or (lon, lat)), lon, lat) < 1.0

        if not self._confirm(sails):                # It took the order and forgot it, as it does now and then with one that comes just before a fleet arrives somewhere
            self.client.move_fleet(fleet.id, lon, lat)
            if not self._confirm(sails):
                remarks.note(f"The game took the order for {name}, but it does not sail there. Look at it again after the next wait.")
        goal = describe(lon, lat, "fleet")
        there = goal if water.name in goal or far >= NOT_THERE else f"{water.name} ({goal})"
        aside = ""
        voyage = self._voyage(fleet, lon, lat, way)
        if far >= NOT_THERE and water.fits_there(fleet):
            remarks.note("Fleets keep apart from each other, unless you give the position in numbers.")
        elif far >= NOT_THERE:
            why = "no ship can enter it" if self._closed(water.name) else water.why[0].lower() + water.why[1:]
            aside = f" ({far:.0f} degrees from {water.name}, because {why})"
        return f"{name} sails to {there}{aside}, {voyage}"

    def _voyage(self, fleet: Fleet, lon: float, lat: float, way: dict[str, Any]) -> str:
        """How long it takes, in words."""
        arc, told = geo.distance(fleet.lon, fleet.lat, lon, lat), float(way.get("eta") or 0.0)
        speed = min((geo.SUB_SPEED if ship.type == "sub" else geo.SHIP_SPEED for ship in map(self.board.unit, fleet.units) if ship), default=0.0)
        # The game reckons with the speed of this moment, and a fleet that turns has hardly any: "794 s" for six degrees
        if not speed:
            return f"{told:.0f} s"
        long = float(way.get("distance") or arc)
        likely, text = geo.sailing_time(long / speed, arc / speed)
        if long > DETOUR * arc and (via := self._between(fleet, lon, lat, arc)) and via[1] / speed < 0.9 * likely:
            place, total = via
            text += f' (by way of {place} it goes straight all the time and takes {total / speed:.0f} s: to="{place}; {geo.format_position(lon, lat)}")'
        return text + self._held_up(fleet, lon, lat)

    def _between(self, fleet: Fleet, lon: float, lat: float, arc: float) -> tuple[str, float] | None:
        """One place on the way from which the goal can be reached in a straight line, as it can from here, and how many degrees that makes. The game sails over a coarse net of points
        whenever land or an island is in the straight way, around Svalbard and back once, and two models found out by themselves that a point between is the cure."""
        found: list[tuple[float, str]] = []
        for part in (0.5, 0.3, 0.7):
            x, y = geo.between(fleet.lon, fleet.lat, lon, lat, part)
            for aside in (3.0, -3.0, 6.0, -6.0, 10.0, -10.0):
                a, b = map(round, geo.destination(x, y, geo.bearing(x, y, lon, lat) + 90.0, aside))            # As it is told, and will be given back
                first, second = geo.distance(fleet.lon, fleet.lat, a, b), geo.distance(a, b, lon, lat)
                if first + second > 1.4 * arc or not abs(b) < 85:
                    continue
                way = self.client.can_move_fleet(fleet.id, a, b)
                if way.get("ok") and float(way.get("distance") or 1e9) < 1.03 * first and float(self.client.measure((a, b), (lon, lat)).get("ship_distance") or 1e9) < 1.03 * second:
                    found.append((first + second, geo.format_position(a, b)))
            if found:
                break
        return (min(found)[1], min(found)[0]) if found else None

    def _held_up(self, fleet: Fleet, lon: float, lat: float) -> str:
        """That foreign warships near it, or near its goal, slow a fleet down. Three models took that for wrong sailing times."""
        if all(ship.type == "sub" for ship in map(self.board.unit, fleet.units) if ship):
            return ""
        foes = [enemy for enemy in self.board.state.enemies if enemy.type in ("battleship", "carrier") and (enemy.visible or enemy.seen_ago < 120)]
        here, there = (min(((geo.distance(x, y, enemy.lon, enemy.lat), enemy) for enemy in foes), key=lambda entry: entry[0], default=(99.0, None)) for x, y in ((fleet.lon, fleet.lat), (lon, lat)))
        arc, enemy = min(here, there, key=lambda entry: entry[0])
        if enemy is None or geo.drag(arc) > 0.75:
            return ""
        return f", and longer because warships of t{enemy.team} are {arc:.0f} degrees from {'it' if arc == here[0] else 'there'}: that near, a fleet makes {geo.drag(arc):.0%} of its speed"

    def _seas_within_reach(self, fleet: Fleet, lon: float, lat: float) -> str:
        """The nearest seas to a place that a fleet can really get to, and how long that takes."""
        found: list[tuple[str, str]] = []
        for sea in by_distance(lon, lat):
            way = self.client.can_move_fleet(fleet.id, sea.lon, sea.lat)
            if way.get("ok") and sea.name not in [name for name, _ in found]:
                found.append((sea.name, self._voyage(fleet, sea.lon, sea.lat, way)))
            if len(found) == 3:
                break
        return f"Seas near there: {', '.join(f'{name} ({time})' for name, time in found)}." if found else ""

    def _land(self, units: Sequence[Unit], home: str | None, remarks: Remarks) -> Outcome:
        planes = [unit for unit in units if unit.type in AIRCRAFT]
        if not planes:
            raise ToolFailure("Only aircraft in the air can land.")
        bases = [unit for unit in self.resolver.units([home]) if unit.type in ROOM] if home else None
        if bases == []:
            raise ToolFailure(f"{home} is neither an airbase nor a carrier.")
        done = []
        for plane in planes:
            landed = self.land_somewhere(plane, bases)
            if isinstance(landed, Unit):
                done.append(f"{ref('u', plane.id)} lands at {ref('u', landed.id)}")
                self._touch([plane])
            else:
                remarks.refuse(landed, ref("u", plane.id))
        return self._answer("; ".join(done) + "." if done else "", remarks)

    def land_somewhere(self, plane: Unit, bases: Sequence[Unit] | None = None) -> Unit | str:
        """Sends an aircraft home, to one of these bases if somebody named them. Returns the base, or why it did not work."""
        pads = self.landing_pads(plane)
        if bases is not None:                       # The nearest that has room, and if none has, the nearest: the game sends it on from there
            named = {base.id for base in bases}
            pads = [pad for pad in pads if pad.id in named] or sorted(bases, key=lambda base: geo.distance(plane.lon, plane.lat, base.lon, base.lat))[:1]
        reason = "there is no airbase or carrier with room"
        for pad in pads:
            try:
                self.client.land(plane.id, pad.id)
                self._homeward[plane.id] = pad.id
                return pad
            except ApiError as error:
                reason = error.message
        return reason

    def landing_pads(self, plane: Unit) -> list[Unit]:
        """Own airbases and carriers that have room, nearest first. Whoever flies there already has taken his."""
        others = [other for other in self.board.units(plane.type) if other.id != plane.id]
        self._homeward = {id: base for id, base in self._homeward.items() if any(other.id == id and other.landing is None for other in others)}      # The others have landed, or the game knows
        coming = Counter([*(other.landing for other in others if other.landing is not None), *self._homeward.values()])
        pads = [pad for pad in self.board.units("airbase", "carrier") if self._aboard(pad, plane.type) + coming[pad.id] < ROOM[pad.type][AIRCRAFT.index(plane.type)]]
        return sorted(pads, key=lambda pad: geo.distance(plane.lon, plane.lat, pad.lon, pad.lat))

    @staticmethod
    def _aboard(pad: Unit, type: str) -> int:
        return (pad.fighters, pad.bombers)[AIRCRAFT.index(type)] or 0

    def fits_in(self, plane: Unit) -> bool:
        """Whether the base that an aircraft is flying to will have room for it. When many come home at once, those that are nearer get it."""
        base = self.board.unit(plane.landing) if plane.landing is not None else None
        if base is None or base.type not in ROOM:
            return True
        def way(other: Unit) -> tuple[float, int]:
            return geo.distance(other.lon, other.lat, base.lon, base.lat), other.id

        before = sum(1 for other in self.board.units(plane.type) if other.landing == base.id and way(other) < way(plane))
        return self._aboard(base, plane.type) + before < ROOM[base.type][AIRCRAFT.index(plane.type)]

    def _at_hand(self, units: Sequence[Unit], names: Sequence[str], goals: Sequence[Aim | Wish], remarks: Remarks) -> list[Unit]:
        """Leaves out aircraft in the air that were only meant by a word such as "all bombers" and are far away, as long as others are near: they have something else to do."""
        named = {reference[1] for name in names for part in re.split(r"[,;]| and ", name) if (reference := parse_ref(part)) and reference[0] in ("", "u")}
        ways = {unit.id: min(geo.distance(unit.lon, unit.lat, goal.lon, goal.lat) for goal in goals) for unit in units if unit.type in AIRCRAFT and unit.id not in named}
        far = [f"{ref('u', id)} ({way:.0f} degrees)" for id, way in ways.items() if way > FAR]
        if not far or len(far) == len(ways):
            return list(units)
        remarks.note(f"Left alone, because they are far from there: {', '.join(far)}. Name them if you mean them.")
        return [unit for unit in units if ways.get(unit.id, 0.0) <= FAR]

    def _attack(self, names: Sequence[str], units: Sequence[Unit], state: str | None, target: str | None, to: str | None, count: int | None, remarks: Remarks) -> Outcome:
        if not target and not to:
            raise ToolFailure("Say what to attack with `target`, or where to send aircraft with `to`.")
        goals: list[Aim | Wish] = [aim for group in self.resolver.targets(target) for aim in group.aims] if target else list(self.resolver.wishes(str(to)))
        for goal in goals:
            if isinstance(goal, Aim):
                self._spare_friends(goal)
        ready = units = self._at_hand(units, names, goals, remarks)
        if state:
            ready = self._set_state([unit for unit in units if not self.board.modes(unit.type) or any(mode.name == state for mode in self.board.modes(unit.type))], state, remarks)
        for unit in ready:
            self._refuse_early_nukes(unit.type, unit.state)
        shots = self._share_out(ready, goals, count or min(10, max(1, math.ceil(len(goals) / max(1, len(ready))))), remarks)
        courses = {fleet.id: self._course(fleet) for fleet in map(self.board.fleet, dict.fromkeys(unit.fleet for unit, _, _ in shots if unit.fleet is not None)) if fleet}
        answers = self._fire([(unit, aim) for unit, aim, _ in shots], remarks) if shots else []
        accepted = [(unit, aim, goal, answer) for (unit, aim, goal), answer in zip(shots, answers) if answer is not None]
        armed = {unit.id: self._launcher(unit, weapon) for unit in ready for weapon, states in WEAPONS.items() if states.get(unit.type) == unit.state and unit.state in NUCLEAR_STATES.get(unit.type, ())}
        plan = Plan([], self._foreign_cities(), buildings=self._foreign_buildings())
        for unit, aim, _, _ in accepted:
            if unit.id in armed:
                plan.fire(armed[unit.id], aim)
        told = [self._tell(plan.shots, plan)] if plan.shots else []
        for goal in goals:
            group = [(unit, aim, answer) for unit, aim, chosen, answer in accepted if chosen is goal and unit.id not in armed]
            told += self._tell_flights(goal, [entry for entry in group if entry[0].state in AIRCRAFT_OF])
            told += self._tell_guns(goal, [entry for entry in group if entry[0].state not in AIRCRAFT_OF])
        pursuing = {unit.fleet for unit, _, _, answer in accepted if answer.get("pursuing")}
        for fleet in map(self.board.fleet, courses):
            now = self._course(fleet) if fleet else None
            before = courses[fleet.id] if fleet else None
            if fleet and now and fleet.id not in pursuing and (before is None or geo.distance(*now, *before) > 1.0):        # The game sends a fleet after what one of its ships attacks, and does not say so
                instead = f" and not to {describe(*before, 'fleet')} any more" if before else ""
                remarks.note(f"{ref('f', fleet.id)} sails to {describe(*now, 'fleet')} now{instead}, after what it attacks. Order it back if you do not want that.")
        return self._answer(" ".join(told), remarks)

    @staticmethod
    def _course(fleet: Fleet) -> tuple[float, float] | None:
        """Where a fleet is sailing to. None if it lies still."""
        return (fleet.target["lon"], fleet.target["lat"]) if fleet.moving and fleet.target else None

    def _share_out(self, units: Sequence[Unit], goals: Sequence[Aim | Wish], count: int, remarks: Remarks) -> list[tuple[Unit, Aim, Aim | Wish]]:
        """Who goes where: every unit has `count` shots or aircraft, and every goal gets the nearest one that is left, in turns."""
        crews: dict[int, list[Unit]] = {}           # Ships that shoot follow their target with their whole fleet, so all of a fleet get the same
        for unit in units:
            if unit.type in SHIPS and unit.state not in AIRCRAFT_OF and unit.state not in NUCLEAR_STATES.get(unit.type, ()):
                crews.setdefault(unit.fleet if unit.fleet is not None else -unit.id, []).append(unit)
        first = {crew[0].id: crew for crew in crews.values()}
        followers = {unit.id for crew in crews.values() for unit in crew[1:]}
        units = [unit for unit in units if unit.id not in followers]
        left = {unit.id: 1 if unit.id in first else count for unit in units}                # Guns go on by themselves
        shots: list[tuple[Unit, Aim, Aim | Wish]] = []
        ways = {(unit.id, index): self._flight(unit, self._aim(unit, goal)) for unit in units for index, goal in enumerate(goals) if unit.state in AIRCRAFT_OF}
        reachable = {(unit.id, index) for unit in units for index in range(len(goals)) if (unit.id, index) not in ways or ways[unit.id, index].way <= ways[unit.id, index].fuel}
        for index, goal in enumerate(goals):
            able = [unit for unit in units if (unit.id, index) in reachable]
            for unit in units if len(goals) == 1 else () if able else sorted(units, key=lambda unit: ways[unit.id, index].way)[:1]:
                if (unit.id, index) not in reachable:
                    flight = ways[unit.id, index]
                    remarks.refuse(f"{goal.label} is {flight.way:.0f} degrees from {ref('u', unit.id)}, and {a(flight.plane)} has fuel for {flight.fuel:.0f}: it would be lost on the way.", ref("u", unit.id))
        waiting, without = list(range(len(goals))), list[str]()
        while waiting:
            for index in list(waiting):
                goal = goals[index]
                able = [unit for unit in units if left[unit.id] and (unit.id, index) in reachable]
                if not able:
                    waiting.remove(index)
                    if not any(chosen is goal for _, _, chosen in shots) and any((unit.id, index) in reachable for unit in units):
                        without.append(goal.label)
                    continue
                unit = able[0] if len(goals) == 1 else min(able, key=lambda unit: geo.distance(unit.lon, unit.lat, goal.lon, goal.lat))
                left[unit.id] -= 1
                shots += [(member, self._aim(member, goal), goal) for member in first.get(unit.id, [unit])]
        if without:
            remarks.note(f"Nobody was left for {', '.join(without)}: several targets are shared out among the units"
                         + (", and a fleet attacks one at a time. Attack the next when this is done." if crews else ". Name more units, or a higher count."))
        return shots

    def _aim(self, unit: Unit, goal: Aim | Wish) -> Aim:
        """Where an aircraft of this base goes: to its goal, or "towards" it as far as its fuel lasts."""
        if isinstance(goal, Aim):
            return goal
        lon, lat, label = goal.lon, goal.lat, goal.label
        if goal.towards and unit.state in AIRCRAFT_OF:
            way, most = geo.distance(unit.lon, unit.lat, lon, lat), FUEL[AIRCRAFT_OF[unit.state]] - 1.0
            if way > most:
                lon, lat = geo.between(unit.lon, unit.lat, lon, lat, most / way)
                label = describe(lon, lat)
        return Aim(None, None, "place", lon, lat, label)

    def _tell_flights(self, goal: Aim | Wish, group: Sequence[tuple[Unit, Aim, dict[str, Any]]]) -> list[str]:
        """Which aircraft go there, how long they take, and whether they come back."""
        told = []
        for state in dict.fromkeys(unit.state for unit, _, _ in group):
            bases = {unit.id: (unit, aim, answer) for unit, aim, answer in group if unit.state == state}
            numbers = Counter(unit.id for unit, _, _ in group)
            parts = []
            for id, (unit, aim, answer) in bases.items():
                flight = self._flight(unit, aim)
                parts.append(f"{numbers[id]} from u{id} ({f'as far as {aim.label}, ' if aim.label != goal.label else ''}{flight.way:.0f} degrees, "
                             f"{float(answer.get('flight_time') or flight.way / SPEED[flight.plane]):.0f} s{'' if flight.returns else ', no fuel to come back'})")
            told.append(f"{AIRCRAFT_OF[str(state)].capitalize()}s {'towards' if isinstance(goal, Wish) and goal.towards else 'to'} {goal.label}: {', '.join(parts)}.")
        return told

    def _tell_guns(self, goal: Aim | Wish, group: Sequence[tuple[Unit, Aim, dict[str, Any]]]) -> list[str]:
        """Ships and aircraft that shoot. A ship does not stop after one shot, and its whole fleet sails after what is out of its reach."""
        if not group:
            return []
        units = list({unit.id: unit for unit, _, _ in group}.values())
        odds = sorted({round(float(answer["odds"])) for _, _, answer in group if answer.get("odds")})
        chance = f", {'-'.join(map(str, [odds[0], odds[-1]] if len(odds) > 1 else odds))}% to hit with each shot" if odds else ""
        text = f"{who(units)} {'attacks' if len(units) == 1 else 'attack'} {goal.label}{chance}."
        ships = [unit for unit in units if unit.type in SHIPS]
        if ships:
            text += f" {'It goes' if len(ships) == 1 else 'They go'} on until it is sunk or out of sight."
        after = list(dict.fromkeys(ref("f", unit.fleet) for unit, _, answer in group if answer.get("pursuing") and unit.fleet is not None))
        if after:
            text += f" It is out of reach, so {', '.join(after)} {'sails' if len(after) == 1 else 'sail'} there with all ships."
            if len(after) > 1:
                text += " They will be close together, and one missile sinks every ship within two degrees."
        elif fleets := list(dict.fromkeys(ref("f", ship.fleet) for ship in ships if ship.fleet is not None)):          # Somebody gave the course again and again, and the game changed it again
            text += (f" Whatever its course was, {fleets[0]} follows it now until it is 5 degrees away." if len(fleets) == 1 else f" Whatever their course was, {', '.join(fleets)} follow it now until they are "
                     "5 degrees away.") + " To hold a course: cancel, then move. Ships fire by themselves at what comes near."
        return [text]

    def _flight(self, base: Unit, aim: Aim) -> Flight:
        """The way of an aircraft from its base to a target, and whether its fuel lasts for the way back to any base of ours."""
        plane = AIRCRAFT_OF[str(base.state)]
        way = geo.distance(base.lon, base.lat, aim.lon, aim.lat)
        home = min((geo.distance(pad.lon, pad.lat, aim.lon, aim.lat) for pad in self.board.units("airbase", "carrier")), default=way)
        return Flight(plane, way, FUEL[plane], way + home < FUEL[plane] - 1.0)

    # -----------------------------------------------------------------------------------------------------------------
    # Other players

    def diplomacy(
        self,
        action: Annotated[Literal["ceasefire", "end_ceasefire", "share_radar", "stop_sharing_radar", "propose_alliance", "leave_alliance", "propose_kick", "vote_yes",
                                  "vote_no"], Doc("What to do")],
        team: Annotated[str | None, Doc('The other team, such as "t0"')] = None,
        vote: Annotated[int | None, Doc("Number of the open vote, for vote_yes and vote_no")] = None,
    ) -> Outcome:
        """Deals with other teams: ceasefire, joining or leaving an alliance, voting. Computer players make no deals, vote on nothing and never answer.

        A ceasefire binds only you: your units hold their fire, your silos do not shoot at his missiles either, and your missiles that fly to him at that moment destroy themselves. What you order
        later flies. He is not told and has to do the same himself, and a MIRV does not know of it. Whoever joins or leaves an alliance loses all his ceasefires, and others theirs with him: before
        DEFCON 1 yours are set again for you, unless you left. Allies see each other's radar, win and lose separately, and may betray you. Lending radar to others works in few matches.
        """
        self._look()
        if action.startswith("vote"):
            open_votes = [int(entry["vote"]) for entry in self.board.state.votes if entry.get("vote") is not None]
            if vote is None and len(open_votes) == 1:
                vote = open_votes[0]
            if vote is None:
                raise ToolFailure(f"Say which vote. Open votes: {', '.join(map(str, open_votes)) or 'none'}.")
            try:
                self.client.vote(vote, action.removeprefix("vote_"))
            except ApiError as error:
                ended = next((event.data["result"] for event in reversed(self.board.events) if event.event == "vote" and event.data.get("vote") == vote and event.data.get("result")), None)
                raise ToolFailure(f"Vote {vote} is over, it ended with {ended}. A vote ends as soon as enough have answered." if ended else error.message) from None
            return Outcome(f"You voted {action.removeprefix('vote_')} in vote {vote}.")
        if action == "leave_alliance":
            gone = [f"t{other.id} {other.name}" for other in self.board.state.teams if other.we_ceasefire and not other.ally and other.id != self.board.me]
            self.client.propose("leave")
            self.truces.clear()                     # Whoever leaves turns against somebody. What he keeps is his to say
            return Outcome("You leave the alliance." + (f" With that the game forgets your ceasefires with {' and '.join(gone)} too: your units fire at them from now on. Set them again if you want to keep them."
                                                        if gone else ""))
        if not team:
            raise ToolFailure("Say which team.")
        id = self.resolver.team(team)
        other = next(found for found in self.board.state.teams if found.id == id)
        name, computer = f"t{id} {other.name}", other.kind == "cpu"
        if action == "ceasefire":
            flying = self._flying_to(id)
            if flying and self._warned.get(id, -1e9) < self.board.time - 300:
                self._warned[id] = self.board.time
                raise ToolFailure(f"{plural(flying, 'missile')} of yours {'is' if flying == 1 else 'are'} on the way to {name}, and a ceasefire destroys them in the air. Call this again if you want that.")
            self.client.ceasefire(id, True)
            self.truces[id] = False
            return Outcome(f"Your units hold their fire at {name} from now on, and your silos let his missiles through." + (f" {plural(flying, 'missile')} on the way to him destroy themselves." if flying else "")
                           + (" He is a computer player and goes on as before." if computer else " He is not told. Say it in the chat if he shall do the same."))
        if action == "end_ceasefire":
            self.client.ceasefire(id, False)            # Also if we see none: one that was made a moment ago does not show yet
            self.truces.pop(id, None)
            return Outcome(f"The ceasefire with {name} is over. Your units fire at him again." if other.we_ceasefire else f"There is no ceasefire with {name} now. Your units fire at him.")
        if action in ("share_radar", "stop_sharing_radar"):
            self.client.share_radar(id, action == "share_radar")
            return Outcome(f"{name} {'sees what your radar sees' if action == 'share_radar' else 'does not see any more what your radar sees'}.")
        if action == "propose_alliance" and computer:
            raise ToolFailure(f"{name} is a computer player. They never vote, so nobody can join them.")
        if action == "propose_kick" and not other.ally:
            raise ToolFailure(f"{name} is not your ally, and only an ally can be thrown out of an alliance.")
        join = action == "propose_alliance"
        self.client.propose("join" if join else "kick", id)
        asked = f"{name} was asked whether you may join his alliance." if join else f"The other allies were asked whether {name} shall leave the alliance."
        return Outcome(f"{asked} The vote is open for a minute of real time, and wait() tells how it ends.")

    def lost_truces(self) -> list[Team]:
        """Those with whom we have set a ceasefire that the game has forgotten since. It does so whenever one of the two joins or leaves an alliance, and tells nobody (runs/tools/after/sides.txt)."""
        lost = []
        for team in self.board.state.teams:
            if team.id not in self.truces:
                continue
            if team.ally:                           # That is more than a ceasefire, and whoever breaks it shall not find one below it
                del self.truces[team.id]
            elif team.we_ceasefire:
                self.truces[team.id] = True
            elif self.truces[team.id]:
                lost.append(team)
        return lost

    def keep_truces(self) -> list[str]:
        """Sets those again, for whoever looks at the match all the time (autopilot.Reflexes): four players who had promised each other a truce at sea found two ships sunk before they knew of it. Not
        after DEFCON 1: a ceasefire leaves us without defence against his missiles, so that is for the player to decide. Returns what it did."""
        done = []
        for team in self.lost_truces() if self.board.state.defcon > 1 else ():
            try:
                self.client.ceasefire(team.id, True)
            except ApiError:
                continue
            self.truces[team.id] = False
            done.append(f"your ceasefire with t{team.id} {team.name} is set again, the game had forgotten it because one of you has changed his alliance")
        return done

    def _flying_to(self, team: int) -> int:
        """How many missiles of ours are on the way to cities and buildings of a team."""
        owners = {city.id: city.team for city in self.board.state.cities} | {enemy.id: enemy.team for enemy in self.board.state.enemies}
        return sum(number for target, number in self.board.on_the_way().items() if owners.get(target) == team)

    def chat(
        self,
        text: Annotated[str | None, Doc("One or two short sentences, plain text. Without it you read again what was said so far")] = None,
        to: Annotated[str, Doc('"all", "allies", or one player such as "t1", who alone reads it then. Without a text: only what he said, and you to him')] = "all",
    ) -> Outcome:
        """Talks to the other players in the game's chat: to everybody, to your allies, or to one of them in private. Without a text it shows the whole conversation again.

        Negotiate, threaten, bluff, promise, and answer when somebody talks to you: persons and language models do, the computer players are scripts and never answer. Lines are short in this
        game: long ones are split, and what does not fit into three lines is dropped.
        """
        if text is None:
            return Outcome(self._said_so_far(to))
        channel: str | int = {"all": "public", "public": "public", "everybody": "public", "allies": "alliance", "alliance": "alliance"}.get(to.strip().lower(), "")
        if channel == "":
            self.board.refresh()
        in_match = self.board.status.phase in ("playing", "finished")
        seats = {seat.id: seat for seat in self.board.status.teams if seat.kind != "me"}
        if channel == "":                           # In the lobby there are seats and no teams yet, and whoever wants an ally begins there
            channel = self.resolver.team(to) if in_match else next((id for id, seat in seats.items() if to.strip().lower() in (f"t{id}", str(id), seat.name.lower())), -1)
            if channel == -1:
                raise ToolFailure(f"There is nobody called {to} here. Others: {', '.join(f't{id} {seat.name}' for id, seat in seats.items()) or 'nobody'}.")
        parts = tidy_chat(text)
        if not parts:
            raise ToolFailure("There is nothing left to say after removing what the game cannot show.")
        for part in parts:
            self.client.chat(part, channel)
        if self.on_chat is not None:
            self.on_chat(" ".join(parts), to)
        other: Team | Seat | None = next((team for team in self.board.state.teams if team.id == channel), None) or (seats.get(channel) if isinstance(channel, int) else None)
        name = f"t{channel} {other.name}" if other else to
        whom = {"public": "all", "alliance": "your allies alone"}.get(str(channel), f"{name} alone")
        self.said.append((self.board.time, max((event.seq for event in self.board.events), default=0) + 0.5, whom, " ".join(parts)))
        alone = channel == "alliance" and in_match and not any(team.ally for team in self.board.state.teams)
        return Outcome(f"Said to {whom}: {' '.join(parts)}" + (" (You have no allies, so nobody reads that.)" if alone else " (He is a computer player and never answers.)" if other and other.kind == "cpu" else ""))

    def _said_so_far(self, to: str = "all", most: int = 60) -> str:
        """The conversation of this match, ours and theirs, with who could read each line. All of it, or that with one player: what he has promised, in a war of an hour with 262 lines."""
        self.board.refresh()
        seats = {seat.id: seat.name for seat in self.board.status.teams if seat.kind != "me"}
        him = next((id for id, name in seats.items() if to.strip().lower() in (f"t{id}", str(id), name.lower())), None)
        lines = [(when, after, f"you to {whom}: {quote(text)}") for when, after, whom, text in self.said if him is None or whom == "all" or whom.startswith(f"t{him} ")]
        for event, who, channel, text in conversation(self.board.talk, self.board.me):
            if him is not None and who != him:
                continue
            name = f"t{who} {self.board.team_name(who)}" if who >= 0 else f"a spectator, {quote(str(event.data.get('name')))},"
            lines.append((event.time, float(event.seq), f"{name} to {channel}: {quote(text)}"))
        lines.sort(key=lambda line: line[:2])       # In the lobby the clock stands still
        shown = [f"  {clock(when)} {line}" for when, _, line in lines[-most:]]
        rest = f", the last {most} of {len(lines)} lines{'' if him is not None else ' (with to=t1 those of one player)'}" if len(lines) > most else ""
        return "\n".join([f"THE CHAT SO FAR, words of players{rest}:", *shown]) if shown else "Nobody has said anything yet."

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


def conversation(events: Iterable[Event], me: int) -> list[tuple[Event, int, str, str]]:
    """What others have said in the chat, without the notices of the game itself: the last event of each message, the sender, who could read it, and the words. A long message goes out in
    two or three lines of 120 letters, and comes back as one here: read as three they looked like three thoughts, and like somebody who does not finish his sentences."""
    said: list[tuple[Event, int, str, str]] = []
    for event in events:
        if event.event != "chat":
            continue
        who, to, text = read_chat(event)
        if who == me or who < 0 and not event.data.get("name"):
            continue
        last = said[-1] if said else None
        if last and last[1:3] == (who, to) and last[0].data.get("name") == event.data.get("name") and event.time - last[0].time <= 1.0 and len(read_chat(last[0])[2]) > CHAT_LIMIT // 3:
            said[-1] = (event, who, to, f"{last[3]} {text}")
        else:
            said.append((event, who, to, text))
    return said


def tidy_chat(text: str, limit: int = CHAT_LIMIT, most: int = 3) -> list[str]:
    """Splits a message into lines that the game can show.

    Percent signs are spelled out: the chat window of the original game uses messages as format strings, so that "50% sure" can crash the
    other players. A leading slash would be a command.
    """
    text = "".join({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-", "\u2026": "..."}.get(letter, letter) for letter in text)
    text = "".join(letter for letter in unicodedata.normalize("NFKC", text).replace("%", " percent") if letter.isspace() or "\x20" <= letter <= "\xff" and letter.isprintable())
    text = re.sub(r"\s+", " ", text).strip().lstrip("/ ")
    parts: list[str] = []
    while text and len(parts) < most:
        if len(text) <= limit:
            parts.append(text)
            break
        sentence = max(text.rfind(mark, 0, limit) + 1 for mark in (". ", "! ", "? ")) if len(parts) < most - 1 else 0
        cut = max(sentence, text.rfind(", ", 0, limit) + 1) if len(parts) < most - 1 else 0
        if cut < limit // 3:                        # A short sentence may stand alone if there is room for all the rest
            fits = len(text) - sentence <= limit * (most - len(parts) - 1) and not text[sentence:].lstrip().startswith("/")
            cut = sentence if sentence > 1 and fits else text.rfind(" ", 0, limit)
        cut = cut if cut > 0 else limit
        while text[cut:].lstrip().startswith("/") and (earlier := text.rfind(" ", 0, cut)) > 0:       # The game takes a line that begins so for a command
            cut = earlier
        parts.append(text[:cut].strip())
        text = text[cut:].strip().lstrip("/ ")
    return parts
