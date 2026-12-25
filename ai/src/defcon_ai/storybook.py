"""An album as data, and its pages.

An album is a folder with the pictures, `album.json` (everything about every picture), `album.md` (the storyboard), `album.html` (the same to look at and to print),
`events.jsonl` (the diary of the match) and `match.dcrec` (the game's recording, from which more pictures can be printed).

The pages tell the match in chapters, one for each DEFCON level. The pictures come with their captions, and between them stands what happened meanwhile, from the diary.
The page for the browser is one file and needs nothing from the network. Printed from the browser it is a book: one moment on every sheet.
"""

from __future__ import annotations

import contextlib
import html
import json
import os
import re
from collections import Counter
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Mapping, Sequence, TypeVar

from . import __version__, geo
from .board import BLAST_SHARE
from .errors import DefconError
from .models import AIRCRAFT, BUILDINGS, SHIPS, Event
from .report import clock, plural
from .tape import DEFCON_AT

# How many moments of a kind an album has room for, in the order in which the photographer takes them if there is a choice
KEEP: dict[str, int] = {"opening": 1, "deployment": 1, "countdown": 1, "defcon": 4, "contact": 1, "fight": 3, "launch": 3, "sky": 4, "shield": 2, "wreck": 2, "first": 1, "hit": 10,
                        "timer": 1, "end": 1}
# How close in place (degrees) and time (game seconds) two moments of a kind are one story, of which one picture is enough
ONE_STORY = {"hit": (18.0, 200.0), "fight": (16.0, 600.0), "shield": (20.0, 900.0), "sky": (360.0, 45.0)}
# Which prints show the same event as the pictures of a moment: its kinds, and how close in place and time. A city is often hit several times, and a picture of the last
# hit is none of the first
SAME_EVENT = {"film-hit": (("first", "hit"), 0.0, 240.0), "film-launch": (("launch",), 0.0, 240.0), "film-fight": (("fight",), 10.0, 150.0)}
CITIES = ("first", "hit", "wreck")      # Moments whose subject is a city
LOSERS = 3                              # Of so many sides the losses are told in full
LANDS = {"north_america": "North America", "south_america": "South America", "europe": "Europe", "russia": "Russia", "south_asia": "South Asia", "africa": "Africa"}
CHAPTERS = {5: ("DEFCON 5", "Peace"), 4: ("DEFCON 4", "The ships put to sea"), 3: ("DEFCON 3", "War at sea and in the air"), 2: ("DEFCON 2", "The last quiet minutes"),
            1: ("DEFCON 1", "Nuclear war"), 0: ("", "What is left")}
LEAVES = 8                              # Up to so many orders have a page of their own in the printed book
SERIES = 30                             # Pictures of the steady series on their page of the printed book
QUIET = 120.0                           # So many seconds between two moments need a word about what happened meanwhile
# The colours of the alliances as the game paints them, a step darker so that lines are not glaring. Red and green look alike to some people, and no other choice is
# ours, so nothing in a chart is told by its colour alone: every side has a chart with its name
INK = {"red": "#ef4a52", "green": "#12a53a", "blue": "#5b73ff", "yellow": "#b89a00", "orange": "#e2661c", "turquoise": "#00a5b0"}
LABELS = "With names: u is a unit and f a fleet of this seat, e somebody else's unit, c a city."
T = TypeVar("T")


class AlbumError(DefconError):
    code = "album"


def listing(things: Sequence[str]) -> str:
    """a, b and c."""
    return " and ".join(filter(None, [", ".join(things[:-1]), *things[-1:]]))


def people(number: float) -> str:
    """10.1 million, 850,000."""
    if number >= 995000:
        return f"{number / 1e6:.1f} million"
    return f"{round(number, -3):,.0f}" if number >= 1000 else f"{number:.0f}"


def counted(number: int, word: str) -> str:
    """a carrier, 2 carriers."""
    return f"{'an' if word[0] in 'aeiou' else 'a'} {word}" if number == 1 else f"{number} {word}s"


def blow(city: str, hits: Sequence[Event], title: Callable[[Any], str]) -> str:
    """What has happened to a city until now. The game adds its dead up on the screen, and so does this."""
    first, last = hits[0], hits[-1]
    dead, left = sum(float(hit.data.get("deaths") or 0) for hit in hits), last.data.get("left")
    alive = f", {people(left)} are left" if left is not None else ""
    senders = listing(list(Counter(title(hit.data["by"]) for hit in hits if hit.data.get("by") is not None)))
    if len(hits) == 1:
        text = f"{city} is hit at {clock(first.time)}. {people(dead)} people die{alive}."
        return f"{text} The missile came from {senders}." if senders else text
    text = f"{city} has been hit {'twice' if len(hits) == 2 else f'{len(hits)} times'} since {clock(first.time)}. {people(dead)} people are dead{alive}."
    return f"{text} The missiles came from {senders}." if senders else text


def wreck(hit: Event, diary: Iterable[Event]) -> Event | None:
    """What was shot down over a city, if that is what killed the people there. Whatever guns destroy goes up in an explosion, which costs lives in a city within 0.6 degrees. The
    game reports that like a missile, half a second before the loss of the unit, and does not say that they belong together. Where the city lies is only known of hits that a
    photographer has seen, so of others it counts what nobody could have fired."""
    dead, left = float(hit.data.get("deaths") or 0), float(hit.data.get("left") or 0)
    if hit.data.get("by") is not None or dead > BLAST_SHARE * (dead + left) + 50_000 and left:         # So many no explosion can kill
        return None
    lon, lat = hit.data.get("lon"), hit.data.get("lat")
    if lon is None and hit.time >= DEFCON_AT[1]:
        return None
    fallen = [event for event in diary if event.event in ("destroyed", "lost") and event.data.get("type") in (*AIRCRAFT, *SHIPS, "nuke") and abs(event.time - hit.time) <= 1.5]
    return next((event for event in fallen if lon is None or lat is None or geo.distance(lon, lat, float(event.data.get("lon") or 0), float(event.data.get("lat") or 0)) < 1.0), None)


def wreckage(city: str, hit: Event, unit: Event, owner: str, title: Callable[[Any], str]) -> str:
    """A city on which something has come down that guns have destroyed."""
    left, by, type = hit.data.get("left"), unit.data.get("by"), str(unit.data.get("type"))
    what = f"{counted(1, 'missile' if type == 'nuke' else type)} of {owner}"
    text = f"{what[0].upper()}{what[1:]} explodes off {city}" if type in SHIPS else f"The wreck of {what} falls on {city}"
    shot = f" {title(by)} has {'sunk' if type in SHIPS else 'shot'} it{'' if type in SHIPS else ' down'}." if by is not None else ""
    alive = f", {people(float(left))} are left" if left is not None else ""
    return f"{text} at {clock(hit.time)}.{shot} {people(float(hit.data.get('deaths') or 0))} people die{alive}."


def strike(city: str, hits: Sequence[Event], title: Callable[[Any], str]) -> str:
    """A hit, and those that follow before the picture is taken. One by one, because the label in the picture shows the sum of some of them."""
    first, rest = hits[0], hits[1:]
    left, by = hits[-1].data.get("left"), first.data.get("by")
    text = f"A missile{f' of {title(by)}' if by is not None else ''} comes down on {city}, and {people(float(first.data.get('deaths') or 0))} people die."
    if rest:
        others = [f"at {clock(hit.time)} ({people(float(hit.data.get('deaths') or 0))} dead)" for hit in rest]
        text += f" {'Another one follows' if len(rest) == 1 else 'More follow'} {listing(others)}."
    return f"{text} {people(float(left))} are left." if left is not None else text


# ---------------------------------------------------------------------------------------------------------------------
# The album


@dataclass
class Side:
    """One of the players, as the album speaks of him: by the land that he holds."""

    id: int
    name: str = ""
    lands: list[str] = field(default_factory=list)
    colour: str = ""
    kind: str = ""                      # me, human or cpu, as in `status`

    @property
    def title(self) -> str:
        return listing([LANDS.get(land, land) for land in self.lands]) or self.name or f"team {self.id}"


