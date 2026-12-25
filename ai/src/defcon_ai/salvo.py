"""Who fires at what: what a hit is worth, and a salvo that gets the most out of a magazine.

What counts is where a missile comes down. Every building within two degrees of that point is hit as if the missile had been meant for it, and a MIRV that is aimed at a
bare position still sends nine of its ten warheads to the cities around. So a missile need not wait until somebody has seen a silo: it is enough to know where one stands
most of the time (habits.py). And whoever lives near a target is hit, too: half of the people right below, and fewer the farther away they are, until nobody is at two degrees.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Any, Callable, Collection, Iterable, Mapping, Sequence, Union

from . import geo
from .arsenal import spread
from .models import City, Enemy

BLAST = 1.9                         # Degrees. Measured: a missile 1.92 beside a silo hurts it as much as one that hits it, and one 2.01 beside it does nothing
# The unit of all worth is a point of the usual score, which is a million people of ours, or half a million of theirs
ENOUGH = 0.3                        # Below that a hit is hardly worth a missile, and what somebody has named is a target like any other
# What the first hit is worth, the second, and so on until nothing is left of it. Each hit on a silo burns half of the missiles that are still in it, so the first one is worth ten missiles
HITS: dict[str, tuple[float, ...]] = {"silo": (5.0, 2.5, 1.2, 0.6, 0.6), "airbase": (0.3, 0.2), "radar": (0.1,)}


@dataclass(frozen=True)
class Place:
    """Where an enemy silo stands with this `chance`, although nobody has seen it."""

    id: int                                     # Below zero, so that it is nobody else's
    team: int
    lon: float
    lat: float
    chance: float
    type: str = "silo"


Target = Union[City, Enemy, Place]


def order_for(target: Target) -> dict[str, Any]:
    """What an attack order says about a target. The game refuses a city where nobody is left, but not the position where it was."""
    bare = isinstance(target, Place) or isinstance(target, City) and not target.population
    return {"lon": target.lon, "lat": target.lat} if bare else {"target": target.id}


class Prospect:
    """What will be left of everybody when everything has come down that flies or is ordered, and what more hits would be worth then."""

    def __init__(self, targets: Iterable[Target], cities: Collection[City], coming: Mapping[int, int], spared: Collection[int], ours: Collection[City] = ()) -> None:
        """`cities`: all that a MIRV may hit, whether we want that or not. `coming`: how many warheads are aimed at what. `spared`: nothing of ours may hit these. `ours`: our own cities,
        and those of our friends."""
        self.things: dict[int, Target] = {city.id: city for city in cities}
        self.things.update((thing.id, thing) for thing in targets)
        self.cities, self.spared, self.ours = cities, set(spared), {city.id for city in ours}
        buildings = [thing for thing in self.things.values() if not isinstance(thing, City)]
        self.hurt = {thing.id: [thing.id, *(other.id for other, _ in _around(thing, buildings, BLAST))] for thing in self.things.values()}     # What a warhead that comes down there hits
        people = [city for city in (*cities, *ours) if city.population]
        self.kills = {thing.id: [(city, 1 - way / 2) for city, way in _around(thing, people, 2.0)] for thing in self.things.values()}         # And whom it kills: half of them, or a part of that
        for thing in self.things.values():
            if isinstance(thing, City):
                self.kills[thing.id].append((thing, 1.0))
        self.left: dict[int, float] = {city.id: 1.0 for city in (*cities, *ours)}      # The part of the people who will be left
        self.hits: Counter[int] = Counter()
        self.add([id for id, count in coming.items() if id in self.things for _ in range(count)])

    def falls(self, aim: Target, splits: bool) -> list[int]:
        """On what the warheads of a missile come down that is aimed at this target. `splits`: it is a MIRV."""
        return [aim.id, *(city.id for city in spread(aim.lon, aim.lat, self.cities))] if splits else [aim.id]

    def add(self, falls: Collection[int]) -> None:
        """These warheads are on their way now, too."""
        for id in falls:
            self.hits.update(self.hurt[id])
            for city, part in self.kills[id]:
                self.left[city.id] *= 1 - 0.5 * part

    def worth(self, id: int) -> float:
        """What a hit on it is worth after all that is on its way, without what stands around it."""
        thing = self.things[id]
        return thing.population / 1e6 * self.left[id] if isinstance(thing, City) else self._building(thing, self.hits[id])

    def gain(self, falls: Collection[int]) -> float:
        """What these warheads are worth together. Less than nothing if they must not be fired, because they would hit somebody whom we spare."""
        total, more, left = 0.0, Counter[int](), dict[int, float]()
        for point in falls:
            for id in self.hurt[point]:
                if id in self.spared:
                    return -1.0
                thing = self.things[id]
                if not isinstance(thing, City):
                    total += self._building(thing, self.hits[id] + more[id])
                    more[id] += 1
            for city, part in self.kills[point]:
                before = left.get(city.id, self.left[city.id])
                left[city.id] = before * (1 - 0.5 * part)
                people = city.population / 1e6 * before * part
                if city.id in self.ours:
                    total -= people
                elif city.id in self.spared and people > 0.1:
                    return -1.0
                else:
                    total += people
        return total

    def _building(self, thing: Enemy | Place, before: int) -> float:
        values = HITS.get(thing.type, ())
        return (values[before] if before < len(values) else 0.0) * (thing.chance if isinstance(thing, Place) else 1.0)


def _around(thing: Target, others: Iterable[Any], limit: float) -> list[tuple[Any, float]]:
    """What stands within so many degrees of it, and how far away."""
    near = [other for other in others if other.id != thing.id and abs(other.lat - thing.lat) <= limit]
    return [(other, way) for other in near if (way := geo.distance(thing.lon, thing.lat, other.lon, other.lat)) <= limit]


@dataclass(frozen=True)
class Gun:
    """A silo or a submarine with missiles in the magazine that is to be used."""

    id: int
    lon: float
    lat: float
    ready: float                                # Seconds until it can fire the first one
    reload: float
    left: int


@dataclass(frozen=True)
class Shot:
    gun: int
    aim: Target
    after: float                                # Seconds from now until it comes down


def plan(guns: Sequence[Gun], targets: Sequence[Target], prospect: Prospect, splits: bool, least: float, order: Callable[[Target], tuple[int, ...]] = lambda target: ()) -> list[Shot]:
    """One missile after the other goes where it gains most, until that is less than `least` or no missiles are left. Whoever hits soonest fires it.

    `order` decides before the gain does: a target with a smaller one comes first. What is planned is written into `prospect`."""
    falls = {target.id: prospect.falls(target, splits) for target in targets}
    shots: list[Shot] = []
    used: Counter[int] = Counter()
    while any(used[gun.id] < gun.left for gun in guns):
        gains = {target.id: prospect.gain(falls[target.id]) for target in targets}
        good = [target for target in targets if gains[target.id] >= least]
        if not good:
            break
        aim = min(good, key=lambda target: (order(target), -gains[target.id], prospect.hits[target.id]))
        when = {gun.id: gun.ready + used[gun.id] * gun.reload + geo.nuke_time(geo.distance(gun.lon, gun.lat, aim.lon, aim.lat)) for gun in guns if used[gun.id] < gun.left}
        first = min(when, key=lambda id: when[id])
        shots.append(Shot(first, aim, when[first]))
        used[first] += 1
        prospect.add(falls[aim.id])
    return shots
