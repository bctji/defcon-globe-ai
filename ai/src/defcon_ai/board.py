"""What our side knows, kept up to date: the latest state, the events, and where foreign missiles are probably going."""

from __future__ import annotations

import math
import re
import threading
from bisect import bisect_left
from collections import Counter, deque
from dataclasses import dataclass, field
from typing import Callable, Iterable

from . import geo
from .arsenal import EXTRA, WARHEADS, Arsenal, Magazine, spread
from .client import GameClient
from .errors import ConnectionLost, DefconError
from .models import AIRCRAFT, BUILDINGS, SHIPS, Candidate, City, Enemy, Estimate, Event, Fleet, Missile, State, Status, Team, Unit, UnitState

CITY_IDS = 100000               # Cities have the ids from here on
ANYWHERE = 179.0                # A range of so many degrees reaches everything
IN_MATCH = ("playing", "finished")
KEPT_EVENTS = 2000              # The game remembers so many, and gives all of them at once
LONG_WAY = ((0.0, 0.0), (179.0, 0.0))       # Long, so that times in whole seconds are exact enough, and from sea to sea, so that there is one for ships
COURSE_WIDTH = 0.5              # Degrees to either side. The ellipses that the game gives are at most about as wide
RADAR_RANGE = {"radar": 40.0, "airbase": 15.0, "carrier": 15.0, "silo": 10.0, "battleship": 10.0}      # Of an ally's units, in degrees. Our own say it themselves
REMEMBERED = 45.0               # Seconds of game time, a little less than the 48 for which the game goes on listing a missile that no radar of ours sees any more
CITY_SEES = 5.0                 # Degrees round a city of ours in which we see everything, without any radar. A missile needs its last 25 s for them
FLEET_SIZE = 2.0                # Degrees. When a submarine launches, everybody hears where the middle of its fleet is
SHOT_DOWN = 10.0                # A missile that vanishes more than so many seconds before its impact has not hit anything
NUKE_RANGE = 2.0                # Degrees. A nuclear weapon hits everything that is so near: it sinks ships, damages buildings, and kills half of a city, or less with the distance
BLAST_RANGE = 0.6               # The same for the explosion of an aircraft, a ship or a missile that is shot down
BLAST_SHARE = 0.15              # The part of a city that it kills at most
FLOWN_ON = 0.2                  # Degrees that a thing can be off where the game says that it was destroyed
A_STEP = 2.5                    # Seconds, and a little more than the game takes for one step at speed 20. What is destroyed goes with the next step
MAGAZINES = {"silo": (20, 30.0), "sub": (10, 10.0)}     # Missiles for state launch at the start, and seconds from one to the next
MOST_ESTIMATES = 25             # How many flights are worked out per refresh


# ---------------------------------------------------------------------------------------------------------------------
# Short names for ids: c12 is a city, u57 our unit, f2 our fleet, e210 an enemy unit, m301 a missile, t0 a team


def city_ref(id: int) -> str:
    return f"c{id - CITY_IDS}"


def ref(kind: str, id: int) -> str:
    return city_ref(id) if id >= CITY_IDS else f"{kind}{id}"


def parse_ref(text: str) -> tuple[str, int] | None:
    """Kind letter ("" if there was none) and id in the game. None if it is not a reference."""
    match = re.fullmatch(r"#?([cufemt]?)\s?-?(\d+)", text.strip().lower())
    if not match:
        return None
    number = int(match[2])
    if match[1] == "c" and number < CITY_IDS:
        number += CITY_IDS
    return ("c" if number >= CITY_IDS else match[1]), number


# ---------------------------------------------------------------------------------------------------------------------
# Foreign missiles


@dataclass
class Sighting:
    time: float
    lon: float
    lat: float
    altitude: float


