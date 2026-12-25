"""The game's own film camera: pictures of a recorded match, from any side and at any size.

The game keeps a recording of every match in its war archive: files that end in .dcrec, some kilobytes each, because it plays the match again from
the orders in it. When the variable DEFCON_FILM names a film script, the game plays a recording, saves what its camera sees as PNG files, and ends:

    replay "C:/Users/you/AppData/Roaming/Defcon Globe/replays/2026-12-25_022712.dcrec"
    output "C:/albums/prints"
    size 2560 1440
    fps 1
    quit 1
    shot city at hit 1 +1.5 seconds 1 hit 1 distance 0.2 elevation 10

The camera can stand on the ground, ride behind a missile or look at the whole planet. It sees all sides at once, unless `eyes 0` makes it see what team
0 saw. `Take` is one shot, `film` lets the game shoot some, and `survey` sends a tiny film through the whole match to find out what happened, when and where.

`glance` shows the last moment of a match that is still being played, for somebody who plays it: from wherever he wants to stand (`Vantage`), and with
nothing in it that his own radar does not see.

`studio` is a copy of the game's data folder with settings of its own, for `--data`: with city lights and the night side in the pictures that programs
take, and under a sky of your choice. The installation of the game and its preferences stay as they are.
"""

from __future__ import annotations

import csv
import json
import math
import os
import re
import shutil
import struct
import subprocess
import tempfile
import time
import zlib
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable, Iterable, Mapping, NamedTuple, Sequence

from . import geo, launcher
from .errors import DefconError
from .models import Missile
from .places import CLOSED_SEAS, LANDS, SEAS, region_name
from .tape import DEFCON_AT, RECORDING, CinemaError, Clock, Recording, Tape
from .worldmap import is_land

CAMERAS: dict[str, str] = {
    "planet": "the whole earth, from far away",
    "orbit": "a continent, from space",
    "horizon": "over the edge of the earth, with the missiles above it",
    "city": "from close to the ground",
    "follow": "behind a missile",
    "pose": "wherever you put it",
    "director": "the game chooses",
}
LARGEST = (7680, 4320)                  # What the game accepts. 16 is the smallest side
TICKS_PER_SECOND = 10                   # The server's steps in a second of real time. One step is a tenth of a second of the match at speed 1, and two seconds at 20
LETTERS = "mbcs" if os.name == "nt" else "utf-8"         # Windows programs read files in the code page of the computer
SURVEY_STEP, SURVEY_FRAMES = 4, 1600      # Eight seconds of a match at full speed from one picture to the next, unless that makes too many
SURVEY_SIZE = (64, 36)
FORGIVEN = 0.8                          # Degrees between a hit and the city that it is counted for


# ---------------------------------------------------------------------------------------------------------------------
# Recordings


def archives() -> list[Path]:
    """Folders in which the game may have kept recordings, those that exist: DEFCON_REPLAYS, where the launcher has the matches of our own clients recorded, our studios,
    next to the game, and the user's own."""
    folders: list[Path] = []
    if os.environ.get("DEFCON_REPLAYS"):
        folders.append(Path(os.environ["DEFCON_REPLAYS"]))
    folders.append(launcher.home() / "replays")
    folders += sorted(launcher.home().glob("studio*/replays"))
    try:
        folders.append(game_folder() / "replays")
    except DefconError:
        pass
    if os.environ.get("APPDATA"):
        folders.append(Path(os.environ["APPDATA"]) / "Defcon Globe" / "replays")
    if os.name != "nt":                         # The Windows version under Wine
        prefix = Path(os.environ.get("WINEPREFIX") or Path.home() / ".wine")
        folders += sorted(prefix.glob("drive_c/users/*/AppData/Roaming/Defcon Globe/replays"))
    return [folder for folder in dict.fromkeys(folders) if folder.is_dir()]


def recordings(folders: Iterable[Path] | None = None) -> list[Recording]:
    """All recorded matches, the latest first. Files that cannot be read are left out."""
    found = []
    for folder in archives() if folders is None else folders:
        for file in folder.glob(f"*{RECORDING}"):
            try:
                found.append((file.stat().st_mtime, Recording.read(file)))
            except (CinemaError, OSError):
                pass
    return [recording for _, recording in sorted(found, key=lambda entry: -entry[0])]


def recording_of(names: Sequence[str], since: float, folders: Iterable[Path] | None = None) -> Recording | None:
    """The recording of the match that these players are in, if the game has written to it after `since` (seconds since 1970)."""
    for recording in recordings(folders):
        try:
            if recording.file.stat().st_mtime < since - 60:
                return None
        except OSError:
            continue
        if sorted(team.name for team in recording.teams) == sorted(names):
            return recording
    return None


# ---------------------------------------------------------------------------------------------------------------------
# The studio


def game_folder() -> Path:
    """The folder that has the game's "data" folder in it: DEFCON_DATA, or where the game is."""
    wanted = os.environ.get("DEFCON_DATA")
    if wanted:
        return Path(wanted).expanduser().resolve()
    game = launcher.find_game()
    near = launcher.data_near(game[-1]) if game else None
    if not near:
        raise CinemaError("I cannot find the folder of the game. Start this in the folder that Defcon.exe is in, or set DEFCON_DATA to it.")
    return Path(near)


def _settings(file: Path) -> list[str]:
    try:
        return file.read_text(encoding="latin-1").splitlines()
    except OSError:
        return []


def _names_setting(line: str, names: Iterable[str]) -> bool:
    return line.split("=", 1)[0].strip().lower() in {name.lower() for name in names}


