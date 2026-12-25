"""Who fires at what: what a hit is worth, and a salvo that gets the most out of a magazine.

What counts is where a missile comes down. Every building within two degrees of that point is hit as if the missile had been meant for it, and a MIRV that is aimed at a
bare position still sends nine of its ten warheads to the cities around. So a missile need not wait until somebody has seen a silo: it is enough to know where one stands
most of the time (habits.py).
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Any, Callable, Collection, Iterable, Mapping, Sequence, Union

from . import geo
from .arsenal import spread
from .models import City, Enemy

BLAST = 1.9                         # Degrees. Measured: a missile 1.92 beside a silo hurts it as much as one that hits it, and one 2.01 beside it does nothing
# What the first hit is worth, the second, and so on until nothing is left of it. The unit is a point of the usual score, which is a million people of ours, or half a million
# of theirs. Each hit on a silo burns half of the missiles that are still in it, so the first one is worth ten missiles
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
    """What an attack order says about a target."""
    return {"lon": target.lon, "lat": target.lat} if isinstance(target, Place) else {"target": target.id}


class Prospect:
    """What will be left of the enemies when everything has come down that flies or is ordered, and what more hits would be worth then."""

    def __init__(self, targets: Iterable[Target], cities: Collection[City], coming: Mapping[int, int], spared: Collection[int]) -> None:
        """`cities`: all that a MIRV may hit, whether we want that or not. `coming`: how many warheads are aimed at what. `spared`: nothing of ours may hit these."""
        self.things: dict[int, Target] = {city.id: city for city in cities}
        self.things.update((thing.id, thing) for thing in targets)
        self.cities, self.spared = cities, set(spared)
        buildings = [thing for thing in self.things.values() if not isinstance(thing, City)]
        self.hurt = {thing.id: [thing.id, *(other.id for other in buildings if other is not thing and geo.distance(thing.lon, thing.lat, other.lon, other.lat) <= BLAST)]
                     for thing in self.things.values()}         # What a warhead that comes down there hits
        self.hits: Counter[int] = Counter()
        self.add([id for id, count in coming.items() if id in self.things for _ in range(count)])

    def falls(self, aim: Target, splits: bool) -> list[int]:
        """On what the warheads of a missile come down that is aimed at this target. `splits`: it is a MIRV."""
        return [aim.id, *(city.id for city in spread(aim.lon, aim.lat, self.cities))] if splits else [aim.id]

    def add(self, falls: Collection[int]) -> None:
        """These warheads are on their way now, too."""
        for id in falls:
            self.hits.update(self.hurt[id])

    def worth(self, id: int, more: int = 0) -> float:
        """What a hit is worth after all that is on its way, and `more` hits. Each hit on a city kills half of the people who are left in it."""
        thing, before = self.things[id], self.hits[id] + more
        if isinstance(thing, City):
            return thing.population / 1e6 * 0.5 ** before
        values = HITS.get(thing.type, ())
        return (values[before] if before < len(values) else 0.0) * (thing.chance if isinstance(thing, Place) else 1.0)

    def gain(self, falls: Collection[int]) -> float:
        """What these warheads are worth together. Less than nothing if they must not be fired, because one would hit somebody whom we spare."""
        total, more = 0.0, Counter[int]()
        for id in (hurt for point in falls for hurt in self.hurt[point]):
            if id in self.spared:
                return -1.0
            total += self.worth(id, more[id])
            more[id] += 1
        return total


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
