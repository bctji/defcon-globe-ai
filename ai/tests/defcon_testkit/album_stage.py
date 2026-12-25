"""A small stage for the tests of the album: a game client that plays a scripted war and draws one-coloured pictures.

Not a test itself. `Stage` has the methods of `GameClient` that a board and a photographer use.
"""

from __future__ import annotations

import base64
import struct
import zlib
from pathlib import Path
from typing import Any, Callable, Sequence

from defcon_ai.cinema import Deed, Place, Recording, War
from defcon_ai.errors import ApiError
from defcon_ai.models import Event, Picture, State, Status

CITY = 100000


def png(width: int, height: int, colour: Callable[[int, int], tuple[int, int, int]] = lambda x, y: (0, 0, 40), filters: tuple[int, ...] = (0,)) -> bytes:
    """A PNG with 8 bits per colour. Line n is packed with filter n of `filters`, over and over."""
    lines, above = [], bytes(width * 3)
    for y in range(height):
        line = b"".join(bytes(colour(x, y)) for x in range(width))
        how = filters[y % len(filters)]
        packed = bytearray()
        for i, value in enumerate(line):
            left, up, corner = (line[i - 3] if i > 2 else 0), above[i], (above[i - 3] if i > 2 else 0)
            guess = left + up - corner
            nearest = min((abs(guess - left), 0, left), (abs(guess - up), 1, up), (abs(guess - corner), 2, corner))[2]
            packed.append(value - {0: 0, 1: left, 2: up, 3: (left + up) // 2, 4: nearest}[how] & 255)
        lines.append(bytes([how]) + bytes(packed))
        above = line

    def chunk(name: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))

    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(b"".join(lines))) + chunk(b"IEND", b"")


class Stage:
    """`script`: events by game time. Every look at the state moves the clock on by `step` seconds times the speed, unless the match stands still."""

    def __init__(self, script: list[tuple[float, str, dict[str, Any]]], me: int = 0, end: float = 3000.0, step: float = 10.0, sees: bool = True, others: str = "cpu",
                 speeds: tuple[int, ...] = (0, 1, 5, 10, 20)) -> None:
        self.script = sorted(script, key=lambda entry: entry[0])
        self.me, self.end, self.step, self.sees, self.others, self.speeds = me, end, step, sees, others, speeds
        self.now, self.speed = 0.0, 20
        self.nukes: list[dict[str, Any]] = []
        self.seen: list[dict[str, Any]] = [{"id": 50, "type": "battleship", "team": 2, "lon": -30.0, "lat": 48.0, "visible": True}]    # Foreign units that are on the map
        self.pictures: list[dict[str, Any]] = []
        self.asked: list[int] = []              # Speeds that somebody asked for
        self.earth = {"sun": {"lon": 170.0, "lat": -1.0}, "lights": 2931, "lights_start": 2931, "fires": 0, "soot": 0, "sunlight": 1, "cooling": 0}

    @property
    def defcon(self) -> int:
        return 5 - sum(self.now >= begins for begins in (360, 720, 1200, 1800))

    # What Board and Photographer call

    def status(self) -> Status:
        changes = [360.0, 720.0, 1200.0, 1800.0]
        kinds = ["me" if team == self.me else self.others for team in range(3)]
        lands = ("europe", "russia", "north_america")
        teams = [{"id": team, "name": f"Player {team}", "kind": kinds[team], "alliance": team, "ready": True, "territories": [lands[team]], "score": 10 * team} for team in range(3)]
        return Status.read({"phase": "finished" if self.now >= self.end else "playing", "team": self.me if self.me >= 0 else None, "spectator": self.me < 0, "time": self.now, "defcon": self.defcon,
                            "next_defcon_in": next((change - self.now for change in changes if change > self.now), None), "speed": self.speed, "speeds_allowed": list(self.speeds),
                            "teams": teams, "winner": 2 if self.now >= self.end else None, "can_see": self.sees})

    def state(self, *sections: str) -> State:
        if self.speed and self.now < self.end:
            self.now = min(self.end, self.now + self.step)
        cities = [("London", 0, -0.1, 51.5, 9e6, True), ("Paris", 0, 2.3, 48.9, 1.1e7, True), ("Moscow", 1, 37.6, 55.8, 2e7, True), ("New York", 2, -74.0, 40.7, 1.9e7, False)]
        units = [{"id": 1, "type": "silo", "lon": 5.0, "lat": 48.0, "state": "defend"}, {"id": 2, "type": "radar", "lon": 9.0, "lat": 50.0},
                 {"id": 3, "type": "carrier", "lon": -20.0, "lat": 50.0, "fleet": 7}]
        data: dict[str, Any] = {
            "time": self.now, "defcon": self.defcon, "enemies": self.seen, "nukes": self.nukes, "earth": self.earth,
            "teams": [{"id": team, "name": f"Player {team}", "kind": "cpu", "population": 9e7} for team in range(3)],
            "cities": [{"id": CITY + index, "name": name, "team": team, "lon": lon, "lat": lat, "population": people, "population_start": people, "capital": capital}
                       for index, (name, team, lon, lat, people, capital) in enumerate(cities)]}
        if self.me >= 0:
            data |= {"units": units, "fleets": [{"id": 7, "lon": -20.0, "lat": 50.0, "units": [3]}],
                     "me": {"team": self.me, "units_left": {"silo": 0} if self.now > 60 else {"silo": 5}, "population": 8e7, "population_start": 1e8, "nukes": {"silo": 10}}}
        return State.read(data)

    def events(self, since: int = 0, limit: int = 100) -> tuple[list[Event], int]:
        found = [Event.read({"event": name, "seq": number, "time": when, "data": data}) for number, (when, name, data) in enumerate(self.script, 1) if when <= self.now and number > since]
        return found[:limit], len([entry for entry in self.script if entry[0] <= self.now])

    def set_speed(self, speed: int) -> None:
        self.asked.append(speed)
        self.speed = speed

    def screenshot(self, view: str, lon: float | None, lat: float | None, zoom: float, width: int, height: int, marks: bool, layers: Any, interface: bool) -> Picture:
        if not self.sees:
            raise ApiError("This client can not draw pictures.", "no_graphics")
        self.pictures.append({"view": view, "lon": lon, "lat": lat, "zoom": zoom, "size": (width, height), "marks": marks, "layers": layers, "interface": interface, "speed": self.speed, "time": self.now})
        return Picture.read({"width": width, "height": height, "data": base64.b64encode(png(4, 4)).decode(), "view": view, "lon": lon or 0.0, "lat": 10.0 if lat is None else lat, "zoom": zoom,
                             "time": self.now})