def studio(folder: Path | None = None, sky: str | None = None, style: str | None = None, living: bool = True, settings: Mapping[str, object] | None = None,
           source: Path | None = None) -> Path:
    """Prepares a folder for `--data` and returns it. Nothing in the installation of the game is changed.

    `living`: pictures that programs take show the living earth: night and day, city lights, aurora. The game leaves it out of them as long as
    its defaults (data/prefs_default.txt) have a line EffectsLevel, so the copy has none. `sky`: the moment whose sun and stars the match begins under, such as
    1983.09.26.00.15 (year, month, day, hour and minute in universal time). `style`: one of data/styles, such as red. A folder with a preferences.txt
    is also where the game keeps its logs and recordings.
    """
    folder = folder or launcher.home() / "studio"
    source = source or game_folder()
    origin, data = source / "data", folder / "data"
    if not origin.is_dir():
        raise CinemaError(f"There is no data folder in {source}.")
    stamp = folder / "studio.json"
    now = {"source": str(origin), "changed": max((entry.stat().st_mtime for entry in origin.rglob("*") if entry.is_file()), default=0.0)}
    try:
        fresh = json.loads(stamp.read_text(encoding="utf-8")) == now and data.is_dir()
    except (OSError, ValueError):
        fresh = False
    if not fresh:
        shutil.rmtree(data, ignore_errors=True)
        silent = (origin / "sounds_nosound.txt").is_file()          # Sounds are half of the data, and nobody listens here
        left_out = {"sounds", "ambx"} if silent else set()
        shutil.copytree(origin, data, ignore=lambda where, names: left_out.intersection(names) if Path(where) == origin else ())
        if silent:
            shutil.copyfile(origin / "sounds_nosound.txt", data / "sounds.txt")
        original = source / "main.dat"                              # The map of the original game, for those who own it. A match has to be played again on its own map
        if original.is_file():
            shutil.copyfile(original, folder / "main.dat")
        stamp.write_text(json.dumps(now), encoding="utf-8")

    wishes: dict[str, object] = {"ScreenWindowed": 1, "ScreenWidth": 640, "ScreenHeight": 400}
    if sky:
        wishes["SkyDate"] = _sky(sky)
    if style:
        if not (data / "styles" / f"{style}.txt").is_file():
            known = ", ".join(sorted(file.stem for file in (data / "styles").glob("*.txt")))
            raise CinemaError(f"There is no style {style}. Styles: {known}.")
        wishes["InterfaceStyle"] = f"{style}.txt"
    wishes.update(settings or {})
    gone = [*wishes, *(["EffectsLevel"] if living and "EffectsLevel" not in wishes else [])]
    lines = [line for line in _settings(origin / "prefs_default.txt") if not _names_setting(line, gone)]
    text = [f"{name} = {value}" for name, value in wishes.items()]
    (data / "prefs_default.txt").write_text("\n".join([*lines, *text]) + "\n", encoding="latin-1")
    (folder / "preferences.txt").write_text("\n".join(text) + "\n", encoding="latin-1")
    return folder


def _sky(text: str) -> str:
    """A moment for the setting SkyDate. Accepts "1983-09-26 00:15" as well as "1983.09.26.00.15"."""
    numbers = re.findall(r"\d+", text)
    if not 3 <= len(numbers) <= 5:
        raise CinemaError(f'"{text}" is not a moment. Write year, month, day, hour and minute in universal time: 1983.09.26.00.15.')
    return ".".join([*numbers, "12", "00"][:5] if len(numbers) == 3 else [*numbers, "00"][:5])


# ---------------------------------------------------------------------------------------------------------------------
# Filming


@dataclass
class Take:
    """One shot of a film script. `at`: when, such as "tick 1094", "hit 1 +1.5" or "defcon 1". `of`: what it looks at, such as "hit 1" or "missile next",
    unless `lon` and `lat` say it. `camera`: azimuth (where the camera stands, seen from there: 180 is south of it), elevation, distance (in radii of the
    earth), height, roll, lens, eyes, speed, title, and to-azimuth and so on for where a moving camera ends."""

    kind: str
    at: str
    of: str = ""
    lon: float | None = None
    lat: float | None = None
    camera: dict[str, float | str] = field(default_factory=dict)
    seconds: float = 1.0
    seat: int | None = None             # Only what the radar of this team sees. None: everything

    def line(self) -> str:
        if self.kind not in CAMERAS:
            raise CinemaError(f"There is no camera {self.kind}. Cameras: {', '.join(CAMERAS)}.")
        parts = ["shot", self.kind, "at", self.at, "seconds", f"{self.seconds:g}"]
        parts += [self.of] if self.of else []
        if self.lon is not None and self.lat is not None:
            parts += ["lon", f"{self.lon:.3f}", "lat", f"{self.lat:.3f}"]
        for name, value in self.camera.items():
            parts += [name, _quoted(value) if isinstance(value, str) else f"{value:g}"]
        parts += [] if self.seat is None else ["eyes", str(self.seat)]
        return " ".join(parts)


def _quoted(text: str) -> str:
    """Words for a picture as one word of a script. The game has no way to write a quotation mark, and only plain letters look alike on every computer."""
    tidy = " ".join(text.replace('"', "'").split()).encode("ascii", "replace").decode("ascii")
    return f'"{tidy}"'


def _path(path: Path) -> str:
    """A path as one word of a script, as it is."""
    if '"' in str(path):
        raise CinemaError(f"The game cannot read a path with a quotation mark in it: {path}")
    return f'"{path}"'


def script(recording: Path, takes: Sequence[Take], output: Path, size: tuple[int, int], fps: int = 1, seed: int = 1) -> str:
    """The text of a film script."""
    width, height = size
    if not (16 <= width <= LARGEST[0] and 16 <= height <= LARGEST[1]):
        raise CinemaError(f"The game can draw pictures from 16x16 to {LARGEST[0]}x{LARGEST[1]}, not {width}x{height}.")
    head = [f"replay {_path(recording)}", f"output {_path(output)}", f"fps {fps}", f"seed {seed}", f"size {width} {height}", "quit 1"]
    return "\n".join([*head, *(take.line() for take in takes)]) + "\n"


def _write(file: Path, text: str) -> None:
    """A film script, in the letters in which the game reads the paths in it."""
    try:
        file.write_text(text, encoding=LETTERS)
    except UnicodeEncodeError as error:
        raise CinemaError(f'The game cannot read a path with "{error.object[error.start:error.end]}" in it. Take a folder whose name has only plain letters: --out for an '
                          "album, DEFCON_AI_HOME for the working files.") from error