@dataclass
class Track:
    """A foreign missile in the air, and what is known about where and when it comes down.

    The game itself says that (`follow`): it is what people read on its threat board, with all its doubt. Versions from before the threat board say nothing,
    so for them the flight is worked out here, from what the radar sees (`add`).
    """

    id: int
    team: int
    sightings: list[Sighting] = field(default_factory=list)     # Only for our own estimate
    lon: float = 0.0                                # Where it is, or was when our radar lost it
    lat: float = 0.0
    visible: bool = True
    heading: float | None = None                    # None: its course is not known yet
    on_course: list[City | Unit] | None = None      # What of ours lies ahead on its course
    impact: tuple[float, float] | None = None       # Where it will probably come down. None: too early to tell
    impact_at: float | None = None                  # Game time
    error: float | None = None                      # How many seconds earlier or later it may be. None: not known
    aim: City | Unit | Fleet | None = None          # What of ours is there
    certain: bool = False                           # It can hit nothing else
    other: Candidate | None = None                  # What else it may hit, or, without an aim, what of somebody else it will
    likeliest: Candidate | None = None              # Of all that it may hit
    mirv: bool = False                              # It has not split yet, and counts as one missile until then
    splits_at: float | None = None
    falls_on: list[City] = field(default_factory=list)          # Our cities that its other warheads will hit then, if it has the likeliest target
    estimates: int = 0
    _steady: int = 0                                # Estimates in a row that agree
    _wait: int = 0                                  # Sightings until the next estimate

    @property
    def may_hit_us(self) -> bool:
        """False if it goes elsewhere, as far as we know."""
        if self.impact is None:
            return self.mirv or self.on_course != []
        return self.aim is not None or bool(self.falls_on)

    @property
    def warheads(self) -> int:
        """How many missiles may come to us with it. A MIRV of which we do not know more can bring all of its ten."""
        if not self.may_hit_us:
            return 0
        return 1 if not self.mirv else WARHEADS if self.impact is None else (self.aim is not None) + len(self.falls_on)

    def follow(self, missile: Missile, estimate: Estimate, now: float, ours: dict[int, City | Unit]) -> None:
        """Takes over what the game says."""
        self.heading = missile.heading if estimate.quality != "none" else None
        self.impact = (estimate.lon, estimate.lat) if estimate.lon is not None and estimate.lat is not None else None
        self.impact_at = now + missile.impact_in if missile.impact_in is not None else None
        self.error = missile.impact_error
        self.aim = ours.get(missile.threatens) if missile.threatens is not None else None
        self.certain = estimate.places_inside == 1
        inside = [place for place in estimate.places if place.inside]
        self.likeliest = next(iter(inside), None)
        self.other = next((place for place in inside if place.id != missile.threatens), None)
        self.mirv, self.splits_at = missile.mirv, now + missile.split_in if missile.split_in is not None else None

    # What follows is for games that do not say where missiles go

    @property
    def last(self) -> Sighting:
        return self.sightings[-1]

    def add(self, sighting: Sighting, may_estimate: bool = True) -> bool:
        """Returns whether the flight was estimated anew."""
        if self.sightings and sighting.time - self.last.time < 0.5:
            return False
        self.sightings.append(sighting)
        if len(self.sightings) > 24:
            del self.sightings[1::2]                # Keep the long baseline, thin out the middle
        self._wait -= 1
        if not may_estimate or self._steady >= 3 or self._wait > 0 or len(self.sightings) < 2:
            return False
        before = self.impact
        self._estimate()
        self.estimates += 1
        agrees = before and self.impact and geo.distance(*before, *self.impact) < 0.5
        self._steady = self._steady + 1 if agrees else 0
        self.certain = self._steady > 0
        self._wait = 0 if self.estimates < 6 else 4
        return True

    def _estimate(self) -> None:
        """Finds the flight that passes all sightings, at their heights and at their times."""
        last = self.last
        near = [sighting for sighting in self.sightings if geo.distance(sighting.lon, sighting.lat, last.lon, last.lat) < 40]
        first, middle = near[0], near[len(near) // 2]
        if geo.distance(first.lon, first.lat, last.lon, last.lat) < 0.5 or last.time <= first.time:
            return
        self.heading = (geo.bearing(last.lon, last.lat, first.lon, first.lat) + 180.0) % 360.0

        flight = _find_flight(first.altitude, [(geo.distance(first.lon, first.lat, sighting.lon, sighting.lat), sighting.time - first.time,
                                                sighting.altitude) for sighting in ((last,) if middle in (first, last) else (middle, last))])
        if flight:
            arc, done = flight
            self.impact = geo.destination(last.lon, last.lat, self.heading, arc * (1 - done))
            self.impact_at = last.time + geo.nuke_time_left(arc, done)


Seen = list[tuple[float, float, float]]             # Distance and time from the first sighting, height


def _find_flight(height: float, later: Seen) -> tuple[float, float] | None:
    """Length of the flight in degrees, and which part of it is done. None if no flight fits.

    We know neither the length nor where on its arc the missile was when we saw it first, but the height ties the two together.
    Up to 90 degrees the search runs over the distance from the top of the arc, because the height then gives the length. Longer
    flights are all equally high, so for them it runs over the length.
    """
    top = min(height, geo.apogee(90.0))

    def by_offset(offset: float) -> tuple[float, float]:
        low, high = max(0.5, 2 * abs(offset)), 90.0
        if low >= high or geo.altitude(high, 0.5 + offset / high) < top - 2:
            return 0.0, 0.0
        for _ in range(24):
            arc = (low + high) / 2
            if geo.altitude(arc, 0.5 + offset / arc) < top:
                low = arc
            else:
                high = arc
        return high, offset

    def rising(arc: float) -> tuple[float, float]:
        return arc, -_from_top(arc, top)

    def falling(arc: float) -> tuple[float, float]:
        return arc, _from_top(arc, top)

    best = (math.inf, 0.0, 0.0)
    for flight, low, high, step in ((by_offset, -44.0, 44.0, 2.0), (rising, 90.0, 178.0, 4.0), (falling, 90.0, 178.0, 4.0)):
        guesses = [low + step * index for index in range(int((high - low) / step) + 1)]
        for guess in sorted(guesses, key=lambda guess: _misfit(*flight(guess), later)[0])[:2]:
            size = step / 2
            for _ in range(10):
                guess = min((guess - size, guess, guess + size), key=lambda guess: _misfit(*flight(guess), later)[0])
                size /= 2
            best = min(best, _misfit(*flight(guess), later))
    return best[1:] if best[0] < 3 else None


def _from_top(arc: float, height: float) -> float:
    """At what distance from the top of its arc a missile has this height, in degrees."""
    top_radius = geo.EARTH_RADIUS_M + geo.apogee(arc)
    eccentricity = geo.apogee(arc) / (top_radius - geo.EARTH_RADIUS_M * math.cos(math.radians(arc / 2)))
    cosine = (1 - top_radius * (1 - eccentricity) / (geo.EARTH_RADIUS_M + height)) / eccentricity
    return math.degrees(math.acos(max(-1.0, min(1.0, cosine))))


def _misfit(arc: float, offset: float, later: Seen) -> tuple[float, float, float]:
    """How badly a flight fits (1 is about the error of the figures we get), its length, and which part of it is done."""
    if not 0 < arc < 180:
        return math.inf, 0.0, 0.0
    start = arc / 2 + offset
    height_error = 1500.0 + 0.004 * geo.apogee(arc)
    misfit = done = 0.0
    for flown, seconds, altitude in later:
        done = (start + flown) / arc
        if done > 1.03:
            return math.inf, arc, 1.0
        done = min(done, 1.0)
        took = geo.nuke_time_left(arc, max(start, 0.0) / arc) - geo.nuke_time_left(arc, done)
        misfit += abs(took - seconds) / (0.01 * seconds + 0.5) + abs(geo.altitude(arc, done) - altitude) / height_error
    return misfit / (2 * len(later)), arc, done


@dataclass
class Launch:
    """One message about launches, which everybody hears. The game reports a place once, and once in a while again if there are more."""

    seq: int
    time: float
    team: int
    lon: float
    lat: float
    more: bool = False


@dataclass
class Struck:
    """A building of ours was hit and still stands. The game sends no event for that. Several hits at once are one entry."""

    time: float
    building: int                                   # Its id
    by: int | None = None                           # Whose weapon it was. None: our side does not know, or two of them came down at once
    nuclear: bool | None = True                     # False: it was the explosion of something that `by` shot down there. None: nobody can tell


@dataclass(frozen=True)
class Bombers:
    """What our bombers can still do with nuclear weapons."""

    ready: int = 0                                  # On the ground, with a missile and without an order
    ordered: int = 0                                # On the ground, with a missile and an order
    flying: int = 0                                 # In the air with a missile
    spare: int = 0                                  # Missiles in airbases and on carriers that no bomber is there to carry


@dataclass
class Attack:
    """What is coming down on one place of ours."""

    place: City | Unit | Fleet
    tracks: list[Track]                             # The first to hit at the front

    @property
    def certain(self) -> int:
        """How many of them can hit nothing else."""
        return sum(track.certain for track in self.tracks)


@dataclass
class Shown:
    """What another team has let us see of its forces. A zero means that we have seen none, not that there is none."""

    known: Counter[str]                             # Units that our side sees or remembers, by type
    firing: int = 0                                 # Silos that we know to be in launch mode. They cannot shoot down what we send
    launches: int = 0                               # Reports of launches, which everybody hears. One can stand for several missiles
    last_launch: float | None = None                # Game time
    flying: int = 0                                 # Its missiles that our radar has seen and that are still in the air, wherever they go


# ---------------------------------------------------------------------------------------------------------------------


class Board:
    """`refresh` reads the game. Everything else answers from what was read last, without waiting."""

    def __init__(self, client: GameClient) -> None:
        self.client = client
        self.lock = threading.RLock()
        self.status = Status()
        self.state = State()
        self.tracks: dict[int, Track] = {}
        self.launches: deque[Launch] = deque(maxlen=400)
        self.last_seen: dict[int, float] = {}       # Team: when our radar last had a missile of theirs, game time
        self.struck: list[Struck] = []
        self._life: dict[int, int] = {}             # Of each building when we looked last
        self._shot_down: set[int] = set()           # Ids of missiles
        self.events: deque[Event] = deque(maxlen=KEPT_EVENTS)
        self.match = 0                                      # Changes when another match begins, so that others can forget, too
        self.hits: list[Event] = []                         # Every hit on a city in this match. `events` forgets the oldest ones in a long war
        self.talk: list[Event] = []                         # Every line of the chat. A war fills `events` in minutes, and the promises of the peace were gone then
        self.arsenal = Arsenal(client)
        self._last_event: Event | None = None
        self._looked_at = 0.0                       # Game time of the look before this one
        self._modes: dict[str, list[UnitState]] = {}
        self._knows_speeds = False
        self._reading = threading.Lock()

    def refresh(self) -> Status:
        """Reads status, state and events. Raises a DefconError if the game is gone."""
        with self._reading:
            status = self.client.status()
            state = self.client.state() if status.phase in IN_MATCH else State()
            fresh = self._fetch_events()
            with self.lock:
                if status.phase == "playing" and state.time < self.state.time - 5:
                    self._forget()                  # The match is played again from its beginning, which the game does when it was out of sync
                mine = state.me.team if state.me else status.team
                state.teams = [team for team in state.teams if team.id != mine and team.kind != "me"]
                self._looked_at = self.state.time
                self.status, self.state = status, state
                for event in fresh:
                    if event.event == "phase" and event.data.get("phase") in ("idle", "connecting"):
                        self._forget()              # The game keeps the events of earlier matches, but these phases lie between two of them
                    self.events.append(event)
                    if event.event == "city_hit":
                        self.hits.append(event)
                    if event.event == "chat":
                        self.talk.append(event)
                    if event.event == "destroyed" and event.data.get("type") == "nuke":
                        self._shot_down.add(int(event.data.get("id") or 0))
                    if event.event == "launch":
                        team, lon, lat = (event.data.get(name) for name in ("team", "lon", "lat"))
                        self.launches.append(Launch(event.seq, event.time, -1 if team is None else int(team), float(lon or 0.0), float(lat or 0.0), bool(event.data.get("more"))))
                if status.phase in IN_MATCH and not self._knows_speeds:
                    self._learn_speeds()
                self._track(state)
                self.arsenal.look(state.units)
            return status

    def _learn_speeds(self) -> None:
        """Asks the game how fast things move in this match. If the connection breaks just now, the next look asks again."""
        try:
            geo.take_speeds(self.client.measure(*LONG_WAY))
        except ConnectionLost:
            return
        except (DefconError, AttributeError):       # An old game, or a stand-in for one that knows no `measure`
            pass
        self._knows_speeds = True

    def _forget(self) -> None:
        """Another match begins."""
        self.match += 1
        self.tracks.clear()
        self.launches.clear()
        self.last_seen.clear()
        self.struck.clear()
        self._life.clear()
        self._shot_down.clear()
        self.events.clear()
        self.hits.clear()
        self.talk.clear()
        self.arsenal.look([])
        self._modes.clear()
        self._knows_speeds = False

    def _fetch_events(self) -> list[Event]:
        """What has happened since the last look. A game client that was started anew counts from 1 again, so the last event that we know has to be there still."""
        fresh: list[Event] = []
        known = self._last_event
        while True:
            batch, _ = self.client.events(known.seq - 1 if known else 0, KEPT_EVENTS)
            if known:
                if not batch or batch[0].seq == known.seq and batch[0] != known:
                    known = None
                    continue
                batch = [event for event in batch if event.seq > known.seq]
            fresh += batch
            known = batch[-1] if batch else known
            if len(batch) < KEPT_EVENTS - 1:
                self._last_event = known            # Not before the last answer: if the connection breaks between two, all of them are asked for again
                return fresh

    def _track(self, state: State) -> None:
        """Takes over what the game says about foreign missiles. Where it says nothing, `_work_out` does."""
        ours: dict[int, City | Unit] = {city.id: city for city in self.my_cities()}
        ours |= {unit.id: unit for unit in state.units if unit.type in BUILDINGS}
        flying = {missile.id: missile for missile in state.nukes if not missile.mine and not self.is_ally(missile.team)}
        down: list[Track] = []
        doubtful: list[Track] = []
        for id, track in list(self.tracks.items()):
            # What vanishes before our eyes is down. What we had lost before that flies on until its time has come: the threat board counts it, too
            if id not in flying and (track.visible or track.impact_at is None or track.impact_at <= state.time):
                if id not in self._shot_down and track.impact_at is not None:
                    if track.impact_at < state.time + SHOT_DOWN:
                        down.append(track)
                    elif state.time - self._looked_at > REMEMBERED:         # We have looked away for so long that the game can have lost it and forgotten it
                        doubtful.append(track)
                del self.tracks[id]
        for building in self.units(*BUILDINGS):
            if building.life < self._life.get(building.id, building.life):
                self.struck.append(self._what_struck(building, down, state.time))
        self._life = {building.id: building.life for building in self.units(*BUILDINGS)}

        for id, missile in flying.items():
            track = self.tracks.setdefault(id, Track(id, missile.team))
            track.lon, track.lat, track.visible = missile.lon, missile.lat, missile.visible
            if missile.visible:
                self.last_seen[missile.team] = state.time
            if missile.estimate:
                track.follow(missile, missile.estimate, state.time, ours)
        if not state.threats:
            self._work_out([missile for missile in flying.values() if not missile.estimate], state.time)

        for track in self.tracks.values():          # Cities and buildings change, and may be gone by now
            track.aim = ours.get(track.aim.id) if isinstance(track.aim, (City, Unit)) else None
            if track.impact and not track.aim and not track.other:
                track.aim, track.certain = self._fleet_at(*track.impact), False
            elif track.impact is None and track.on_course is not None:
                track.on_course = [ours[place.id] for place in track.on_course if place.id in ours]
            elif track.impact is None and track.heading is not None and track.visible:      # The heading of a missile that we have lost is an old one
                track.on_course = self._on_course(track, ours.values())
            track.falls_on = self._falls_on(track, *track.impact) if track.mirv and track.impact else []

        for place in state.threats.places if state.threats and doubtful else []:
            counted = sum(1 for track in self.tracks.values() if isinstance(track.aim, (City, Unit)) and track.aim.id == place.id)
            lost = [track for track in doubtful if isinstance(track.aim, (City, Unit)) and track.aim.id == place.id]
            for track in sorted(lost, key=lambda track: -(track.impact_at or 0.0))[:max(0, place.missiles - counted)]:
                track.visible, self.tracks[track.id] = False, track

    def _falls_on(self, track: Track, lon: float, lat: float) -> list[City]:
        """Our cities among the nine that a MIRV hits besides its target. Nobody's MIRVs hit the cities of his own alliance."""
        if track.likeliest:
            lon, lat = track.likeliest.lon, track.likeliest.lat
        attacker = self.team(track.team)
        spared = {team.id for team in self.state.teams if team.id == track.team or attacker and team.alliance == attacker.alliance}
        return [city for city in spread(lon, lat, [city for city in self.state.cities if city.team not in spared]) if city.team == self.me]

    def _what_struck(self, building: Unit, down: list[Track], now: float) -> Struck:
        """Which of the missiles that have just come down hit this building, or else, what was shot down over it since the last look."""
        teams = {track.team for track in down if track.impact and geo.distance(*track.impact, building.lon, building.lat) < NUKE_RANGE + FLOWN_ON}
        if teams:
            return Struck(now, building.id, next(iter(teams)) if len(teams) == 1 else None)
        kill = self._shot_down_over(building.lon, building.lat, min(self._looked_at, now - A_STEP), now)
        by = kill.data.get("by") if kill else None
        return Struck(now, building.id, by, False if kill or not self._nuclear_war(now) else None)

    @staticmethod
    def _on_course(track: Track, places: Iterable[City | Unit]) -> list[City | Unit]:
        """What a missile can hit if it flies straight on, nearest first. That is worked out only once, because it does fly straight on."""
        found = [(geo.track_offset(track.lon, track.lat, track.heading or 0.0, place.lon, place.lat), place) for place in places]
        return [place for (ahead, beside), place in sorted(found, key=lambda entry: entry[0]) if ahead > 0 and abs(beside) < COURSE_WIDTH]

    def _work_out(self, missiles: list[Missile], now: float) -> None:
        """Estimates flights ourselves. Missiles that were estimated least often come first: dozens can appear at once, and each estimate takes a few milliseconds."""
        estimates = MOST_ESTIMATES
        for missile in sorted(missiles, key=lambda missile: self.tracks[missile.id].estimates):
            if missile.altitude is None or not missile.visible:
                continue                            # Only a memory. If we have seen enough of it, the track still tells when and where
            track = self.tracks[missile.id]
            if track.add(Sighting(now, missile.lon, missile.lat, missile.altitude), may_estimate=estimates > 0):
                estimates -= 1
                track.aim = self._what_is_at(*track.impact) if track.impact else None

    def _what_is_at(self, lon: float, lat: float) -> City | Unit | None:
        """Our city or building where a missile comes down. Our estimates are good to half a degree."""
        ours: list[City | Unit] = [*self.my_cities(), *(unit for unit in self.state.units if unit.type in BUILDINGS)]
        near = min(ours, key=lambda thing: geo.distance(lon, lat, thing.lon, thing.lat), default=None)
        return near if near and geo.distance(lon, lat, near.lon, near.lat) < 1 else None

    def _fleet_at(self, lon: float, lat: float) -> Fleet | None:
        """Our fleet where a missile comes down, if it stays there. The threat board knows only cities and buildings, but people see their ships next to it."""
        near = {ship.fleet for ship in self.units(*SHIPS) if geo.distance(lon, lat, ship.lon, ship.lat) < NUKE_RANGE}
        return next((fleet for fleet in self.state.fleets if fleet.id in near), None)

    # -----------------------------------------------------------------------------------------------------------------
    # Questions

    @property
    def time(self) -> float:
        return self.state.time or self.status.time

    @property
    def me(self) -> int:
        if self.state.me:
            return self.state.me.team
        return self.status.team if self.status.team is not None else -1

    def team(self, id: int) -> Team | None:
        return next((team for team in self.state.teams if team.id == id), None)

    def team_name(self, id: int) -> str:
        """What a player calls himself, without quotation marks and line breaks: whoever puts a name into quotes can rely on them."""
        if id == self.me:
            return "you"
        team = self.team(id) or next((seat for seat in self.status.teams if seat.id == id), None)
        return one_line(team.name) if team and team.name else f"t{id}"

    def is_ally(self, id: int) -> bool:
        team = self.team(id)
        return bool(team and team.ally)

    def enemies(self) -> list[Team]:
        """Teams that we may shoot at."""
        return [team for team in self.state.teams if not team.ally and not team.we_ceasefire]

    def units(self, *types: str) -> list[Unit]:
        return [unit for unit in self.state.units if not types or unit.type in types]

    def unit(self, id: int) -> Unit | None:
        return next((unit for unit in self.state.units if unit.id == id), None)

    def fleet(self, id: int) -> Fleet | None:
        return next((fleet for fleet in self.state.fleets if fleet.id == id), None)

    def city(self, id: int) -> City | None:
        return next((city for city in self.state.cities if city.id == id), None)

    def enemy(self, id: int) -> Enemy | None:
        """A unit of somebody else, also of an ally: his stand in the report, too, and one can look at them. The tools refuse to fire at them."""
        return next((other for other in [*self.state.enemies, *self.state.allies] if other.id == id), None)

    def my_cities(self) -> list[City]:
        return [city for city in self.state.cities if city.team == self.me]

    def enemy_cities(self) -> list[City]:
        teams = {team.id for team in self.enemies()}
        return [city for city in self.state.cities if city.team in teams]

    def on_the_way(self) -> dict[int, int]:
        """How many of our own missiles are flying to each target."""
        count: dict[int, int] = {}
        for missile in self.state.nukes:
            target = self._missile_target(missile) if missile.mine else None
            if target is not None:
                count[target] = count.get(target, 0) + 1
        return count

    def allied_fire(self) -> dict[int, list[Missile]]:
        """Missiles of our allies in the air by what they are for, the first to come down first. The game tells us as much of them as of our own."""
        fire: dict[int, list[Missile]] = {}
        for missile in sorted(self.state.nukes, key=lambda missile: missile.impact_in or 0.0):
            if not missile.mine and self.is_ally(missile.team) and isinstance(missile.target, dict) and missile.target.get("id") is not None:
                fire.setdefault(int(missile.target["id"]), []).append(missile)
        return fire

    def our_hits(self) -> Counter[int]:
        """How many warheads of ours will come down at each target: also the nine that a MIRV on its way has not released yet."""
        hits = Counter(self.on_the_way())
        foreign = [city for city in self.state.cities if city.team != self.me and not self.is_ally(city.team)]
        for missile in self.state.nukes:
            if missile.mine and missile.mirv and isinstance(missile.target, dict):
                hits.update(city.id for city in spread(float(missile.target["lon"]), float(missile.target["lat"]), foreign))
        return hits

    def _missile_target(self, missile: Missile) -> int | None:
        """The API may give the target of our own missiles as an id or as a position."""
        if isinstance(missile.target, int):
            return missile.target
        if isinstance(missile.target, dict):
            if isinstance(missile.target.get("id"), int):
                return int(missile.target["id"])
            lon, lat = missile.target.get("lon"), missile.target.get("lat")
            if lon is not None and lat is not None:
                things = [(city.id, city.lon, city.lat) for city in self.state.cities] + [(enemy.id, enemy.lon, enemy.lat) for enemy in self.state.enemies]
                near = min(things, key=lambda thing: geo.distance(lon, lat, thing[1], thing[2]), default=None)
                if near and geo.distance(lon, lat, near[1], near[2]) < 0.3:
                    return near[0]
        return None

    def incoming(self) -> list[Track]:
        """Foreign missiles, those that hit first at the front."""
        return sorted(self.tracks.values(), key=lambda track: track.impact_at if track.impact_at is not None else math.inf)

    def attacks(self) -> list[Attack]:
        """The same by the place of ours that they will hit, as far as that is known: cities first, then buildings, then fleets, each kind in the order of the
        first impact."""
        places: dict[tuple[type, int], Attack] = {}
        for track in self.incoming():
            if track.aim:
                places.setdefault((type(track.aim), track.aim.id), Attack(track.aim, [])).tracks.append(track)
        return sorted(places.values(), key=lambda attack: (City, Unit, Fleet).index(type(attack.place)))

    def arrival(self, launch: Launch) -> tuple[float, float]:
        """From when to when the missiles of a launch come down if they are for us. Game times: at our nearest city, and at the one that is farthest away."""
        ways = [geo.distance(launch.lon, launch.lat, city.lon, city.lat) for city in self.my_cities()] or [0.0]
        size = 0.0 if self.launcher(launch) else FLEET_SIZE
        return launch.time + geo.nuke_time(max(0.0, min(ways) - size)), launch.time + geo.nuke_time(max(ways) + size)

    def unwatched(self) -> list[City]:
        """Our cities that are in reach of no radar of ours, nor of an ally who shares his, the largest first. The game shows every missile that one of our units can
        see, or that is within five degrees of one of our cities, and no other."""
        eyes = [(unit.lon, unit.lat, unit.radar or 0.0) for unit in self.state.units if unit.type not in AIRCRAFT]
        sharing = {team.id for team in self.state.teams if team.ally and team.shares_radar}
        eyes += [(unit.lon, unit.lat, RADAR_RANGE.get(unit.type, 0.0)) for unit in self.state.allies if unit.team in sharing]
        dark = [city for city in self.my_cities() if all(geo.distance(city.lon, city.lat, lon, lat) >= reach for lon, lat, reach in eyes)]
        return sorted(dark, key=lambda city: -city.population)

    def launcher(self, launch: Launch) -> Enemy | None:
        """The silo that has fired, None if it was a fleet. Everybody sees a silo that launches, right where the launch is told."""
        return next((other for other in [*self.state.enemies, *self.state.allies] if other.type == "silo" and other.team == launch.team
                     and geo.distance(other.lon, other.lat, launch.lon, launch.lat) < 0.1), None)

    def unseen(self, team: int) -> list[Launch]:
        """Launches of a team that can still bring us missiles, although our radar has not shown any of that team since. With radar we would have seen what is
        for us by the time that the first of it can be here, without it we have to wait for the last."""
        blind = not self.units("radar")
        return [launch for launch in self.launches if launch.team == team and launch.time > self.last_seen.get(team, -1.0) and self.arrival(launch)[blind] > self.time]

    def magazine(self, unit: Unit) -> Magazine:
        """What a silo or a submarine of ours has left to fire. The first time it has to ask the game, which `nukes` tells only half of it (arsenal.py)."""
        return self.arsenal.magazine(unit)

    def stocks(self, type: str) -> Magazine:
        """What all our silos have left together, or all our submarines, without what orders have claimed already (`waiting`)."""
        magazines = [self.magazine(unit) for unit in self.units(type)]
        return Magazine(sum(magazine.launch for magazine in magazines), sum(magazine.extra for magazine in magazines))

    def waiting(self, type: str) -> Magazine:
        """Missiles in our silos, or in our submarines, that have an order and are not launched yet. They go down with their unit like the others."""
        units = self.units(type)
        return Magazine(sum(min(unit.nukes or 0, unit.queue) for unit in units if unit.state == "launch"), sum(unit.queue for unit in units if unit.state == EXTRA.get(type)))

    def bombers(self) -> Bombers:
        """Our bombers that have a missile, and the missiles that have no bomber."""
        bases, ready = self.units("airbase", "carrier"), self.bombers_ready()
        armed = sum(min(base.bombers or 0, base.nukes or 0) for base in bases)
        return Bombers(ready, armed - ready, sum(1 for plane in self.units("bomber") if plane.nukes), sum(base.nukes or 0 for base in bases) - armed)

    def bombers_ready(self) -> int:
        """Bombers that stand on the ground with a missile and without an order."""
        return sum(max(0, min(base.bombers or 0, base.nukes or 0) - (base.queue if base.state == "bombers" else 0)) for base in self.units("airbase", "carrier"))

    def people(self, team: int) -> tuple[int, int]:
        """How many people of a team are alive, and how many there were at the start. For others that is a sum of cities, and those are rounded to 100,000."""
        if self.state.me and team == self.me:
            return self.state.me.population, self.state.me.population_start
        other = self.team(team)
        return other.population if other else 0, sum(city.population_start for city in self.state.cities if city.team == team)

    def killed(self, since: int = 0) -> Counter[tuple[int, int]]:
        """How many people have died after event number `since`: by whose weapons (-1: our side does not know), and of which team."""
        dead: Counter[tuple[int, int]] = Counter()
        for event in self.hits:
            if event.seq > since:
                by, team = event.data.get("by"), event.data.get("team")
                dead[-1 if by is None else int(by), -1 if team is None else int(team)] += int(event.data.get("deaths") or 0)
        return dead

    def nuclear(self, event: Event) -> bool | None:
        """Whether a nuclear weapon hit a city (`city_hit`) or destroyed a building (`lost`, `destroyed`). False: it was the explosion of something that was shot
        down there (`blast`). That kills people and buildings, too, and long before DEFCON 1. None: what our side knows does not decide it, or not yet, because
        the game tells the kill one step after a hit on a city, which is up to two seconds. Whoever must not be wrong asks again then."""
        data = event.data
        by = data.get("by")
        if event.event == "city_hit":
            dead, left = int(data.get("deaths") or 0), int(data.get("left") or 0)
            if by is not None or dead > BLAST_SHARE * (dead + left) + 50_000:       # The game rounds to 100,000, and names nobody for the other explosions
                return True
            return False if self.blast(event) or not self._nuclear_war(event.time) else None
        if data.get("type") not in BUILDINGS or not _has_place(event):
            return None
        if by == (self.me if event.event == "lost" else data.get("team")) or self.blast(event) or not self._nuclear_war(event.time):    # Nobody fires at his own
            return False
        ours, _ = self._nearest(data["lon"], data["lat"], event.time - A_STEP, event.time, lambda event: event.event == "arrived" and event.data.get("type") == "nuke")
        return True if by is not None or ours < NUKE_RANGE else None

    def blast(self, event: Event) -> Event | None:
        """The end of what was shot down so near to a city or a building that was hit, and at that moment, that its explosion can have done it."""
        if event.event == "city_hit":
            city = self.city(int(event.data.get("id") or 0))
            return self._shot_down_over(city.lon, city.lat, event.time, event.time + A_STEP) if city else None
        kill = self._shot_down_over(event.data["lon"], event.data["lat"], event.time, event.time) if _has_place(event) else None
        return kill if kill and kill.data.get("by") == event.data.get("by") is not None else None       # A nuclear weapon would have taken it along, too

    def _shot_down_over(self, lon: float, lat: float, since: float, until: float) -> Event | None:
        far, kill = self._nearest(lon, lat, since, until, lambda event: event.event in ("lost", "destroyed") and event.data.get("type") not in BUILDINGS)
        return kill if far < BLAST_RANGE + FLOWN_ON else None

    def _nearest(self, lon: float, lat: float, since: float, until: float, wanted: Callable[[Event], bool]) -> tuple[float, Event | None]:
        """How many degrees from a place the nearest event of a certain kind was, among those between two times, and which one."""
        events = list(self.events)
        near: list[tuple[float, Event | None]] = [(math.inf, None)]
        for event in events[bisect_left(events, since - 0.1, key=lambda event: event.time):]:
            if event.time > until + 0.1:
                break
            if _has_place(event) and wanted(event):
                near.append((geo.distance(lon, lat, event.data["lon"], event.data["lat"]), event))
        return min(near, key=lambda entry: entry[0])

    def _nuclear_war(self, time: float) -> bool:
        """Whether anybody could have hit anything with a nuclear weapon by then: from DEFCON 1 on, and before that if somebody was heard to launch one all the
        same, which the game allows for MIRVs and doomsday missiles."""
        began = next((event.time for event in self.events if event.event == "defcon" and event.data.get("level") == 1), None)
        return (self.state.defcon == 1 if began is None else time >= began) or any(launch.time <= time for launch in self.launches)

    def shown(self, team: int) -> Shown:
        """What we have seen of another team."""
        enemies, launches = [enemy for enemy in self.state.enemies if enemy.team == team], [launch for launch in self.launches if launch.team == team]
        return Shown(Counter(enemy.type for enemy in enemies), sum(enemy.type == "silo" and enemy.state not in (None, "defend") for enemy in enemies),
                     len(launches), launches[-1].time if launches else None, sum(track.team == team for track in self.tracks.values()))

    def modes(self, type: str) -> list[UnitState]:
        """States of a unit type with their ranges and times, as the game gives them. Empty if we have no such unit."""
        if type not in self._modes:
            sample = next(iter(self.units(type)), None)
            if sample is None:
                return []
            try:
                states = self.client.unit(sample.id).states
            except DefconError:
                return []
            if not states:
                return []
            self._modes[type] = states
        return self._modes[type]

    def mode(self, type: str, name: str) -> UnitState | None:
        return next((state for state in self.modes(type) if state.name == name), None)

    def forget_modes(self) -> None:
        self._modes.clear()


def _has_place(event: Event) -> bool:
    return event.data.get("lon") is not None and event.data.get("lat") is not None


def one_line(text: str) -> str:
    """The words of somebody else, so that they can stand between quotation marks."""
    return " ".join("".join(letter if letter.isprintable() else " " for letter in text).split()).replace('"', "'")


def missiles_left(unit: Unit) -> int:
    """Missiles that a silo or submarine can still launch, not counting orders that wait. Orders belong to the state in which they were given."""
    return max(0, (unit.nukes or 0) - (unit.queue if unit.state == "launch" else 0))


def switching(unit: Unit) -> bool:
    """Whether a unit is changing its state. `switching_in` alone does not say so, because the game also gives it for silos and submarines in state launch
    that only reload. Those have fired, so their magazine is not full any more, and they wait no longer than a reload takes."""
    if unit.state != "launch" or unit.type not in MAGAZINES:
        return unit.switching_in > 0
    full, reload = MAGAZINES[unit.type]
    return unit.switching_in > reload or unit.switching_in > 0 and (unit.nukes or 0) >= full


def reaches(range: float | None, distance: float) -> bool:
    return range is None or range >= ANYWHERE or range >= distance
