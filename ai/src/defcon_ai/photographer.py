"""Who follows a match and takes the pictures: decides what is worth one, from where, and what to say about it.

A photographer cannot know what will still come, so he takes more pictures than the album has room for, and lets go of the weaker ones as better ones come in. Where nobody
minds, the match stands still for a picture, so that the clean one and the one with names show the same moment.
"""

from __future__ import annotations

import math
import time
from collections import Counter, deque
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Callable, Iterator, Mapping, Sequence

from . import cinema, geo
from .board import Board
from .cinema import SHOOTERS, face, slug, whereabouts
from .client import GameClient
from .errors import DefconError
from .eyes import SIZES, Eyes
from .models import BUILDINGS, SHIPS, City, Event, State, Status
from .report import clock, plural
from .storybook import KEEP, LABELS, Album, AlbumError, Moment, Shot, Side, blow, counted, listing, people, wreck, wreckage

WORLD = (2048, 1024)                    # The flat map is twice as wide as high. 2048 is the most that the game sends
GLOBE = (2048, 1280)
RHYTHM = SIZES["map"]
COLOURS = ("red", "green", "blue", "yellow", "orange", "turquoise")     # Of the alliances 0 to 5, as the game paints them
RULES = {4: "Radar begins to show foreign units. Units can still be placed.", 3: "Placing is over. Ships and aircraft may fight, nuclear weapons stay locked.",
         2: "The last quiet minutes.", 1: "Nuclear weapons are free."}
BLOOM = 10.0                            # Game seconds from a hit until its cloud can be seen
FRESH = 60.0                            # Game seconds until something is over and no picture any more
COUNTDOWN = 25.0                        # Game seconds before DEFCON 1
TYPING = 3.0                            # Real seconds until a message of the game stands there in full
SOON = 20.0                             # Game seconds
SILO_REACH = 25.0                       # Degrees within which a silo shoots at missiles, roughly
LAUNCHERS = {"silo": 1.5, "sub": 3.0, "bomber": 4.0}   # What fires missiles, and so many degrees away it can be when the news of the launch comes
COMMON = ("hit", "sky")                 # What there is much of can wait for what comes once
UNKNOWN = -1                            # The side of something of which nobody knows whose it was


def inventory(count: Mapping[str, int], types: tuple[str, ...]) -> str:
    """6 silos, 7 radars and an airbase."""
    return listing([counted(count[type], type) for type in types if count.get(type)])


def planet(earth: Mapping[str, Any]) -> str:
    """What the war has done to the earth, in a sentence or two."""
    lights, start = earth.get("lights"), earth.get("lights_start")
    if not start or lights is None:
        return ""
    text = f"Of {start:,} cities on the map {lights:,} still have light" + (f", {earth['fires']} fires burn." if earth.get("fires") else ".")
    if earth.get("soot"):
        text += (f" {earth['soot']:.0f} megatonnes of soot let {100 * float(earth.get('sunlight') or 0):.0f} percent of the sunlight through, and it is "
                 f"{float(earth.get('cooling') or 0):.0f} degrees colder.")
    return text


@dataclass
class View:
    """One way to look at a moment."""

    name: str                           # For the file: world, globe, close
    lon: float | None = None
    lat: float | None = None
    zoom: float = 1.0
    kind: str = "globe"
    layers: tuple[str, ...] = ()
    names: bool = True                  # Also with names, grid and legend
    interface: bool = False             # Has to be taken while the match runs: a match that stands still says PAUSED
    wait: float = 0.0                   # Seconds before the picture. The game types its messages letter by letter
    says: str = ""                      # What is special about this picture


@dataclass
class Chance:
    """Something that is worth a picture as soon as the match has come to `due`. It is gone at `until`."""

    kind: str
    subject: str
    weight: float
    due: float
    until: float
    trigger: str
    lon: float = 0.0
    lat: float = 0.0
    facts: dict[str, Any] = field(default_factory=dict)


Frame = tuple[Moment, list[View]]


class Onlooker(Board):
    """The board of somebody who only looks, and does not have to work out where each missile will come down."""

    def _track(self, state: State) -> None:
        pass