@dataclass
class Shot:
    """One picture."""

    file: str
    time: float = 0.0                   # Game seconds
    clock: str = ""
    defcon: int = 5
    camera: str = "seat"                # seat: the `screenshot` of a seat. film: the game's film camera
    view: str = "map"                   # map or globe, or which film camera
    lon: float = 0.0
    lat: float = 0.0
    zoom: float = 1.0
    width: int = 0
    height: int = 0
    layers: list[str] = field(default_factory=list)
    marks: bool = False                 # With names, grid and legend
    interface: bool = False
    trigger: str = ""                   # What made the photographer press the button
    caption: str = ""
    take: str = ""                      # The line of the film script


@dataclass
class Moment:
    """Something that happened, with its pictures."""

    kind: str
    title: str
    caption: str
    time: float
    defcon: int = 5
    lon: float = 0.0
    lat: float = 0.0
    subject: str = ""
    weight: float = 0.0
    trigger: str = ""
    facts: dict[str, Any] = field(default_factory=dict)
    shots: list[Shot] = field(default_factory=list)


@dataclass
class Voice:
    """Something that was said or ordered at a moment of the match. It stands in the story where it belongs, between the pictures."""

    time: float
    text: str
    by: str = ""                        # "the commander", "the model", the name of a player
    kind: str = "word"                  # word: somebody speaks. order: the standing orders change. strike: the rules do what nobody has ordered now. consult: a model is asked.
                                        # question: words that get a page of their own in the book, such as a question that much depends on
    title: str = ""
    force: list[str] = field(default_factory=list)              # With an order: everything that holds from now on, a sentence each
    acts: list[str] = field(default_factory=list)               # What the rules made of it
    # A model that was asked (kind consult): what it was shown and why, how long it thought, what it ordered, and what it wrote down for itself
    picture: str = ""
    asked: str = ""
    seconds: float = 0.0
    orders: list[str] = field(default_factory=list)
    note: str = ""
    answered: float | None = None                               # Game time of the answer