def run_script(file: Path, data: Path, timeout: float = 1200.0) -> None:
    """Has the game shoot a film script. It opens a small window meanwhile. Raises a CinemaError with what the game said if it did not work."""
    game = launcher.find_game()
    if not game:
        raise CinemaError(f"I cannot find the game itself ({launcher.GAME}). Start this in its folder, or set DEFCON_GAME to where it is.")
    wine = len(game) > 1 and game[-1].lower().endswith(".exe")          # The paths in the script need nothing: the game finds them there, too
    environment = {**(launcher.wine_environment() if wine else os.environ), "DEFCON_FILM": str(file)}
    command = [*game, "--data", launcher.windows_path(str(data), game[0]) if wine else str(data)]
    with tempfile.TemporaryFile() as words:         # Not a pipe: the first program under Wine starts Wine's own services, which hold on to it, and we would wait for them
        try:
            subprocess.run(command, cwd=data, env=environment, stdin=subprocess.DEVNULL, stdout=words, stderr=subprocess.STDOUT, timeout=timeout)
        except subprocess.TimeoutExpired:
            raise CinemaError(f"The game did not finish the film within {timeout:.0f} seconds.") from None
        except OSError as error:
            raise CinemaError(f"Cannot start {game[0]}: {error.strerror or error}") from error
        words.seek(0)
        said = re.findall(r"DEFCON_(?:FILM|REPLAY): (.*)", words.read().decode("latin-1"))
    if said:
        raise CinemaError(f"The game cannot make the film: {said[-1].strip()}")


def film(recording: Path, takes: Sequence[Take], folder: Path, size: tuple[int, int], data: Path | None = None, timeout: float = 1200.0) -> list[Path]:
    """Shoots the takes, one picture each, and returns the files in the order of the takes. They are in `folder`, with the script and the game's notes.

    The takes are best in the order of the match: to go back, the game has to play it from the beginning.
    """
    if not takes:
        return []
    folder = folder.resolve()
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("frame_*.png"):
        old.unlink()
    file = folder / "script.txt"
    _write(file, script(recording.resolve(), takes, folder, size))
    run_script(file, data or studio(launcher.home() / "studio-film", living=False), timeout)
    found = sorted(folder.glob("frame_*.png"))
    lengths = [max(1, int(take.seconds + 0.5)) for take in takes]
    if len(found) != sum(lengths):
        raise CinemaError(f"The game made {len(found)} pictures instead of {sum(lengths)}. Its notes are in {folder}.")
    last, chosen = 0, []
    for length in lengths:                      # A take of several seconds is one with a title, which takes a second to appear: the last picture counts
        last += length
        chosen.append(found[last - 1])
    return chosen


# ---------------------------------------------------------------------------------------------------------------------
# Standing somewhere, while the match goes on

EARTH_KM = geo.EARTH_RADIUS_M / 1000
HEIGHTS = {"low": 100.0, "aircraft": 250.0, "high": 650.0, "satellite": 2000.0, "space": 10000.0}         # Kilometres
LENS = 895 / 720                        # The camera "city": how far away a picture is that is 1 high, so 43.8 degrees from top to bottom. Measured, to the pixel
WRITTEN_EVERY = 30.0                    # Real seconds. So often the game writes the recording of a running match anew
PLAIN = {"RecordMatches": 0, "EffectsLevel": 1, "RenderCountryNames": 1}       # For somebody who reads the picture: lands with their names, explosions that hide nothing
_Vector = tuple[float, float, float]


def _vector(lon: float, lat: float, far: float = 1.0) -> _Vector:
    a, b = math.radians(lon), math.radians(lat)
    return far * math.cos(b) * math.cos(a), far * math.cos(b) * math.sin(a), far * math.sin(b)


def _dot(a: _Vector, b: _Vector) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


