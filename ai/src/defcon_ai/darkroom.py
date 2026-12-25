"""The darkroom: large pictures out of the recording of a match, taken with the game's film camera (see cinema.py).

It works in three steps. A survey of the whole match tells what happened, when and where. For every scene that is worth a picture, tiny ones are taken from several
sides, and the side that shows most is kept. Then these are taken once more, large. A recording is enough for all of this, so that any match in the war archive can
become an album. If somebody watched the match while it ran, the captions also say who did what.
"""

from __future__ import annotations

import math
import shutil
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from . import cinema, geo, launcher
from .cinema import SHOOTERS, Deed, Lands, Place, Take, War, face, slug, whereabouts
from .models import SHIPS, Event
from .report import clock, plural
from .storybook import counted, listing, people, strike
from .tape import Clock, Recording

SIZE = (2560, 1440)
PROOF = (320, 180)                      # Of the tiny pictures that decide where the camera stands
SCENES = 18
STRIP = (1280, 720)                     # Of the pictures of the steady series
SERIES = 240                            # So many at most
FIGHTS = 2
STILL = 0.001                           # Speed of the match while the camera looks at it
UNFOLD = 4.0                            # Seconds of film until the cloud of a hit has unfolded, although the match stands still. Two seconds later it fades
AFTER = 8                               # Ticks after a hit
BESIDE = (6.0, 8.0)                     # So many degrees and game seconds can lie between a hit in the film and the same in the diary
ROUNDED = 110000.0                      # The API rounds people to 100,000
WATCHED = 600.0                         # A diary that begins later than this has missed something
MOMENT = 20.0                           # Game seconds after a hit that its picture can show
ROUND = (0, 45, 90, 135, 180, 225, 270, 315)
HEIGHTS = ((0.34, 15), (0.2, 10), (0.3, 45), (0.5, 28))      # How the camera looks at burning cities, in turn: distance in radii of the earth, and elevation
TWINS = (10.0, 120.0)                   # Two cities that burn so close in place (degrees) and time (game seconds) make the same picture


@dataclass
class Scene:
    """Something that is worth a large picture, and the ways to look at it."""

    kind: str
    title: str
    caption: str
    tick: int
    takes: list[Take]
    lon: float = 0.0
    lat: float = 0.0
    time: float = 0.0
    subject: str = ""                   # The city that was hit, so that the print finds its way to other pictures of it
    fallout: bool = False               # Shows the radiation, as the game does when it is asked to
    facts: dict[str, float] = field(default_factory=dict)       # Numbers for the front page of the album
    same: str = ""                      # Scenes of the same name are taken from the same side, so that they can be compared
    leads: bool = False                 # And this one of them decides which


@dataclass
class Print:
    """A scene that was printed."""

    scene: Scene
    take: Take
    file: Path


def _look(kind: str, at: str, of: str = "", lon: float | None = None, lat: float | None = None, **camera: float) -> Take:
    return Take(kind, at, of, lon, lat, {"speed": STILL, **camera})


def around(kind: str, at: str, lon: float, lat: float, distance: float, elevation: float, sides: Sequence[int] = ROUND) -> list[Take]:
    return [_look(kind, at, lon=lon, lat=lat, azimuth=azimuth, distance=distance, elevation=elevation) for azimuth in sides]


def from_afar(at: str, lon: float, lat: float, turns: Sequence[int]) -> list[Take]:
    return [_look("planet", at, lon=lon + turn, lat=lat, distance=3.1) for turn in turns]


def clusters(deeds: Sequence[Deed], reach: float, ticks: int, weigh: Callable[[Deed], float] = lambda deed: 1.0) -> list[list[Deed]]:
    """Groups of deeds that are close in place and time, the weightiest first. No deed is in two of them."""
    def close(deed: Deed) -> list[Deed]:
        return [other for other in left if abs(other.tick - deed.tick) <= ticks and geo.distance(deed.lon, deed.lat, other.lon, other.lat) <= reach]

    left, found = list(deeds), list[list[Deed]]()
    while left and len(found) < 40:
        best = max(map(close, left[:400]), key=lambda group: sum(map(weigh, group)))
        found.append(best)
        taken = set(map(id, best))
        left = [deed for deed in left if id(deed) not in taken]
    return found


