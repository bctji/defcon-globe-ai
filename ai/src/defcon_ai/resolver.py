"""Finds out what somebody means by "u57", "all idle silos", "Moscow", "e210" or "Norwegian Sea"."""

from __future__ import annotations

import difflib
import math
import re
from dataclasses import dataclass
from typing import Iterator, Sequence

from . import geo
from .board import Board, city_ref, parse_ref, ref
from .models import AIRCRAFT, SHIPS, City, Enemy, Fleet, Unit
from .places import SEAS, TERRITORIES, Region, find_place, parse_position
from .worldmap import VIEWS
from .tooling import ToolFailure

_WORDS = {"submarine": "sub", "plane": "aircraft", "jet": "fighter", "base": "airbase", "ship": "ships", "warship": "battleship"}
_GROUP = re.compile(r"(?:(all|every|any|\d+)\s+)?(?:(?:my|our|the)\s+)?(idle|free|defending|launching|armed)?\s*"
                    r"(silo|radar|airbase|battleship|carrier|sub(?:marine)?|fighter|bomber|aircraft|plane|jet|ship|fleet|unit)s?"
                    r"(?:\s+in\s+(\w+)(?:\s+mode)?)?")
_KINDS = {"cities": "city", "silos": "silo", "airbases": "airbase", "bases": "airbase", "radars": "radar", "radar stations": "radar", "subs": "sub", "submarines": "sub"}
_OF_A_TEAM = re.compile(rf"(?:all\s+)?(?:the\s+)?(?:({'|'.join(_KINDS)})\s+(?:of|in)\s+)?(?:the\s+)?(.+?)(?:'s?)?(?:\s+({'|'.join(_KINDS)}))?")
_HITS = re.compile(r"(.+?)(?:\s*[*\u00d7]\s*|\s+x\s*|(?<=\d)x)(\d+)")           # "c31*5", "Moscow x 5"


class Gone(ToolFailure):
    """What somebody named is not there any more. Others that he named may be."""


@dataclass(frozen=True)
class Aim:
    """Something to shoot at or to go to."""

    id: int | None                  # Below zero for a bare position that has to be told from others
    team: int | None
    type: str
    lon: float
    lat: float
    label: str

    def params(self) -> dict[str, object]:
        """How the agent API wants to hear it."""
        return {"target": self.id} if self.id is not None and self.id >= 0 else {"lon": self.lon, "lat": self.lat}


@dataclass(frozen=True)
class Group:
    """What somebody named as a target: one thing, or all of a kind that a team has."""

    aims: list[Aim]
    kind: str                   # city, silo and so on
    team: int | None = None     # Only if the whole of a team was meant
    hits: int | None = None     # How many were asked for: 5 for "c31*5"


@dataclass(frozen=True)
class Wish:
    """Where somebody would like to have something. `towards`: as near to it as the game allows, however far that is. `exact`: it was given in numbers, and is meant so."""

    label: str
    lon: float
    lat: float
    towards: bool = False
    exact: bool = False