@dataclass(frozen=True)
class Vantage:
    """Where somebody stands and which way he looks: over a place, so many kilometres high, in a direction (0 is north, 90 east), and so many degrees `down` from
    the horizontal, where 90 is straight down. It cannot look higher than the horizon, which is in the middle of the picture then."""

    lon: float
    lat: float
    km: float = HEIGHTS["aircraft"]
    heading: float = 0.0
    down: float = 90.0
    place: str = ""                     # What it stands over, in the words of whoever has chosen it
    goal: tuple[str, float, float] | None = None        # What it looks at, for the description

    @classmethod
    def over(cls, lon: float, lat: float, km: float = HEIGHTS["space"]) -> "Vantage":
        """Straight down, north is up."""
        return cls(lon, lat, km)

    @classmethod
    def pole(cls, lon: float, south: bool = False, km: float = HEIGHTS["space"]) -> "Vantage":
        """From above a pole, with the lands of this longitude at the bottom: the only place from which one sees who fires at whom across the Arctic."""
        return cls(lon, -90.0 if south else 90.0, km, 180.0 if south else 0.0)

    @classmethod
    def towards(cls, lon: float, lat: float, to_lon: float, to_lat: float, km: float = HEIGHTS["aircraft"]) -> "Vantage":
        """From one place in the direction of another. What is near enough is in the middle of the picture. Behind the horizon nothing can be seen: what lies there is
        where the missiles come up."""
        start = cls(lon, lat, km, geo.bearing(lon, lat, to_lon, to_lat), goal=("", to_lon, to_lat))
        arc = geo.distance(lon, lat, to_lon, to_lat)
        return replace(start, down=max(start.horizon + 4.0, start._down_to(arc)) if arc < start.horizon else start.horizon + 4.0)

    @classmethod
    def out_to_sea(cls, lon: float, lat: float, km: float = HEIGHTS["aircraft"]) -> "Vantage":
        """From a coast to where the sea is widest."""
        water = [sum(not is_land(*geo.destination(lon, lat, way, arc)) for arc in range(1, 26)) for way in range(0, 360, 10)]
        best = max(range(36), key=lambda at: sum(water[(at + turn) % 36] for turn in range(-4, 5)))
        start = cls(lon, lat, km, best * 10.0)
        return replace(start, down=start.horizon + 4.0)

    @classmethod
    def behind(cls, lon: float, lat: float, metres: float, course: float) -> "Vantage":
        """Behind something that flies, and a little above it, looking where it flies. See `behind` for a missile of a match that goes on."""
        back = geo.destination(lon, lat, course + 180.0, 6.0)
        for above in range(200, 1000, 100):
            start = cls(*back, metres / 1000 + above, geo.bearing(*back, lon, lat))
            aim = start._down_to(6.0, metres / 1000)
            if start.horizon - aim < 12.0:      # It cannot look higher than the horizon, so it stands high enough to have both in the picture
                break
        return replace(start, down=max(start.horizon, (aim + start.horizon) / 2))

    def moved(self, right: float = 0.0, up: float = 0.0, closer: float = 1.0, ahead: float = 0.0) -> "Vantage":
        """The same camera turned (`right`, `up`, in degrees), nearer to the ground (`closer` 2 is half as high), or so many degrees of the earth further on."""
        lon, lat = geo.destination(self.lon, self.lat, self.heading, ahead)
        heading = (geo.bearing(lon, lat, self.lon, self.lat) + (180.0 if ahead > 0 else 0.0) if ahead else self.heading) + right
        km = max(20.0, min(40000.0, self.km / max(closer, 0.01)))
        there = Vantage(lon, lat, km, heading % 360.0, place="" if ahead else self.place)
        return replace(there, down=max(there.horizon, min(90.0, self.down - self.horizon + there.horizon - up if self.down < 90.0 or up else 90.0)))

    def step(self, words: str) -> "Vantage":
        """The same in words, as somebody would press the arrow keys: "right 30, closer", "back 5; up 10". Without a number a turn is 30 degrees, a step 5."""
        view = self
        found = re.findall(r"(left|right|up|down|closer|nearer|farther|further|higher|lower|forward|ahead|back)\s*(?:by\s*)?(\d+(?:\.\d+)?)?", words.lower())
        if not found:
            raise CinemaError(f'I do not know how to move the camera "{words}". {STEPS}')
        for way, number in found:
            much = float(number) if number else 0.0
            if way in ("left", "right"):
                view = view.moved(right=(much or 30.0) * (1 if way == "right" else -1))
            elif way in ("up", "down"):
                view = view.moved(up=(much or 10.0) * (1 if way == "up" else -1))
            elif way in ("closer", "nearer", "lower"):
                view = view.moved(closer=max(1.0, much) if much else 2.0)
            elif way in ("farther", "further", "higher"):
                view = view.moved(closer=1 / (max(1.0, much) if much else 2.0))
            else:
                view = view.moved(ahead=(much or 5.0) * (-1 if way == "back" else 1))
        return view

    @property
    def horizon(self) -> float:
        """How many degrees below the horizontal the edge of the earth is, which is as many as it is away."""
        return math.degrees(math.acos(1 / (1 + max(self.km, 1.0) / EARTH_KM)))

    def _down_to(self, arc: float, km: float = 0.0) -> float:
        """How many degrees below the horizontal something is that is `arc` degrees away and `km` high."""
        there, angle = 1 + km / EARTH_KM, math.radians(arc)
        return math.degrees(math.atan2(1 + self.km / EARTH_KM - there * math.cos(angle), there * math.sin(angle)))

    def _aim(self) -> tuple[float, float, float, float, float]:
        """The same for the film camera: longitude and latitude of the middle of the picture, and from there the direction in which the camera stands, how many degrees
        above the horizon, and how far away in radii of the earth."""
        high = 1 + max(self.km, 1.0) / EARTH_KM
        steep = math.radians(90.0 - max(self.horizon + 0.05, min(90.0, self.down)))                 # From the straight down
        arc = math.asin(min(1.0, high * math.sin(steep))) - steep
        lat = max(-89.9, min(89.9, self.lat))                                                       # At a pole itself no direction means anything
        lon, lat2 = geo.destination(self.lon, lat, self.heading, math.degrees(arc))
        back = geo.bearing(lon, lat2, self.lon, lat) if arc > 1e-4 else self.heading + 180.0
        far = math.sin(arc) / math.sin(steep) if arc > 1e-4 else high - 1
        return lon, lat2, back % 360.0, math.degrees(math.pi / 2 - steep - arc), far

    def take(self, tick: int, seat: int | None = None) -> Take:
        """The shot for a film script. `seat`: with the eyes of this team."""
        lon, lat, azimuth, elevation, distance = self._aim()
        return Take("city", f"tick {tick}", lon=lon, lat=lat, seat=seat,
                    camera={"azimuth": azimuth, "elevation": max(0.0, elevation), "distance": distance, "speed": 0.001})

    def sees(self, lon: float, lat: float, metres: float = 0.0, wide: float = 16 / 9) -> tuple[float, float] | None:
        """Where in the picture something is: from the left and from the top, as parts of its width and of its height. None: it is outside, or the earth is before it."""
        to_lon, to_lat, azimuth, elevation, distance = self._aim()
        up, a, e = _vector(to_lon, to_lat), math.radians(azimuth), math.radians(elevation)
        east = -math.sin(math.radians(to_lon)), math.cos(math.radians(to_lon)), 0.0
        north = up[1] * east[2] - up[2] * east[1], up[2] * east[0] - up[0] * east[2], up[0] * east[1] - up[1] * east[0]
        back = tuple(math.cos(a) * n + math.sin(a) * o for n, o in zip(north, east))                # Level, from what it looks at to below the camera
        away = tuple(math.cos(e) * b + math.sin(e) * u for b, u in zip(back, up))
        camera = tuple(u + distance * w for u, w in zip(up, away))
        thing = _vector(lon, lat, 1 + metres / geo.EARTH_RADIUS_M)
        way = tuple(t - c for t, c in zip(thing, camera))
        right = tuple(math.sin(a) * n - math.cos(a) * o for n, o in zip(north, east))
        top = tuple(math.cos(e) * u - math.sin(e) * b for b, u in zip(back, up))
        deep = -sum(x * y for x, y in zip(way, away))
        if deep <= 0:
            return None
        nearest_to_centre = max(0.0, min(1.0, -sum(c * w for c, w in zip(camera, way)) / sum(w * w for w in way)))
        if sum((c + nearest_to_centre * w) ** 2 for c, w in zip(camera, way)) < 0.998:              # The line of sight goes through the earth
            return None
        x = 0.5 + LENS * sum(r * w for r, w in zip(right, way)) / deep / wide
        y = 0.5 - LENS * sum(t * w for t, w in zip(top, way)) / deep
        return (x, y) if 0 <= x <= 1 and 0 <= y <= 1 else None

    def says(self) -> str:
        """Where it stands and where it looks, in words."""
        if abs(self.lat) > 88.0:
            where = f"above the {'North' if self.lat > 0 else 'South'} Pole"
        else:
            where = f"above {_called(self.place) or whereabouts(self.lon, self.lat)}"
        look = "looking straight down" if self.down > 85.0 else f"looking {COMPASS_WORDS[geo.compass(self.heading)]}"
        if self.goal and self.goal[0] and self.down <= 85.0:
            name, lon, lat = self.goal
            away = geo.distance(self.lon, self.lat, lon, lat)
            look += f" towards {_called(name)}" + (f", which is {away - self.horizon:.0f} degrees behind the horizon" if away > self.horizon + 1 else "")
        return f"{self.km:,.0f} km {where}, {look}"