class Brake:
    """Lets the match stand still for a picture. Only where nobody minds: it must allow a pause, and no other person may play. Afterwards it runs as its player had it before.

    `speed`: what the game was asked for just now, if it was. It says so itself only when it has heard of it, and until then it says what was before."""

    def __init__(self, client: GameClient, speed: int | None = None, patience: float = 3.0) -> None:
        self.client, self.speed, self.patience = client, speed or 0, patience
        self._asked = -math.inf if speed is None else time.monotonic()       # When we have asked for a speed last
        self._owes = False                          # We have asked for a pause, and have not seen the match run again since

    def stop(self) -> bool:
        """True if the match stands still now. `go` has to follow in any case: a pause can also come when we do not wait for it any more."""
        try:
            status = self.client.status()
            # A client can be seconds behind its server, and is at the beginning of every match. Then a pause comes too late, and what it says of the speed is older than what we asked for
            behind = status.connection.latency_real if status.connection else 0.0
            if status.phase != "playing" or 0 not in status.speeds_allowed or status.other_humans or behind > min(self.patience, time.monotonic() - self._asked):
                return False
            if not self._owes:
                self.speed = _wish(status)
            if not self.speed:                      # Its player has stopped it himself
                return True
            self._owes = True
            return self._ask(0)
        except DefconError:
            return False

    def go(self) -> None:
        """Takes the pause back, if there is one: the match runs as before, or as its player has asked for meanwhile."""
        if not self._owes:
            return
        try:
            self.speed = _wish(self.client.status()) or self.speed
            self._owes = not self._ask(self.speed)
        except DefconError:                         # Perhaps it stands still and nobody has heard us, so whoever looks next tries it again
            pass

    def _ask(self, speed: int) -> bool:
        self.client.set_speed(speed)
        self._asked = time.monotonic()
        while time.monotonic() < self._asked + self.patience:
            status = self.client.status()
            if status.phase != "playing" or (status.speed > 0) == (speed > 0):
                return True
            time.sleep(0.03)
        return False


def _wish(status: Status) -> int:
    """The speed that this seat asks for. At the beginning of a match its client runs faster than that, to catch up with the server."""
    return int(status.speed_requests.get(str(status.team), status.speed))


