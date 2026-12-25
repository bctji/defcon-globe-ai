"""Where submarines should wait for DEFCON 1: every degree nearer to a city is 8.6 seconds less for a MIRV, and whoever hits a city first gets most of its people."""

from __future__ import annotations

import math
from functools import lru_cache
from typing import Callable, Mapping, Sequence

from . import geo
from .places import CLOSED_SEAS
from .worldmap import is_land

Point = tuple[float, float]
NET = 3.0                           # Degrees between the points that are tried
ROUNDS = 3                          # How often every fleet may think again, knowing where the others go
TRIES = 40                          # Points that the game is asked about, for one fleet in one round


@lru_cache(maxsize=1)
def open_sea() -> list[Point]:
    """A net of points over all seas that the game lets ships enter."""
    points: list[Point] = []
    for lat in (index * NET for index in range(-19, 28)):
        row = max(1, round(360 * math.cos(math.radians(lat)) / NET))
        points += [(geo.wrap_lon(360 * index / row), lat) for index in range(row)]
    return [(lon, lat) for lon, lat in points if not is_land(lon, lat) and all(geo.distance(lon, lat, sea.lon, sea.lat) > sea.size for sea in CLOSED_SEAS)]


def clear_way(start: Point, goal: Point) -> bool:
    """Whether the straight way between two points at sea crosses no land."""
    steps = max(1, int(geo.distance(*start, *goal) / 2))
    return not any(is_land(*geo.between(*start, *goal, step / steps)) for step in range(1, steps))


def approach(fleets: Mapping[int, Point], people: Sequence[tuple[float, float, float]], reach: float, can_sail: Callable[[int, Point], bool], others: Sequence[Point] = ()) -> dict[int, Point]:
    """For each fleet the point at which it should be, so that all people have a submarine as near as possible: every fleet in turn takes the point that does most for that,
    given where the rest is. A fleet that can do nothing for it stays where it is.

    `people`: longitude, latitude and number. `reach`: how many degrees a fleet can sail. `others`: where submarines will be that have their orders already."""
    ways: dict[Point, list[float]] = {}

    def far(point: Point) -> list[float]:
        """Its distance to all people."""
        if point not in ways:
            ways[point] = [geo.distance(*point, lon, lat) for lon, lat, _ in people]
        return ways[point]

    goals = dict(fleets)
    nets = {id: [here, *(point for point in open_sea() if geo.distance(*here, *point) <= reach)] for id, here in fleets.items()}
    asked: dict[tuple[int, Point], bool] = {}
    for _ in range(ROUNDS):
        for id, here in fleets.items():
            rest = [far(point) for point in [*others, *(goal for other, goal in goals.items() if other != id)]]
            nearest = [min(column) for column in zip(*rest)] if rest else [180.0] * len(people)
            ranked = sorted(nets[id], key=lambda point: sum(count * min(own, best) for (_, _, count), own, best in zip(people, far(point), nearest)))
            for point in ranked[:TRIES]:
                if point != here and (id, point) not in asked:
                    asked[id, point] = can_sail(id, point)
                if point == here or asked[id, point]:
                    goals[id] = point
                    break
            else:
                goals[id] = here
    return goals