COMPASS_WORDS = {"N": "north", "NNE": "north-north-east", "NE": "north-east", "ENE": "east-north-east", "E": "east", "ESE": "east-south-east", "SE": "south-east",
                 "SSE": "south-south-east", "S": "south", "SSW": "south-south-west", "SW": "south-west", "WSW": "west-south-west", "W": "west", "WNW": "west-north-west",
                 "NW": "north-west", "NNW": "north-north-west"}
WAYS = {word.replace("-", ""): 22.5 * at for at, word in enumerate(COMPASS_WORDS.values())}
STEPS = 'Say for example "right 30", "left", "up 10", "down", "closer", "farther", "forward 5" or "back", also several at once.'
VIEWS = ('Say where to stand and what to look at: stand "Paris" and at "New York", at "west" or at "sea". Stand "pole" is above the North Pole. Without a place to stand '
         f'the camera looks straight down at what you name. Heights: {", ".join(HEIGHTS)}, or a number of kilometres.')


def vantage(find: Callable[[str], tuple[str, float, float]], at: str = "", stand: str = "", height: str | float | None = None) -> Vantage:
    """A view in the words of somebody who plays. `stand`: a place by its name, "pole" or "south pole". `at`: a place, a direction such as "west", "sea" for where the sea
    is widest, or "down". `height`: a word of HEIGHTS, or kilometres. `find` knows the name and the position of a place, as `Resolver.place` does."""
    at, stand = " ".join(at.split()), " ".join(stand.split())
    km = None if height in (None, "") else _kilometres(height)
    if not stand and not at:
        raise CinemaError(VIEWS)
    pole = re.fullmatch(r"(?:the |above the |over the )?(?:(north|south)\w* )?pole", stand.lower())
    if pole:
        lon = find(at)[1] if at and at.lower() != "down" else 0.0
        return Vantage.pole(lon, pole[1] == "south", km or HEIGHTS["space"])
    if not stand:
        name, lon, lat = find(at)
        return replace(Vantage.over(lon, lat, km or HEIGHTS["satellite"]), place=name)
    name, lon, lat = find(stand)
    way = re.sub(r"[^a-z]", "", re.sub(r"^(to )?(the )?", "", at.lower()))
    if way in ("", "down", "straightdown", "below"):
        return replace(Vantage.over(lon, lat, km or HEIGHTS["satellite"]), place=name)
    km = km or HEIGHTS["aircraft"]
    if way in ("sea", "opensea", "outtosea", "ocean"):
        return replace(Vantage.out_to_sea(lon, lat, km), place=name)
    if way in WAYS:
        return replace(Vantage.towards(lon, lat, *geo.destination(lon, lat, WAYS[way], 60.0), km), place=name, goal=None)
    goal = find(at)
    if geo.distance(lon, lat, goal[1], goal[2]) < 0.3:
        return replace(Vantage.over(lon, lat, km), place=name)
    return replace(Vantage.towards(lon, lat, goal[1], goal[2], km), place=name, goal=goal)


def behind(missile: Missile, now: float) -> Callable[[float], Vantage]:
    """The place behind a missile that the board sees at the time `now`, for `glance`: its picture is some moments older, so the missile is put back on its way by as much."""
    def view(moment: float) -> Vantage:
        if missile.fraction is None or missile.impact_in is None or missile.heading is None:
            raise CinemaError("Of this missile nobody here knows enough to fly behind it.")
        half, done = geo.NUKE_SPEED / 2, min(0.999, missile.fraction)
        arc = missile.impact_in * half / (math.atan(1.0) - math.atan(done))         # The same arithmetic as geo.nuke_time_left
        passed = arc / half * math.atan(done) - (now - moment)
        if passed <= 0:
            raise CinemaError(f"This missile was fired {-passed:.0f} seconds of the match after the newest picture that can be had. Try again in a moment.")
        then = min(1.0, math.tan(passed * half / arc))
        lon, lat = geo.destination(missile.lon, missile.lat, missile.heading + 180.0, arc * (done - then))
        course = geo.bearing(lon, lat, missile.lon, missile.lat) if done - then > 0.001 else missile.heading
        metres = geo.altitude(arc, then)
        if missile.altitude and missile.altitude - geo.altitude(arc, done) > 100_000:           # A warhead that a MIRV has let go high up
            metres = missile.altitude
        return replace(Vantage.behind(lon, lat, metres, course), goal=("", *geo.destination(lon, lat, course, arc * (1.0 - then))))

    return view


def _kilometres(height: str | float) -> float:
    if isinstance(height, str) and height.strip().lower() in HEIGHTS:
        return HEIGHTS[height.strip().lower()]
    number = re.fullmatch(r"([\d.,]+)\s*(?:km|kilomet\w+)?", str(height).strip().lower())
    try:
        km = float(number[1].replace(",", "")) if number else 0.0
    except ValueError:
        km = 0.0
    if km <= 0:
        raise CinemaError(f'"{height}" is not a height. {VIEWS}')
    return max(20.0, min(40000.0, km))


class Glance(NamedTuple):
    image: bytes                        # PNG
    time: float                         # The moment of the match that it shows
    text: str                           # What it shows
    seconds: float                      # Real ones, what it took: all views of one call together


