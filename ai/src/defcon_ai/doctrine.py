"""Standing orders for the built-in player: somebody who thinks decides what the war is about, and the rules carry it out at their own speed.

A language model needs many seconds for a thought, and a person has two hands, so neither should have to fire every missile. They set a doctrine instead:
a few words from short lists, which hold until they are changed. The autopilot reads it at every step (autopilot.py). What nobody has said is what won most
matches in the arena (arena.py), so a match without any orders is played as well as we know how.

    doctrine = Doctrine().changed({"release": "when_attacked", "first": ["t3", "c31"]})     only what is named changes
    doctrine.describe()                                                                     what was ordered, in plain words
    schema(["t1", "t2", "t3", "c31"])                                                       the JSON schema that a small model can be held to
    moment(board, asked)                                                                    whether it is worth asking somebody now, and for which orders
"""

from __future__ import annotations

import dataclasses
import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Any, Callable, Collection, Literal, Mapping, Sequence

from . import geo
from .board import Board
from .tooling import Doc, Outcome, Tool, ToolFailure, check, description, parameters

DEFCON_1 = 1800.0               # Game time at which nuclear weapons are allowed
LAST_WORD = 120.0               # Seconds before that at which the opening has to be decided
FIRST_EXCHANGE = 360.0          # Seconds after the first missile until it is worth asking who is left
PATIENCE = 120.0                # Seconds for which the rules wait with building until a commander has said towards whom
DEAD_HAND_AFTER = 300.0         # Seconds without a word from the commander after which the dead hand strikes back for him, once our land is hit
LISTS = ("first", "spare")

# For each order: what it is called in the report, what it decides, and what each word makes the autopilot do. Models choose from these texts alone
WORDS: dict[str, tuple[str, str, dict[str, str]]] = {
    "release": ("Nuclear weapons", "When to fire nuclear weapons", {
        "at_once": "as soon as DEFCON 1 allows it", "when_attacked": "when an enemy has fired one",
        "after_their_silos": "when half of the enemy silos that we know are firing and so do not defend, or when the match is about to end",
        "hold": "not until this order is changed"}),
    "aim": ("Targets", "What to hit first", {
        "both": "whatever is worth most, cities or silos", "cities": "people, and silos only when no city is left", "silos": "every silo that we know or can guess, then cities"}),
    "mirv": ("MIRVs", "The submarines' 10 extra missiles each, every one with 10 warheads", {
        "at_once": "fire them first", "reserve": "keep them for silos that begin to fire, and for the end", "never": "never fire them"}),
    "doomsday": ("Doomsday missiles", "The silos' 10 extra missiles each, all fired within seconds", {
        "at_once": "fire them first", "reserve": "keep them for silos that begin to fire near us, and for the end", "never": "never fire them"}),
    "silos": ("Silos", "What our silos do from DEFCON 1 on", {
        "defend": "all shoot down missiles, and fire their own 40 minutes after DEFCON 1 or when the match is about to end", "half": "half fire, the others defend", "all_out": "all fire, and defend when they are empty"}),
    "submarines": ("Submarines", "Where our submarines wait for DEFCON 1", {
        "coasts": "close to the enemy's people", "home": "hidden near home"}),
    "fleets": ("Warships", "Where our battleships and carriers go", {
        "coasts": "to the enemy's coast, to fight there and to see his silos", "between": "together to a place between us and the nearest enemy", "home": "where submarines come up to fire at us, and the carriers look for them there"}),
    "fighters": ("Fighters", "What our fighters do", {
        "scout": "look for enemy silos", "guard": "shoot down bombers that come near", "stay": "stay on the ground"}),
    "bombers": ("Bombers", "What our bombers do", {
        "strike": "carry nuclear missiles to the enemy", "ships": "one at every enemy ship that we see in their reach", "stay": "stay on the ground"}),
    "ending": ("At the end", "What to do when the match is about to end", {
        "fire_everything": "fire all that is left", "keep_defending": "the silos go on defending"}),
    "dead_hand": ("Dead hand", "What happens if our land is hit and nothing is heard from you", {
        "off": "nothing by itself", "armed": f"armed. If nuclear weapons have hit our land and the commander is silent for {DEAD_HAND_AFTER / 60:.0f} minutes of the match, all that is left goes at "
                                             "those who hit us, whatever else is ordered. Silos defend first while many missiles come in"}),
}