def middle(deeds: Sequence[Deed]) -> tuple[float, float]:
    return geo.middle([(deed.lon, deed.lat) for deed in deeds])


def times(number: int) -> str:
    return {1: "once", 2: "twice"}.get(number, f"{number} times")


class Chronicle:
    """What is known about a recorded match: the survey, the cities of the map, and the diary of whoever has watched it. `sides`: what the captions call them. `holders`: who
    held which territory."""

    def __init__(self, war: War, places: Sequence[Place], sides: Mapping[int, str] | None = None, diary: Sequence[Event] = (), lands: Lands | None = None,
                 holders: Mapping[int, str] | None = None) -> None:
        self.war, self.sides, self.diary, self.lands, self.holders = war, dict(sides or {}), list(diary), lands, dict(holders or {})
        self.cities: dict[Deed, str] = {}
        self.spots = {place.name: (place.lon, place.lat) for place in sorted(places, key=lambda place: place.people)}
        for deed in war.of("hit"):
            place = cinema.nearest(places, deed.lon, deed.lat)
            self.cities[deed] = place.name if place else whereabouts(deed.lon, deed.lat)
        self.clock = war.clock()
        self.witness = self._compare()
        if not war.tape.speeds:         # A match that stood still for a picture has ticks without time. The hits that the diary knows set the clock right
            self.clock = Clock([*self.clock.known, *((deed.tick, event.time) for deed, event in self.witness.items())])
        began = min((event.time for event in self.diary), default=math.inf)
        if began > WATCHED:             # Nobody has watched the match, or only its end
            self.diary = [*self._tell(began), *self.diary]
        # When cities were hit, and how many people died each time. The diary knows it better than the film camera, which has looked every now and then
        self.blows = [(event.time, float(event.data.get("deaths") or 0)) for event in self.diary if event.event == "city_hit"]
        self.blows = self.blows or [(self.time(deed), deed.value) for deed in war.of("hit") if deed.value]
        # The last tick with something to see. A recording goes on for a while when the match is over, and breaks off before that if the client was ended by force
        self.last = max(war.recording.start_tick, min(war.recording.ticks, self.clock.tick(war.recording.game_time or math.inf)) - 1)
        self.doubt = max(0, (war.step - cinema.SURVEY_STEP) // 2)       # The survey of a long match goes in larger steps, and can be wrong by so many ticks more about a deed

    def _compare(self) -> dict[Deed, Event]:
        """The hits of the survey with what the diary says about them: the same city, and as many dead."""
        known: dict[str, list[Event]] = defaultdict(list)
        for event in self.diary:
            if event.event == "city_hit":
                known[str(event.data.get("city")).lower()].append(event)
        found = {}
        for deed, city in self.cities.items():
            for event in known.get(city.lower(), ()):
                if abs(float(event.data.get("deaths") or 0) - deed.value) <= max(ROUNDED, deed.value * 0.02) and deed.value > 300000:
                    found[deed] = event
                    known[city.lower()].remove(event)
                    break
        if self.war.tape.speeds:                        # The film can put a warhead some degrees beside its city. The diary knows the city, by the same moment and as many dead
            rest = [event for events in known.values() for event in events]
            for deed in self.cities:
                if deed in found or deed.value <= 300000:
                    continue
                for event in rest:
                    lon, lat = self.spots.get(str(event.data.get("city")), (math.inf, 0.0))
                    if (abs(event.time - self.clock.time(deed.tick)) <= BESIDE[1] and abs(float(event.data.get("deaths") or 0) - deed.value) <= max(ROUNDED, deed.value * 0.02)
                            and lon < math.inf and geo.distance(lon, lat, deed.lon, deed.lat) <= BESIDE[0]):
                        found[deed], self.cities[deed] = event, str(event.data["city"])
                        rest.remove(event)
                        break
        return found

    def _tell(self, until: float) -> list[Event]:
        """A diary from the film: when which city was hit, and how many died."""
        sides = {name: id for id, name in self.holders.items()}
        found = []
        for deed in self.war.of("hit"):
            when, land = self.time(deed), self.land(deed.lon, deed.lat)
            if deed.value >= 50000 and when < until:
                facts = {"city": self.cities[deed], "deaths": round(deed.value, -4), "film": True}
                found.append(Event("city_hit", 0, when, {**facts, "team": sides[land]} if land in sides else facts))
        return found

    def spot(self, deed: Deed) -> tuple[float, float]:
        """Where a hit is to be seen: at its city, if the film has put it far beside that."""
        lon, lat = self.spots.get(self.cities.get(deed, ""), (deed.lon, deed.lat))
        return (lon, lat) if geo.distance(lon, lat, deed.lon, deed.lat) > 1.0 else (deed.lon, deed.lat)

    def land(self, lon: float, lat: float) -> str:
        """Which territory a place belongs to, or nothing if nobody knows."""
        return self.lands.of(lon, lat) if self.lands else ""

    def time(self, deed: Deed) -> float:
        return self.witness[deed].time if deed in self.witness else self.clock.time(deed.tick)

    def toll(self, start: float, end: float) -> tuple[int, float]:
        """How often cities were hit between two moments, and how many people died."""
        dead = [deaths for when, deaths in self.blows if start <= when < end]
        return len(dead), sum(dead)

    def within(self, start: float, end: float) -> list[Deed]:
        """The hits that the film shows between two moments. If somebody has watched the match, one that he has counted with other numbers can be some seconds earlier in the film."""
        early = BESIDE[1] if any(event.event == "city_hit" and "film" not in event.data for event in self.diary) else 0.0
        return [deed for deed in self.war.of("hit") if start - (0.0 if deed in self.witness else early) <= self.time(deed) < end]

    def curve(self, every: float = 120.0, people: float = 1e8) -> list[dict[str, Any]]:
        """How many were alive when, for a match that nobody has watched. `people`: how many live in a territory, unless an option was changed."""
        sides = {name: id for id, name in self.holders.items()}
        losses = sorted((self.time(deed), sides[land], deed.value) for deed in self.war.of("hit") if deed.value and (land := self.land(deed.lon, deed.lat)) in sides)
        found: list[dict[str, Any]] = []
        for step in range(int(self.war.recording.game_time // every) + 2 if losses else 0):
            now = min(step * every, self.war.recording.game_time)
            alive = {side: people - sum(dead for when, whose, dead in losses if whose == side and when <= now) for side in sides.values()}
            found.append({"time": now, "sides": [{"id": side, "people": round(left)} for side, left in alive.items()]})
        if found and self.war.recording.finished:       # At the end the game has counted everybody, also those who did not die in a city that is hit
            dead = {team.id: team.dead for team in self.war.recording.teams}
            for entry in found[-1]["sides"]:
                entry["people"] = max(0, round(people - dead[entry["id"]])) if dead.get(entry["id"]) else entry["people"]
        return found

    def blow(self, deed: Deed) -> str:
        """A hit in words. The diary knows who has fired, how many are left, and what came down on the same city a moment later. The film camera counts all that die of a
        missile, also in the next city."""
        event = self.witness.get(deed)
        city, when = (str(event.data.get("city")), event.time) if event else (self.cities[deed], self.time(deed))
        hits = [other for other in self.diary if other.event == "city_hit" and other.data.get("city") == city and 0 <= other.time - when <= MOMENT and (event or "film" in other.data)]
        if not hits:
            return f"A missile comes down on {city}, and {people(deed.value)} people die."
        return strike(city, hits, lambda side: self.sides.get(side, "somebody"))

    def losses(self, lon: float, lat: float, time: float) -> str:
        """Which ships were lost in a fight, side by side, if the diary knows."""
        count: dict[int | None, Counter[str]] = defaultdict(Counter)
        ours = self._owner()
        for event in self.diary:
            data, own = event.data, event.event == "lost"           # Only our own things are `lost`, and the game does not say whose they were
            team = data.get("team", ours if own else None)
            if (own or event.event == "destroyed" and isinstance(team, int)) and data.get("type") in SHIPS and abs(event.time - time) < 200 \
                    and geo.distance(lon, lat, float(data.get("lon") or 0), float(data.get("lat") or 0)) < 16:
                count[team][data["type"]] += 1
        lost = {team: listing([counted(number, type) for type, number in ships.items()]) for team, ships in count.items()}
        return " ".join(f"{'Our side' if team is None else self.sides.get(team, f'Team {team}')} loses {ships}." for team, ships in lost.items())

    def _owner(self) -> int | None:
        """In whose seat the diary was written. It does not say so, but whatever it has seen, seen destroyed or heard firing was somebody else's. None if that leaves more than one."""
        others = {event.data.get("team") for event in self.diary if event.event in ("sighted", "destroyed", "launch")}
        left = ({team.id for team in self.war.recording.teams} or set(self.sides)) - others
        return left.pop() if len(left) == 1 else None


# ---------------------------------------------------------------------------------------------------------------------
# Which scenes


def plan(chronicle: Chronicle, most: int = SCENES, wanted: Sequence[Scene] = ()) -> list[Scene]:
    """The scenes of a match, in their order. What every war has comes first, the rest is for the cities that were hit worst. `wanted`: scenes that have to be in."""
    war = chronicle.war
    hits = sorted(war.of("hit"), key=lambda deed: -deed.value)
    scenes = [*_beginning(chronicle), *_launches(chronicle), *_ending(chronicle, hits), *_height(chronicle, hits), *_fights(chronicle)]
    burning: list[Scene] = []
    for rank, deed in enumerate(hits, 1):
        if len(scenes) + len(burning) >= most:
            break
        name, when = chronicle.cities[deed], chronicle.time(deed)
        if any(scene.subject == name or abs(scene.time - when) < TWINS[1] and geo.distance(scene.lon, scene.lat, deed.lon, deed.lat) < TWINS[0] for scene in burning):
            continue
        distance, elevation = HEIGHTS[len(burning) % len(HEIGHTS)]
        at, tick = f"hit {rank} +{AFTER / cinema.TICKS_PER_SECOND:g}", deed.tick + AFTER
        lon, lat = chronicle.spot(deed)
        takes = [_look("city", at, f"hit {rank}", azimuth=azimuth, distance=distance, elevation=elevation) for azimuth in ROUND]
        if (lon, lat) != (deed.lon, deed.lat) or tick + war.step // 2 > chronicle.last:             # Otherwise the game finds the hit by itself, to the tick
            tick += chronicle.doubt
            takes = [_look("city", f"tick {tick}", lon=lon, lat=lat, azimuth=azimuth, distance=distance, elevation=elevation) for azimuth in ROUND]
        burning.append(Scene("hit", f"{name} burns", chronicle.blow(deed), tick, takes, lon, lat, when, name))
    scenes += burning
    return sorted((_in_time(chronicle, scene) for scene in [*wanted, *scenes[:max(most, 1)]]), key=lambda scene: scene.tick)


def _in_time(chronicle: Chronicle, scene: Scene) -> Scene:
    """A scene whose moment would come after the end shows the last one that there was: some matches are left in their first minutes, and some break off when a missile has just risen."""
    if scene.tick <= chronicle.last:
        return scene
    takes = [replace(take, at=f"tick {chronicle.last}") for take in scene.takes]
    return replace(scene, tick=chronicle.last, time=min(scene.time, chronicle.clock.time(chronicle.last)), takes=takes)


def _beginning(chronicle: Chronicle) -> list[Scene]:
    war = chronicle.war
    lon, lat = face([(deed.lon, deed.lat) for deed in war.of("launch", "hit")] or [(10.0, 40.0)])
    tick = chronicle.clock.tick(330.0)
    at = f"tick {tick}"
    return [Scene("peace", "Peace", "The armies take their places, and nobody has fired a shot. The cities are lit where it is night.", tick,
                  [*from_afar(at, lon, lat, (-40, 0, 40)), *around("orbit", at, lon, lat, 1.2, 40, (90, 180, 270))], lon, lat, 330.0)]


def _fights(chronicle: Chronicle) -> list[Scene]:
    """Ships that were sunk close to each other, best before the first missile, when the war at sea is all there is. The same waters are not shown twice within a quarter of
    an hour."""
    scenes: list[Scene] = []
    first = min((deed.tick for deed in chronicle.war.of("launch")), default=10 ** 9)
    sunk = chronicle.war.of("sunk")
    early, late = ([deed for deed in sunk if (deed.tick < first) == before] for before in (True, False))
    for fight in [*(fight for fight in clusters(early, 12, 60) if len(fight) > 1), *clusters(late, 12, 60)]:
        lon, lat = middle(fight)
        tick = max(deed.tick for deed in fight)
        where, when = whereabouts(lon, lat, "fleet"), chronicle.clock.time(tick)
        if len(scenes) >= FIGHTS or any(scene.subject == where and abs(scene.time - when) < 900 for scene in scenes):
            continue
        at = f"tick {tick}"
        what = chronicle.losses(lon, lat, when) or f"{plural(len(fight), 'ship')} went down here."
        scenes.append(Scene("fight", f"The fight in {where}", f"Ships and aircraft fight in {where}. {what}", tick,
                            around("city", at, lon, lat, 0.3, 28, ROUND[::2]) + around("city", at, lon, lat, 0.42, 42, ROUND[1::2]), lon, lat, when, where))
    return scenes


def _launches(chronicle: Chronicle) -> list[Scene]:
    """The moment before the first missile, the first missile, and the largest salvos at sea and on land."""
    war, launches = chronicle.war, chronicle.war.of("launch")
    if not launches:
        return []
    first = launches[0].tick
    quiet = max(war.recording.start_tick, first - 4 - chronicle.doubt)
    lon, lat = middle(clusters([deed for deed in launches if deed.tick <= first + 200], 14, 200)[0])
    when = chronicle.clock.time(quiet)
    scenes = [Scene("quiet", "The last quiet minute", "In a moment the first missile will rise.", quiet,
                    around("orbit", f"tick {quiet}", lon, lat, 0.9, 32), lon, lat, when)]
    rise, deed = first + 8 + chronicle.doubt, launches[0]
    when = chronicle.clock.time(rise)
    where, by = whereabouts(deed.lon, deed.lat, deed.by or None), SHOOTERS.get(deed.by)
    words = f"The first missile of the war {f'comes from {by.format(where)}' if by else f'rises over {where}'}."
    scenes.append(Scene("launch", "The first launch", words, rise,
                        around("city", f"tick {rise}", deed.lon, deed.lat, 0.1, 10), deed.lon, deed.lat, when, "first"))
    for by, title, who in (("sub", "Submarines fire in {}", "Submarines come up and fire"), ("silo", "Silos open over {}", "Silos fire")):
        group = clusters([deed for deed in launches if deed.by == by], 8, 40)[:1]
        if group and len(group[0]) > 2:
            lon, lat = middle(group[0])
            tick = sorted(deed.tick for deed in group[0])[len(group[0]) * 2 // 3] + 6 + chronicle.doubt         # Late enough for the trails, early enough for the flames
            when = chronicle.clock.time(tick)
            words = f"{who}: {plural(len(group[0]), 'missile')} within moments of each other."
            scenes.append(Scene("salvo", title.format(whereabouts(lon, lat, by)), words, tick, around("city", f"tick {tick}", lon, lat, 0.26, 14), lon, lat, when))
    return scenes


def _height(chronicle: Chronicle, hits: Sequence[Deed]) -> list[Scene]:
    """When most missiles are in the air, and when most people die."""
    war, launches = chronicle.war, chronicle.war.of("launch")
    scenes: list[Scene] = []
    tick, number = war.fullest()
    if number:
        lon, lat = face([(deed.lon, deed.lat) for deed in launches if tick - 150 <= deed.tick <= tick])
        when = chronicle.clock.time(tick)
        words = f"About {plural(number, 'missile')} are in the air, more than at any other time."
        scenes += [Scene("sky", "The sky is full", words, tick, from_afar(f"tick {tick}", lon, lat, (-60, -30, 0, 30, 60)), lon, lat, when, facts={"flying": number}),
                   Scene("arcs", "Over the edge of the earth", "The same moment from the side: the missiles climb far above the edge of the earth before they fall.", tick, around("horizon", f"tick {tick}", lon, lat, 0.9, 10), lon, lat, when)]
    # The minute begins with a hit of whoever counts them. The film says where to look, and what it does not have cannot be shown
    minutes = sorted((when for when, _ in chronicle.blows), key=lambda start: -chronicle.toll(start, start + 60)[1])
    begins, worst = next(((start, deeds) for start in minutes if (deeds := chronicle.within(start, start + 60))), (0.0, []))
    if worst:
        lon, lat = middle(clusters(worst, 30, 10 ** 9, lambda deed: deed.value)[0])
        when, tick = max(map(chronicle.time, worst)), max(deed.tick for deed in worst) + 3 + chronicle.doubt
        number, dead = chronicle.toll(begins, begins + 60)
        words = f"Within one minute cities are hit {times(number)}" if number > 1 else "One city is hit"
        scenes.append(Scene("minute", "The worst minute", f"{words}, and {people(dead)} people die.", tick, around("horizon", f"tick {tick}", lon, lat, 0.75, 16), lon, lat, when))
    return scenes


def _ending(chronicle: Chronicle, hits: Sequence[Deed]) -> list[Scene]:
    """What is left when the match is over, or when its recording ends: that is not the same if somebody has left early."""
    recording, last = chronicle.war.recording, chronicle.last
    at = f"tick {last}"
    title = "What is left" if recording.finished else "Here the recording ends"
    note = "" if recording.finished else " The match was not over yet."
    if not hits:
        lon, lat = face([(deed.lon, deed.lat) for deed in chronicle.war.of("launch")] or [(10.0, 40.0)])
        words = "The match is over." if recording.finished else note.strip()
        return [Scene("end", "The end of the match" if recording.finished else title, words, last, from_afar(at, lon, lat, (-30, 0, 30)), lon, lat, recording.game_time)]
    lon, lat = face([(deed.lon, deed.lat) for deed in hits[:60]])
    dead = float(recording.dead) or sum(deed.value for deed in hits)
    words = f"The war has cost {people(dead)} lives. What glows are fires, and soot dims the sun.{note}"
    glow = "The same world with the radiation drawn in, as the game shows it when it is asked to. It is thickest where most missiles came down."
    sides = [*from_afar(at, lon, lat, (-30, 0, 30)), *around("orbit", at, lon, lat, 1.0, 35, (0, 90, 180, 270))]
    return [Scene("end", title, words, last, sides, lon, lat, recording.game_time),
            Scene("fallout", "Fallout", glow, last, from_afar(at, lon, lat, (-40, 0, 40)), lon, lat, recording.game_time, fallout=True)]


# ---------------------------------------------------------------------------------------------------------------------
# Printing


def scout(recording: Path, scenes: Sequence[Scene], work: Path, data: Path) -> list[Take]:
    """Takes tiny pictures of every scene from all its sides, and returns the side that shows most of each. Scenes that belong together get the same side."""
    leaders = {scene.same: scene for scene in reversed(scenes) if scene.same}
    leaders |= {scene.same: scene for scene in scenes if scene.same and scene.leads}
    asked = [scene for scene in scenes if not scene.same or scene is leaders[scene.same]]
    takes: list[Take] = []
    for scene in asked:                         # The first look at each lasts until the clouds have unfolded, and does not count
        takes += [replace(scene.takes[0], seconds=UNFOLD - 1), *scene.takes]
    pictures = iter(cinema.film(recording, takes, work, PROOF, data))
    best: dict[int, int] = {}
    for scene in asked:
        next(pictures)
        scores = [cinema.interest(next(pictures).read_bytes(), fire=scene.kind == "end") for _ in scene.takes]
        best[id(scene)] = scores.index(max(scores))
    return [scene.takes[best[id(leaders[scene.same] if scene.same else scene)]] for scene in scenes]


def examine(recording: Path, work: Path, sides: Mapping[int, str] | None = None, diary: Sequence[Event] = (), holders: Mapping[int, str] | None = None,
            say: Callable[[str], None] = lambda text: None) -> Chronicle:
    """Finds out what happened in a recorded match. `sides`, `diary` and `holders` are for the captions: whose is what, and what somebody saw who watched the match."""
    data = cinema.studio(launcher.home() / "studio-film", living=False, settings={"RecordMatches": 0})
    say("The game plays the recorded match again, to find out what happened in it.")
    try:
        return Chronicle(cinema.survey(Recording.read(recording), work, data), cinema.cities(data), sides, diary, Lands(data), holders)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def develop(recording: Path, scenes: Sequence[Scene], folder: Path, work: Path, size: tuple[int, int] = SIZE, sky: str | None = None, style: str | None = None,
            say: Callable[[str], None] = lambda text: None) -> list[Print]:
    """Prints scenes of a recorded match into a folder, each from the side that shows most of it. `sky`: the moment whose sun and stars the match begins under."""
    prints: list[Print] = []
    try:
        for fallout in (False, True):
            group = sorted((scene for scene in scenes if scene.fallout == fallout), key=lambda scene: scene.tick)
            if not group:
                continue
            glow = {"RenderRadiation": 1} if fallout else {}
            studio = cinema.studio(launcher.home() / ("studio-fallout" if fallout else "studio-film"), sky, style, living=False, settings={"RecordMatches": 0, **glow})
            say(f"Looking for the best side of {plural(len(group), 'scene')}, then printing {'it' if len(group) == 1 else 'them'} in {size[0]}x{size[1]}.")
            takes = [replace(take, seconds=UNFOLD) for take in scout(recording, group, work / "proofs", studio)]
            for scene, take, picture in zip(group, takes, cinema.film(recording, takes, work / "prints", size, studio)):
                file = folder / f"{clock(scene.time).replace(':', '-')}-film-{slug(scene.title)}.png"
                shutil.move(str(picture), file)
                prints.append(Print(scene, take, file))
        return sorted(prints, key=lambda entry: entry.scene.tick)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def series(chronicle: Chronicle, folder: Path, work: Path, sky: str | None = None, style: str | None = None, every: float = 120.0,
           say: Callable[[str], None] = lambda text: None) -> list[tuple[float, Path, Take]]:
    """The same view of the world every two minutes of the match, for an album that nobody has taken pictures for while it ran."""
    recording = chronicle.war.recording
    times = [step * every for step in range(int(recording.game_time // every) + 1)][:SERIES]
    seen = [(deed.lon, deed.lat) for deed in chronicle.war.of("launch", "hit")]
    lon, lat = face(seen or [(10.0, 40.0)])
    takes = [_look("planet", f"tick {min(chronicle.clock.tick(when), chronicle.last)}", lon=lon, lat=lat, distance=2.7) for when in times]
    say(f"Taking the steady series: {plural(len(takes), 'picture')} of the same view.")
    studio = cinema.studio(launcher.home() / "studio-film", sky, style, living=False, settings={"RecordMatches": 0})
    folder.mkdir(parents=True, exist_ok=True)
    try:
        files = []
        for number, picture in enumerate(cinema.film(recording.file, takes, work / "series", STRIP, studio), 1):
            files.append(folder / f"{number:04}.png")
            shutil.move(str(picture), files[-1])
        return list(zip(times, files, takes))
    finally:
        shutil.rmtree(work, ignore_errors=True)