Named = tuple[str, float, float, float]                 # A name, a longitude, a latitude, and how much it matters
Wanted = Vantage | Callable[[float], Vantage]


def glance(recording: Path, seat: int | None, views: Sequence[Wanted], size: tuple[int, int] = (1280, 720), known: Iterable[Named] | None = None,
           wait: float = 8.0, data: Path | None = None, timeout: float = 180.0) -> list[Glance]:
    """Pictures of the newest moment that a recording holds, from wherever `views` stand, with the eyes of a team (`seat`, None: everything). Also of a match that is
    still being played: the game writes its recording anew every half minute of real time. If the next one is due within `wait` seconds, we wait for it. In a match that
    stands still the picture shows the present, otherwise a moment up to half a minute ago, and `time` says which. A view that depends on the moment, such as one behind
    a missile, is given as a function of the time.

    To get to that moment, the game has to play the match again from its beginning, without pictures: `glance_cost` says what that takes. Several views at once cost
    hardly more than one. `known`: what the text may name, the larger ones first. The cities of the world, if nothing is given."""
    if not views:
        return []
    began = time.monotonic()
    folder = Path(tempfile.mkdtemp(prefix="glance-", dir=_made(launcher.home())))
    try:
        copy, tick, moment = _newest(recording, folder, wait)
        data = data or studio(launcher.home() / f"studio-glance-{'all' if seat is None else seat}", living=False, settings=PLAIN)
        chosen = [view if isinstance(view, Vantage) else view(moment) for view in views]
        pictures = film(copy, [view.take(tick, seat) for view in chosen], folder, size, data, timeout)
        named = list(known) if known is not None else [(city.name, city.lon, city.lat, city.people) for city in cities(data)]
        images = [picture.read_bytes() for picture in pictures]
        took = time.monotonic() - began
        return [Glance(image, moment, describe(view, named, moment, seat, size), took) for view, image in zip(chosen, images)]
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def glance_cost(recording: Recording) -> float:
    """About how many seconds of a processor a glance takes. It does not go by the clock of the match but by the real time that has been played, ten steps a second, and by
    the number of sides: measured were 6 seconds for 4,500 steps with three sides, 17 for 7,500, and with six sides 11 for 3,700, 37 for 7,300 and 44 for 10,800."""
    return 1.0 + 0.0006 * max(0, recording.ticks - recording.start_tick) * max(2, len(recording.teams))


