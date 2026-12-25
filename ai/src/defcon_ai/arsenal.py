"""What can still be fired, and where it comes down: the magazines of silos and submarines, and the ten warheads of a MIRV.

A silo has 20 missiles for its state `launch` and 10 more for `doomsday`, a submarine 10 for `launch` and 10 more for `mirv`. `nukes` in the answers of the
game counts only the first kind. How many of the others are left it tells in `unit`, for one unit at a time.

A MIRV flies half of its way as one missile. There one warhead goes on to the target, and nine more start from the same point, each to a city near the target. Which
cities these are follows a rule (`spread`), so a strike can say beforehand whom it hits and when. tests/live/test_contract_orders.py holds the rule against the game.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Sequence

from . import geo
from .client import GameClient
from .errors import DefconError
from .models import City, Unit

EXTRA = {"silo": "doomsday", "sub": "mirv"}     # The state in which each fires its second magazine
WARHEADS = 10                                   # Of a MIRV: one for the target, nine for cities near it
SPLIT_AT = 0.5                                  # The part of its way after which a MIRV splits
HITS_NEEDED = {"silo": 5, "airbase": 2, "radar": 1}


@dataclass(frozen=True)
class Magazine:
    """Missiles of a silo or a submarine that no order has claimed yet."""

    launch: int = 0
    extra: int = 0                              # Doomsday missiles of a silo, MIRVs of a submarine


class Arsenal:
    """Counts the missiles of one side. It asks the game about a unit once, and again only after the unit has been in the state that uses up its second magazine."""

    def __init__(self, client: GameClient) -> None:
        self.client = client
        self._extra: dict[int, int] = {}

    def look(self, units: Iterable[Unit]) -> None:
        """Forgets what may have changed, and units that are gone: the next match gives their numbers to others. For whoever has just read the state of the game."""
        self._extra = {unit.id: self._extra[unit.id] for unit in units if unit.id in self._extra and unit.state != EXTRA.get(unit.type)}

    def magazine(self, unit: Unit) -> Magazine:
        """What this unit has left to fire. Hits on a silo halve its ordinary missiles, and leave the doomsday missiles alone."""
        extra = EXTRA.get(unit.type)
        if extra is None:
            return Magazine()
        waiting = unit.queue if unit.state == "launch" else 0       # Orders belong to the state in which they were given
        launch = max(0, (unit.nukes or 0) - waiting)
        if unit.state != extra and unit.id in self._extra:
            return Magazine(launch, self._extra[unit.id])
        try:
            state = self.client.unit(unit.id).option(extra)
        except DefconError:                     # It has just been destroyed
            return Magazine()
        left = max(0, state.left) if state else 0                   # The game has taken off what waits already
        if unit.state != extra:                 # Only then it stays so
            self._extra[unit.id] = left
        return Magazine(launch, left)


def spread(lon: float, lat: float, cities: Iterable[City]) -> list[City]:
    """The nine cities that a MIRV hits besides its target, which is at this position. The target itself can be among them.

    `cities`: all except those of the team that fires and of its allies. The game does not ask whether anybody is left in a city, nor whether we have a ceasefire.

    The game puts the cities into a row in the order of their numbers, each one in front of the first whose right-hand neighbour is farther from the target than
    itself (behind the last there is nothing, which counts as far). Then it takes the first nine. That is nearly the nine nearest, but not quite."""
    row: list[tuple[float, City]] = []
    for city in sorted(cities, key=lambda city: city.id):
        far = geo.distance(lon, lat, city.lon, city.lat)
        place = next((index for index in range(len(row) - 1) if far < row[index + 1][0]), max(0, len(row) - 1))
        row.insert(place, (far, city))
    first = [city for _, city in row[:WARHEADS - 1]]
    return [first[index % len(first)] for index in range(WARHEADS - 1)] if first else []


def flight_times(start: tuple[float, float], target: tuple[float, float], cities: Sequence[City]) -> list[float]:
    """Seconds from the launch of a MIRV until its warheads come down: the one for the target, and then one for each of `cities`."""
    arc = geo.distance(*start, *target)
    split = geo.nuke_time(arc) - geo.nuke_time_left(arc, SPLIT_AT)
    middle = geo.between(*start, *target, SPLIT_AT)
    return [geo.nuke_time(arc), *(split + geo.nuke_time(geo.distance(*middle, city.lon, city.lat)) for city in cities)]
