"""Shares out the missiles of a strike: who fires what at whom, and what comes of it.

`Plan` knows nothing of names and orders. The tool `strike` (toolbox.py) tells it what shall be hit and what may be fired, and turns its shots into orders."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Iterable, Mapping, Sequence

from . import geo
from .arsenal import flight_times, spread
from .board import reaches
from .models import City, Unit
from .resolver import Aim

WORTH = {"silo": 3.0e6, "airbase": 0.5e6, "radar": 0.3e6}       # Of a building as a target, in people
MISSILE_REACH = 25.0                            # From where a bomber fires its missile, in degrees
ARMING = 240.0                                  # Seconds after its start before which it cannot, however near its target is
RELUCTANCE = {"silo": 120.0, "sub": 30.0}       # Seconds that we rather wait for one that fires already than have another one leave its defence or come up


@dataclass
class Launcher:
    """A unit with one of its weapons. A silo is two of them, and a submarine too."""

    unit: Unit
    weapon: str                 # As the tool `strike` calls it
    state: str                  # In which the unit fires it
    free: int                   # Missiles that no order has claimed yet
    ready_in: float             # Seconds until the next one can go
    reload: float
    range: float | None = None
    fresh: bool = False         # It would have to leave its defence for this, or to come up

    def time_to(self, lon: float, lat: float) -> float:
        """Seconds until a missile that is ordered now comes down there."""
        arc = geo.distance(self.unit.lon, self.unit.lat, lon, lat)
        if self.weapon != "bombers":
            return self.ready_in + geo.nuke_time(arc)
        flown = max(0.0, arc - MISSILE_REACH) / geo.BOMBER_SPEED
        if self.unit.type != "bomber":              # It is still on the ground
            flown = max(ARMING, flown)
        return self.ready_in + flown + geo.nuke_time(abs(arc - flown * geo.BOMBER_SPEED))


@dataclass
class Shot:
    """One missile of a plan."""

    unit: Unit
    weapon: str
    state: str
    aim: Aim
    lands: list[tuple[int | None, float]] = field(default_factory=list)     # What each warhead hits, the target first, and in how many seconds


class Plan:
    """Every missile is given to whoever brings it down soonest. A unit fires from one state only, because it forgets the orders that wait when it changes its state."""

    def __init__(self, launchers: Sequence[Launcher], cities: Iterable[City], coming: Mapping[int, int] | None = None) -> None:
        """`cities`: those of everybody but ourselves and our allies. `coming`: how many warheads are on their way to cities and buildings already."""
        self.launchers = list(launchers)
        self.cities = {city.id: city for city in cities}
        self.hits: Counter[int] = Counter(coming or {})         # On their way, with those of this plan
        self.shots: list[Shot] = []
        self._state: dict[int, str] = {}
        self._falls: dict[tuple[float, float], list[City]] = {}

    def falls(self, aim: Aim) -> list[City]:
        """The nine cities that a MIRV hits besides this target."""
        place = (aim.lon, aim.lat)
        if place not in self._falls:
            self._falls[place] = spread(aim.lon, aim.lat, self.cities.values())
        return self._falls[place]

    def worth(self, id: int | None, hits: int = 1, kind: str = "city") -> float:
        """How many people so many more hits kill there. Every hit kills about half of those who are left. Buildings count as if they were small cities."""
        if id is None:
            return 0.0
        people = float(self.cities[id].population) if id in self.cities else WORTH.get(kind, 0.0)
        return people * 0.5 ** self.hits[id] * (1 - 0.5 ** hits)

    def kills(self, aim: Aim) -> float:
        """How many people one MIRV kills that is aimed there."""
        return sum(self.worth(id, number, aim.type) for id, number in Counter([aim.id, *(city.id for city in self.falls(aim))]).items())

    def cover(self, need: Counter[int], aims: Iterable[Aim], least: int) -> None:
        """Fires MIRVs as long as one of them brings at least `least` of the hits that are needed, and takes those off `need`."""
        falls = {aim: Counter(id for id in [aim.id, *(city.id for city in self.falls(aim))] if id is not None) for aim in aims}
        while True:
            useful = {aim: {id: min(number, need[id]) for id, number in hits.items() if need[id] > 0} for aim, hits in falls.items()}
            good = [aim for aim, hits in useful.items() if sum(hits.values()) >= least]
            best = max(good, key=lambda aim: sum(self.worth(id, number, aim.type) for id, number in useful[aim].items()), default=None)
            launcher = self._soonest(best, "mirv") if best else None
            if best is None or launcher is None:
                return
            self.fire(launcher, best)
            for id, number in falls[best].items():
                need[id] = max(0, need[id] - number)

    def fill(self, need: Counter[int], aims: Sequence[Aim], *weapons: str) -> None:
        """Fires single missiles until nothing is needed any more, the first at every target before the second at any, and takes the hits off `need`."""
        able = [aim for aim in aims if aim.id is not None]
        while able:
            for aim in list(able):
                launcher = self._soonest(aim, *weapons) if need[aim.id or 0] > 0 else None
                if launcher is None:
                    able.remove(aim)
                else:
                    self.fire(launcher, aim)
                    need[aim.id or 0] -= 1

    def fire(self, launcher: Launcher, aim: Aim) -> None:
        if launcher.weapon == "mirv":
            cities = self.falls(aim)
            times = flight_times((launcher.unit.lon, launcher.unit.lat), (aim.lon, aim.lat), cities)
            lands: list[tuple[int | None, float]] = [(id, launcher.ready_in + time) for id, time in zip([aim.id, *(city.id for city in cities)], times)]
        else:
            lands = [(aim.id, launcher.time_to(aim.lon, aim.lat))]
        self.shots.append(Shot(launcher.unit, launcher.weapon, launcher.state, aim, lands))
        self.hits.update(id for id, _ in lands if id is not None)
        self._state[launcher.unit.id] = launcher.state
        launcher.free -= 1
        launcher.ready_in += launcher.reload

    def _soonest(self, aim: Aim, *weapons: str) -> Launcher | None:
        able = [launcher for launcher in self.launchers if launcher.weapon in weapons and launcher.free > 0 and self._state.get(launcher.unit.id, launcher.state) == launcher.state
                and reaches(launcher.range, geo.distance(launcher.unit.lon, launcher.unit.lat, aim.lon, aim.lat))]

        def cost(launcher: Launcher) -> float:
            fresh = launcher.fresh and launcher.unit.id not in self._state
            return launcher.time_to(aim.lon, aim.lat) + (RELUCTANCE.get(launcher.unit.type, 0.0) if fresh else 0.0)

        return min(able, key=cost, default=None)