def _made(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _newest(recording: Path, folder: Path, wait: float) -> tuple[Path, int, float]:
    """A copy of a recording that may be written anew at any moment, its last tick, and which moment of the match that is."""
    try:
        written = recording.stat().st_mtime
        due = written + WRITTEN_EVERY - time.time()
        until = time.monotonic() + min(wait, due + 2.0) if 0 < due <= wait else 0.0
        while time.monotonic() < until and recording.stat().st_mtime == written:
            time.sleep(0.25)
    except OSError as error:
        raise CinemaError(f"There is no recording {recording}: {error.strerror or error}") from error
    for attempt in range(5):
        try:
            copy = Path(shutil.copyfile(recording, folder / f"match{RECORDING}"))
            head = Recording.read(copy)
            if head.ticks > head.start_tick:
                last = head.ticks - 1
                # While a match goes on, the head of its recording says how late it is. When it is over, that is the time of the end, and the recording may have gone on
                return copy, last, Clock.of(head, Tape.read(head)).time(last) if head.finished or not head.game_time else head.game_time
        except (OSError, CinemaError):                      # We came while the game was writing it
            if attempt == 4:
                raise
        time.sleep(0.3)
    raise CinemaError("The recording of this match is still empty. The game writes it every half minute.")


def describe(view: Vantage, known: Iterable[Named], moment: float, seat: int | None = None, size: tuple[int, int] = (1280, 720), most: int = 7) -> str:
    """What a picture shows: the moment, where the camera stands, and which of the known places are where in the picture. Of those close together only the largest."""
    seen: list[tuple[str, float, float, bool]] = []
    for name, lon, lat, _ in sorted(known, key=lambda thing: -thing[3]):
        at = view.sees(lon, lat, 0.0, size[0] / size[1])
        if at and all(math.hypot(at[0] - x, (at[1] - y) / 2) > 0.1 for _, x, y, _ in seen):
            seen.append((name, *at, view.down < 85 and geo.distance(view.lon, view.lat, lon, lat) > 0.8 * view.horizon))
            if len(seen) == most:
                break
    hours, rest = divmod(int(moment), 3600)
    text = f"{hours:02}:{rest // 60:02}:{rest % 60:02}, {'everything' if seat is None else 'what your own side sees'}, from {view.says()}."
    if not seen:
        return text + " No place with a name is in the picture."
    return text + " From left to right: " + ", ".join(f"{name} ({_part(x, y, far)})" for name, x, y, far in sorted(seen, key=lambda thing: thing[1])) + "."


def _part(x: float, y: float, far: bool) -> str:
    """A place in a picture in words. `far`: near the horizon."""
    side = "left" if x < 0.36 else "right" if x > 0.64 else "middle"
    level = "at the horizon" if far else "top" if y < 0.36 else "bottom" if y > 0.64 else ""
    return f"{side} at the horizon" if far else side if not level else level if side == "middle" else f"{level} {side}"


# ---------------------------------------------------------------------------------------------------------------------
# What happened in a recorded match


class Deed(NamedTuple):
    """Something that happened. `what`: launch, impact (of a missile, on anything), hit (of a city), shotdown (a missile), sunk (a ship), downed (an aircraft), razed (a
    building) or defcon."""

    tick: int
    what: str
    lon: float
    lat: float
    value: float = 0.0                  # hit: how many people died. defcon: the new level
    by: str = ""                        # launch: silo, sub or bomber


_DEEDS = {("marker", "launch"): "launch", ("marker", "hit"): "hit", ("marker", "shotdown"): "shotdown", ("marker", "defcon"): "defcon",
          ("Object_nuke", "Detonate"): "impact", ("Blast", "KillSea"): "sunk", ("Blast", "KillAir"): "downed", ("Blast", "KillGround"): "razed"}
_LAUNCHERS = {"Object_silo": ("silo", 1.0), "Object_sub": ("sub", 6.0)}    # Who fires is noted beside the launch, so many degrees away: a silo on the spot, a submarine in the
                                                                           # middle of its fleet
SHOOTERS = {"silo": "a silo in {}", "sub": "a submarine in {}", "bomber": "a bomber over {}"}


@dataclass
class War:
    """All of a recorded match, as a survey finds it."""

    recording: Recording
    deeds: list[Deed]
    step: int = 1                       # The ticks of the deeds are right to so many
    tape: Tape = field(default_factory=Tape)

    def of(self, *kinds: str) -> list[Deed]:
        return [deed for deed in self.deeds if deed.what in kinds]

    def clock(self) -> Clock:
        """Ticks and game time. The tape of the recording knows them. Without one the beginning, the DEFCON steps and the end have to do."""
        if self.tape.speeds:
            return Clock.of(self.recording, self.tape)
        known = [(deed.tick, DEFCON_AT[int(deed.value)]) for deed in self.of("defcon") if int(deed.value) in DEFCON_AT]
        return Clock([*known, *Clock.of(self.recording).known])

    def fullest(self) -> tuple[int, int]:
        """The tick at which most missiles are in the air, and about how many: those that were launched and have not come down yet."""
        best, now, when = 0, 0, self.recording.start_tick
        for deed in self.deeds:
            now += 1 if deed.what == "launch" else -1 if deed.what in ("impact", "shotdown") else 0
            if now > best:
                best, when = now, deed.tick
        return when, best


def survey(recording: Recording, folder: Path, data: Path | None = None, step: int | None = None) -> War:
    """Lets a tiny film run through the whole match and reads the game's list of what was to be heard in it: every launch, every hit and what it cost. `step`: so many ticks
    go by from one picture to the next, and so far the times of the deeds may be off."""
    length = max(1, recording.ticks - recording.start_tick)
    step = step or max(SURVEY_STEP, math.ceil(length / SURVEY_FRAMES))
    nowhere = {"distance": 0.02, "elevation": 80.0}         # Straight down on the empty South Pacific, where there is least to draw
    take = Take("city", "tick 0", lon=-140.0, lat=-50.0, camera={"speed": step * 10 / TICKS_PER_SECOND, **nowhere}, seconds=math.ceil(length / step) / 10)
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("frame_*.png"):
        old.unlink()
    file = folder / "survey.txt"
    _write(file, script(recording.file.resolve(), [take], folder.resolve(), SURVEY_SIZE, fps=10))
    run_script(file, data or studio(launcher.home() / "studio-film", living=False))
    try:
        rows = list(csv.DictReader((folder / "sounds.csv").read_text(encoding="latin-1").splitlines()))
        began = re.search(r"match at tick (\d+)", (folder / "film.txt").read_text(encoding="latin-1"))
    except OSError as error:
        raise CinemaError(f"The game left no notes about the film in {folder}: {error.strerror or error}") from error
    for picture in folder.glob("frame_*.png"):
        picture.unlink()
    return War(recording, _deeds(rows, int(began[1]) if began else recording.start_tick, step), step, Tape.read(recording))


def _deeds(rows: Iterable[Mapping[str, str]], first: int, step: int) -> list[Deed]:
    """The rows of sounds.csv that matter. What is in a picture happened since the one before it, so half a step is taken off."""
    rows = list(rows)
    found: list[Deed] = []
    fires: dict[str, list[tuple[str, float, float]]] = {}
    for row in rows:
        if row.get("event") == "LaunchNuke" and row.get("type") in _LAUNCHERS:
            fires.setdefault(row["frame"], []).append((row["type"], *_spot(row)))
    for row in rows:
        what = _DEEDS.get((row.get("type") or "", row.get("event") or ""))
        if what:
            tick, (lon, lat) = first + (int(row["frame"]) - 1) * step - step // 2, _spot(row)
            found.append(Deed(max(first, tick), what, lon, lat, float(row.get("value") or 0.0), _launcher(fires.get(row["frame"], []), lon, lat) if what == "launch" else ""))
    return sorted(set(found) if step > 1 else found, key=lambda deed: deed.tick)


def _spot(row: Mapping[str, str]) -> tuple[float, float]:
    return float(row.get("longitude") or 0.0), float(row.get("latitude") or 0.0)


def _launcher(fires: Iterable[tuple[str, float, float]], lon: float, lat: float) -> str:
    """What has launched a missile here. The game notes silos and submarines that fire, so whatever neither of them has launched came from a bomber."""
    near = {_LAUNCHERS[type][0] for type, x, y in fires if geo.distance(x, y, lon, lat) <= _LAUNCHERS[type][1]}
    return next((kind for kind in ("silo", "sub") if kind in near), "bomber")


# ---------------------------------------------------------------------------------------------------------------------
# Names


WITH_ARTICLE = ("Alps", "Balkans", "Baltic states", "Canadian Prairies", "Caucasus", "Guianas", "Himalayas", "Levant", "Low Countries", "Moscow region", "Philippines",
                "Russian Far East", "Sahara", "Urals", "Volga", "Yukon")


class Place(NamedTuple):
    name: str
    country: str
    lon: float
    lat: float
    people: int
    capital: bool


def cities(folder: Path) -> list[Place]:
    """The cities of the game's own map (data/earth/free/cities.txt), which is cut into columns."""
    found = []
    try:
        lines = (folder / "data" / "earth" / "free" / "cities.txt").read_text(encoding="latin-1").splitlines()
    except OSError:
        return []
    for line in lines:
        numbers = line[81:].split()
        if len(numbers) >= 4:
            found.append(Place(line[:41].strip(), line[41:81].strip(), float(numbers[0]), float(numbers[1]), int(numbers[2]), numbers[3] == "1"))
    return found


class Lands:
    """Which territory a place belongs to, by the game's own maps of the six (data/earth/europe.bmp and the others). Knows nothing where they are missing."""

    FILES = {"north_america": "northamerica", "south_america": "southamerica", "europe": "europe", "russia": "russia", "south_asia": "southasia", "africa": "africa"}
    FAINT = 40                          # The maps fade out at the edges

    def __init__(self, folder: Path) -> None:
        self.maps: dict[str, tuple[bytes, int, int, int]] = {}
        for name, file in self.FILES.items():
            try:
                data = (folder / "data" / "earth" / f"{file}.bmp").read_bytes()
                start, (width, height), depth = struct.unpack("<I", data[10:14])[0], struct.unpack("<ii", data[18:26]), struct.unpack("<H", data[28:30])[0]
            except (OSError, struct.error):
                continue
            if data[:2] == b"BM" and depth == 24 and width > 0 and height > 0 and len(data) >= start + (width * 3 + 3) // 4 * 4 * height:
                self.maps[name] = data, start, width, height

    def of(self, lon: float, lat: float) -> str:
        """The territory, as `status` names it, or nothing. The maps reach from pole to pole and ten degrees beyond, south at the bottom."""
        found = {}
        for name, (data, start, width, height) in self.maps.items():
            x, y = int((lon + 180) * width / 360) % width, min(height - 1, max(0, int((lat + 100) * height / 200)))
            found[name] = data[start + y * ((width * 3 + 3) // 4 * 4) + x * 3]
        best = max(found, key=lambda name: found[name], default="")
        return best if best and found[best] > self.FAINT else ""


def nearest(places: Sequence[Place], lon: float, lat: float, within: float = FORGIVEN) -> Place | None:
    """The largest city that a hit at this position can have been meant for."""
    near = [place for place in places if abs(place.lat - lat) < within and geo.distance(lon, lat, place.lon, place.lat) < within]
    return max(near, key=lambda place: place.people, default=None)


def whereabouts(lon: float, lat: float, of: str | None = None) -> str:
    """The region as it stands in a sentence: the North Sea, the Alps, the waters off Japan, Germany. `of`: what is there, as for `places.region_name`."""
    return _in_a_sentence(region_name(lon, lat, of))


def _in_a_sentence(name: str) -> str:
    if name.startswith("Waters"):
        return f"the w{name[1:]}"
    return f"the {name}" if name in WITH_ARTICLE or name.startswith("US ") or all(name != land.name for land in LANDS) and name not in ("Baffin Bay", "Hudson Bay") else name


def _called(name: str) -> str:
    """A name that somebody has given, in a sentence: a region may need an article, a city never does."""
    return _in_a_sentence(name) if any(name == region.name for region in (*SEAS, *CLOSED_SEAS, *LANDS)) else name


def slug(text: str) -> str:
    """A text as part of a file name."""
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:48] or "picture"


def face(points: Sequence[tuple[float, float]], reach: float = 65.0) -> tuple[float, float]:
    """The side of the globe that shows most of the points: its middle. Not too close to a pole, where the globe is hard to recognise."""
    if not points:
        return 0.0, 30.0

    def seen_from(centre: tuple[float, float]) -> list[tuple[float, float]]:
        return [point for point in points if geo.distance(centre[0], centre[1], point[0], point[1]) < reach]

    best = max(((float(lon), float(lat)) for lat in (-20, 0, 20, 40, 60) for lon in range(-180, 180, 20)), key=lambda centre: len(seen_from(centre)))
    lon, lat = geo.middle(seen_from(best) or [best])
    return lon, max(-50.0, min(65.0, lat))


# ---------------------------------------------------------------------------------------------------------------------
# Looking at a picture without eyes


def pixels(data: bytes) -> tuple[int, int, int, bytes]:
    """Width, height, bytes per pixel and the bytes of a PNG with 8 bits per colour, which is what the game writes. Slow, so meant for small pictures."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise CinemaError("This is not a PNG file.")
    width, height, depth, colours, _, _, interlaced = struct.unpack(">IIBBBBB", data[16:29])
    channels = {2: 3, 6: 4}.get(colours, 0)
    if depth != 8 or not channels or interlaced:
        raise CinemaError("This kind of PNG file is not known here.")
    packed, at = [], 8
    while at < len(data):
        length = struct.unpack_from(">I", data, at)[0]
        if data[at + 4:at + 8] == b"IDAT":
            packed.append(data[at + 8:at + 8 + length])
        at += 12 + length
    raw = zlib.decompress(b"".join(packed))
    stride = width * channels
    above, lines = bytearray(stride), []
    for row in range(height):
        start = row * (stride + 1)
        how, line = raw[start], bytearray(raw[start + 1:start + 1 + stride])
        if how == 1:
            for i in range(channels, stride):
                line[i] = line[i] + line[i - channels] & 255
        elif how == 2:
            for i in range(stride):
                line[i] = line[i] + above[i] & 255
        elif how == 3:
            for i in range(stride):
                line[i] = line[i] + ((line[i - channels] if i >= channels else 0) + above[i] >> 1) & 255
        elif how == 4:
            for i in range(stride):
                left, corner = (line[i - channels], above[i - channels]) if i >= channels else (0, 0)
                up = above[i]
                guess = left + up - corner
                a, b, c = abs(guess - left), abs(guess - up), abs(guess - corner)
                line[i] = line[i] + (left if a <= b and a <= c else up if b <= c else corner) & 255
        lines.append(bytes(line))
        above = line
    return width, height, channels, b"".join(lines)


def interest(data: bytes, cells: int = 16, fire: bool = False) -> float:
    """How much there is to see in a picture, from 0 (nothing) to about 1. The sea, the coastlines and the night are blue and always there, so what counts
    is fire, light and the colours of the units, and over how much of the picture they are spread. `fire`: only what glows counts."""
    width, height, channels, body = pixels(data)
    seen: set[tuple[int, int]] = set()
    loud = 0
    for y in range(0, height, 2):
        row = y * width * channels
        for x in range(0, width, 2):
            red, green, blue = body[row + x * channels:row + x * channels + 3]
            warm = red > 110 and red > blue * 1.6 and red > green * 1.25
            if warm if fire else max(red, green, blue) > 96 and (red > blue * 1.15 or green > blue * 1.15 or min(red, green, blue) > 200):
                loud += 1
                seen.add((x * cells // width, y * cells // height))
    share = loud / max(1, (width // 2) * (height // 2))
    return round(0.7 * len(seen) / (cells * cells) + 0.3 * min(1.0, share * 8), 4)