class Photographer:
    """Call `step` twice a second or so, after `board.refresh()`, and `finish` when the match is over.

    `brake`: how the match can be stopped for a picture. `every`: minutes of the match between two pictures of the steady series, 0 for none. `names`: also take
    pictures with names, grid and legend. `keep`: for how many moments of each kind the album has room.
    """

    def __init__(self, board: Board, album: Album, brake: Brake | None = None, every: float = 2.0, names: bool = True, keep: Mapping[str, int] | None = None,
                 say: Callable[[str], None] | None = None) -> None:
        self.board, self.album, self.brake, self.every, self.names = board, album, brake, every, names
        self.keep = {**KEEP, **(keep or {})}
        self.say = say or (lambda text: None)
        self.eyes = Eyes(board)
        self._seen = 0                              # Number of the last event that was looked at
        self._chances: list[Chance] = []
        self._next_rhythm = 0.0
        self._sky = 0                               # Missiles in the air at the last picture of them
        self._hits = 0
        self._dead = 0.0
        self._fired: set[int] = set()               # Sides that have launched a missile
        self._sunk: deque[tuple[float, float, float, str, int]] = deque(maxlen=60)      # Time, place, type and side
        self._stopped: deque[tuple[float, float, float, int]] = deque(maxlen=60)        # Missiles that were shot down: time, place and by whom
        self._ready = False
        self._home: tuple[float, float] | None = None

    # -----------------------------------------------------------------------------------------------------------------
    # Watching

    def step(self) -> Moment | None:
        """One look at the match. Returns what was photographed."""
        if self.board.status.phase not in ("playing", "finished"):
            return None
        if self.brake:
            self.brake.go()                         # In case that the game has not heard us after the last picture
        if not self.album.sides:
            self._meet()
        self._listen()
        self._watch()
        moment = self._choose()
        self._keep_rhythm()
        return moment

    def _meet(self) -> None:
        """Who takes part."""
        for seat in self.board.status.teams:
            self.album.sides.append(Side(seat.id, seat.name, list(seat.territories), COLOURS[seat.alliance % 6] if seat.alliance >= 0 else "", seat.kind))
        mine = self.album.side(self.board.me)
        self.album.seat = mine.title if mine else "spectator"
        if not self.album.title:
            self.album.title = f"The war between {listing([side.title for side in self.album.sides])}" if len(self.album.sides) < 5 else "A world war"

    def _title(self, team: Any, nobody: str = "somebody") -> str:
        side = self.album.side(team)
        return side.title if side else nobody

    def _listen(self) -> None:
        """Turns events into chances for a picture."""
        if any(missile.mine for missile in self.board.state.nukes):
            self._fired.add(self.board.me)          # The game reports only the launches of others
        fresh = [event for event in self.board.events if event.seq > self._seen]
        if fresh:
            self._seen = fresh[-1].seq
            self.album.diary += fresh
        for event in fresh:
            data, now = event.data, event.time
            lon, lat = float(data.get("lon") or 0.0), float(data.get("lat") or 0.0)
            team = UNKNOWN if data.get("team") is None else int(data["team"])
            if event.event == "defcon" and data.get("level") in RULES:
                level = data["level"]
                self._chances.append(Chance("defcon", str(level), 10.0 - level, now, now + FRESH, f"DEFCON {level} came at {clock(now)}", facts={"at": now}))
            elif event.event == "launch":
                self._note_launch(team, now, lon, lat)
            elif event.event == "city_hit":
                self._note_hit(event)
            elif event.event in ("destroyed", "lost"):
                victim = team if event.event == "destroyed" else self.board.me
                if data.get("type") in SHIPS:
                    self._sunk.append((now, lon, lat, str(data["type"]), victim))
                    self._note_fight(now)
                elif data.get("type") == "nuke" and data.get("by") is not None:
                    self._stopped.append((now, lon, lat, int(data["by"])))
                    self._note_shield()
            elif event.event == "sighted" and data.get("type") in SHIPS and now < cinema.DEFCON_AT[1] and self.board.me >= 0:
                self._chances.append(Chance("contact", "contact", 1.0, now, now + FRESH, f"the radar found a foreign {data['type']} at {clock(now)}", lon, lat,
                                            {"team": data.get("team"), "type": data["type"]}))
            elif event.event == "victory_timer":
                self._chances.append(Chance("timer", "timer", 1.0, now, now + 300, f"the victory timer started at {clock(now)}", facts={"seconds": data.get("seconds")}))

    def _note_launch(self, team: int, now: float, lon: float, lat: float) -> None:
        if team in self._fired or team == UNKNOWN and self._fired:         # Then it may be of a side that has begun already
            return
        self._fired.add(team)
        first = len(self._fired) == 1
        whose = "the war" if first else self._title(team)
        self._chances.append(Chance("launch", "first" if first else str(team), 10.0 if first else 5.0 - len(self._fired) * 0.5, now + 16, now + 150,
                                    f"the first launch of {whose} at {clock(now)}", lon, lat, {"team": team, "at": now, "first": first, "by": self._shooter(team, lon, lat)}))

    def _shooter(self, team: int, lon: float, lat: float) -> str:
        """What has fired from this place. The game only names the side and the place, so it is what stands there. Empty if we see nothing there that could."""
        state = self.board.state
        units: Sequence[Any] = state.units if team == self.board.me else [unit for unit in state.enemies if unit.team == team]
        near = [(geo.distance(unit.lon, unit.lat, lon, lat) / LAUNCHERS[unit.type], unit.type) for unit in units if unit.type in LAUNCHERS]
        return min(near)[1] if near and min(near)[0] <= 1.0 else ""

    def _note_hit(self, event: Event) -> None:
        data, now = event.data, event.time
        city = self.board.city(int(data.get("id") or -1))
        deaths = float(data.get("deaths") or 0)
        self._dead += deaths
        if city is None:
            return
        data.update(lon=city.lon, lat=city.lat)                 # The event only names the city
        if self.board.nuclear(event) is False:                  # Something that was shot down there has exploded
            self._chances.append(Chance("wreck", city.name, 1.0, now + 2, now + FRESH, f"people died in {city.name} at {clock(now)}, and nobody had fired a missile",
                                        city.lon, city.lat, {"id": city.id, "team": city.team, "at": now}))
            return
        self._hits += 1
        weight = deaths / 1e6 * (1.4 if city.team == self.board.me else 1.0) * (1.2 if city.capital else 1.0)
        facts = {"id": city.id, "team": city.team, "at": now}
        self._chances.append(Chance("first" if self._hits == 1 else "hit", city.name, weight, now + BLOOM, now + FRESH, f"{city.name} was hit at {clock(now)}",
                                    city.lon, city.lat, facts))

    def _note_fight(self, now: float) -> None:
        """A fight is ships that sink near each other within some minutes. The picture waits for a while, so that it is one of the whole fight and not of the first loss."""
        last = self._sunk[-1]
        near = [ship for ship in self._sunk if ship[0] > now - 200 and geo.distance(ship[1], ship[2], last[1], last[2]) < 16]
        lon, lat = geo.middle([(ship[1], ship[2]) for ship in near])
        losses = Counter((ship[4], ship[3]) for ship in near)
        weight = len(near) + 0.5 * len({ship[4] for ship in near}) + (2.0 if not self._fired else 0.0)
        waiting = next((chance for chance in self._chances if chance.kind == "fight" and geo.distance(chance.lon, chance.lat, lon, lat) < 16), None)
        if waiting:
            self._chances.remove(waiting)
        due = waiting.due if waiting else now + 60
        self._chances.append(Chance("fight", whereabouts(lon, lat, "fleet"), weight, due, due + 40, f"{plural(len(near), 'ship')} sank close to each other", lon, lat,
                                    {"losses": [[team, type, number] for (team, type), number in losses.items()]}))

    def _note_shield(self) -> None:
        """Silos that stop several missiles in a row. A missile can also be lost in other ways, so there has to be a silo of that side in reach."""
        now, lon, lat, by = self._stopped[-1]
        near = [stop for stop in self._stopped if stop[3] == by and stop[0] > now - 90 and geo.distance(stop[1], stop[2], lon, lat) < 16]
        state = self.board.state
        silos = [unit for unit in state.units if unit.type == "silo"] if by == self.board.me else [unit for unit in state.enemies if unit.type == "silo" and unit.team == by]
        if len(near) >= 3 and any(geo.distance(silo.lon, silo.lat, lon, lat) < SILO_REACH for silo in silos):
            lon, lat = geo.middle([(stop[1], stop[2]) for stop in near])
            self._chances.append(Chance("shield", whereabouts(lon, lat), float(len(near)), now, now + 30, f"{len(near)} missiles were shot down within 90 seconds",
                                        lon, lat, {"team": by, "number": len(near)}))

    def _watch(self) -> None:
        """What no event tells."""
        board, status, state, now = self.board, self.board.status, self.board.state, self.board.time
        if status.phase == "finished":
            return
        known = {moment.kind for moment in self.album.moments} | {chance.kind for chance in self._chances}
        if "opening" not in known and now < 120:
            self._chances.append(Chance("opening", "opening", 1.0, now, now + 600, "the match began"))
        if not self._ready and state.defcon >= 4:
            left = sum(state.me.units_left.values()) if state.me else 0
            placed = not left and now > 30 and bool(board.units(*BUILDINGS)) if state.me else now > 300
            if placed or state.defcon == 4:
                self._ready = True
                self._chances.append(Chance("deployment", "deployment", 1.0, now, now + 600, "everything was placed" if placed and state.me else "there was time to place everything"))
        # Status and state are read one after the other. Around the change of a level they do not agree for a moment
        left_until = status.next_defcon_in or 0.0
        if "countdown" not in known and state.defcon == status.defcon == 2 and 4 < left_until <= COUNTDOWN:
            self._chances.append(Chance("countdown", "countdown", 1.0, now, now + left_until - 2, f"DEFCON 1 was {left_until:.0f} seconds away"))
        flying = len(state.nukes)
        if flying >= 12 and flying >= self._sky * 1.5:
            self._chances = [chance for chance in self._chances if chance.kind != "sky"]
            self._chances.append(Chance("sky", str(flying), float(flying), now, now + 20, f"{flying} missiles were in the air"))

    def _choose(self) -> Moment | None:
        """Takes the best of what is due now."""
        now = self.board.time
        self._chances = [chance for chance in self._chances if chance.until >= now and self._worth(chance)]
        due = [chance for chance in self._chances if chance.due <= now]
        if not due:
            return None
        if all(chance.kind in COMMON for chance in due) and any(chance.kind not in COMMON and chance.due <= now + SOON for chance in self._chances):
            return None                                 # A picture takes a while, and the first launch must not be missed for it
        order = list(KEEP)
        best = max(due, key=lambda chance: (chance.kind not in COMMON, chance.weight if chance.kind in COMMON else -order.index(chance.kind), chance.weight))
        self._chances.remove(best)
        return self._take(best)

    def _worth(self, chance: Chance) -> bool:
        """Whether a picture of it would stay in the album as it is now."""
        kind = [moment for moment in self.album.moments if moment.kind == chance.kind]
        same = self.album.rivals(chance.kind, chance.subject, chance.lon, chance.lat, self.board.time)
        if same:
            return chance.weight > max(moment.weight for moment in same) * 1.25
        return len(kind) < self.keep.get(chance.kind, 99) or chance.weight > min(moment.weight for moment in kind) * 1.1

    # -----------------------------------------------------------------------------------------------------------------
    # Pressing the button

    @contextmanager
    def _still(self) -> Iterator[None]:
        """The match stands still meanwhile, if it may."""
        try:
            held = self.brake.stop() if self.brake else False
            give_up = time.monotonic() + 2.0
            while held and self.board.refresh().speed and time.monotonic() < give_up:
                time.sleep(0.05)                    # A spectator hears of it a moment later
            yield
        finally:
            if self.brake:
                self.brake.go()

    def _take(self, chance: Chance) -> Moment:
        frame: Callable[[Chance], Frame] = getattr(self, f"_frame_{chance.kind}")
        moment, views = frame(chance)
        moment.shots = [shot for view in views if view.interface for shot in self._press(view, chance, moment)]
        if not all(view.interface for view in views):
            with self._still():
                screens = moment.shots
                moment, views = frame(chance)           # Once more: a moment has passed until the match stood still
                moment.shots = screens + [shot for view in views if not view.interface for shot in self._press(view, chance, moment)]
        self.album.add(moment, self.keep)
        self.album.save()
        self.say(f"{clock(moment.time)}  {moment.title}  ({plural(len(moment.shots), 'picture')})")
        return moment

    def _press(self, view: View, chance: Chance, moment: Moment) -> list[Shot]:
        """Takes the picture, clean and with names."""
        time.sleep(view.wait)
        size = WORLD if view.kind == "map" and view.zoom <= 1 else GLOBE
        shots = []
        for marks in (False, True) if view.names and self.names else (False,):
            stem = f"{clock(moment.time).replace(':', '-')}-{slug(moment.title)}-{view.name}{'-names' if marks else ''}"
            shot = self._expose(stem, view, marks, size)
            shot.trigger = chance.trigger
            shot.caption = " ".join(filter(None, [moment.caption, view.says, LABELS if marks else ""]))
            shots.append(shot)
        return shots

    def _expose(self, stem: str, view: View, marks: bool, size: tuple[int, int]) -> Shot:
        layers = list(view.layers)                      # An empty list, too: without one the game draws the orders on top
        picture = self.eyes.look(view.lon, view.lat, view.zoom, view.kind, layers, marks, view.interface, *size)
        if picture is None:
            raise AlbumError(f"{self.eyes.blind} An album needs a game client that can draw: defcon client start --eyes")
        file, count = self.album.folder / f"{stem}.png", 1
        file.parent.mkdir(parents=True, exist_ok=True)
        while file.exists():
            count += 1
            file = self.album.folder / f"{stem}-{count}.png"
        file.write_bytes(picture.image)
        return Shot(file.relative_to(self.album.folder).as_posix(), picture.time, clock(picture.time), self.board.state.defcon, "seat", picture.view, round(picture.lon, 2),
                    round(picture.lat, 2), picture.zoom, picture.width, picture.height, layers, marks, view.interface)

    def _keep_rhythm(self) -> None:
        now = self.board.time
        if not self.every or now < self._next_rhythm or self.board.status.phase != "playing":
            return
        self._next_rhythm = (int(now / (self.every * 60)) + 1) * self.every * 60
        shot = self._expose(f"timelapse/{len(self.album.rhythm) + 1:04}", View("world", kind="map"), False, RHYTHM)
        shot.trigger, shot.caption = f"every {self.every:g} minutes", f"The world at {shot.clock}, DEFCON {shot.defcon}."
        self.album.rhythm.append(shot)
        self.album.curve.append(self._numbers())

    def _numbers(self) -> dict[str, Any]:
        """What a chart of the match needs, at this moment."""
        state, scores = self.board.state, {seat.id: seat.score for seat in self.board.status.teams}
        sides = [{"id": team.id, "people": team.population, "score": scores.get(team.id, team.score), "nukes": team.raw.get("nukes")} for team in state.teams]
        if state.me:
            me = state.me
            sides.append({"id": me.team, "people": me.population, "score": scores.get(me.team, me.score), "nukes": sum(me.nukes.values())})
        numbers = {"time": round(state.time, 1), "defcon": state.defcon, "flying": len(state.nukes), "sides": sorted(sides, key=lambda side: int(side["id"] or 0))}
        return {**numbers, "earth": self._earth()} if self._earth() else numbers

    def _earth(self) -> dict[str, Any]:
        """The state of the planet as the engine counts it, or nothing if this version of the game does not tell: `lights` of `lights_start` cities, `fires`, `soot` in
        megatonnes, `sunlight` from 0 to 1, `cooling` in degrees, and where the `sun` is."""
        earth = self.board.state.raw.get("earth")
        return dict(earth) if isinstance(earth, dict) else {}

    # -----------------------------------------------------------------------------------------------------------------
    # Where to look, and what to say. Each of these knows one kind of moment

    def _moment(self, chance: Chance, title: str, caption: str, lon: float | None = None, lat: float | None = None, **facts: Any) -> Moment:
        lon, lat = (chance.lon, chance.lat) if lon is None or lat is None else (lon, lat)
        return Moment(chance.kind, title, caption, round(self.board.time, 1), self.board.state.defcon, round(lon, 2), round(lat, 2), chance.subject, round(chance.weight, 2),
                      chance.trigger, {**chance.facts, **facts})

    def home(self) -> tuple[float, float]:
        """The middle of our land. A spectator has none, and looks where most cities are."""
        if self._home is None:
            cities = self.board.state.cities
            if not cities:
                return 0.0, 30.0
            ours = [(city.lon, city.lat) for city in cities if city.team == self.board.me]
            self._home = geo.middle(ours) if ours else face([(city.lon, city.lat) for city in cities])
        return self._home

    def _ruins(self) -> tuple[float, float]:
        """Where most people died. A side looks at its own land instead."""
        cities = {city.id: city for city in self.board.state.cities}
        hits = [(cities[event.data["id"]], float(event.data.get("deaths") or 0)) for event in self.album.diary if event.event == "city_hit" and event.data.get("id") in cities]
        if self.board.me >= 0 or not hits:
            return self.home()

        def toll(city: City) -> float:
            return sum(deaths for other, deaths in hits if geo.distance(city.lon, city.lat, other.lon, other.lat) < 18)

        worst = max({city.id: city for city, _ in hits}.values(), key=toll)
        return geo.middle([(city.lon, city.lat) for city, _ in hits if geo.distance(city.lon, city.lat, worst.lon, worst.lat) < 18])

    def _front(self) -> tuple[float, float]:
        """Where ships of different sides are closest to each other. Our home if we see none."""
        state = self.board.state
        ships = [(unit.lon, unit.lat, self.board.me) for unit in state.units if unit.type in SHIPS]
        ships += [(unit.lon, unit.lat, unit.team) for unit in state.enemies if unit.type in SHIPS]
        pairs = [(geo.distance(*a[:2], *b[:2]), a, b) for index, a in enumerate(ships) for b in ships[index + 1:] if a[2] != b[2]]
        if not pairs:
            return self.home()
        _, a, b = min(pairs)
        return geo.middle([a[:2], b[:2]])

    def _placed(self) -> Counter[str]:
        """What stands on the map so far: what is ours, or of everybody if we only watch."""
        state = self.board.state
        units: Sequence[Any] = state.units if self.board.me >= 0 else state.enemies
        return Counter(unit.type for unit in units)

    def _air(self) -> str:
        """Whose missiles are in the air."""
        count, seat = Counter(missile.team for missile in self.board.state.nukes), self.board.me >= 0
        number, known = sum(count.values()), " as far as the radar can tell" if seat else ""
        if not count:                                   # A seat hears of every launch, and sees only what is on its radar
            return f"The radar of {self._title(self.board.me)} shows no missile." if seat else "No missile is in the air."
        if number == 1:
            return f"One missile of {self._title(next(iter(count)))} is in the air{known}."
        text = f"{number} missiles are in the air{known}"
        if len(count) == 1:
            return f"{text}, all of {self._title(next(iter(count)))}."
        return f"{text}: {listing([f'{number} of {self._title(team)}' for team, number in count.most_common()])}."

    def _toll(self) -> str:
        return f"The war has cost {people(self._dead)} lives so far." if self._dead >= 1e6 else ""

    def _frame_opening(self, chance: Chance) -> Frame:
        lon, lat = self.home()
        cities = self.board.state.cities
        everybody = sum(city.population for city in cities)
        cast = listing([f"{side.title} ({side.colour})" if side.colour else side.title for side in self.album.sides])
        placed = inventory(self._placed(), (*BUILDINGS, *SHIPS))
        caption = f"{plural(len(self.album.sides), 'side')}, {len(cities)} cities, {people(everybody)} people: {cast}. {f'Placed so far: {placed}' if placed else 'Nothing is placed yet'}."
        return self._moment(chance, "The world before the war", caption, lon, lat, people=everybody, cities=len(cities)), [
            View("world", kind="map", says="A line runs where day meets night, and where it is night the cities are lit." if self._earth() else ""),
            View("lands", kind="map", layers=("territory",), names=False, says="Who holds which land, and which waters."),
            View("people", kind="map", layers=("people",), names=False, says="The brighter the colour, the more people live there."),
            View("globe", lon, lat, 1.15, layers=("territory",), names=False)]

    def _frame_deployment(self, chance: Chance) -> Frame:
        state, (lon, lat), kinds = self.board.state, self.home(), self._placed()
        if self.board.me < 0:                           # Nobody tells us who has something left to place
            caption = f"Placed so far, on all sides: {inventory(kinds, (*BUILDINGS, *SHIPS)) or 'nothing'}."
            return self._moment(chance, "The armies are in place", caption, lon, lat, units=dict(kinds)), [View("world", kind="map"), View("globe", lon, lat, 1.6)]
        who, left = self._title(self.board.me), inventory(state.me.units_left if state.me else {}, (*BUILDINGS, *SHIPS))
        land, ships = inventory(kinds, BUILDINGS), inventory(kinds, SHIPS)
        placed = ", ".join(filter(None, [land and f"{land} on land", ships and f"{ships} in {plural(len(state.fleets), 'fleet')} at sea"]))
        ready = bool(placed) and not left               # Units can be placed until DEFCON 3
        caption = f"{who} has placed {'everything: ' if ready else ''}{placed or 'nothing yet'}." + (f" Still to be placed: {left}." if left else "")
        views = [View("home", lon, lat, 3.2),
                 View("radar", lon, lat, 1.6, layers=("radar",), names=False, says="The light area is what the radar covers. What happens outside of it stays unseen.")]
        if state.fleets:
            views.append(View("sea", *geo.middle([(fleet.lon, fleet.lat) for fleet in state.fleets]), 2.2, names=False, says="The ships at sea."))
        return self._moment(chance, f"{who} is {'' if ready else 'not '}ready{'' if ready else ' yet'}", caption, lon, lat, units=dict(kinds), fleets=len(state.fleets)), views

    def _frame_defcon(self, chance: Chance) -> Frame:
        level = int(chance.subject)
        lon, lat = self.home()
        moment = self._moment(chance, f"DEFCON {level}", f"DEFCON {level} since {clock(chance.facts['at'])}. {RULES[level]}", lon, lat, level=level)
        if level == 4 and self.board.me >= 0:
            return moment, [View("orders", lon, lat, 1.4, layers=("orders",), says="The lines lead to where the fleets are going.")]
        if level == 4:                                  # Whoever sees everybody has just seen this side of the world
            far = [(unit.lon, unit.lat) for unit in self.board.state.enemies if unit.type in SHIPS and geo.distance(unit.lon, unit.lat, lon, lat) > 70]
            return moment, [View("other-side", *(face(far) if far else (lon + 180, 20.0)), 1.6, says="The fleets on the other side of the world.")]
        if level == 3:
            layers = ("radar",) if self.board.me >= 0 else ()
            return moment, [View("world", kind="map", layers=layers, says="The light areas are under the radar of this seat." if layers else "")]
        return moment, [View("globe", *self._front(), 1.8 if level == 2 else 3.0, says="Where the sides are closest to each other.")]

    def _frame_countdown(self, chance: Chance) -> Frame:
        lon, lat = self.home()
        caption = "In less than half a minute nuclear weapons are free. The game counts down on the screen."
        return self._moment(chance, "The countdown", caption, lon, lat), [View("screen", lon, lat, 1.15, names=False, interface=True)]

    def _frame_contact(self, chance: Chance) -> Frame:
        where, ship = whereabouts(chance.lon, chance.lat, str(chance.facts["type"])), counted(1, str(chance.facts["type"]))
        caption = f"The radar of {self._title(self.board.me)} finds the first foreign ship: {ship} of {self._title(chance.facts['team'])} in {where}."
        return self._moment(chance, f"First contact in {where}", caption), [View("globe", chance.lon, chance.lat, 3.5)]

    def _frame_fight(self, chance: Chance) -> Frame:
        where = whereabouts(chance.lon, chance.lat, "fleet")
        losses: dict[int, list[str]] = {}
        for team, type, number in chance.facts["losses"]:
            losses.setdefault(team, []).append(counted(number, type))
        caption = " ".join([f"Ships fight in {where}.", *(f"{self._title(team, 'Somebody')} loses {listing(lost)}." for team, lost in losses.items())])
        return self._moment(chance, f"The fight in {where}", caption), [View("globe", chance.lon, chance.lat, 4.5)]

    def _frame_launch(self, chance: Chance) -> Frame:
        who, first, at = self._title(chance.facts["team"], ""), chance.facts["first"], clock(chance.facts["at"])
        where, by = whereabouts(chance.lon, chance.lat, chance.facts["by"] or None), SHOOTERS.get(chance.facts["by"])
        caption = f"The first missile of {'the war' if first else who} rises at {at}"
        caption += f": {by.format(where)} has fired{f' for {who}' if first else ''}." if by else f" over {where}.{f' {who} has fired it.' if first and who else ''}"
        return self._moment(chance, "The first launch" if first else f"{who} opens fire", f"{caption} {self._air()}"), [View("globe", chance.lon, chance.lat, 2.2)]

    def _frame_sky(self, chance: Chance) -> Frame:
        missiles = self.board.state.nukes
        self._sky = max(self._sky, len(missiles))
        lon, lat = face([(missile.lon, missile.lat) for missile in missiles]) if missiles else self.home()
        soonest = min((missile.impact_in for missile in missiles if missile.impact_in is not None), default=None)
        caption = " ".join(filter(None, [self._air(), f"The next one comes down in {plural(round(soonest), 'second')}." if soonest is not None else "", self._toll()]))
        moment = self._moment(chance, f"{plural(len(missiles), 'missile')} in the air", caption, lon, lat, flying=len(missiles))
        moment.weight = float(len(missiles))
        return moment, [View("globe", lon, lat, 1.25), View("world", kind="map")]

    def _frame_shield(self, chance: Chance) -> Frame:
        where = whereabouts(chance.lon, chance.lat)
        caption = f"The silos of {self._title(chance.facts['team'])} hold the sky over {where}: {chance.facts['number']} missiles were shot down within 90 seconds."
        return self._moment(chance, f"The shield over {where}", caption), [View("globe", chance.lon, chance.lat, 3.5)]

    def _frame_first(self, chance: Chance) -> Frame:
        moment, _ = self._frame_hit(chance)
        moment.title = f"The first city: {chance.subject}"
        return moment, [View("globe", chance.lon, chance.lat, 4.5)]

    def _frame_hit(self, chance: Chance) -> Frame:
        city, now = chance.subject, self.board.time
        hits = [event for event in self.album.diary if event.event == "city_hit" and event.data.get("id") == chance.facts["id"] and event.time <= now]
        hit = next((event for event in hits if event.time == chance.facts["at"]), None)
        if hit and self.board.nuclear(hit) is False:            # That is told a moment after the hit
            return self._frame_wreck(chance)
        hits = [event for event in hits if self.board.nuclear(event) is not False]
        moment = self._moment(chance, f"{city} is hit", blow(city, hits, self._title), side=self._title(chance.facts["team"]))
        moment.caption = f"{moment.caption} {self._toll()}".strip()
        return moment, [View("globe", chance.lon, chance.lat, 2.6)]

    def _frame_wreck(self, chance: Chance) -> Frame:
        """An aircraft that was shot down over a city falls on it, which the game reports in the same way as a missile."""
        city, diary = chance.subject, self.album.diary
        hit = next(event for event in diary if event.event == "city_hit" and event.data.get("id") == chance.facts["id"] and event.time == chance.facts["at"])
        aircraft = self.board.blast(hit) or wreck(hit, diary)
        caption = f"{people(float(hit.data.get('deaths') or 0))} people die in {city} at {clock(hit.time)}, and nobody has fired a missile."
        if aircraft:
            caption = wreckage(city, hit, aircraft, self._title(aircraft.data.get("team", self.board.me)), self._title)
        moment = self._moment(chance, f"A wreck falls on {city}" if aircraft else f"The fire in {city}", caption, side=self._title(chance.facts["team"]))
        return moment, [View("globe", chance.lon, chance.lat, 4.0)]

    def _frame_timer(self, chance: Chance) -> Frame:
        minutes = float(chance.facts.get("seconds") or 0) / 60
        caption = f"Only a fifth of all missiles is left. The match ends in {minutes:.0f} minutes. {self._toll()}".strip()
        return self._moment(chance, "The clock runs out", caption, *self.home()), [
            View("screen", *self.home(), 1.15, names=False, interface=True, wait=TYPING), View("world", kind="map")]

    def _frame_end(self, chance: Chance) -> Frame:
        lon, lat = self.home()
        caption = " ".join(filter(None, [self.verdict(), self._survivors(), planet(self._earth())]))
        return self._moment(chance, "What is left", caption, lon, lat, **self.album.result), [
            View("screen", lon, lat, 1.15, names=False, interface=True, wait=TYPING), View("close", *self._ruins(), 3.2, names=False),
            View("globe", lon, lat, 1.15), View("world", kind="map"),
            View("people", kind="map", layers=("people",), names=False, says="The colours show where people still live.")]

    def verdict(self) -> str:
        """Who has won, and the points."""
        status, now = self.board.status, clock(self.board.time)
        points = listing([f"{self._title(seat.id)} {seat.score:g}" for seat in sorted(status.teams, key=lambda seat: -seat.score)])
        if status.phase != "finished":
            return f"The match was left at {now}. Points: {points}."
        won = isinstance(status.winner, int) and not status.draw
        return f"The war is over after {now}. {f'{self._title(status.winner)} wins' if won else 'Nobody wins'}. Points: {points}."

    def _survivors(self) -> str:
        state = self.board.state
        alive = {team.id: team.population for team in state.teams}
        if state.me:
            alive[state.me.team] = state.me.population
        left = listing([f"{people(number)} in {self._title(team)}" for team, number in sorted(alive.items(), key=lambda entry: -entry[1])])
        return " ".join(filter(None, [f"{people(self._dead)} people are dead." if self._dead else "", f"Alive are {left}." if left else ""]))

    # -----------------------------------------------------------------------------------------------------------------
    # The end

    def finish(self) -> None:
        """The last pictures, and the pages. The match may be over, or has been left. If the game is gone the album gets what was taken until then."""
        try:
            self.board.refresh()
            status = self.board.status
            if status.phase in ("playing", "finished"):
                if not self.album.sides:                # It was over when we came
                    self._meet()
                self.album.result = {"finished": status.phase == "finished", "winner": status.winner, "draw": status.draw, "time": round(self.board.time, 1),
                                     "scores": {str(seat.id): seat.score for seat in status.teams}, "dead": 0}
                if self._earth():
                    self.album.result["earth"] = self._earth()
                self._listen()
                self.album.result["dead"] = round(self._dead)
                self.album.curve.append(self._numbers())
                self._take(Chance("end", "end", 1.0, 0.0, math.inf, "the match was over" if status.phase == "finished" else "the photographer left"))
        except AlbumError:
            raise
        except DefconError as error:
            self.say(f"No last pictures: {error.message}")
        finally:
            self.album.finish()