@dataclass
class Album:
    """A folder of pictures and what there is to say about them."""

    folder: Path
    title: str = ""
    made: str = ""                      # When, local time
    seat: str = ""                      # Whose eyes: the title of a side, or "spectator"
    sky: str = ""                       # The moment under whose sun and stars the match began, if one was chosen
    sides: list[Side] = field(default_factory=list)
    result: dict[str, Any] = field(default_factory=dict)
    recording: str = ""
    moments: list[Moment] = field(default_factory=list)
    rhythm: list[Shot] = field(default_factory=list)            # The same view again and again
    curve: list[dict[str, Any]] = field(default_factory=list)   # Numbers over time: who is alive, what is in the air, what is left of the light
    diary: list[Event] = field(default_factory=list)
    voices: list[Voice] = field(default_factory=list)           # Of whoever commands, if he left something in writing (dispatches.py)
    parts: list[list[Any]] = field(default_factory=list)        # Chapters of its own instead of the DEFCON levels, each with its first moment, its title and, if they are
                                                                # not to be counted out of the diary, the words below it
    subtitle: str = ""                  # Instead of what the album says about itself
    afterword: list[str] = field(default_factory=list)          # Paragraphs for the last page

    FILE = "album.json"
    EVENTS = "events.jsonl"

    def side(self, id: int | None) -> Side | None:
        return next((side for side in self.sides if side.id == id), None)

    def shots(self) -> Iterator[Shot]:
        for moment in self.moments:
            yield from moment.shots
        yield from self.rhythm

    def rivals(self, kind: str, subject: str, lon: float, lat: float, time: float) -> list[Moment]:
        """Moments that tell the same story: the same subject, or close to it in place and time."""
        reach, span = ONE_STORY.get(kind, (0.0, 0.0))
        return [other for other in self.moments if other.kind == kind and (
            _alike(other, subject, lon, lat) or abs(other.time - time) <= span and (reach >= 180 or geo.distance(lon, lat, other.lon, other.lat) <= reach))]

    def add(self, moment: Moment, keep: Mapping[str, int] = KEEP) -> list[Moment]:
        """Puts a moment in, and takes out what it replaces: the same story told before, and the weakest of its kind if there are too many."""
        same = self.rivals(moment.kind, moment.subject, moment.lon, moment.lat, moment.time)
        self.moments = sorted([*(other for other in self.moments if other not in same), moment], key=lambda entry: entry.time)
        kind = sorted((other for other in self.moments if other.kind == moment.kind), key=lambda entry: entry.weight)
        surplus = kind[:max(0, len(kind) - keep.get(moment.kind, len(kind)))]
        self.moments = [other for other in self.moments if other not in surplus]
        for other in [*same, *surplus]:
            self.throw_away(other.shots)
        return [*same, *surplus]

    def hang(self, moment: Moment) -> None:
        """Puts a print of the film camera where it belongs: with the pictures that show the same event, the nearest in time if there are several, or by itself."""
        kinds, reach, span = SAME_EVENT.get(moment.kind, ((), 0.0, 0.0))
        for other in sorted(self.moments, key=lambda entry: abs(entry.time - moment.time)):
            near = _alike(other, moment.subject, moment.lon, moment.lat) or geo.distance(other.lon, other.lat, moment.lon, moment.lat) < reach
            if other.kind in kinds and near and abs(other.time - moment.time) < span:
                other.shots += moment.shots
                return
        self.moments = sorted([*self.moments, moment], key=lambda entry: entry.time)

    def take_out(self, unwanted: Callable[[Shot], bool]) -> None:
        """Deletes pictures, and moments that have no other."""
        for moment in self.moments:
            gone = [shot for shot in moment.shots if unwanted(shot)]
            moment.shots = [shot for shot in moment.shots if not unwanted(shot)]           # Not `not in gone`: the print of today can be equal to the one that it replaces
            self.throw_away(gone)
        self.moments = [moment for moment in self.moments if moment.shots]

    def throw_away(self, shots: Iterable[Shot]) -> None:
        """Deletes the files of pictures that the album does not use any more."""
        used = {shot.file for shot in self.shots()}
        for shot in shots:
            if shot.file not in used:
                (self.folder / shot.file).unlink(missing_ok=True)

    def tidy(self) -> int:
        """Forgets pictures whose files are gone, and moments without a picture. That is how you throw something out: delete the file, then `page`."""
        before = sum(1 for _ in self.shots())
        for moment in self.moments:
            moment.shots = [shot for shot in moment.shots if (self.folder / shot.file).is_file()]
        self.moments = [moment for moment in self.moments if moment.shots]
        self.rhythm = [shot for shot in self.rhythm if (self.folder / shot.file).is_file()]
        blind = [voice for voice in self.voices if voice.picture and not (self.folder / voice.picture).is_file()]
        for voice in blind:                             # What a model has answered stays, also without the picture that it was shown
            voice.picture = ""
        return before - sum(1 for _ in self.shots()) + len(blind)

    def save(self) -> None:
        """Writes album.json, in one step, so that a match that breaks off leaves a whole one."""
        data = {"album": 1, "program": f"defcon-ai {__version__}", **{name: value for name, value in _plain(self).items() if name not in ("folder", "diary")}}
        part = self.folder / (self.FILE + ".part")
        part.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(part, self.folder / self.FILE)

    def finish(self) -> None:
        """Writes everything: the data, the diary and the pages."""
        self.tidy()
        self.save()
        if self.diary:
            lines = [json.dumps(event.raw or _plain(event), ensure_ascii=False, separators=(",", ":")) for event in self.diary]
            (self.folder / self.EVENTS).write_text("\n".join(lines) + "\n", encoding="utf-8")
        write(self)

    @classmethod
    def load(cls, folder: Path) -> "Album":
        file = folder / cls.FILE if folder.is_dir() else folder
        try:
            data = json.loads(file.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise AlbumError(f"There is no album in {folder}: {error}") from error
        try:
            return cls._made_of(file, data)
        except (AttributeError, KeyError, TypeError, ValueError) as error:         # Somebody has edited it, to give it a subtitle, and a field is misspelt
            raise AlbumError(f"{file} has something in it that does not belong there, or lacks something: {error}") from error

    @classmethod
    def _made_of(cls, file: Path, data: Mapping[str, Any]) -> "Album":
        album = cls(file.parent, **{name: data[name] for name in ("title", "made", "seat", "sky", "result", "recording", "curve", "parts", "subtitle", "afterword") if name in data})
        album.sides = [_known(Side, entry) for entry in data.get("sides") or []]
        album.moments = [_known(Moment, {**entry, "shots": [_known(Shot, shot) for shot in entry.get("shots") or []]}) for entry in data.get("moments") or []]
        album.rhythm = [_known(Shot, entry) for entry in data.get("rhythm") or []]
        album.voices = [_known(Voice, entry) for entry in data.get("voices") or []]
        try:
            lines = (file.parent / cls.EVENTS).read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            lines = []
        for line in lines:
            with contextlib.suppress(ValueError, TypeError, AttributeError):       # Half a line, from a match that broke off, costs only that line
                album.diary.append(Event.read(json.loads(line)))
        return album


def _alike(moment: Moment, subject: str, lon: float, lat: float) -> bool:
    """Whether a moment is about this side, this sea or this city. The game's list has 52 names twice, so a city has to be at the same place, too."""
    return moment.subject == subject and (moment.kind not in CITIES or geo.distance(moment.lon, moment.lat, lon, lat) < 2.0)


def _known(kind: type[T], data: Mapping[str, Any]) -> T:
    """An object from what a file says, without what this version does not know."""
    names = {entry.name for entry in fields(kind)}      # type: ignore[arg-type]
    return kind(**{name: value for name, value in data.items() if name in names})


def _plain(value: Any) -> dict[str, Any]:
    return {name: entry for name, entry in asdict(value).items() if name not in ("raw", "FILE", "EVENTS")}


# ---------------------------------------------------------------------------------------------------------------------
# Chapters, and what happened between two pictures


@dataclass
class Chapter:
    level: int                          # The DEFCON level, 0 for the end, -1 for a part of its own
    kicker: str                         # What stands above the title
    title: str
    begins: float                       # What happens from here until the next chapter begins belongs to it
    ends: float
    moments: list[Moment] = field(default_factory=list)
    words: str | None = None            # What stands below the title, if somebody has written it


def chapters(album: Album) -> list[Chapter]:
    """The moments, by DEFCON level, or by the parts that the album has been given. The end of the match is a chapter of its own."""
    found: list[Chapter] = []
    for moment in album.moments:
        begins, own = moment.time - 5, None             # A picture shows what has happened a moment before it was taken
        if moment.kind in ("end", "film-end", "film-fallout"):
            level, name = 0, CHAPTERS[0]
        elif album.parts:
            begins, title, *more = max((part for part in album.parts if part[0] <= moment.time), default=album.parts[0], key=lambda part: part[0])
            own = str(more[0]) if more else None
            level, name = -1, ("", str(title))
        else:
            level, name = moment.defcon, CHAPTERS[moment.defcon]
        if not found or (found[-1].kicker, found[-1].title) != name:
            found.append(Chapter(level, *name, begins, moment.time, words=own))
        found[-1].moments.append(moment)
        found[-1].ends = moment.time
    return found


def meanwhile(album: Album, start: float, end: float) -> str:
    """What the diary says about the time between two moments, in a few sentences. Empty if nothing happened that the seat could know."""
    titles = {side.id: side.title for side in album.sides}
    me = next((side.id for side in album.sides if side.kind == "me"), None)
    hits: list[Event] = []
    wrecks: list[Event] = []
    lost: dict[int, Counter[str]] = {}
    shot_down = 0
    for event in album.diary:
        if not start < event.time <= end:
            continue
        data = event.data
        if event.event == "city_hit":
            (wrecks if wreck(event, album.diary) else hits).append(event)
        elif event.event in ("destroyed", "lost"):
            type, team = str(data.get("type")), data.get("team", me) if event.event == "destroyed" else me
            if type == "nuke":
                shot_down += 1
            elif isinstance(team, int) and type in (*BUILDINGS, *SHIPS, *AIRCRAFT):
                lost.setdefault(team, Counter())["aircraft" if type in AIRCRAFT else type] += 1
    said = []
    if hits:
        cities = {str(event.data.get("city")) for event in hits}
        dead = sum(float(event.data.get("deaths") or 0) for event in hits)
        times = f", {len(hits)} times in all" if len(hits) > len(cities) else ""
        said.append(f"{'One city was' if len(cities) == 1 else f'{len(cities)} cities were'} hit{times}, and {people(dead)} people died.")
    if wrecks:
        dead = sum(float(event.data.get("deaths") or 0) for event in wrecks)
        said.append(f"{'The wreck of an aircraft' if len(wrecks) == 1 else f'The wrecks of {len(wrecks)} aircraft'} fell on {listing(sorted({str(event.data.get('city')) for event in wrecks}))}, "
                    f"and {people(dead)} people died.")
    worst = sorted(lost.items(), key=lambda entry: -sum(entry[1].values()))
    for team, count in worst[:LOSERS]:
        things = [f"{number} aircraft" if word == "aircraft" else plural(number, word) for word, number in count.most_common()]
        said.append(f"{titles.get(team, f'Team {team}')} lost {listing(things)}.")
    if len(worst) > LOSERS:
        said.append("The other lost less." if len(worst) == LOSERS + 1 else "The others lost less.")
    if shot_down:
        said.append(f"{plural(shot_down, 'missile')} {'was' if shot_down == 1 else 'were'} shot down.")
    return " ".join(said)


@dataclass
class Passage:
    """A piece of the story: a chapter that begins, words between two moments, something that was said, or a moment."""

    chapter: Chapter | None = None
    words: str = ""
    start: float = 0.0
    end: float = 0.0
    moment: Moment | None = None
    voice: Voice | None = None
    force: list[str] = field(default_factory=list)              # The orders in force at this moment


def story(album: Album) -> Iterator[Passage]:
    """The album from its beginning to its end, the way both pages tell it."""
    told = chapters(album)
    waiting = sorted(album.voices, key=lambda voice: voice.time)
    # Which orders were in force from when on: from the answer of a model, and not from when it was asked. A dead hand asks no order
    given = sorted(((voice.time if voice.answered is None else voice.answered, [] if voice.kind == "strike" else voice.force)
                    for voice in album.voices if voice.kind in ("order", "consult", "strike")), key=lambda entry: entry[0])
    last = 0.0
    for index, chapter in enumerate(told):
        while index and waiting and waiting[0].time < chapter.begins:               # What was said before this chapter began stands in the one before it
            yield Passage(voice=waiting.pop(0))
        until = told[index + 1].begins if index + 1 < len(told) else chapter.ends
        words = meanwhile(album, chapter.begins, until) if chapter.level else ""
        yield Passage(chapter, chapter.words if chapter.words is not None else f"{length(until - chapter.begins)}. {words}" if words else "")
        for moment in chapter.moments:
            while waiting and waiting[0].time <= moment.time:
                yield Passage(voice=waiting.pop(0))
            between = meanwhile(album, last, moment.time) if moment.time - last > QUIET and moment is not chapter.moments[0] and moment.kind != "strip" else ""
            if between:
                yield Passage(words=between, start=last, end=moment.time)
            last = moment.time
            yield Passage(moment=moment, force=next((force for since, force in reversed(given) if since <= moment.time), []))
    for voice in waiting:
        yield Passage(voice=voice)


def length(seconds: float) -> str:
    """12 minutes, 1 hour and 20 minutes."""
    minutes = max(1, round(seconds / 60))
    if minutes < 60:
        return plural(minutes, "minute")
    return listing([plural(minutes // 60, "hour"), *([plural(minutes % 60, "minute")] if minutes % 60 else [])])


def subtitle(album: Album) -> str:
    if album.subtitle:
        return album.subtitle
    result = album.result
    seen = {"": "", "spectator": "seen from outside, all sides at once"}.get(album.seat, f"seen by {album.seat}")
    early = "to where the recording ends" if result.get("time") and not result.get("finished") else ""
    parts = [f"{length(result['time'])} of war" if result.get("time") else "", early, seen, f"under the sky of {date_of(album.sky)}" if album.sky else ""]
    return ", ".join(filter(None, parts))


def date_of(sky: str) -> str:
    """A moment for the sky, as people write it."""
    months = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")
    try:
        year, month, day, hour, minute = [*(int(part) for part in re.findall(r"\d+", sky)[:5]), *(12, 0)[max(0, len(re.findall(r"\d+", sky)) - 3):]]
        return f"{day} {months[month - 1]} {year}, {hour:02}:{minute:02} UTC"
    except (ValueError, IndexError):
        return sky


def lead(moment: Moment) -> Shot:
    """The picture that stands for a moment: from the film camera if there is one, else clean, and of the globe. A war begins with the map of the world, though."""
    view = "map" if moment.kind == "opening" else "globe"
    return max(moment.shots, key=lambda shot: (shot.camera == "film", not shot.marks, not shot.interface, shot.view == view, not shot.layers))


# ---------------------------------------------------------------------------------------------------------------------
# album.md


def markdown(album: Album) -> str:
    """The storyboard."""
    lines = [f"# {_prose(album.title)}", "", subtitle(album).rstrip(".") + ".", ""]
    if album.sides:
        scores = album.result.get("scores") or {}
        lines += ["| side | player | colour | points |", "|---|---|---|---|"]
        for side in album.sides:
            player = _prose(side.name) + (" (computer)" if side.kind == "cpu" else "")
            lines.append(f"| {_prose(side.title)} | {player} | {side.colour or '-'} | {scores.get(str(side.id), '-')} |")
        lines.append("")
    for passage in story(album):
        if passage.chapter:
            lines += [f"## {': '.join(filter(None, (passage.chapter.kicker, passage.chapter.title)))}", ""] + ([_prose(passage.words), ""] if passage.words else [])
        elif passage.voice:
            voice = passage.voice
            if voice.picture:
                lines += [f"![What the model was shown]({voice.picture})", ""]
            lines.append(f"> **{clock(voice.time)} {_prose(_heading(voice))}** {_prose(voice.text)}")
            for name, said in _consulted(voice):
                lines += ["> ", f"> {name}: {_prose(said)}"]
            lines += ["> ", *(f"> - {_prose(act)}" for act in voice.acts), ""] if voice.acts else [""]
        elif passage.moment:
            moment = passage.moment
            if moment.kind == "strip":
                lines += [f"### {clock(moment.time)} {_prose(moment.title)}", "", _prose(moment.caption), "", *(f"- {shot.clock} [{shot.file}]({shot.file}): {_prose(shot.caption)}" for shot in moment.shots), ""]
                continue
            first = lead(moment)
            lines += [f"### {first.clock or clock(moment.time)} {_prose(moment.title)}", "", f"![{_prose(moment.title)}]({first.file})", "", _prose(words(moment)), ""]
            others = [shot for shot in moment.shots if shot is not first]
            lines += [f"- [{_kind_of(shot)}]({shot.file})" + (f": {_prose(words(moment, shot))}" if words(moment, shot) else "") for shot in others]
            lines += [""] if others else []
            lines += [f"Orders in force: {_prose(' '.join(passage.force))}", ""] if passage.force else []
        else:
            lines += [f"*{clock(passage.start)} to {clock(passage.end)}: {_prose(passage.words)}*", ""]
    for title, paragraphs in _last_words(album):
        lines += [f"## {_prose(title)}", ""] + [line for words in paragraphs for line in (_prose(words), "")]
    if album.rhythm:
        folder = album.rhythm[0].file.rsplit("/", 1)[0]
        lines += ["## The steady series", "",
                  f"{plural(len(album.rhythm), 'picture')} of the whole world from {album.rhythm[0].clock} to {album.rhythm[-1].clock}, always the same view, in `{folder}`. "
                  f"As a film: `ffmpeg -framerate 6 -i {folder}/%04d.png -pix_fmt yuv420p war.mp4`", ""]
    lines += ["## All pictures", "", "| file | time | DEFCON | camera | centre | zoom | size | layers | why |", "|---|---|---|---|---|---|---|---|---|"]
    for shot in (shot for moment in album.moments for shot in moment.shots):
        camera = f"film, {shot.view}" if shot.camera == "film" else ", ".join([shot.view, *(["names"] if shot.marks else []), *(["screen"] if shot.interface else [])])
        cells = [f"[{shot.file}]({shot.file})", shot.clock, str(shot.defcon), camera, f"{shot.lon:.1f}, {shot.lat:.1f}", f"{shot.zoom:g}" if shot.zoom else "-",
                 f"{shot.width}x{shot.height}", ", ".join(shot.layers) or "-", _prose(shot.trigger)]
        lines.append(f"| {' | '.join(cells)} |")
    return "\n".join(lines) + "\n"


def _heading(voice: Voice) -> str:
    """Order 2, by the model:"""
    if voice.kind == "consult":
        return f"{voice.title}: {voice.by}:"
    return f"{', by '.join(filter(None, (voice.title, voice.by if voice.title else '')))}:" if voice.title else f"{voice.by or 'Somebody'}:"


def _consulted(voice: Voice) -> list[tuple[str, str]]:
    """What there is to say about an answer besides the answer."""
    waited = f"{plural(round(voice.seconds), 'second')} of thought" if voice.seconds else ""
    passed = 0.0 if voice.answered is None else voice.answered - voice.time
    if passed > 5:
        waited = f"{waited}. Meanwhile {length(passed) if passed >= 60 else plural(round(passed), 'second')} of the match went by".lstrip(". ")
    return [(name, said) for name, said in (("Asked because", voice.asked), ("Took", waited), ("Orders", " ".join(voice.orders)), ("Note to itself", voice.note)) if said]


def _prose(text: str) -> str:
    """Names are the words of players, and must not break a table, a link or the page that somebody makes of this."""
    return " ".join(text.split()).replace("|", "/").replace("[", "(").replace("]", ")").replace("<", "&lt;")


def _kind_of(shot: Shot) -> str:
    """A few words for a link."""
    if shot.camera == "film":
        return f"film camera, {shot.view}"
    layers = {"territory": "who holds what", "people": "where people live", "radar": "radar cover", "orders": "orders", "nukes": "missiles"}
    place = "the globe" if shot.view == "globe" else "the world" if shot.zoom <= 1 else "the map"
    words = [place, *([] if shot.marks else [layers.get(layer, layer) for layer in shot.layers])]
    return ", ".join([*words, *(["with names"] if shot.marks else []), *(["as on the screen"] if shot.interface else [])])


# ---------------------------------------------------------------------------------------------------------------------
# album.html


def _charts(album: Album) -> list[dict[str, Any]]:
    """One small chart for each side: how many of its people are alive, over time."""
    charts = []
    for side in album.sides:
        points = [[round(entry["time"]), round(float(value.get("people") or 0) / 1e6, 4)]
                  for entry in album.curve for value in entry.get("sides") or [] if value.get("id") == side.id]
        if len(points) > 2:
            charts.append({"name": side.title, "ink": INK.get(side.colour, "#8c8cff"), "points": points})
    return charts


def _last_words(album: Album) -> list[tuple[str, list[str]]]:
    """The pages after the story. A paragraph that begins with "# " is the heading of a new one."""
    pages: list[tuple[str, list[str]]] = []
    for words in album.afterword:
        if words.startswith("# ") or not pages:
            pages.append((words.removeprefix("# ") if words.startswith("# ") else "Afterword", []))
        if not words.startswith("# "):
            pages[-1][1].append(words)
    return pages


def _afterword(album: Album) -> str:
    return "".join(f'<section class="afterword{" short" if sum(map(len, paragraphs)) < 500 else ""}"><h2>{html.escape(title)}</h2>'
                   f'<div>{"".join(f"<p>{html.escape(words)}</p>" for words in paragraphs)}</div></section>' for title, paragraphs in _last_words(album))


def _note(album: Album) -> str:
    """How to read the labels in the pictures. Without it the book seems to contradict them."""
    if not any(event.event == "city_hit" for event in album.diary):
        return ""
    return ("The labels in the pictures are the game's own. One like MOSCOW HIT, 23.3M DEAD adds up all missiles that have come down on the city while it is shown. "
            "The captions count them one by one, in rounded numbers.")


def _figures(album: Album) -> list[tuple[str, str]]:
    """The numbers of the match that stand on their own."""
    hits = [event for event in album.diary if event.event == "city_hit"]
    cities, dead = len({event.data.get("city") for event in hits}), float(album.result.get("dead") or 0)
    earth = album.result.get("earth") or {}
    flying = max([0, *(int(entry.get("flying") or 0) for entry in album.curve), *(int(moment.facts.get("flying") or 0) for moment in album.moments)])
    found = [
        (f"{dead / 1e6:.0f} million" if dead >= 995000 else people(dead), "people died", dead),
        (str(len(hits)), f"{'hit' if len(hits) == 1 else 'hits'} on {'1 city' if cities == 1 else f'{cities} cities'}", hits),
        (str(flying), "missiles in the air at once" if album.seat == "spectator" else "missiles seen in the air at once", flying),
        (f"{earth.get('lights') or 0:,} of {earth.get('lights_start') or 0:,}", "cities still have light", earth.get("lights_start")),
        (f"{100 * float(earth.get('sunlight') or 0):.0f}%", f"of the sunlight is left under {earth.get('soot') or 0:.0f} megatonnes of soot", earth.get("soot")),
        (f"{earth.get('cooling') or 0:.0f} degrees", "colder than before", earth.get("cooling"))]
    return [(value, what) for value, what, worth in found if worth]


def _twin(shot: Shot, shots: Sequence[Shot]) -> Shot | None:
    """The same picture with names."""
    def view(shot: Shot) -> tuple[object, ...]:
        return shot.camera, shot.view, shot.lon, shot.lat, shot.zoom

    if shot.marks or shot.interface or shot.camera == "film":
        return None
    return next((other for other in shots if other.marks and view(other) == view(shot) and (not shot.layers or shot.layers == other.layers)), None)


def words(moment: Moment, shot: Shot | None = None) -> str:
    """What stands under the large picture of a moment, or what `shot` has to add to that."""
    first = lead(moment)
    main = first.caption if first.camera == "film" and first.caption else moment.caption
    if shot is None or shot is first:
        return main.removeprefix(f"{first.clock}. ")            # The time stands beside the title already
    own = shot.caption.removesuffix(f" {LABELS}")
    return "" if own == main else own.removeprefix(f"{main} ")


def _picture(moment: Moment, shot: Shot, main: bool) -> str:
    twin = _twin(shot, moment.shots)
    names = f' data-names="{html.escape(twin.file)}"' if twin else ""
    says = "" if main else words(moment, shot)
    return (f'<a class="shot{" main" if main else ""}" href="{html.escape(shot.file)}"{names} title="{html.escape(shot.caption or moment.caption)}">'
            f'<img loading="lazy" src="{html.escape(shot.file)}" width="{shot.width}" height="{shot.height}" alt="{html.escape(moment.title)}">'
            f'{f"<span>{html.escape(says)}</span>" if says else ""}</a>')


def _strip(moment: Moment, before: str, orders: str) -> str:
    """A moment that is told by a row of small pictures, each with its own words, and by bars that show what took how long: `bars` in its facts, each with what it was, when it
    began and ended, a few words about it, and whose it was (hand or model), which is its colour."""
    tiles = "".join(f'<li><a class="shot" href="{html.escape(shot.file)}" title="{html.escape(shot.caption)}"><img loading="lazy" src="{html.escape(shot.file)}" width="{shot.width}" '
                    f'height="{shot.height}" alt=""><span><time>{shot.clock}</time> {html.escape(shot.caption)}</span></a></li>' for shot in moment.shots)
    bars: Sequence[Sequence[Any]] = moment.facts.get("bars") or []
    begin, end = min((bar[1] for bar in bars), default=0.0), max((bar[2] for bar in bars), default=1.0)
    rows = "".join(f'<li><p><b>{html.escape(str(what))}</b> {html.escape(str(said))}</p><i class="{html.escape(str(whose))}" style="margin-left:{100 * (start - begin) / (end - begin):.2f}%;'
                   f'width:{100 * (stop - start) / (end - begin):.2f}%"></i></li>' for what, start, stop, said, whose in bars)
    return (f'<article class="moment strip"><section class="plate">{before}<header><time>{moment.shots[0].clock}</time><h3>{html.escape(moment.title)}</h3></header>'
            f'<ul class="tiles">{tiles}</ul>{f"""<ul class="bars">{rows}</ul>""" if rows else ""}<p class="caption">{html.escape(moment.caption)}</p>{orders}</section></article>')


def _section(moment: Moment, before: str = "", force: Sequence[str] = ()) -> str:
    """A moment: the plate with the large picture and the words, which is a page of the printed book, and below it the other pictures. `before`: what happened until then."""
    first = lead(moment)
    orders = f'<p class="force">In force: {html.escape(" ".join(force))}</p>' if force else ""
    if moment.kind == "strip":
        return _strip(moment, before, orders)
    twins = {twin.file for twin in (_twin(shot, moment.shots) for shot in moment.shots) if twin}
    rest = [_picture(moment, shot, False) for shot in moment.shots if shot is not first and shot.file not in twins]
    button = '<button class="names" type="button" aria-pressed="false">names</button>' if twins else ""
    more = f'<div class="more">{"".join(rest)}</div>' if rest else ""
    header = f"<header><time>{first.clock or clock(moment.time)}</time><h3>{html.escape(moment.title)}</h3>{button}</header>"
    return (f'<article class="moment {html.escape(moment.kind)}"><section class="plate">{before}{header}{_picture(moment, first, True)}'
            f'<p class="caption">{html.escape(words(moment))}</p>{orders}</section>{more}</article>')


def _veil(shot: Shot | None) -> str:
    """The picture behind the words of a page in the printed book."""
    return f'<img class="veil" loading="lazy" src="{html.escape(shot.file)}" alt="">' if shot else ""


def _chapter(chapter: Chapter, text: str) -> str:
    """The heading of a chapter. In the printed book it is a page, with one of the pictures of the chapter behind it."""
    behind = max((lead(moment) for moment in chapter.moments), key=lambda shot: shot.camera == "film")
    kicker = f"<span>{html.escape(chapter.kicker)}</span> " if chapter.kicker else ""
    words = f'<p class="lead">{html.escape(text)}</p>' if text else ""
    return f'<div class="chapter d{chapter.level}">{_veil(behind)}<h2>{kicker}{html.escape(chapter.title)}</h2>{words}</div>'


def _voice(voice: Voice, behind: Shot | None = None) -> str:
    """What somebody said or ordered. With a picture behind it, it is a page of the printed book. A model that was asked has its own: the picture that it was shown, and below
    it why it was asked, what it answered, and what it ordered."""
    acts = f"<ul>{''.join(f'<li>{html.escape(act)}</li>' for act in voice.acts)}</ul>" if voice.acts else ""           # What the rules have made of it
    if voice.kind == "consult":
        more = "".join(f"<div><h4>{name}</h4><p>{html.escape(said)}</p></div>" for name, said in _consulted(voice))
        file = html.escape(voice.picture)
        seen = f'<a class="shot" href="{file}" title="What the model was shown"><img loading="lazy" src="{file}" alt="What the model was shown"></a>' if file else ""
        return (f'<section class="voice consult leaf">{seen}<div class="answer"><p class="who"><time>{clock(voice.time)}</time> {html.escape(_heading(voice).rstrip(":"))}</p>'
                f'<p class="said">{html.escape(voice.text)}</p><div class="besides">{more}</div>{acts}</div></section>')
    return (f'<section class="voice {html.escape(voice.kind)}{" leaf" if behind else ""}">{_veil(behind)}<div><p class="who"><time>{clock(voice.time)}</time> '
            f'{html.escape(_heading(voice).rstrip(":"))}</p><p class="said">{html.escape(voice.text)}</p>{acts}</div></section>')


def _series(album: Album) -> str:
    """The steady series on one page of the printed book."""
    number = min(SERIES, len(album.rhythm) // 6 * 6)
    if not number:
        return ""
    chosen = [album.rhythm[round(index * (len(album.rhythm) - 1) / (number - 1))] for index in range(number)]
    cells = "".join(f'<li><img loading="lazy" src="{html.escape(shot.file)}" alt=""><span>{shot.clock}</span></li>' for shot in chosen)
    return f'<section class="series"><h2>The whole war in one view</h2><ul>{cells}</ul></section>'


def _side(album: Album, side: Side) -> str:
    points = (album.result.get("scores") or {}).get(str(side.id))
    won = album.result.get("finished") and album.result.get("winner") == side.id
    player = f" <small>{html.escape(side.name)}</small>" if side.name != side.title else ""
    return (f'<li><i style="background:{INK.get(side.colour, "#8c8cff")}"></i><b>{html.escape(side.title)}</b>{player}'
            f'{f" <span>{points:g} points</span>" if points is not None else ""}{" <em>winner</em>" if won else ""}</li>')


def _cover(album: Album) -> str:
    """The widest view of the worst: the edge of the earth, the full sky, or the heaviest hit."""
    order = ("film-arcs", "film-sky", "sky", "hit")
    ranked = [moment for kind in order for moment in sorted(album.moments, key=lambda moment: -moment.weight) if moment.kind == kind]
    return lead((ranked or album.moments)[0]).file if album.moments else ""


def page(album: Album) -> str:
    """The album as one page for the browser, and as a book when it is printed."""
    body, before = [], ""
    passages = list(story(album))
    leaves = sum(voice.kind in ("order", "strike") for voice in album.voices) <= LEAVES
    for index, passage in enumerate(passages):
        if passage.chapter:
            body.append(_chapter(passage.chapter, passage.words))
        elif passage.moment:
            body.append(_section(passage.moment, before, passage.force))
            before = ""
        elif passage.voice:
            following = next((later.moment for later in passages[index:] if later.moment), None)
            if following and (passage.voice.kind == "word" or passage.voice.kind in ("order", "strike") and not leaves):
                before += _voice(passage.voice)
            else:                                       # Orders, and what is said when all is over
                body.append(_voice(passage.voice, lead(following or album.moments[-1]) if album.moments else None))
        else:
            before += f'<p class="between"><time>{clock(passage.start)} to {clock(passage.end)}</time> {html.escape(passage.words)}</p>'
    body.append(before)
    end = album.result.get("time") or max((entry["time"] for entry in album.curve), default=0)        # There is no result if the game was gone before the match was over
    data = {"charts": _charts(album), "end": round(end), "film": [[shot.file, shot.clock, shot.defcon] for shot in album.rhythm]}
    parts = {
        "TITLE": html.escape(album.title), "SUBTITLE": html.escape(subtitle(album)), "COVER": html.escape(_cover(album)),
        "SIDES": "".join(_side(album, side) for side in album.sides),
        "FIGURES": "".join(f"<li><b>{html.escape(value)}</b>{html.escape(what)}</li>" for value, what in _figures(album)), "STORY": "\n".join(body),
        "NOTE": html.escape(_note(album)), "SERIES": _series(album), "AFTERWORD": _afterword(album), "MADE": html.escape(f"{album.made}. {CREDITS}"),
        "DATA": json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")}
    return re.sub(r"@@([A-Z]+)@@", lambda found: parts[found[1]], _PAGE)             # In one go: somebody may have written @@DATA@@ in the chat


def write(album: Album) -> None:
    (album.folder / "album.md").write_text(markdown(album), encoding="utf-8")
    (album.folder / "album.html").write_text(page(album), encoding="utf-8")


CREDITS = ("Pictures: DEFCON on a globe. Map: Natural Earth. Cities: Natural Earth, and United Nations, World Urbanization Prospects 2018 (CC BY 3.0 IGO). "
           "Stars: Yale Bright Star Catalogue.")

_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>@@TITLE@@</title>
<style>
:root { --paper: #07070d; --ink: #ececf4; --quiet: #a3a3b8; --faint: #26263a; --sea: #8c8cff; --fire: #ff9a3c; color-scheme: dark }
* { box-sizing: border-box }
body { margin: 0; background: var(--paper); color: var(--ink); font: 17px/1.55 "Segoe UI", system-ui, -apple-system, "Helvetica Neue", Arial, sans-serif }
main { max-width: 1240px; margin: 0 auto; padding: 0 24px 80px }
ul { list-style: none; padding: 0; margin: 0 }

.cover { position: relative; min-height: min(88vh, 900px); display: flex; align-items: flex-end; background: #000 url("@@COVER@@") center / cover }
.cover::after { content: ""; position: absolute; inset: 0; background: linear-gradient(to bottom, rgba(7, 7, 13, 0) 45%, rgba(7, 7, 13, .92) 100%) }
.cover div { position: relative; z-index: 1; max-width: 1240px; width: 100%; margin: 0 auto; padding: 0 24px 40px }
.cover p { margin: 0; color: #d6d6e4; font-size: 19px }
h1 { font-size: clamp(30px, 5vw, 62px); line-height: 1.06; margin: 0 0 10px; letter-spacing: -.01em; text-wrap: balance }

.sides { display: flex; flex-wrap: wrap; gap: 8px 28px; padding: 26px 0 0 }
.sides i { display: inline-block; width: 11px; height: 11px; border-radius: 3px; margin-right: 8px }
.sides span, .sides small { color: var(--quiet); font-size: inherit }
.sides span::before { content: "\\00b7  " }
.sides em { font-style: normal; color: var(--fire) }
.figures { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 22px 28px; padding: 30px 0 6px }
.figures li { color: var(--quiet); font-size: 15px; line-height: 1.35 }
.figures b { display: block; color: var(--ink); font-size: 28px; line-height: 1.25; font-weight: 600 }
.charts { display: grid; grid-template-columns: repeat(auto-fit, minmax(250px, 1fr)); gap: 24px 28px; padding: 26px 0 10px }
.charts figure { margin: 0 }
.charts figcaption { display: flex; justify-content: space-between; font-size: 15px }
.charts figcaption span { color: var(--quiet) }
.charts svg { display: block; width: 100%; height: auto; overflow: visible }
.charts text { fill: var(--quiet); font-size: 11px }
.note { color: var(--quiet); font-size: 14px; margin: 0 }

h2 { font-size: 40px; line-height: 1.1; margin: 0 0 12px }
h2 span { color: var(--sea); margin-right: 12px; font-weight: 500 }
.chapter, .film { margin-top: 96px; padding-top: 22px; border-top: 1px solid var(--faint) }
.d3 span { color: #e8d440 }
.d2 span { color: var(--fire) }
.d1 span { color: #ff5a5a }
.veil, .series { display: none }
.lead { font-size: 20px; color: #d0d0de; max-width: 62em; margin: 0 0 8px }
.between { color: var(--quiet); border-left: 2px solid var(--faint); padding-left: 16px; margin: 0 0 40px; max-width: 62em }
.voice { margin: 52px 0 0; padding: 20px 26px 22px; border-left: 4px solid var(--sea); background: #0f0f1c }
.voice p { margin: 0 }
.voice .who { color: var(--quiet); font-size: 15px }
.voice .said { font-size: 26px; line-height: 1.35; margin-top: 6px; max-width: 42em }
.voice ul { margin-top: 14px; color: var(--quiet); font-size: 15px }
.voice.strike { border-color: #ff5a5a }
.voice.strike .said { color: #ff8f86 }
.voice.question { border-color: #e8d440 }
.voice.question .said { color: #f2e68c }
.voice.word { margin: 0 0 40px; padding: 2px 0 4px 24px; background: none }
.voice.word .said { font-size: 20px }
.voice.consult { border-color: #e8d440; padding: 0; background: #0b0b16 }
.consult .answer { padding: 18px 26px 24px }
.besides { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 14px 30px; margin-top: 16px }
.besides h4 { margin: 0; font-size: 14px; font-weight: 500; color: #e8d440 }
.besides p { font-size: 15px; line-height: 1.45; color: #c9c9d8 }
.force { color: var(--quiet); font-size: 14px; margin: 6px 0 0; max-width: 70em }
.moment { margin: 44px 0 0 }
.moment header { display: flex; align-items: baseline; gap: 14px; margin-bottom: 10px }
.moment h3 { font-size: 25px; margin: 0; flex: 1; font-weight: 600 }
.caption { max-width: 62em; margin: 12px 0 0 }
time { color: var(--quiet); font-variant-numeric: tabular-nums; font-size: 15px }
.shot { display: block; cursor: zoom-in }
.shot img { display: block; width: 100%; height: auto; border-radius: 4px; background: #000 }
.more { display: grid; grid-template-columns: repeat(auto-fill, minmax(230px, 1fr)); gap: 12px; margin-top: 14px }
.more span { display: block; color: var(--quiet); font-size: 14px; line-height: 1.4; margin-top: 6px }
.more a, .tiles a { text-decoration: none }
.tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(270px, 1fr)); gap: 16px 14px }
.tiles img { display: block; width: 100%; height: auto }
.tiles time { font-variant-numeric: tabular-nums; color: var(--quiet) }
.tiles span { display: block; color: #c9c9d8; font-size: 14px; line-height: 1.4; margin-top: 6px }
.bars { margin: 26px 0 14px }
.bars li { margin-top: 12px }
.bars p { margin: 0 0 4px; font-size: 15px; color: #c9c9d8 }
.bars b { color: var(--ink) }
.bars i { display: block; height: 12px; border-radius: 0 4px 4px 0; background: var(--sea) }
.bars .hand { background: #b83a24 }
.bars .model { background: #b09e1c }
.bars .nobody { background: #7474f2 }

button { background: #161626; color: var(--ink); border: 1px solid #3a3a55; border-radius: 5px; font: inherit; font-size: 15px; padding: 4px 14px; cursor: pointer }
button:hover, button[aria-pressed=true] { border-color: var(--sea); background: #23233c }
button:focus-visible, a:focus-visible, input:focus-visible { outline: 2px solid var(--sea); outline-offset: 2px }
.afterword { margin-top: 96px; padding-top: 22px; border-top: 1px solid var(--faint) }
.afterword p { max-width: 42em; font-size: 19px; margin: 0 0 16px }
.film img { width: 100%; height: auto; display: block; border-radius: 4px }
.film div { display: flex; gap: 16px; align-items: center; margin-top: 12px }
.film input { flex: 1; accent-color: var(--sea) }
footer { color: var(--quiet); font-size: 14px; margin-top: 90px; border-top: 1px solid var(--faint); padding-top: 18px }
dialog { border: 0; padding: 0; background: #000; max-width: 100vw; max-height: 100vh; width: 100vw; height: 100vh }
dialog img { width: 100%; height: calc(100vh - 64px); object-fit: contain; display: block }
dialog p { height: 64px; margin: 0; padding: 10px 24px; font-size: 15px; line-height: 1.4; overflow: auto; color: #d0d0de }
dialog::backdrop { background: #000 }
#tip { position: fixed; display: none; z-index: 5; pointer-events: none; padding: 6px 11px; font-size: 14px }
#tip { background: #161626; border: 1px solid #3a3a55; border-radius: 5px }

/* The book: one moment on every page, as dark as the pictures */
@media print {
  @page { size: A4 landscape; margin: 0 }
  html, body { background: var(--paper); -webkit-print-color-adjust: exact; print-color-adjust: exact }
  body { font-size: 10.5pt; line-height: 1.42 }
  main { max-width: none; padding: 0 }
  .cover, .intro, .chapter, .plate, .opening .more { width: 297mm; height: 209mm; overflow: hidden; break-after: page; break-inside: avoid }
  .cover { min-height: 0 }
  .cover div { max-width: none; padding: 0 18mm 16mm }
  .cover p { font-size: 13pt }
  h1 { font-size: 46pt }
  .intro { padding: 16mm 18mm 0 }
  .figures { grid-template-columns: repeat(3, 1fr) }
  .figures b { font-size: 20pt }
  .figures li, .charts figcaption, .note { font-size: 10pt }
  .charts { grid-template-columns: repeat(3, 1fr) }
  .chapter { position: relative; display: flex; flex-direction: column; justify-content: flex-end; margin: 0; padding: 0 18mm 18mm; border: 0 }
  .veil { display: block; position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; opacity: .7 }
  .chapter::before { content: ""; position: absolute; z-index: 1; inset: 0; background: linear-gradient(to bottom, rgba(7, 7, 13, 0) 30%, rgba(7, 7, 13, .94) 82%) }
  .chapter h2, .chapter p { position: relative; z-index: 2 }
  .chapter h2 { font-size: 40pt }
  .chapter h2 span { display: block; font-size: 20pt }
  .lead { font-size: 12pt }
  .moment { margin: 0 }
  .plate { display: flex; flex-direction: column; padding-bottom: 9mm }
  .plate .shot { flex: 1; min-height: 0 }
  .plate .shot img { width: 100%; height: 100%; object-fit: contain; border-radius: 0; background: none }
  .plate header { order: 1; margin: 5mm 18mm 0 }
  .plate h3 { font-size: 17pt }
  .plate time { font-size: 10pt }
  .caption { order: 2; margin: 1.5mm 18mm 0; max-width: 240mm }
  .plate .between { order: 3; margin: 2.5mm 18mm 0; max-width: 240mm; font-size: 9pt }
  .force { order: 3; margin: 1.5mm 18mm 0; font-size: 8.5pt }
  .voice.leaf { position: relative; width: 297mm; height: 209mm; overflow: hidden; break-after: page; break-inside: avoid }
  .voice.leaf { display: flex; align-items: center; margin: 0; padding: 0 26mm; border: 0; background: none }
  .voice.leaf .veil { opacity: .28 }
  .voice.leaf div { position: relative; z-index: 2 }
  .voice.leaf .who { font-size: 13pt }
  .voice.leaf .said { font-size: 26pt; line-height: 1.3; margin-top: 4mm }
  .voice.leaf ul { font-size: 11pt; margin-top: 8mm }
  .voice.leaf.consult { flex-direction: column; align-items: stretch; padding: 0 }
  .consult .shot { flex: 1; min-height: 0 }
  .consult .shot img { width: 100%; height: 100%; object-fit: contain; border-radius: 0 }
  .voice.leaf .answer { padding: 5mm 18mm 8mm }
  .voice.leaf .answer .who { font-size: 10pt }
  .voice.leaf .answer .said { font-size: 16pt; margin-top: 1mm; max-width: none }
  .voice.leaf .answer ul { font-size: 8.5pt; margin-top: 3mm; line-height: 1.35 }
  .voice.leaf .besides { grid-auto-flow: column; grid-auto-columns: 1fr; grid-template-columns: none; gap: 8mm; margin-top: 3mm }
  .besides h4 { font-size: 8.5pt }
  .besides p { font-size: 8.5pt; line-height: 1.35 }
  .plate .voice { order: 2; margin: 2.5mm 18mm 0; padding: 0 0 0 4mm; border-width: .7mm }
  .plate .voice .who { font-size: 8.5pt }
  .plate .voice .said { font-size: 11pt; margin-top: 0; max-width: 240mm }
  .plate .voice ul { font-size: 8.5pt; margin-top: 1mm }
  .more, .names, .film, #tip, dialog { display: none }
  .opening .more { display: grid; grid-template-columns: 1fr 1fr; gap: 6mm; align-content: center; margin: 0; padding: 0 18mm }
  .more span { font-size: 10pt }
  .strip .plate { padding: 0 18mm; justify-content: center }
  .strip .plate header, .strip .plate .caption, .strip .plate .force { order: 0; margin-left: 0; margin-right: 0 }
  .strip .plate header { margin-top: 0 }
  .tiles { grid-template-columns: repeat(3, 1fr); gap: 4mm 4mm; margin-top: 4mm }
  .strip .plate .shot img { height: auto }
  .tiles span { font-size: 9pt; margin-top: 1mm }
  .bars { margin: 6mm 0 3mm }
  .bars li { margin-top: 3mm }
  .bars p { font-size: 10pt; margin-bottom: 1mm }
  .bars i { height: 3.2mm; border-radius: 0 1mm 1mm 0 }
  .afterword { width: 297mm; height: 209mm; overflow: hidden; break-after: page; margin: 0; padding: 26mm 18mm 0; border: 0 }
  .afterword h2 { font-size: 30pt; margin-bottom: 9mm }
  .afterword div { columns: 2; column-gap: 14mm }
  .afterword p { font-size: 12.5pt; line-height: 1.5; margin: 0 0 4mm; break-inside: avoid }
  .afterword.short div { columns: 1 }
  .afterword.short p { font-size: 22pt; line-height: 1.4; margin: 0 0 8mm; max-width: 235mm }
  .series { display: block; padding: 15mm 18mm 0; break-inside: avoid }
  .series h2 { font-size: 22pt }
  .series ul { display: grid; grid-template-columns: repeat(6, 1fr); gap: 3mm }
  .series img { display: block; width: 100%; height: auto }
  .series span { color: var(--quiet); font-size: 8pt }
  footer { margin: 5mm 18mm 0; padding-top: 3mm; font-size: 8pt }
}
</style>
</head>
<body>
<div class="cover"><div><h1>@@TITLE@@</h1><p>@@SUBTITLE@@</p></div></div>
<main>
<div class="intro">
<ul class="sides">@@SIDES@@</ul>
<ul class="figures">@@FIGURES@@</ul>
<div class="charts" id="charts"></div>
<p class="note">@@NOTE@@</p>
</div>
@@STORY@@
@@AFTERWORD@@
@@SERIES@@
<section class="film" id="film" hidden>
<h2>The whole war in one view</h2>
<img alt="The world map">
<div><button type="button">Play</button><input type="range" min="0" value="0" aria-label="Time"><time></time></div>
</section>
<footer>@@MADE@@</footer>
</main>
<dialog id="large"><img alt=""><p></p></dialog>
<div id="tip"></div>
<script>
const data = @@DATA@@;
const byId = id => document.getElementById(id);
const hour = s => Math.floor(s / 3600) + ":" + String(Math.floor(s / 60) % 60).padStart(2, "0");

// One chart for each side: how many of its people are alive. All have the same axes, so that they can be compared
const svgName = "http://www.w3.org/2000/svg";
const draw = (parent, name, attributes, text) => {
  const element = document.createElementNS(svgName, name);
  for (const key in attributes) element.setAttribute(key, attributes[key]);
  if (text !== undefined) element.textContent = text;
  return parent.appendChild(element);
};
const wide = 300, high = 110, left = 30, below = 18, above = 6, end = data.end || 1;
const most = Math.max(1, ...data.charts.flatMap(chart => chart.points.map(point => point[1])));
const x = time => left + (wide - left) * time / end;
const y = value => above + (high - above - below) * (1 - value / most);
const charts = data.charts.map(chart => {
  const last = chart.points[chart.points.length - 1];
  const figure = byId("charts").appendChild(document.createElement("figure"));
  const caption = figure.appendChild(document.createElement("figcaption"));
  caption.appendChild(document.createElement("b")).textContent = chart.name;
  caption.appendChild(document.createElement("span")).textContent = last[1].toFixed(1) + " million alive";
  const svg = draw(figure, "svg", { viewBox: `0 0 ${wide} ${high}`, role: "img",
    "aria-label": `${chart.name}: people alive over time, from ${chart.points[0][1]} to ${last[1]} million` });
  for (const value of [0, most / 2, most]) {
    draw(svg, "line", { x1: left, x2: wide, y1: y(value), y2: y(value), stroke: "var(--faint)" });
    draw(svg, "text", { x: left - 6, y: y(value) + 4, "text-anchor": "end" }, Math.round(value));
  }
  for (const time of [0, end]) draw(svg, "text", { x: x(time), y: high - 3, "text-anchor": time ? "end" : "start" }, hour(time));
  const line = chart.points.map((point, i) => (i ? "L" : "M") + x(point[0]).toFixed(1) + " " + y(point[1]).toFixed(1)).join("");
  draw(svg, "path", { d: `${line}L${x(last[0])} ${y(0)}L${x(chart.points[0][0])} ${y(0)}Z`, fill: chart.ink, opacity: .12 });
  if (end > 1800) {
    draw(svg, "line", { x1: x(1800), x2: x(1800), y1: above, y2: y(0), stroke: "var(--quiet)", "stroke-dasharray": "6 4", "stroke-width": 1.5 });
    draw(svg, "text", { x: x(1800) - 5, y: y(most / 4) + 4, "text-anchor": "end" }, "DEFCON 1");     // Between two numbers of the axis: in a long match it reaches over them
  }
  draw(svg, "path", { d: line, fill: "none", stroke: chart.ink, "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round" });
  const hair = draw(svg, "line", { y1: above, y2: y(0), stroke: "var(--quiet)", visibility: "hidden" });
  const dot = draw(svg, "circle", { r: 4, fill: chart.ink, stroke: "var(--paper)", "stroke-width": 2, visibility: "hidden" });
  return { chart, svg, hair, dot };
});
const show = on => { for (const { hair, dot } of charts) for (const mark of [hair, dot]) mark.setAttribute("visibility", on ? "visible" : "hidden") };
for (const { chart, svg } of charts) {
  svg.addEventListener("pointermove", event => {
    const box = svg.getBoundingClientRect(), time = ((event.clientX - box.left) / box.width * wide - left) / (wide - left) * end;
    for (const other of charts) {
      const point = other.chart.points.reduce((a, b) => Math.abs(b[0] - time) < Math.abs(a[0] - time) ? b : a);
      other.hair.setAttribute("x1", x(point[0]));
      other.hair.setAttribute("x2", x(point[0]));
      other.dot.setAttribute("cx", x(point[0]));
      other.dot.setAttribute("cy", y(point[1]));
      if (other.chart !== chart) continue;
      const value = document.createElement("b");
      value.textContent = point[1].toFixed(1) + " million";
      byId("tip").replaceChildren(value, ` alive in ${chart.name} at ${hour(point[0])}`);
    }
    show(true);
    Object.assign(byId("tip").style, { display: "block", left: Math.min(event.clientX + 14, innerWidth - 280) + "px", top: event.clientY + 16 + "px" });
  });
  svg.addEventListener("pointerleave", () => { show(false); byId("tip").style.display = "none" });
}
if (charts.length) {
  const note = document.createElement("p");
  note.className = "note";
  note.textContent = "Millions of people alive, over the hours of the match.";
  byId("charts").after(note);
}

// The large view. The arrow keys go on to the next picture
const large = byId("large"), shots = [...document.querySelectorAll(".shot")];
let now = 0;
const open = index => {
  now = (index + shots.length) % shots.length;
  large.querySelector("img").src = shots[now].querySelector("img").getAttribute("src");
  large.querySelector("p").textContent = shots[now].title;
};
shots.forEach((shot, index) => shot.addEventListener("click", event => { event.preventDefault(); open(index); large.showModal() }));
large.addEventListener("click", () => large.close());
addEventListener("keydown", event => {
  if (!large.open || !["ArrowLeft", "ArrowRight"].includes(event.key)) return;
  event.preventDefault();
  open(now + (event.key === "ArrowRight" ? 1 : -1));
});

// The same pictures with names
for (const button of document.querySelectorAll(".names")) {
  button.addEventListener("click", () => {
    const on = button.getAttribute("aria-pressed") !== "true";
    button.setAttribute("aria-pressed", on);
    for (const shot of button.closest(".moment").querySelectorAll("[data-names]")) shot.querySelector("img").src = on ? shot.dataset.names : shot.getAttribute("href");
  });
}

// The steady series as a film
if (data.film.length > 2) {
  const film = byId("film"), image = film.querySelector("img"), range = film.querySelector("input"), button = film.querySelector("button");
  let timer = 0;
  const go = index => {
    const [file, clock, level] = data.film[index];
    range.value = index;
    image.src = file;
    film.querySelector("time").textContent = `${clock}  DEFCON ${level}`;
  };
  const stop = () => { clearInterval(timer); timer = 0; button.textContent = "Play" };
  const last = range.max = data.film.length - 1;
  range.addEventListener("input", () => { stop(); go(+range.value) });
  button.addEventListener("click", () => {
    if (timer) return stop();
    if (+range.value >= last) go(0);
    button.textContent = "Stop";
    timer = setInterval(() => +range.value >= last ? stop() : go(+range.value + 1), 180);
  });
  film.hidden = false;
  go(0);
}

// On paper no link leads to a picture, and a PDF would keep the path of this folder on this computer in each of them
const links = [...document.querySelectorAll("a[href]")].filter(link => !/^https?:/.test(link.getAttribute("href")));
const paths = links.map(link => link.getAttribute("href"));
addEventListener("beforeprint", () => links.forEach(link => link.removeAttribute("href")));
addEventListener("afterprint", () => links.forEach((link, i) => link.setAttribute("href", paths[i])));
</script>
</body>
</html>
"""
