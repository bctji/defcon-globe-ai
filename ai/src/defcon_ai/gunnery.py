"""Shares out the missiles of a strike: who fires what at whom, and what comes of it.

`Plan` knows nothing of names and orders. The tool `strike` (toolbox.py) tells it what shall be hit and what may be fired, and turns its shots into orders."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Iterable, Mapping, Sequence

from . import geo
from .arsenal import flight_times, spread
from .board import reaches
from .models import City, Enemy, Unit
from .resolver import Aim

WORTH = {"silo": 3.0e6, "airbase": 0.5e6, "radar": 0.3e6}       # Of a building as a target, in people
MISSILE_REACH = 25.0                            # From where a bomber fires its missile, in degrees
ARMING = 240.0                                  # Seconds after its start before which it cannot, however near its target is
BLAST = 1.9                                     # Degrees around a hit in which buildings are hurt as if it had been meant for them. Measured: 1.92 beside a silo does, 2.01 does not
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


class Blast:
    """What is hit besides, where a warhead comes down: every building of an enemy that is right beside the place."""

    def __init__(self, buildings: Iterable[Enemy], cities: Iterable[City] = ()) -> None:
        self.buildings = list(buildings)
        self.places = {city.id: (city.lon, city.lat) for city in cities} | {building.id: (building.lon, building.lat) for building in self.buildings}
        self._beside: dict[int, tuple[int, ...]] = {}

    def add(self, aim: Aim) -> None:
        """Lets a target take part that is neither a city nor a building: a bare position."""
        if aim.id is not None:
            self.places.setdefault(aim.id, (aim.lon, aim.lat))

    def beside(self, id: int | None) -> tuple[int, ...]:
        """The buildings that are hit together with this city or building."""
        if id is None or id not in self.places:
            return ()
        if id not in self._beside:
            self._beside[id] = tuple(other.id for other in self.buildings if other.id != id and geo.distance(*self.places[id], other.lon, other.lat) <= BLAST)
        return self._beside[id]

    def all(self, hits: Counter[int]) -> Counter[int]:
        """The same hits, with those that others of them bring along."""
        found = Counter(hits)
        for id, number in hits.items():
            for other in self.beside(id):
                found[other] += number
        return found


class Plan:
    """Every missile is given to whoever brings it down soonest. A unit fires from one state only, because it forgets the orders that wait when it changes its state."""

    def __init__(self, launchers: Sequence[Launcher], cities: Iterable[City], coming: Mapping[int, int] | None = None, buildings: Sequence[Enemy] = ()) -> None:
        """`cities`: those of everybody but ourselves and our allies. `coming`: how many warheads are on their way to cities and buildings already. `buildings`: those of enemies that we know."""
        self.launchers = list(launchers)
        self.cities = {city.id: city for city in cities}
        self.kinds = {building.id: building.type for building in buildings}
        self.blast = Blast(buildings, self.cities.values())
        self.hits: Counter[int] = Counter(coming or {})         # On their way, with those of this plan
        self.shots: list[Shot] = []
        self.until: float | None = None                         # Seconds until the match ends. What comes down later hits nobody any more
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
        people = float(self.cities[id].population) if id in self.cities else WORTH.get(self.kinds.get(id, kind), 0.0)
        return people * 0.5 ** self.hits[id] * (1 - 0.5 ** hits)

    def kills(self, aim: Aim) -> float:
        """How many people one MIRV kills that is aimed there."""
        return sum(self.worth(id, number, aim.type) for id, number in Counter([aim.id, *(city.id for city in self.falls(aim))]).items())

    def cover(self, need: Counter[int], aims: Iterable[Aim], least: int) -> None:
        """Fires MIRVs as long as one of them brings at least `least` of the hits that are needed, and takes those off `need`."""
        aims = list(aims)
        for aim in aims:
            self.blast.add(aim)
        falls = {aim: self.blast.all(Counter(id for id in [aim.id, *(city.id for city in self.falls(aim))] if id is not None)) for aim in aims}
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
                    for id in (aim.id or 0, *self.blast.beside(aim.id)):
                        need[id] = max(0, need[id] - 1)

    def spend(self, aims: Sequence[Aim], number: int, least: float, *weapons: str) -> None:
        """Fires so many missiles, each where it kills most of the people in `aims`, until that is less than `least`. Buildings count as in `worth`."""
        wanted = {aim.id for aim in aims} | {other for aim in aims for other in self.blast.beside(aim.id)}

        def gain(aim: Aim, weapon: str) -> float:
            falls = [aim.id, *(city.id for city in self.falls(aim))] if weapon == "mirv" else [aim.id]
            hits = self.blast.all(Counter(id for id in falls if id is not None))
            return sum(self.worth(id, count, aim.type) for id, count in hits.items() if id in wanted)

        able = list(weapons)
        while number > 0 and able and aims:
            best, aim, weapon = max(((gain(aim, weapon), aim, weapon) for weapon in able for aim in aims), key=lambda choice: choice[0])
            if best < least:
                return
            launcher = self._soonest(aim, weapon)
            if launcher is None:                    # Nobody who has this weapon reaches it any more, or it is used up
                able.remove(weapon)
                continue
            self.fire(launcher, aim)
            number -= 1

    def fire(self, launcher: Launcher, aim: Aim) -> None:
        self.blast.add(aim)
        if launcher.weapon == "mirv":
            cities = self.falls(aim)
            times = flight_times((launcher.unit.lon, launcher.unit.lat), (aim.lon, aim.lat), cities)
            lands: list[tuple[int | None, float]] = [(id, launcher.ready_in + time) for id, time in zip([aim.id, *(city.id for city in cities)], times)]
        else:
            lands = [(aim.id, launcher.time_to(aim.lon, aim.lat))]
        self.shots.append(Shot(launcher.unit, launcher.weapon, launcher.state, aim, lands))
        self.hits.update(self.blast.all(Counter(id for id, _ in lands if id is not None)))
        self._state[launcher.unit.id] = launcher.state
        launcher.free -= 1
        launcher.ready_in += launcher.reload

    def free(self, weapon: str) -> int:
        """Missiles of a kind that this plan has not fired. "auto": of all kinds."""
        return sum(launcher.free for launcher in self.launchers if weapon in ("auto", launcher.weapon) and self._state.get(launcher.unit.id, launcher.state) == launcher.state)

    def in_time(self, launcher: Launcher, aim: Aim) -> bool:
        return self.until is None or launcher.time_to(aim.lon, aim.lat) < self.until

    def _soonest(self, aim: Aim, *weapons: str) -> Launcher | None:
        able = [launcher for launcher in self.launchers if launcher.weapon in weapons and launcher.free > 0 and self._state.get(launcher.unit.id, launcher.state) == launcher.state
                and reaches(launcher.range, geo.distance(launcher.unit.lon, launcher.unit.lat, aim.lon, aim.lat)) and self.in_time(launcher, aim)]

        def cost(launcher: Launcher) -> float:
            fresh = launcher.fresh and launcher.unit.id not in self._state
            return launcher.time_to(aim.lon, aim.lat) + (RELUCTANCE.get(launcher.unit.type, 0.0) if fresh else 0.0)

        return min(able, key=cost, default=None)