def hit(city: str, team: int, deaths: float, by: int | None = 1, left: float = 1e6) -> dict[str, Any]:
    number = ("London", "Paris", "Moscow", "New York").index(city)
    return {"id": CITY + number, "city": city, "team": team, "deaths": deaths, "left": left, "by": by}


# ---------------------------------------------------------------------------------------------------------------------
# A recorded match, as the film camera has surveyed it

PLACES = [Place(name, "", lon, lat, 10 ** 7, True) for name, lon, lat in (("Moscow", 37.6, 55.8), ("Paris", 2.3, 48.9), ("London", -0.1, 51.5), ("New York", -74.0, 40.7), ("Tokyo", 139.7, 35.7),
                                                                         ("Cairo", 31.2, 30.0), ("Madrid", -3.7, 40.4), ("Rome", 12.5, 41.9))]
SIDES = {0: "Europe", 1: "Russia"}


def war(hits: Sequence[tuple[int, str, float]], more: Sequence[Deed] = ()) -> War:
    """A match at speed 20: two seconds to the tick."""
    where = {place.name: place for place in PLACES}
    deeds = [Deed(196, "defcon", 0, 0, 4), Deed(376, "defcon", 0, 0, 3), Deed(616, "defcon", 0, 0, 2), Deed(916, "defcon", 0, 0, 1)]
    deeds += [Deed(930 + n * 3, "launch", -20.0 + n % 3, 60.0, by="sub") for n in range(12)] + [Deed(960 + n, "launch", 10.0, 50.0, by="silo") for n in range(5)]
    deeds += [Deed(tick, kind, where[city].lon + 0.05, where[city].lat, deaths) for tick, city, deaths in hits for kind in ("impact", "hit")]
    return War(Recording(Path("war.dcrec"), start_tick=16, ticks=3016, game_time=6000.0, finished=True, dead=int(sum(deaths for _, _, deaths in hits))), sorted([*deeds, *more], key=lambda deed: deed.tick), 8)


HITS = [(1000, "Moscow", 1.5e7), (1010, "Moscow", 7e6), (1020, "Paris", 5.5e6), (1021, "London", 4.8e6), (1100, "New York", 8e6), (1200, "Tokyo", 5e6), (1300, "Cairo", 7.5e6), (1400, "Madrid", 3e6)]