class Resolver:
    def __init__(self, board: Board) -> None:
        self.board = board

    def units(self, selectors: Sequence[str], gone: list[str] | None = None) -> list[Unit]:
        """Our units, each once, in the order in which they were named. `gone` takes the names of those that are not there any more, as long as others are: without it, or if nobody is left,
        they are an error."""
        found: dict[int, Unit] = {}
        missing: dict[str, Gone] = {}
        for selector in selectors:
            for part in re.split(r"[,;]| and ", selector):
                if part.strip():
                    try:
                        for unit in self._select(part.strip().lower()):
                            found.setdefault(unit.id, unit)
                    except Gone as error:
                        missing[part.strip()] = error
        if missing and (gone is None or not found):
            raise ToolFailure(" ".join(dict.fromkeys(error.message for error in missing.values())))
        if gone is not None:
            gone += missing
        if not found:
            raise ToolFailure('Say which units, for example ["u57", "f3"] or ["all silos"].')
        return list(found.values())

    def _select(self, text: str) -> list[Unit]:
        reference = parse_ref(text)
        if reference:
            kind, id = reference
            if kind == "f":
                return self.fleet_units(self.fleet(text))
            unit = self.board.unit(id)
            if unit:
                return [unit]
            fleet = self.board.fleet(id) if kind == "" else None
            if fleet:
                return self.fleet_units(fleet)
            if kind in ("", "u"):
                raise Gone(f"You have no unit {text}. It may have been destroyed.")
            raise ToolFailure(f"{text} is not one of your units.")
        match = _GROUP.fullmatch(text)
        if not match:
            raise ToolFailure(f'I do not understand the units "{text}". Use names from the report such as u57 or f3, or "all silos".')
        number, condition, word, state = match.groups()
        word = _WORDS.get(word, word)
        units = [unit for unit in self.board.state.units
                 if word in ("unit", unit.type) or word == "aircraft" and unit.type in AIRCRAFT or word in ("ships", "fleet") and unit.type in SHIPS]
        if condition in ("idle", "free"):
            units = [unit for unit in units if not unit.queue and unit.busy_for <= 0]
        wanted = {"defending": "defend", "launching": "launch", "armed": "launch"}.get(condition or "", state)
        if wanted:
            units = [unit for unit in units if unit.state == wanted]
        if not units:
            raise Gone(f'You have no "{text}" at the moment.')
        return units[:int(number)] if number and number.isdigit() else units

    def fleet(self, text: str) -> Fleet:
        reference = parse_ref(text)
        fleet = self.board.fleet(reference[1]) if reference else None
        if fleet is None:
            known = ", ".join(ref("f", fleet.id) for fleet in self.board.state.fleets) or "none"
            raise Gone(f"You have no fleet {text}. Your fleets: {known}.")
        return fleet

    def fleet_units(self, fleet: Fleet) -> list[Unit]:
        return [unit for unit in (self.board.unit(id) for id in fleet.units) if unit]

    def _ally(self, id: int) -> Enemy | None:
        """Something that belongs to an ally. The game lists it apart."""
        return next((thing for thing in self.board.state.allies if thing.id == id), None)

    def target(self, text: str) -> Aim:
        """A city or a unit that is not ours."""
        board = self.board
        reference = parse_ref(text)
        if reference:
            kind, id = reference
            city = board.city(id) if kind in ("", "c") else None
            if city:
                return self._city(city)
            enemy = (board.enemy(id) or self._ally(id)) if kind in ("", "e") else None        # Whether a friend may be shot at is asked later
            if enemy:
                return Aim(id, enemy.team, enemy.type, enemy.lon, enemy.lat, f"{ref('e', id)} {enemy.type}")
            if kind in ("", "u") and board.unit(id) or kind == "f" and board.fleet(id):
                raise ToolFailure(f"{text} is your own {'fleet' if kind == 'f' else 'unit'}.")
            if kind == "t":
                raise ToolFailure(f'{text} is a team. Name one of its cities or units, such as c31 or e210.')
            raise ToolFailure(f"{text} is not a target that you know of. It may have been destroyed, or you lost sight of it.")
        wanted = " ".join(text.lower().split())
        cities: dict[str, list[City]] = {}
        for city in board.state.cities:
            cities.setdefault(city.name.lower(), []).append(city)
        if wanted not in cities and (saint := re.sub(r"^st\.? ", "saint ", wanted)) in cities:
            wanted = saint
        if wanted not in cities:
            # A slip of the pen is understood: "Mosocw", "Sao Paolo", "Washington" for "Washington DC". A guess is not: "India" was Indianapolis, "Poland" Portland and "not Moscow" Moscow
            close = [name for name in cities if wanted and name.startswith(wanted)] or difflib.get_close_matches(wanted, cities, n=3, cutoff=0.75)
            sure = [name for name in close if name.startswith(wanted) and not name[len(wanted)].isalpha() or abs(len(name) - len(wanted)) <= 1 and difflib.SequenceMatcher(None, wanted, name).ratio() >= 0.8]
            close = sure if len(sure) == 1 else close
            if len(sure) != 1:
                hint = f" Did you mean {' or '.join(cities[name][0].name for name in close)}?" if close else ""
                raise ToolFailure(f'"{text}" is not a target.{hint} Use names from the report such as c31 or e210, or the name of a city.')
            wanted = close[0]
        found = cities[wanted]
        if len(found) > 1:
            raise ToolFailure(f"There are {len(found)} cities called {found[0].name}: {', '.join(f'{city_ref(city.id)} of t{city.team}' for city in found)}. Use the short name.")
        return self._city(found[0])

    @staticmethod
    def _city(city: City) -> Aim:
        return Aim(city.id, city.team, "city", city.lon, city.lat, f"{city_ref(city.id)} {city.name}")

    def targets(self, text: str) -> list[Group]:
        """Everything that one entry of a list of targets names: "c31", "Moscow*3", "t1" for the cities of a team, "silos of t1", "37.6,55.7", or several of these with commas."""
        return [self._group(name) for name in self._apart(text)]

    def _apart(self, text: str) -> list[str]:
        """Splits at semicolons and commas, but not inside of a name such as "Washington, D.C."."""
        known = {city.name.lower() for city in self.board.state.cities if "," in city.name}
        names: list[str] = []
        for part in text.split(";"):
            pieces = [piece.strip() for piece in part.split(",")]
            while pieces:
                size = next((size for size in range(len(pieces), 1, -1) if _HITS.sub(r"\1", ", ".join(pieces[:size]).lower()) in known), 1)
                if size == 1 and re.fullmatch(r"\(?-?\d+\.?\d*;-?\d+\.?\d*\)?(\s*[*\u00d7x]\s*\d+)?", ";".join(pieces[:2])):       # "37.6,55.7*3" is a position
                    size = 2
                names.append(", ".join(pieces[:size]))
                del pieces[:size]
        return [name for name in names if name]

    def _group(self, text: str) -> Group:
        board, hits = self.board, None
        match = _HITS.fullmatch(text)
        if match:
            text, hits = match[1], max(1, min(10, int(match[2])))
        if position := self._position(text):
            return Group([position], "place", None, hits)
        match = _OF_A_TEAM.fullmatch(text.strip().lower())
        said = (match[1] or match[3]) if match else None
        team = self._team(match[2], bool(said)) if match else None
        if team is None:
            if said and match:
                self.team(match[2])                 # Which says what teams there are
            aim = self.target(text)
            return Group([aim], aim.type, None, hits)
        kind = _KINDS[said or "cities"]
        if kind == "city":
            aims = [self._city(city) for city in sorted(board.state.cities, key=lambda city: -city.population) if city.team == team]
        else:
            aims = [Aim(enemy.id, enemy.team, enemy.type, enemy.lon, enemy.lat, f"{ref('e', enemy.id)} {enemy.type}") for enemy in board.state.enemies if (enemy.team, enemy.type) == (team, kind)]
        if not aims:
            raise ToolFailure(f"You know of no {kind} of t{team}. Fighters and radar find them, and everybody sees a silo that launches.")
        return Group(aims, kind, team, hits)

    def _position(self, text: str) -> Aim | None:
        """A target that is only a place on the map, given in numbers."""
        try:
            position = parse_position(text)
        except ValueError as error:
            raise ToolFailure(str(error)) from None
        if position is None:
            return None
        lon, lat = position                         # The same place gets the same number
        return self.at(lon, lat, geo.format_position(lon, lat))

    @staticmethod
    def at(lon: float, lat: float, label: str) -> Aim:
        """A bare position as a target, with a number of its own."""
        return Aim(-1 - round((lat + 90) * 100) * 40000 - round((lon + 180) * 100), None, "place", lon, lat, label)

    def _team(self, text: str, surely: bool) -> int | None:
        """The team that is meant, by its short name, its name or its land. None if it can be something else, too, or nothing. `surely`: a team has to be meant."""
        reference = parse_ref(text)
        if reference:
            return reference[1] if reference[0] == "t" and any(team.id == reference[1] for team in self.board.state.teams) else None
        for team in self.board.state.teams:
            if surely and text in (team.name.lower(), *(land.replace("_", " ") for land in team.territories)):
                return team.id
        return None

    def place(self, text: str, exact: bool = False) -> tuple[str, float, float]:
        """Name and position of anything that has one."""
        reference = parse_ref(text)
        if reference:
            kind, id = reference
            board = self.board
            things: list[City | Enemy | Unit | Fleet | None] = [
                board.city(id) if kind in ("", "c") else None, (board.enemy(id) or self._ally(id)) if kind in ("", "e") else None, board.unit(id) if kind in ("", "u") else None,
                board.fleet(id) if kind in ("", "f") else None]
            for thing in things:
                if thing:
                    return text, thing.lon, thing.lat
            theirs = [(city.lon, city.lat) for city in board.state.cities if city.team == id] if kind == "t" else []
            if theirs:
                return f"the middle of {text}", *geo.middle(theirs)
            raise ToolFailure(f"I do not know where {text} is.")
        land = re.sub(r"[\s_-]+", "_", text.strip().lower()).replace("southern_asia", "south_asia")
        if land in TERRITORIES:
            west, south, east, north = VIEWS[land]
            return f"the middle of {land.replace('_', ' ').title()}", geo.wrap_lon((west + east) / 2), (south + north) / 2
        try:
            return find_place(text, [(city.name, city.lon, city.lat) for city in self.board.state.cities], exact)
        except ValueError as error:
            hint = "" if "longitude" in str(error).lower() else ' Or give its position as "longitude,latitude".'
            raise ToolFailure(str(error) + hint) from None

    def places(self, text: str) -> list[tuple[float, float]]:
        """Positions of one place, or of several as models like to write them: "c16, c15, c14" or "Norwegian Sea; 9.1,48.2"."""
        return [(wish.lon, wish.lat) for wish in self.wishes(text)]

    def wishes(self, text: str) -> list[Wish]:
        """The same with their names, and with "towards" in front of any of them."""
        names = [name.strip(" \t\"'[]()") for name in re.split(r";" if ";" in text else r",|\band\b", text)]
        names = [name for name in names if name]
        if len(names) > 1 and ";" in text:
            return [self._wish(name) for name in names]
        if len(names) > 1 and not re.fullmatch(r"[\s\d.,()-]+", text):         # "9.1,48.2" is one place
            try:
                return [self._wish(name, exact=True) for name in names]
            except ToolFailure:
                pass                                                        # "London, UK" is one, too
        return [self._wish(text)]

    def _wish(self, text: str, exact: bool = False) -> Wish:
        towards = re.fullmatch(r"\s*towards?\s+(.+)", text, re.IGNORECASE)
        name, lon, lat = self.place(towards[1] if towards else text, exact)
        return Wish(name, lon, lat, bool(towards), not towards and self._position(text) is not None)

    def team(self, text: str) -> int:
        reference = parse_ref(text)
        teams = {team.id: team.name for team in self.board.state.teams}
        if reference and reference[0] in ("", "t") and reference[1] in teams:
            return reference[1]
        named = [id for id, name in teams.items() if name.lower() == text.strip().lower()]
        if len(named) == 1:
            return named[0]
        if not teams:
            raise ToolFailure("There is no other team in this match.")
        raise ToolFailure(f"There is no other team {text}. Teams: {', '.join(f't{id} {name}' for id, name in teams.items())}.")


def seas_near(lon: float, lat: float, count: int = 3) -> str:
    """Names of the nearest seas, for whoever sent a fleet onto land."""
    return ", ".join(sea.name for sea in by_distance(lon, lat)[:count])


def by_distance(lon: float, lat: float, seas: Sequence[Region] = SEAS) -> list[Region]:
    """The seas that a fleet can sail to, or others, the nearest first."""
    return sorted(seas, key=lambda region: geo.distance(lon, lat, region.lon, region.lat))


def around(lon: float, lat: float, reach: float) -> Iterator[tuple[float, float, float]]:
    """Positions around a place with their distance from it, the nearest first: the place itself, and then rings, a degree apart at first and two farther out."""
    yield 0.0, lon, lat
    ring = 1.0
    while ring <= reach:
        number = max(8, round(2 * math.pi * ring / (1.0 if ring <= 5 else 2.0)))
        for index in range(number):
            yield ring, *geo.destination(lon, lat, 360.0 * index / number, ring)
        ring += 1.0 if ring < 5 else 2.0
