"""Finds out what somebody means by "u57", "all idle silos", "Moscow", "e210" or "Norwegian Sea"."""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from typing import Sequence

from . import geo
from .board import Board, city_ref, parse_ref, ref
from .models import AIRCRAFT, SHIPS, Fleet, Unit
from .places import SEAS, find_place
from .tooling import ToolFailure

_WORDS = {"submarine": "sub", "plane": "aircraft", "jet": "fighter", "base": "airbase", "ship": "ships", "warship": "battleship"}
_GROUP = re.compile(r"(?:(all|every|any|\d+)\s+)?(?:(?:my|our|the)\s+)?(idle|free|defending|launching|armed)?\s*"
                    r"(silo|radar|airbase|battleship|carrier|sub(?:marine)?|fighter|bomber|aircraft|plane|jet|ship|fleet|unit)s?"
                    r"(?:\s+in\s+(\w+)(?:\s+mode)?)?")


@dataclass(frozen=True)
class Aim:
    """Something to shoot at or to go to."""

    id: int | None
    team: int | None
    type: str
    lon: float
    lat: float
    label: str

    def params(self) -> dict[str, object]:
        """How the agent API wants to hear it."""
        return {"target": self.id} if self.id is not None else {"lon": self.lon, "lat": self.lat}


class Resolver:
    def __init__(self, board: Board) -> None:
        self.board = board

    def units(self, selectors: Sequence[str]) -> list[Unit]:
        """Our units, each once, in the order in which they were named."""
        found: dict[int, Unit] = {}
        for selector in selectors:
            for part in re.split(r"[,;]| and ", selector):
                if part.strip():
                    for unit in self._select(part.strip().lower()):
                        found.setdefault(unit.id, unit)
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
            raise ToolFailure(f"You have no unit {text}. It may have been destroyed." if kind in ("", "u") else f"{text} is not one of your units.")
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
            raise ToolFailure(f'You have no "{text}" at the moment.')
        return units[:int(number)] if number and number.isdigit() else units

    def fleet(self, text: str) -> Fleet:
        reference = parse_ref(text)
        fleet = self.board.fleet(reference[1]) if reference else None
        if fleet is None:
            known = ", ".join(ref("f", fleet.id) for fleet in self.board.state.fleets) or "none"
            raise ToolFailure(f"You have no fleet {text}. Your fleets: {known}.")
        return fleet

    def fleet_units(self, fleet: Fleet) -> list[Unit]:
        return [unit for unit in (self.board.unit(id) for id in fleet.units) if unit]

    def target(self, text: str) -> Aim:
        """A city or a unit that is not ours."""
        board = self.board
        reference = parse_ref(text)
        if reference:
            kind, id = reference
            city = board.city(id)
            if city:
                return Aim(id, city.team, "city", city.lon, city.lat, f"{city_ref(id)} {city.name}")
            enemy = board.enemy(id)
            if enemy:
                return Aim(id, enemy.team, enemy.type, enemy.lon, enemy.lat, f"{ref('e', id)} {enemy.type}")
            if kind == "u" or board.unit(id):
                raise ToolFailure(f"{text} is your own unit.")
            raise ToolFailure(f"{text} is not a target that you know of. It may have been destroyed, or you lost sight of it.")
        wanted = text.strip().lower()
        cities = {city.name.lower(): city for city in board.state.cities}
        if wanted not in cities:
            close = [name for name in cities if wanted and name.startswith(wanted)] or difflib.get_close_matches(wanted, cities, n=3, cutoff=0.75)
            if len(close) != 1:
                hint = f" Did you mean {' or '.join(cities[name].name for name in close)}?" if close else ""
                raise ToolFailure(f'"{text}" is not a target.{hint} Use names from the report such as c31 or e210, or the name of a city.')
            wanted = close[0]
        city = cities[wanted]
        return Aim(city.id, city.team, "city", city.lon, city.lat, f"{city_ref(city.id)} {city.name}")

    def place(self, text: str, exact: bool = False) -> tuple[str, float, float]:
        """Name and position of anything that has one."""
        reference = parse_ref(text)
        if reference:
            for thing in (self.board.city(reference[1]), self.board.enemy(reference[1]), self.board.unit(reference[1]), self.board.fleet(reference[1])):
                if thing:
                    return text, thing.lon, thing.lat
            raise ToolFailure(f"I do not know where {text} is.")
        try:
            return find_place(text, [(city.name, city.lon, city.lat) for city in self.board.state.cities], exact)
        except ValueError as error:
            raise ToolFailure(str(error)) from None

    def places(self, text: str) -> list[tuple[float, float]]:
        """Positions of one place, or of several as models like to write them: "c16, c15, c14" or "Norwegian Sea; 9.1,48.2"."""
        names = [name.strip(" \t\"'[]()") for name in re.split(r";" if ";" in text else r",|\band\b", text)]
        names = [name for name in names if name]
        if len(names) > 1 and ";" in text:
            return [self.place(name)[1:] for name in names]
        if len(names) > 1 and not re.fullmatch(r"[\s\d.,()-]+", text):         # "9.1,48.2" is one place
            try:
                return [self.place(name, exact=True)[1:] for name in names]
            except ToolFailure:
                pass                                                        # "London, UK" is one, too
        return [self.place(text)[1:]]

    def team(self, text: str) -> int:
        reference = parse_ref(text)
        teams = {team.id: team.name for team in self.board.state.teams}
        if reference and reference[0] in ("", "t") and reference[1] in teams:
            return reference[1]
        named = [id for id, name in teams.items() if name.lower() == text.strip().lower()]
        if len(named) == 1:
            return named[0]
        raise ToolFailure(f"There is no other team {text}. Teams: {', '.join(f't{id} {name}' for id, name in teams.items())}.")


def seas_near(lon: float, lat: float, count: int = 3) -> str:
    """Names of the nearest seas, for whoever sent a fleet onto land."""
    return ", ".join(region.name for region in sorted(SEAS, key=lambda region: geo.distance(lon, lat, region.lon, region.lat))[:count])