def meaning(name: str, word: str) -> str:
    """What the word of an order makes us do, for a line in which the word stands already."""
    if name == "turn":
        return "then our alliance and our ceasefire with them end, and we fire at them first. Nobody is told before" if word else "nobody"
    return WORDS[name][2][word].removeprefix(f"{word}. ")


def _doc(name: str) -> Doc:
    return Doc(f"{WORDS[name][1]}. " + "; ".join(f"{word}: {meaning(name, word)}" for word in WORDS[name][2]))


@dataclass(frozen=True)
class Doctrine:
    """The orders in force. The defaults are what has won most in the arena."""

    release: Annotated[Literal["at_once", "when_attacked", "after_their_silos", "hold"], _doc("release")] = "at_once"
    first: Annotated[list[str], Doc("Teams (t1), cities (c31) or buildings (e210) to hit before all others, the most important first. [] for none")] = field(default_factory=list)
    spare: Annotated[list[str], Doc("Teams, cities or buildings that we do not fire at. [] for none")] = field(default_factory=list)
    aim: Annotated[Literal["both", "cities", "silos"], _doc("aim")] = "both"
    mirv: Annotated[Literal["at_once", "reserve", "never"], _doc("mirv")] = "at_once"
    doomsday: Annotated[Literal["at_once", "reserve", "never"], _doc("doomsday")] = "reserve"
    silos: Annotated[Literal["defend", "half", "all_out"], _doc("silos")] = "defend"
    submarines: Annotated[Literal["coasts", "home"], _doc("submarines")] = "coasts"
    fleets: Annotated[Literal["coasts", "between", "home"], _doc("fleets")] = "between"
    fighters: Annotated[Literal["scout", "guard", "stay"], _doc("fighters")] = "scout"
    bombers: Annotated[Literal["strike", "ships", "stay"], _doc("bombers")] = "strike"
    ending: Annotated[Literal["fire_everything", "keep_defending"], _doc("ending")] = "fire_everything"
    dead_hand: Annotated[Literal["off", "armed"], _doc("dead_hand")] = "off"
    turn: Annotated[str, Doc('Whom we turn on, and when: "t1 t3 at 30:00", or "t1 now". At that second we leave the alliance with them, end the ceasefire, and fire at them before all others, whatever else '
                             'is ordered. Nobody is told before. Other friends stay spared. "nobody" takes it back')] = ""

    # -----------------------------------------------------------------------------------------------------------------

    def changed(self, update: Mapping[str, Any], names: Sequence[str] = ()) -> "Doctrine":
        """These orders with what `update` names changed. What is left out or null stays as it is. Raises a ToolFailure that says what is wrong with it.

        `names`: the teams, cities and buildings that there are, if they shall be checked."""
        if not isinstance(update, Mapping):
            raise ToolFailure('Orders must be a JSON object, for example {"release": "when_attacked"}.')
        tidy = dict(update)
        for key, value in update.items():
            if key in WORDS and isinstance(value, str):
                tidy[key] = re.sub(r"[\s-]+", "_", value.strip().lower())
            if key in LISTS and value is not None:          # "t1, c31" is a list, too
                words = re.split(r"[\s,;]+", value) if isinstance(value, str) else value if isinstance(value, (list, tuple)) else [value]
                tidy[key] = [str(word).strip().lower() for word in words if str(word).strip()]
        orders = check(tidy, schema(names))
        if "turn" in orders:
            orders["turn"] = _tidy_turn(orders["turn"])
        for key in LISTS:
            strange = [word for word in orders.get(key, []) if not re.fullmatch(r"[tce]\d+", word)]
            if strange:
                raise ToolFailure(f'{key} takes short names from the report: teams such as t1, cities such as c31, buildings such as e210. "{strange[0]}" is none.')
            if key in orders:
                orders[key] = list(dict.fromkeys(orders[key]))
        result = dataclasses.replace(self, **orders)
        both = [word for word in result.first if word in result.spare]
        if both:
            raise ToolFailure(f"{both[0]} cannot be hit first and spared. Name it in only one of the lists.")
        return result

    def turning(self) -> tuple[list[str], float]:
        """Whom we turn on, and at what time of the game. Nobody, and never, without such an order."""
        if not self.turn:
            return [], math.inf
        return re.findall(r"t\d+", self.turn), _seconds(self.turn)

    def for_another_match(self) -> "Doctrine":
        """These orders without all that names somebody. Names mean something else in the next match."""
        return dataclasses.replace(self, first=[], spare=[], turn="")

    @classmethod
    def of(cls, orders: Mapping[str, Any]) -> "Doctrine":
        """A doctrine from what `to_dict` gave, or from any part of it."""
        return cls().changed(orders)

    @classmethod
    def of_fierceness(cls, fierceness: float) -> "Doctrine":
        """One number instead of orders: below 0.5 we wait until we are attacked, at 0.5 we play as well as we can, above that nothing stays behind to defend."""
        if fierceness < 0.5:
            return cls(release="when_attacked")
        return cls(silos="all_out", doomsday="at_once") if fierceness > 0.5 else cls()

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)

    @classmethod
    def load(cls, path: str | Path) -> "Doctrine":
        """From a JSON file. What it does not name is as usual."""
        try:
            return cls.of(json.loads(Path(path).expanduser().read_text(encoding="utf-8")))
        except OSError as error:
            raise ToolFailure(f"{path}: {error.strerror or error}") from None
        except ValueError as error:
            raise ToolFailure(f"{path} is not JSON: {error}") from None

    def save(self, path: str | Path) -> None:
        Path(path).expanduser().write_text(json.dumps(self.to_dict(), indent=1) + "\n", encoding="utf-8")

    # -----------------------------------------------------------------------------------------------------------------

    def sentences(self, name_of: Callable[[str], str] = str) -> dict[str, str]:
        """What was ordered, a short sentence for each order that is not as usual. `name_of` may turn a short name into a longer one, such as "c31 Moscow"."""
        found = {}
        for entry in dataclasses.fields(self):
            value = getattr(self, entry.name)
            if value == getattr(_USUAL, entry.name):
                continue
            if entry.name == "first":
                found["first"] = f"First: {', then '.join(map(name_of, value))}."
            elif entry.name == "spare":
                found["spare"] = f"Do not fire at: {', '.join(map(name_of, value))}."
            elif entry.name == "turn":
                whom, when = self.turning()
                found["turn"] = (f"At {_time_of(when)}" if when else "Now") + f" we turn on {', then '.join(map(name_of, whom))}: {meaning('turn', value).removeprefix('then ')}."
            else:
                label, _, words = WORDS[entry.name]
                found[entry.name] = f"{label}: {words[value]}."
        return found

    def describe(self, name_of: Callable[[str], str] = str) -> str:
        """The orders in force in plain words, a line for each. Without any it is two lines."""
        orders = self.sentences(name_of)
        return "\n".join(["ORDERS IN FORCE", *orders.values(), f"Everything{' else' if orders else ''}: as the rules think best."])


