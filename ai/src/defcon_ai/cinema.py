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
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Mapping, NamedTuple, Sequence

from . import geo, launcher
from .errors import DefconError
from .places import LANDS, region_name
from .tape import DEFCON_AT, RECORDING, CinemaError, Clock, Recording, Tape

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
    """Folders in which the game may have kept recordings, those that exist: DEFCON_REPLAYS, our studios, next to the game, and the user's own."""
    folders: list[Path] = []
    if os.environ.get("DEFCON_REPLAYS"):
        folders.append(Path(os.environ["DEFCON_REPLAYS"]))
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

    def line(self) -> str:
        if self.kind not in CAMERAS:
            raise CinemaError(f"There is no camera {self.kind}. Cameras: {', '.join(CAMERAS)}.")
        parts = ["shot", self.kind, "at", self.at, "seconds", f"{self.seconds:g}"]
        parts += [self.of] if self.of else []
        if self.lon is not None and self.lat is not None:
            parts += ["lon", f"{self.lon:.3f}", "lat", f"{self.lat:.3f}"]
        for name, value in self.camera.items():
            parts += [name, _quoted(value) if isinstance(value, str) else f"{value:g}"]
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
    try:
        done = subprocess.run(command, cwd=data, env=environment, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise CinemaError(f"The game did not finish the film within {timeout:.0f} seconds.") from None
    except OSError as error:
        raise CinemaError(f"Cannot start {game[0]}: {error.strerror or error}") from error
    said = re.findall(r"DEFCON_(?:FILM|REPLAY): (.*)", done.stdout.decode("latin-1"))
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
    name = region_name(lon, lat, of)
    if name.startswith("Waters"):
        return f"the w{name[1:]}"
    return f"the {name}" if name in WITH_ARTICLE or name.startswith("US ") or all(name != land.name for land in LANDS) and name not in ("Baffin Bay", "Hudson Bay") else name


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