_USUAL = Doctrine()


def _tidy_turn(text: str) -> str:
    """The order to turn on somebody in the one way that we write it: "t1 t3 at 30:00". Models write "t1, t3 @ 00:30:00" as well."""
    if text.strip().lower() in ("", "none", "off", "nobody", "never"):
        return ""
    whom = list(dict.fromkeys(re.findall(r"\bt\d+\b", text.lower())))
    rest = re.sub(r"\bt\d+\b|\bat\b|\band\b|\bon\b|[\s,;@+&\[\]\"']+", " ", text.lower()).split()
    when = rest[0] if len(rest) == 1 else "" if rest else "30:00"
    if not whom or not (when == "now" or re.fullmatch(r"(\d+:)?\d{1,3}:\d\d", when)):
        raise ToolFailure(f'turn names teams and a time of the game: "t1 t3 at 30:00", or "t1 now", or "nobody". "{text}" is none of these.')
    return f"{' '.join(whom)} {'now' if when == 'now' else 'at ' + _time_of(_seconds(when))}"


def _seconds(text: str) -> float:
    """The time of the game in a text, "30:00" or "1:05:00". 0 if there is none."""
    found = re.search(r"(?:(\d+):)?(\d+):(\d\d)", text)
    return 3600.0 * int(found[1] or 0) + 60.0 * int(found[2]) + int(found[3]) if found else 0.0


def _time_of(seconds: float) -> str:
    whole = int(seconds)
    return f"{whole // 60}:{whole % 60:02}" if whole < 6000 else f"{whole // 3600}:{whole // 60 % 60:02}:{whole % 60:02}"


def schema(names: Sequence[str] = ()) -> dict[str, Any]:
    """The JSON schema of an update. `names`: the teams, cities and buildings that may be named, so that a small model cannot invent any."""
    result = parameters(Doctrine)
    if names:
        for key in LISTS:
            result["properties"][key]["items"] = {"type": "string", "enum": list(names)}
    return result


class _Orders(Tool):
    """The doctrine checks its own words, and forgives more than a schema does."""

    def call(self, arguments: Any) -> Outcome:
        if not isinstance(arguments, (dict, type(None))):
            raise ToolFailure("The arguments must be a JSON object.")
        for name, value in (arguments or {}).items():       # release="none" was taken for left out, and the rules went on firing at once
            words = self.schema["properties"].get(name, {}).get("enum")
            if words and isinstance(value, str) and value.strip().lower() in ("none", "null", "undefined", "nothing", "") and value not in words:
                raise ToolFailure(f'{name}="{value}" can be read in two ways. Leave {name} out if it shall stay as it is, or say one of: {", ".join(words)}.')
        return self.function(**{name: value for name, value in (arguments or {}).items() if value is not None})


def orders_tool(function: Callable[..., Outcome]) -> Tool:
    """A method that takes standing orders by their names, as a tool for a language model. It is told what the rules go by if nobody says anything."""
    usual = ", ".join(f"{name}={value}" for name, value in Doctrine().to_dict().items() if value)
    return _Orders(function.__name__, f"{description(function)}\n\nAt the start: {usual}.", schema(), function)


# ---------------------------------------------------------------------------------------------------------------------
# When to ask


@dataclass(frozen=True)
class Moment:
    """A point of the match at which a thought is worth its time."""

    name: str                   # Comes once in a match, so that whoever asks can remember that he did
    why: str                    # What has happened, or is about to, in one or two sentences
    orders: tuple[str, ...]     # Those that are worth deciding now


def moment(board: Board, asked: Collection[str] = (), fires_at: float | None = None) -> Moment | None:
    """What it is worth asking about now, the most urgent first. None if there is nothing, or if the names are all in `asked`.

    `fires_at`: when the dead hand will strike unless somebody speaks (`Autopilot.dead_hand_at`). Reads only what the board has read last, so it can be called at every
    look. Whoever reads `why` takes every word of it for a fact, so it says nothing that this board has not seen."""
    state, status = board.state, board.status
    if status.phase != "playing":
        return None
    now: list[Moment] = []
    if fires_at is not None:
        now.append(Moment("dead_hand_counts", f"Our land is hit. The dead hand fires in {max(0.0, fires_at - board.time):.0f} s unless you speak.", ("dead_hand", "release", "first", "silos")))
    if status.victory_timer is not None:
        now.append(Moment("victory_timer", f"The match ends in {status.victory_timer:.0f} s. A missile that has not come down by then kills nobody.", ("ending", "silos", "first")))
    for team in board.enemies() if state.defcon == 1 else []:
        silos = [enemy for enemy in state.enemies if enemy.type == "silo" and enemy.team == team.id]
        firing = [silo for silo in silos if silo.state not in (None, "defend")]
        if firing:
            now.append(Moment(f"silos_fire_t{team.id}", f"t{team.id} {team.name} has {len(firing)} of the {len(silos)} silos that we know ready to launch. A full silo has 20 missiles and fires one "
                              "every 30 s.", ("first", "aim", "mirv", "doomsday")))
    if state.defcon == 1:
        begun = _first_missile(board)
        if begun is None and board.time - DEFCON_1 >= FIRST_EXCHANGE:
            now.append(Moment("nobody_fires", f"DEFCON 1 has lasted {(board.time - DEFCON_1) / 60:.0f} minutes, and we have seen no nuclear weapon of anybody.", ("release", "first", "aim", "silos")))
        elif begun is not None and FIRST_EXCHANGE <= board.time - begun < 4 * FIRST_EXCHANGE:
            now.append(Moment("first_exchange_over", _who_is_left(board, begun), ("first", "spare", "aim", "silos")))
    if status.defcon == 2 and status.next_defcon_in is not None and status.next_defcon_in <= LAST_WORD:      # Level and countdown from one answer: the state is read a moment later
        now.append(Moment("before_defcon_1", f"Nuclear weapons are allowed in {status.next_defcon_in:.0f} s. Each hit on a city kills nearly half of the people who are still in it, so the first one "
                          "counts most.", ("release", "first", "spare", "aim", "mirv", "doomsday", "silos")))
    if state.defcon == 3:
        now.append(Moment("defcon_3", "Ships and aircraft may fight from now on, and fighters may look for silos.", ("fighters", "bombers", "fleets", "first")))
    if state.defcon == 5 and state.me and not state.units and board.time < PATIENCE:
        now.append(Moment("before_placing", _before_placing(board), ("first", "spare", "submarines", "fleets")))
    if state.defcon >= 4 and "before_placing" not in asked:
        left = max(0.0, DEFCON_1 - board.time)
        now.append(Moment("start", f"Until DEFCON 1 a submarine can sail {left * geo.SUB_SPEED:.0f} degrees and a ship {left * geo.SHIP_SPEED:.0f}, so the fleets need their orders first.",
                          ("first", "spare", "submarines", "fleets")))
    return next((entry for entry in now if entry.name not in asked), None)


def _before_placing(board: Board) -> str:
    """What a commander has to know before the rules build: they cannot move anything later."""
    middle = {team.id: geo.middle([(city.lon, city.lat) for city in board.state.cities if city.team == team.id] or [(0.0, 0.0)]) for team in board.state.teams}
    home = geo.middle([(city.lon, city.lat) for city in board.my_cities()] or [(0.0, 0.0)])
    ways = ", ".join(f"t{team.id} {team.name} {geo.distance(*home, *middle[team.id]):.0f}" for team in board.enemies())
    return (f"Nothing is built yet, and only ships can be moved later. Name a team first, and airbases and fleets will stand towards it. Degrees from the middle of our land to theirs: {ways}. "
            f"Until DEFCON 1 a submarine sails {DEFCON_1 * geo.SUB_SPEED:.0f} and a ship {DEFCON_1 * geo.SHIP_SPEED:.0f}.")


def _first_missile(board: Board) -> float | None:
    """When we saw the first sign of a nuclear weapon in this match: the launch or the hit of anybody, or one of our own. None: nobody has fired yet, as far as we know."""
    seen = [launch.time for launch in board.launches]
    seen += [event.time for event in board.events if event.event == "city_hit" and board.nuclear(event) or event.event in ("arrived", "lost") and event.data.get("type") == "nuke"]
    if any(missile.mine for missile in board.state.nukes):
        seen.append(board.time)
    return min(seen, default=None)


def _who_is_left(board: Board, begun: float) -> str:
    """What the first exchange has done, in numbers that everybody can see."""
    hit = {(event.data.get("id"), event.data.get("team")) for event in board.events if event.event == "city_hit" and board.nuclear(event)}
    ours = sum(team == board.me for _, team in hit)
    people = [f"we {board.state.me.population / 1e6:.0f}M"] if board.state.me else []
    people += [f"t{team.id} {team.name} {team.population / 1e6:.0f}M" for team in board.state.teams]
    return f"{(board.time - begun) / 60:.0f} minutes after the first missile, {len(hit)} cities are hit, {ours} of them ours. People left: {', '.join(people)}."
