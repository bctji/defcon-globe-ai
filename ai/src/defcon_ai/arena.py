"""The `defcon-arena` command: plays many real matches, several at a time, and tells how good a player is.

    defcon-arena play --matches 30                          the built-in rules against two computer players, from all six territories in turn
    defcon-arena play --ai 1 --matches 30 --pilot old=autopilot@../older --pilot new=autopilot
                                                            two versions of this package in the same matches, with their territories swapped in turn
    defcon-arena play --apart --matches 60 --pilot calm=autopilot:fierceness=0 --pilot wild=autopilot:fierceness=1
                                                            two players in matches of their own, on the same deals
    defcon-arena play --like before.jsonl --out after.jsonl the matches of an earlier file once more, with the player as it is now
    defcon-arena summary before.jsonl after.jsonl           the tables, and the difference between the two

Every match runs on headless game clients of its own, which are started and stopped here, and leaves one JSON line in the results file. The folder
of the same name next to it keeps the plan, the code that played and what every pilot said.

Pilots. Whoever plays is a program of its own. It gets a game client that has a seat in a match which has just begun, plays until the match is over,
and ends. It finds the address of the client in the environment (DEFCON_API), or in its command line, where {api} stands for it. So `defcon autopilot`
is a pilot, and `defcon-player --api {api} --no-start` is one, too. Built in are `autopilot` (all rules), `reflexes` (only what happens by itself while a
model thinks), `idle`, which takes the seat and does nothing, the floor of the scale, and `computer`: the game's own player in our seat, on the same deals.

Deals. Chance decides which territories the computer players get, where they build and when they strike. The game takes its random numbers from the
second in which everybody was ready, and only from the last eight bits of it. So there are 256 deals, and matches that begin in the same of those 256
seconds get the same one. The arena begins every match in the second that its plan says: players are compared on the same deals, and none comes twice
by accident.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import contextlib
import gzip
import hashlib
import itertools
import json
import math
import os
import random
import re
import shlex
import shutil
import signal
import statistics
import subprocess
import sys
import threading
import time
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, NoReturn, Sequence, TextIO, TypedDict

from . import __version__, geo, launcher, session
from .client import GameClient
from .errors import ApiError, DefconError, NotReachable
from .models import SPEEDS, TERRITORY_NAMES
from .report import clock, plural
from .tooling import ToolFailure

DEALS = 256                         # The game keeps eight bits of the second in which a player is ready
FIRST_PORT = 5200
MATCH_PORTS = 1000                  # The match that a client hosts gets the port of its API and so many more, far from the usual one, where somebody may be playing
MOST_AT_ONCE = 32
PREPARATION = (5.0, 3.0)            # Real seconds from starting the clients of a match until everybody can be ready: for one seat, and for every further one
LOOK_EVERY = 0.5                    # Real seconds between two looks at a match
USUAL_SPEED = 20
WORTH_A_WAIT = 120.0                # Real seconds that a place may stay empty so that all pilots play a deal at about the same time
MANNERS = 10.0                      # How long a pilot may take to end when its match is over
SILO_REACH = 30.0                   # Degrees within which a silo defends
SETTINGS: dict[str, tuple[str, ...]] = {"autopilot": ("fierceness", "seed", "habits", "doctrine"), "reflexes": (), "idle": (), "computer": ()}
MISSILES = ("silo", "sub", "airbase", "carrier", "bomber")
EXTRA = {"sub": "mirv", "silo": "doomsday"}                 # States with a stock of their own, which the game leaves out when it counts missiles
ENDINGS = ("finished", "game limit", "real limit")          # Matches that count. The others were broken off by an accident
_WINDOWS = os.name == "nt"

Result = dict[str, Any]


class Interrupted(Exception):
    """Somebody wants the arena to stop."""


# ---------------------------------------------------------------------------------------------------------------------
# Who plays


@dataclass(frozen=True)
class Pilot:
    """Written as [NAME=]KIND[:SETTING=VALUE,...][@FOLDER] for those that are built in, and as [NAME=]run:COMMAND LINE for any other program.

    The autopilot takes `fierceness`, `seed`, and every order of a doctrine by its name (autopilot:release=when_attacked,first=t1+t2), or all of them from a
    file (autopilot:doctrine=calm.json). FOLDER holds another version of this package, for example a git worktree of an older commit.
    """

    name: str
    kind: str
    settings: dict[str, Any] = field(default_factory=dict)
    folder: str = ""
    command: str = ""
    code: str = ""                  # Which version of the package it was, see `keep_code`

    @classmethod
    def parse(cls, text: str) -> "Pilot":
        name, rest = "", text.strip()
        named = re.fullmatch(r"([\w .+-]+)=(.*)", rest, re.DOTALL)
        if named:
            name, rest = named[1].strip(), named[2].strip()
        if rest.startswith("run:"):
            command = rest.removeprefix("run:").strip()
            if not command:
                raise ToolFailure(f'"{text}" names no program. For example: --pilot "claude=run:defcon-player --api {{api}} --no-start"')
            return cls(name or re.split(r"[\\/]", command.split()[0])[-1], "run", command=command)
        rest, _, folder = rest.partition("@")
        kind, _, words = rest.partition(":")
        if kind not in SETTINGS:
            raise ToolFailure(f'There is no pilot "{kind}". Pilots: {", ".join(SETTINGS)}, or run:COMMAND LINE for a program of your own.')
        return cls(name or rest, kind, cls._settings(kind, dict([part.strip() for part in word.partition("=")[::2]] for word in filter(None, words.split(",")))), folder)

    @staticmethod
    def _settings(kind: str, words: dict[str, str]) -> dict[str, Any]:
        from .doctrine import LISTS, WORDS, Doctrine

        settings: dict[str, Any] = {}
        orders: dict[str, Any] = {}
        for key, value in words.items():
            if kind == "autopilot" and (key in WORDS or key in LISTS):
                orders[key] = value.split("+") if key in LISTS else value
            elif key not in SETTINGS[kind]:
                known = [*SETTINGS[kind], *WORDS, *LISTS] if kind == "autopilot" else []
                raise ToolFailure(f'The pilot {kind} has no setting "{key}".' + (f" Settings: {', '.join(known)}." if known else ""))
            elif key != "doctrine":
                try:
                    settings[key] = float(value) if key == "fierceness" else int(value)
                except ValueError:
                    raise ToolFailure(f"{key}={value} is not a number.") from None
        if orders or kind == "autopilot" and "doctrine" in words:       # As `defcon autopilot` reads the same words: an order more leaves the others as they are
            usual = Doctrine.load(words["doctrine"]) if "doctrine" in words else Doctrine.of_fierceness(settings.get("fierceness", 0.5))
            settings["doctrine"] = usual.changed(orders).to_dict()
        return settings

    def start(self, address: str, territory: str, deal: int, store: Path, log: TextIO) -> subprocess.Popen[bytes]:
        """Starts the program for a seat. The built-in pilots play with the code that was put into the store when the arena began."""
        environment = {**os.environ, "DEFCON_API": address, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1", launcher.KEEPER: str(os.getpid())}
        words: str | list[str]
        folder: str | None = None
        if self.kind == "run":
            text = self.command
            for key, value in {"api": address, "name": self.name, "territory": territory, "deal": str(deal)}.items():
                text = text.replace("{" + key + "}", value)
            words = text if _WINDOWS else shlex.split(text)         # Windows takes the line as it is, so that paths keep their backslashes
        else:
            settings = {"seed": deal, **self.settings} if "seed" in SETTINGS[self.kind] else self.settings
            words = [*_this_arena(store), "pilot", self.kind, *(f"--{key}={json.dumps(value) if key == 'doctrine' else value}" for key, value in settings.items())]
            environment["PYTHONPATH"] = folder = str(store / self.code)
        return subprocess.Popen(words, cwd=folder, env=environment, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, **_apart())


# Runs a copy of this file inside whichever version of the package comes first on the path, also inside one that has no arena yet
_LOADER = """import importlib.util, sys
place = importlib.util.spec_from_file_location("defcon_ai.arena", sys.argv.pop(1))
arena = importlib.util.module_from_spec(place)
sys.modules[place.name] = arena
place.loader.exec_module(arena)
sys.exit(arena.main())"""


def _this_arena(store: Path) -> list[str]:
    return [sys.executable, "-c", _LOADER, str(store / "arena.py")]


class _Apart(TypedDict, total=False):
    creationflags: int
    start_new_session: bool


def _apart() -> _Apart:
    """Options for a program that Ctrl+C at our terminal must not reach, because we end it ourselves and in the right order."""
    return {"creationflags": 0x00000200 | 0x08000000} if _WINDOWS else {"start_new_session": True}      # New process group, no console window


def _file_names(players: Sequence[str]) -> list[str]:
    """What the files of the players of one match are called. Two names may differ only in what a file cannot have in its name, or only in capitals, which Windows takes for the same."""
    found: list[str] = []
    for player in players:
        plain = re.sub(r"[^\w+-]+", "_", player)
        name, number = plain, 2
        while name.casefold() in map(str.casefold, found):
            name, number = f"{plain}-{number}", number + 1
        found.append(name)
    return found


def _end(process: subprocess.Popen[bytes], patience: float = 5.0) -> None:
    """Ends a program with everything that it has started, also if it has gone itself and left that behind."""
    for gently in (True, False):
        if process.poll() is not None and not _has_company(process):
            return
        try:
            if _WINDOWS:
                process.terminate()
            else:
                os.killpg(process.pid, signal.SIGTERM if gently else signal.SIGKILL)
        except OSError:
            pass
        until = time.monotonic() + patience
        try:
            process.wait(patience)
        except subprocess.TimeoutExpired:
            pass
        while gently and _has_company(process) and time.monotonic() < until:       # A player may have something to write down before it goes
            time.sleep(0.05)


def _has_company(process: subprocess.Popen[bytes]) -> bool:
    """Whether something that this program has started still runs. Windows does not know that. Ask when the program has just ended: with nobody left in its group, its number is free
    for others."""
    if _WINDOWS:
        return False
    try:
        os.killpg(process.pid, 0)
        return True
    except OSError:
        return False


def _see_off(pid: int, patience: float = 5.0) -> None:
    """Waits until a client that was told to stop is gone, and helps if it hangs. On Windows the launcher has done what can be done with a number."""
    until = time.monotonic() + patience
    try:
        while not _WINDOWS and not os.waitpid(pid, os.WNOHANG)[0]:
            if time.monotonic() > until:
                os.kill(pid, signal.SIGKILL)
            time.sleep(0.05)
    except OSError:
        pass                                                # It was gone already


def package_in(folder: Path) -> Path:
    """Where the package is below a folder such as a worktree of this project."""
    for place in (folder, folder / "src", folder / "ai" / "src", folder / "tools" / "ai" / "src"):
        if (place / "defcon_ai" / "autopilot.py").is_file():
            return place
    raise ToolFailure(f"There is no version of defcon_ai in {folder}.")


def keep_code(source: Path, store: Path) -> str:
    """Copies the package into the store, so that it can be worked on while its matches run, and so that everybody can look up later what played.
    Returns the name of the copy: a hash of the files that the built-in pilots use."""
    files = sorted(path.relative_to(source) for path in (source / "defcon_ai").rglob("*") if path.is_file() and "__pycache__" not in path.parts)
    digest = hashlib.sha256()
    for file in files:
        if len(file.parts) == 2 and file.suffix == ".py" and file.name not in ("arena.py", "cli.py", "mcp_server.py"):
            digest.update(file.as_posix().encode() + b"\0" + (source / file).read_bytes() + b"\0")
    name = digest.hexdigest()[:8]
    if not (store / name).exists():
        for file in files:
            (store / name / file).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source / file, store / name / file)
    return name


# ---------------------------------------------------------------------------------------------------------------------
# Who plays when, and from where


@dataclass
class Match:
    """One match of a plan."""

    match: int
    deal: int
    seats: list[tuple[str, str]]    # Name of the pilot, and its territory. The first one hosts


def schedule(pilots: Sequence[str], matches: int, territories: Sequence[str], apart: bool = False, first: int = 0, at_once: int = 1) -> list[Match]:
    """Who plays when, and from where. Every pilot gets every territory equally often, or as nearly so as the number of matches allows.

    Together: groups of as many matches as there are pilots, in which they take turns on the same territories and the same deal, so that neither geography nor
    luck favours anybody. Apart: each pilot has the match to itself, and all of them play the same territory on the same deal.
    `first`: the second in which the first match may begin.
    """
    if not apart and len(pilots) > len(territories):
        raise ToolFailure(f"{len(pilots)} pilots need as many territories, and there are {len(territories)}.")
    groups: list[list[list[tuple[str, str]]]]
    if apart or len(pilots) == 1:
        groups = [[[(pilot, territory)] for pilot in pilots] for territory in territories]
    else:
        groups = [[list(zip(pilots, lands[turn:] + lands[:turn])) for turn in range(len(pilots))] for lands in _evenly(itertools.combinations(territories, len(pilots)))]
    count = math.ceil(matches / len(pilots))
    seconds = spread_seconds(count, first, max(1, at_once // len(pilots)))
    seats = [(seconds[index], seats) for index in range(count) for seats in groups[index % len(groups)]]
    return [Match(number, deal, people) for number, (deal, people) in enumerate(seats[:matches], 1)]


def _evenly(choices: Iterable[tuple[str, ...]]) -> Iterator[tuple[str, ...]]:
    """The same choices in an order in which every territory comes up early."""
    left, used = list(choices), Counter[str]()
    while left:
        choice = min(left, key=lambda lands: (max(used[land] for land in lands), sum(used[land] for land in lands)))
        left.remove(choice)
        used.update(choice)
        yield choice


def spread_seconds(count: int, first: int, at_once: int) -> list[int]:
    """The deals of `count` matches, all different as long as there are enough. The first ones follow each other at once, the others are spread over
    the 256 seconds, so that one of them is always near when a place becomes free."""
    deals = [(first + index) % DEALS for index in range(min(count, at_once, DEALS))]
    free = [deal for deal in range(DEALS) if deal not in deals]
    dice = random.Random(first)
    while len(deals) < count:
        left = min(count - len(deals), len(free))
        part = [free[index * len(free) // left] for index in range(left)]
        dice.shuffle(part)
        deals += part
        free = list(range(DEALS))
    return deals


def seconds_until(deal: int, now: float) -> float:
    """Real seconds until the next second begins in which a match gets this deal."""
    second = math.floor(now)
    return ((deal - second) % DEALS or DEALS) - (now - second)


# ---------------------------------------------------------------------------------------------------------------------
# What happened, seen from one seat


class Watcher:
    """Follows a match through the eyes of one seat, and keeps account of its weapons and its people.

    It is fed with the answers of the agent API as they are, so it can watch any pilot, and be tested without a game."""

    def __init__(self) -> None:
        self.team: int | None = None                        # Whose seat it is, if that is not the one of the client that we see it with
        self.status: dict[str, Any] = {}
        self.state: dict[str, Any] = {}
        self.last_seq = 0
        self.defcon1: float | None = None
        self.victory_timer: float | None = None
        self.finish: dict[str, Any] | None = None           # What the game said at the end
        self.timeline: list[dict[str, Any]] = []
        self.stock: dict[str, int] = {}                     # Missiles that we had when DEFCON 1 came
        self.extra: dict[str, int] = {}                     # The same for the states with a stock of their own, as counted last
        self.placed: Counter[str] = Counter()
        self.lost: Counter[str] = Counter()
        self.destroyed: Counter[str] = Counter()
        self.flown: dict[str, set[int]] = {"fighter": set(), "bomber": set()}
        self.missiles: dict[int, dict[str, Any]] = {}       # Ours, with where they came from and what became of them
        self.hits: list[dict[str, Any]] = []                # On cities, ours and others
        self.silos_lost: list[dict[str, Any]] = []
        self._units: dict[int, dict[str, Any]] = {}         # Ours as we saw them last, also those that are gone

    @property
    def me(self) -> int:
        team = self.status.get("team") if self.team is None else self.team
        return -1 if team is None else int(team)

    @property
    def over(self) -> bool:
        return self.finish is not None or self.status.get("phase") == "finished"

    @property
    def time(self) -> float:
        return float(self.state.get("time") or 0.0)

    def look(self, status: dict[str, Any], state: dict[str, Any] | None, events: Sequence[dict[str, Any]]) -> None:
        """Takes in one look at the match: the answers of `status` and `state`, and the events since `last_seq`."""
        if status.get("phase") not in ("playing", "finished") or not state:
            self._read(events)                              # The pilot may leave as soon as it is over. Then what we saw last counts
            return
        self.status, self.state = status, state
        units = state.get("units") or []
        for unit in units:
            if unit["type"] in self.flown:
                self.flown[unit["type"]].add(unit["id"])
        for missile in state.get("nukes") or []:
            if missile.get("mine") and missile["id"] not in self.missiles:
                target = missile.get("target") or {}
                self.missiles[missile["id"]] = {"from": self._launcher(missile, units), "at": target.get("type") or "place", "id": target.get("id"),
                                                "fired": self.time, "end": None}
        self._read(events)
        self._units.update((unit["id"], unit) for unit in units)        # After the events: a silo that is lost counts as it was before
        stock = (state.get("me") or {}).get("nukes") or {}
        if state.get("defcon") == 1:
            if self.defcon1 is None:
                self.defcon1 = self.time
                self.stock = {kind: int(stock.get(kind) or 0) for kind in MISSILES}
            if not self.timeline or self.time >= self.timeline[-1]["time"] + 120:
                teams = sorted(state.get("teams") or [], key=lambda team: team["id"])
                self.timeline.append({"time": self.time, "score": [team.get("score") or 0 for team in teams], "alive": [_millions(team.get("population")) for team in teams],
                                      "missiles": sum(int(stock.get(kind) or 0) for kind in ("silo", "sub"))})

    def count_extra(self, details: Sequence[dict[str, Any]]) -> None:
        """Takes in the answers of `unit` for all our silos and submarines: what is left for the states that have a stock of their own."""
        left: Counter[str] = Counter()
        for unit in details:
            left.update({state["name"]: max(0, state.get("left") or 0) for state in unit.get("states") or [] if state["name"] in EXTRA.values()})
        self.extra = dict(left)
        self.stock = {**{kind: count for kind, count in left.items()}, **self.stock}        # What we counted first stays

    @staticmethod
    def _launcher(missile: dict[str, Any], units: Sequence[dict[str, Any]]) -> str:
        """What a missile was fired from: we see it a few seconds later, so it is whatever is nearest. Those that come from a missile that split begin high up."""
        if missile.get("mirv"):
            return "mirv"
        if (missile.get("altitude") or 0) > 250_000 and (missile.get("fraction") or 0) < 0.05:
            return "split"
        able = [unit for unit in units if unit["type"] in ("silo", "sub", "bomber")]
        near = min(able, key=lambda unit: geo.distance(missile["lon"], missile["lat"], unit["lon"], unit["lat"]), default=None)
        return "?" if near is None else "doomsday" if near.get("state") == "doomsday" else str(near["type"])

    def _read(self, events: Sequence[dict[str, Any]]) -> None:
        for event in events:
            self.last_seq = max(self.last_seq, int(event.get("seq") or 0))
            kind, data, when = event.get("event"), event.get("data") or {}, float(event.get("time") or 0.0)
            what = str(data.get("type"))
            if kind == "placed":
                self.placed[what] += 1
            elif kind == "destroyed":
                if data.get("by") == self.me:
                    self.destroyed[what] += 1
            elif what == "nuke" and kind in ("lost", "arrived"):
                missile = self.missiles.setdefault(int(data.get("id") or 0), {"from": "?", "at": "?", "id": None, "fired": when, "end": None})
                missile.update(end="shot down" if kind == "lost" else "came down", ended=when)
            elif kind == "lost":
                self.lost[what] += 1
                if what == "silo":
                    before = self._units.get(int(data.get("id") or 0), {})
                    self.silos_lost.append({"time": when, "state": before.get("state"), "missiles": before.get("nukes")})
            elif kind == "city_hit" and _is_nuclear(data):
                ours = data.get("team") == self.me
                self.hits.append({"time": when, "city": data.get("id"), "team": data.get("team"), "by": data.get("by"), "dead": _millions(data.get("deaths")),
                                  "cover": self._cover(data.get("id")) if ours else None})
            elif kind == "victory_timer":
                self.victory_timer = when
            elif kind == "finished":
                self.finish = data

    def _cover(self, city_id: Any) -> int:
        """How many of our silos defend a city at the moment."""
        city = next((city for city in self.state.get("cities") or [] if city["id"] == city_id), None)
        silos = [unit for unit in self.state.get("units") or [] if unit["type"] == "silo" and unit.get("state") == "defend" and not unit.get("switching_in")]
        return sum(1 for silo in silos if city and geo.distance(silo["lon"], silo["lat"], city["lon"], city["lat"]) <= SILO_REACH)

    # -----------------------------------------------------------------------------------------------------------------

    def report(self) -> dict[str, Any]:
        """How our side did, for the results file. People are in millions."""
        stock = (self.state.get("me") or {}).get("nukes") or {}
        left = {**{kind: int(stock.get(kind) or 0) for kind in MISSILES}, **self.extra}
        fired = Counter(missile["from"] for missile in self.missiles.values())
        ends = Counter(missile["end"] or "in the air" for missile in self.missiles.values())
        shots = [missile["fired"] for missile in self.missiles.values()]
        given = [hit for hit in self.hits if hit["by"] == self.me and hit["dead"] >= 0.1]
        deadly = {hit["time"] for hit in given}
        taken = [hit for hit in self.hits if hit["team"] == self.me]
        cover: defaultdict[str, float] = defaultdict(float)
        for hit in taken:
            cover[str(hit["cover"])] += hit["dead"]
        return {
            "placed": dict(self.placed), "lost_units": dict(self.lost), "destroyed": dict(self.destroyed), "flown": {kind: len(ids) for kind, ids in self.flown.items()},
            "stock": self.stock, "fired": dict(fired), "left": left,
            "wrecked": {kind: max(0, self.stock[kind] - fired[kind] - left.get(kind, 0)) for kind in ("silo", "sub", *EXTRA.values()) if kind in self.stock},   # Lost with what carried them
            "came_down": dict(Counter(missile["at"] for missile in self.missiles.values() if missile["end"] == "came down")),
            "shot_down": ends["shot down"], "in_the_air": ends["in the air"], "first_shot": min(shots, default=None), "last_shot": max(shots, default=None),
            "city_hits": len(given),
            "hits_on_nobody": sum(1 for missile in self.missiles.values() if missile["at"] == "city" and missile["end"] == "came down" and missile["ended"] not in deadly),
            "city_hits_taken": len(taken), "first_hit_taken": min((hit["time"] for hit in taken), default=None),
            "dead_by_cover": {key: round(value, 1) for key, value in sorted(cover.items())},        # By how many silos defended the city when it was hit
            "silos_lost": self.silos_lost,
        }

    def teams(self) -> list[dict[str, Any]]:
        """How every team ended."""
        final = (self.finish or {}).get("scores") or {}
        return [{"team": team["id"], "name": team.get("name"), "pilot": None, "territory": ", ".join(team.get("territories") or []),
                 "score": final.get(str(team["id"]), team.get("score")), "alive": _millions(team.get("population")), "killed": _millions(team.get("kills")),
                 "lost": _millions(team.get("deaths")), "collateral": _millions(team.get("collateral")), "nukes": team.get("nukes")}
                for team in sorted(self.state.get("teams") or [], key=lambda team: team["id"])]


def _is_nuclear(hit: dict[str, Any]) -> bool:
    """Whether a nuclear weapon hit the city. What is shot down explodes, too, and kills up to 15% of a city below it. The game names nobody for that, and rounds to 100,000."""
    dead, left = int(hit.get("deaths") or 0), int(hit.get("left") or 0)
    return hit.get("by") is not None or dead > 0.15 * (dead + left) + 50_000


def _millions(people: Any) -> float:
    return round((people or 0) / 1e6, 2)


# ---------------------------------------------------------------------------------------------------------------------
# One match


@dataclass
class Setup:
    """What is the same for all matches of a plan."""

    ai: int = 2
    options: dict[str, Any] = field(default_factory=dict)
    speed: int = USUAL_SPEED
    game_limit: float = 14400.0     # Game seconds. After that the score counts as it is
    real_limit: float = 1080.0
    record: bool = False            # Keep the answers of the game

    def all_options(self) -> dict[str, Any]:
        """The options of the match. Nobody can slow it down, unless they say so."""
        return {"AdvertiseOnLAN": 0, "AdvertiseOnInternet": 0, "SlowestSpeed": SPEEDS.index(self.speed), **self.options}


class Seat:
    """A seat in a match with all that belongs to it: the game client, the pilot, and what we saw of them."""

    def __init__(self, pilot: Pilot, territory: str, file: str) -> None:
        self.pilot, self.territory = pilot, territory
        self.file = file                                    # What the names of its files begin with
        self.watcher = Watcher()
        self.phase = ""
        self.info: launcher.ClientInfo | None = None
        self.game: GameClient | None = None
        self.process: subprocess.Popen[bytes] | None = None
        self.log: TextIO | None = None
        self.record: TextIO | None = None
        self.ended_early = False
        self.has_left = False                               # The match, while its program may still run
        self.alone = False                                  # Its program has ended and left nothing behind that would have to be ended, too

    @property
    def client(self) -> GameClient:
        assert self.game is not None
        return self.game

    def look(self, last: bool = False) -> None:
        """Looks at the match once. `last`: it is stopped now, although it is not over."""
        client, watcher, before = self.client, self.watcher, self.watcher.time
        status = client.request("status") or {}
        self.phase = str(status.get("phase"))
        state = client.request("state") if self.phase in ("playing", "finished") else None
        events: list[dict[str, Any]] = []
        batch: list[dict[str, Any]] | None = None
        while batch is None or len(batch) == 500:
            batch = list((client.request("events", {"since": events[-1]["seq"] if events else watcher.last_seq, "limit": 500}) or {}).get("events") or [])
            events += batch
        new = watcher.defcon1 is None
        watcher.look(status, state, events)
        if state and (new and watcher.defcon1 is not None or watcher.over or last):     # When the shooting begins, and at the end
            watcher.count_extra([self._details(unit["id"]) for unit in state["units"] if unit["type"] in EXTRA])
        if self.record:
            answers = {"status": status, "state": state, "events": {"events": events}}
            if int(watcher.time / 30) == int(before / 30) and not watcher.over and not last:
                del answers["state"]                        # It is large, and little changes in half a minute
            for method, answer in answers.items():
                self.record.write(json.dumps({"method": method, "result": answer}, separators=(",", ":")) + "\n")

    def _details(self, id: int) -> dict[str, Any]:
        try:
            return dict(self.client.request("unit", {"id": id}) or {})
        except ApiError:                                    # It was destroyed a moment ago
            return {}

    def lines(self) -> list[str]:
        """What the pilot wrote."""
        try:
            return [line for line in Path(f"{self.file}.log").read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()]
        except OSError:
            return []

    def notes(self) -> list[dict[str, Any]]:
        """What one of the built-in pilots wrote down."""
        found = []
        for line in self.lines():
            try:
                note = json.loads(line)
            except ValueError:
                continue
            if isinstance(note, dict):
                found.append(note)
        return found


class Arena:
    """Plays the matches of a plan. The results go into the file `out`, everything else into the folder next to it."""

    def __init__(self, setup: Setup, pilots: Sequence[Pilot], out: Path, at_once: int = 4, first_port: int = FIRST_PORT, program: str | None = None,
                 data: str | None = None) -> None:
        self.setup, self.out, self.at_once, self.first_port, self.program, self.data = setup, out, at_once, first_port, program, data
        self.pilots = {pilot.name: pilot for pilot in pilots}
        self.folder = (out.with_suffix("") if out.suffix == ".jsonl" else out.with_name(out.name + ".d")).resolve()      # The 5 of fierce0.5 belongs to the name
        self.store = self.folder / "code"
        self.stopping = threading.Event()
        self.interrupted = False
        self._ports: set[int] = set()
        self._next_port = first_port
        self._lock = threading.Lock()
        self._janitor: subprocess.Popen[bytes] | None = None
        self._begun: list[Match] = []                       # Matches that have been played or are being played
        self._slowness = 1.0                                # How much longer than usual the last match took to get ready

    # -----------------------------------------------------------------------------------------------------------------
    # The plan

    def prepare(self, matches: Sequence[Match]) -> None:
        """Copies the code of all pilots, and writes the plan down so that somebody can go on with it later."""
        self.store.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(__file__, self.store / "arena.py")
        for name, pilot in self.pilots.items():
            if pilot.kind not in ("run", "computer"):
                source = package_in(Path(pilot.folder).expanduser().resolve()) if pilot.folder else _here()
                self.pilots[name] = replace(pilot, code=keep_code(source, self.store))
        plan = {"setup": asdict(self.setup), "pilots": [asdict(pilot) for pilot in self.pilots.values()], "matches": [asdict(match) for match in matches]}
        (self.folder / "plan.json").write_text(json.dumps(plan, indent=1), encoding="utf-8")

    @classmethod
    def resume(cls, out: Path, **options: Any) -> tuple["Arena", list[Match]]:
        """An arena with what is left of an earlier plan."""
        folder = cls(Setup(), [], out).folder
        if not (folder / "plan.json").exists() and out.suffix:
            folder = out.with_suffix("").resolve()          # Where an earlier version has put it
        try:
            plan = json.loads((folder / "plan.json").read_text(encoding="utf-8"))
        except OSError:
            raise ToolFailure(f"There is no plan next to {out}, so nobody can go on with it.") from None
        done = {result["match"] for result in read_results([out])} if out.exists() else set()
        matches = [Match(match["match"], match["deal"], [(name, territory) for name, territory in match["seats"]]) for match in plan["matches"]]
        arena = cls(Setup(**plan["setup"]), [Pilot(**pilot) for pilot in plan["pilots"]], out, **options)
        arena.folder, arena.store = folder, folder / "code"
        arena._begun = [match for match in matches if match.match in done]
        return arena, [match for match in matches if match.match not in done]

    def run(self, matches: Sequence[Match]) -> Iterator[Result]:
        """Plays the matches and yields each result when it is there. Ctrl+C ends it early, and so does whoever does not want the next result any more."""
        waiting = list(matches)
        running: set[concurrent.futures.Future[Result | None]] = set()
        self._start_janitor()
        try:
            with concurrent.futures.ThreadPoolExecutor(MOST_AT_ONCE, "defcon-arena") as pool:
                try:
                    while waiting or running:
                        while waiting and len(running) < self._places():
                            match = self._next(waiting, time.time())
                            waiting.remove(match)
                            self._begun.append(match)
                            running.add(pool.submit(self._play, match))
                        if not running:                     # Somebody needs the computer and has written 0 into the file `at_once`
                            self.stopping.wait(LOOK_EVERY)
                            continue
                        done, _ = concurrent.futures.wait(running, 0.5, concurrent.futures.FIRST_COMPLETED)
                        for future in done:
                            running.remove(future)
                            result = self._write_down(future)
                            if result:
                                yield result
                except KeyboardInterrupt:
                    self.interrupted = True
                    print("Stopping the matches that run.", file=sys.stderr, flush=True)
                finally:
                    self.stopping.set()
                    for future in concurrent.futures.as_completed(running):     # Everybody tidies up, and some may just have come to the end
                        self._write_down(future)
        finally:
            self._end_janitor()

    def _next(self, waiting: Sequence[Match], now: float) -> Match:
        """The match whose second comes first. But a deal that others have begun is worth a wait: a computer is not equally busy all day, and those who are compared shall play at the same time."""
        begun = {(match.deal, tuple(territory for _, territory in match.seats)) for match in self._begun}

        def cost(match: Match) -> float:
            shared = (match.deal, tuple(territory for _, territory in match.seats)) in begun
            return seconds_until(match.deal, now + self._preparation(match)) - (WORTH_A_WAIT if shared else 0.0)

        return min(waiting, key=lambda match: (cost(match), match.match))

    def _preparation(self, match: Match) -> float:
        """How long it will take until a match can begin. On a busy computer that is longer, and whoever misses his second waits four minutes for the next one."""
        return _usual_preparation(match) * max(1.0, 1.3 * self._slowness)

    def _places(self) -> int:
        """How many matches may run now. Somebody who needs the computer meanwhile can write another number into the file `at_once` in the folder of the run."""
        try:
            return max(0, min(MOST_AT_ONCE, int((self.folder / "at_once").read_text(encoding="utf-8"))))
        except (OSError, ValueError):
            return min(MOST_AT_ONCE, self.at_once)

    def _write_down(self, future: concurrent.futures.Future[Result | None]) -> Result | None:
        """Puts the result of a match into the file, if there is one."""
        result = future.result()
        if result:
            with open(self.out, "ab+") as file:             # Whatever is read, it writes at the end
                broken = file.seek(0, os.SEEK_END) > 0 and file.seek(-1, os.SEEK_END) >= 0 and file.read(1) != b"\n"        # A full disk or a power failure has cut the last line off
                file.write((("\n" if broken else "") + json.dumps(result, ensure_ascii=False, separators=(",", ":")) + "\n").encode())
        return result

    # -----------------------------------------------------------------------------------------------------------------
    # One match

    def _play(self, match: Match) -> Result | None:
        """Plays one match, on a thread of its own. None if the arena was stopped meanwhile. It never raises: what goes wrong is part of the result."""
        seats = [Seat(self.pilots[name], territory, str(self.folder / f"{match.match:04}-{file}")) for (name, territory), file in zip(match.seats, _file_names([name for name, _ in match.seats]))]
        # The game's own player takes over a seat whose client has left. The one that hosts cannot leave, so then somebody hosts who only looks on
        host = seats[0] if all(seat.pilot.kind != "computer" for seat in seats) else Seat(Pilot("Arena", "idle"), "", str(self.folder / f"{match.match:04}-host"))
        everybody = list(dict.fromkeys([host, *seats]))
        trouble: list[str] = []
        ended, began, real_time, waited = "crashed", time.time(), 0.0, 0.0
        try:
            waited = self._open(match, host, seats, trouble)
            began = time.time()
            ended = self._follow(seats, trouble)
            real_time = time.time() - began
        except Interrupted:
            pass
        except DefconError as error:
            trouble.append(error.message)
        except Exception as error:  # noqa: BLE001 - one match must not take the others with it
            trouble.append(f"{type(error).__name__}: {error}")
        seed = self._seed_of(host)
        self._close(everybody, trouble, keep_log=ended not in ENDINGS and not self.stopping.is_set())
        if self.stopping.is_set() and ended not in ENDINGS:
            return None
        return {**self._result(match, seats, trouble, ended, began, real_time), "seed": seed, "waited": round(waited, 1)}

    def _open(self, match: Match, host: Seat, seats: Sequence[Seat], trouble: list[str]) -> float:
        """Starts the clients, brings everybody into the lobby, and begins in the second that the plan says. Returns how long it waited for that second."""
        started = time.monotonic()
        for seat in dict.fromkeys([host, *seats]):
            self._pause(0.0)
            seat.info = self._start_client(seat.pilot.name, () if seat in seats else ("--spectate",))
            seat.game = GameClient(port=seat.info.port, name="defcon-arena", token=os.environ.get("DEFCON_API_TOKEN"))
            seat.game.connect()
            if self.setup.record and seat in seats:
                seat.record = gzip.open(f"{seat.file}.api.jsonl.gz", "wt", encoding="utf-8", compresslevel=6)
        port = host.client.host_game(f"Arena {match.match}", None, len(seats) + self.setup.ai, self.setup.all_options())
        host.client.wait_for_phase("lobby")
        for seat in seats:                                  # Before the computer players, so that every deal gives the teams the same numbers
            if seat is not host:
                session.join(seat.client, f"127.0.0.1:{port}")
        if self.setup.ai:
            host.client.add_ai(self.setup.ai)
        for seat in seats:
            trouble += session.enter_lobby(seat.client, seat.pilot.name, [seat.territory])
        self._slowness = (time.monotonic() - started) / _usual_preparation(match)
        waited = seconds_until(match.deal, time.time()) + 0.1
        self._pause(waited)
        for seat in seats:
            seat.client.ready()
        for seat in seats:
            seat.client.wait_for_phase("playing", timeout=60.0)
            seat.client.set_speed(self.setup.speed)
        for seat in seats:
            if seat.pilot.kind == "computer":
                seat.watcher.team = seat.client.status().team
                seat.client.leave()
                seat.client.close()
                if seat.info:
                    launcher.stop(seat.info)
                    _see_off(seat.info.pid)
                    self._release(seat.info.port)
                seat.info, seat.game = None, host.game      # From now on we see it with the eyes of the one who looks on
            else:
                seat.log = open(f"{seat.file}.log", "w", encoding="utf-8")
                seat.process = seat.pilot.start(f"127.0.0.1:{seat.client.port}", seat.territory, match.deal, self.store, seat.log)
        return waited

    def _follow(self, seats: Sequence[Seat], trouble: list[str]) -> str:
        """Looks on until the match is over. Returns how it ended."""
        started = time.monotonic()
        while True:
            self._pause(LOOK_EVERY)
            for seat in seats:
                seat.look()
            if any(seat.watcher.over for seat in seats):
                for seat in seats:                          # Somebody may have looked a moment too early
                    if not seat.watcher.over:
                        seat.look()
                return "finished"
            now = max(seat.watcher.time for seat in seats)
            if all(seat.phase == "idle" for seat in seats):
                trouble.append(f"The match was gone after {clock(now)}.")
                return "broken off"
            for seat in seats:
                if seat.phase == "idle" and not seat.has_left:          # The game's own player goes on with its units, and what that one does is not the pilot's
                    seat.has_left = True
                    trouble.append(f"The pilot {seat.pilot.name} left the match at {clock(seat.watcher.time)}. The computer has played on for it.")
                if seat.process and seat.process.poll() is not None and not seat.ended_early:
                    seat.ended_early, seat.alone = True, not _has_company(seat.process)
                    words = seat.lines()[-1:]
                    trouble.append(f"The pilot {seat.pilot.name} ended at {clock(now)} with code {seat.process.returncode}." + (f" It said: {words[0].strip()}" if words else ""))
            limit = "game limit" if now > self.setup.game_limit else "real limit" if time.monotonic() - started > self.setup.real_limit else None
            if limit:
                for seat in seats:
                    seat.look(last=True)
                return limit

    def _close(self, seats: Sequence[Seat], trouble: list[str], keep_log: bool) -> None:
        """Ends the pilots, then the clients, and the one that hosts last."""
        until = time.monotonic() + MANNERS
        for seat in seats:
            if seat.process:
                try:
                    seat.process.wait(max(0.0, until - time.monotonic()) if seat.watcher.over else 0.0)
                except subprocess.TimeoutExpired:
                    if seat.watcher.over:
                        trouble.append(f"The pilot {seat.pilot.name} did not end with the match.")
                if not seat.alone:
                    _end(seat.process)
            for file in (seat.log, seat.record):
                if file:
                    file.close()
        for seat in reversed(seats):
            if seat.game:
                seat.game.close()
            if seat.info:
                launcher.stop(seat.info)
                _see_off(seat.info.pid)
                if keep_log:
                    try:
                        shutil.copyfile(seat.info.log, f"{seat.file}.engine.log")
                    except OSError:
                        pass
                self._release(seat.info.port)

    def _pause(self, seconds: float) -> None:
        if self.stopping.wait(max(0.0, seconds)):
            raise Interrupted

    @staticmethod
    def _seed_of(seat: Seat) -> int | None:
        """The random seed that the match began with, as the client says in its log."""
        try:
            found = re.findall(r"RandSeed = (-?\d+)", Path(seat.info.log).read_text(encoding="utf-8", errors="replace")) if seat.info else []
        except OSError:
            found = []
        return int(found[-1]) if found else None

    def _result(self, match: Match, seats: Sequence[Seat], trouble: list[str], ended: str, began: float, real_time: float) -> Result:
        """The line for the results file."""
        watcher = next((seat.watcher for seat in seats if seat.watcher.over), seats[0].watcher)
        teams, pilots = watcher.teams(), []
        for seat in seats:
            for team in teams:
                if team["team"] == seat.watcher.me:
                    team["pilot"] = seat.pilot.name
            notes = seat.notes() if seat.pilot.kind != "run" else []            # What other programs print means whatever they like
            pilots.append({
                "name": seat.pilot.name, "team": seat.watcher.me, "territory": seat.territory, "kind": seat.pilot.kind, "settings": seat.pilot.settings,
                "command": seat.pilot.command, "code": seat.pilot.code, "exit": seat.process.returncode if seat.process else None,
                "did": dict(Counter(note["who"] for note in notes if "who" in note)), "went_wrong": dict(Counter(note["trouble"] for note in notes if "trouble" in note)),
                **next((note["end"] for note in reversed(notes) if "end" in note), {}), **seat.watcher.report()})
        finish = watcher.finish or {}
        return {
            "match": match.match, "began": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(began)), "deal": match.deal, "ai": self.setup.ai,
            "options": self.setup.options, "speed": self.setup.speed, "ended": ended, "winner": finish.get("winner", watcher.status.get("winner")),
            "draw": bool(finish.get("draw", watcher.status.get("draw"))), "game_time": watcher.time, "real_time": round(real_time, 1),
            "defcon1": watcher.defcon1, "victory_timer": watcher.victory_timer, "teams": teams, "pilots": pilots, "timeline": watcher.timeline, "trouble": trouble,
        }

    # -----------------------------------------------------------------------------------------------------------------
    # Game clients

    def _start_client(self, name: str, extra: Sequence[str] = ()) -> launcher.ClientInfo:
        """Starts a headless client on a port of its own. Should somebody else be faster at the port, there is another."""
        attempts = 3
        while True:
            port = self._free_port()
            self._tell_janitor(f"+{port}")
            try:
                # With --verbose it tells its random seed
                return launcher.start(name, port, self.program, self.data, ["--verbose", "--port", str(port + MATCH_PORTS), *extra], eyes=False)
            except launcher.LaunchFailure:
                self._release(port)
                attempts -= 1
                if not attempts:
                    raise

    def _free_port(self) -> int:
        with self._lock:
            for _ in range(200):
                port = self._next_port
                self._next_port = port + 1 if port + 1 < self.first_port + 100 else self.first_port
                if port not in self._ports and launcher.free_port(port) == port:
                    self._ports.add(port)
                    return port
        raise launcher.LaunchFailure(f"There is no free port from {self.first_port} to {self.first_port + 99}.")

    def _release(self, port: int) -> None:
        with self._lock:
            self._ports.discard(port)
        self._tell_janitor(f"-{port}")

    # Somebody has to stop the clients when we cannot do it any more, because our window was closed or we were killed

    def _start_janitor(self) -> None:
        self._janitor = subprocess.Popen([*_this_arena(self.store), "janitor"], cwd=self.store, env={**os.environ, "PYTHONPATH": str(_here())}, stdin=subprocess.PIPE,
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **_apart())

    def _tell_janitor(self, line: str) -> None:
        with self._lock:
            if self._janitor and self._janitor.stdin:
                try:
                    self._janitor.stdin.write(line.encode() + b"\n")
                    self._janitor.stdin.flush()
                except (OSError, ValueError):
                    pass

    def _end_janitor(self) -> None:
        if self._janitor and self._janitor.stdin:
            try:
                self._janitor.stdin.close()
            except OSError:
                pass
            try:
                self._janitor.wait(30.0)
            except subprocess.TimeoutExpired:
                _end(self._janitor)


def _here() -> Path:
    """The folder that holds this version of the package."""
    return Path(__file__).resolve().parent.parent


def _usual_preparation(match: Match) -> float:
    return PREPARATION[0] + PREPARATION[1] * (len(match.seats) - 1)


def keep_tidy(orders: Iterable[str]) -> list[int]:
    """The janitor: hears which clients were started (+PORT) and stopped (-PORT), and stops those that are left when the arena falls silent."""
    ports: set[int] = set()
    for order in orders:
        if re.fullmatch(r"[+-]\d+\s*", order):
            (ports.add if order[0] == "+" else ports.discard)(int(order[1:]))
    left = [info for info in launcher.started_here() if info.port in ports] if ports else []           # Also those that hang
    for info in left:
        launcher.stop(info, force=True)
    return [info.port for info in left]


# ---------------------------------------------------------------------------------------------------------------------
# The built-in pilots


def fly(kind: str, settings: dict[str, Any], client: GameClient, out: TextIO) -> None:
    """Plays until the match is over. Writes what it does as JSON lines. An order that fails is no reason to give up, just as in the cockpit."""
    from .autopilot import Autopilot, Reflexes
    from .board import Board
    from .toolbox import Toolbox

    def say(**note: Any) -> None:
        out.write(json.dumps(note, ensure_ascii=False) + "\n")
        out.flush()

    board = Board(client)
    tools = Toolbox(board)
    crew: list[tuple[str, Callable[[], list[str]]]] = []
    refused: dict[str, int] = {}
    if kind != "idle":
        crew.append(("reflexes", Reflexes(tools).run))
    if kind == "autopilot":
        more: dict[str, Any] = {"use_habits": bool(settings["habits"])} if settings.get("habits") is not None else {}       # Older versions know nothing of it
        autopilot = Autopilot(tools, float(settings.get("fierceness", 0.5)), settings.get("seed"), **more)
        if settings.get("doctrine"):
            from .doctrine import Doctrine
            autopilot.doctrine = Doctrine.of(settings["doctrine"])
        refused = getattr(autopilot, "_failed", refused)
        crew.append(("autopilot", autopilot.step))
    looks, slowest, began = 0, 0.0, time.monotonic()
    last = began
    while (board.refresh() if crew else client.status()).phase == "playing":
        for who, act in crew:
            try:
                for text in act():
                    say(time=board.time, who=who, text=text)
            except NotReachable:
                raise
            except DefconError as error:
                say(time=board.time, trouble=error.message)
        time.sleep(LOOK_EVERY)
        now = time.monotonic()
        looks, slowest, last = looks + 1, max(slowest, now - last), now
    say(end={"looks": looks, "seconds_per_look": round((last - began) / max(1, looks), 2), "slowest_look": round(slowest, 1), "refused": dict(refused)})


# ---------------------------------------------------------------------------------------------------------------------
# Numbers


@dataclass
class Spread:
    """The mean of some values, how far they scatter, and where the true mean lies with 95% confidence."""

    count: int
    mean: float
    deviation: float
    low: float
    high: float

    @classmethod
    def of(cls, values: Sequence[float]) -> "Spread":
        mean = statistics.fmean(values) if values else 0.0
        if len(values) < 2:
            return cls(len(values), mean, 0.0, -math.inf, math.inf)
        deviation = statistics.stdev(values)
        reach = student(len(values) - 1) * deviation / math.sqrt(len(values))
        return cls(len(values), mean, deviation, mean - reach, mean + reach)


def student(freedom: int) -> float:
    """How many standard errors a 95% interval reaches to each side (the 97.5% point of Student's distribution)."""
    table = (12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262)
    if freedom <= len(table):
        return table[max(freedom, 1) - 1]
    z = 1.959964
    return z + (z ** 3 + z) / (4 * freedom) + (5 * z ** 5 + 16 * z ** 3 + 3 * z) / (96 * freedom ** 2)


def share(won: int, played: int) -> tuple[float, float]:
    """Where the true rate lies with 95% confidence (Wilson's interval, which also holds for few matches and for 0% and 100%)."""
    if not played:
        return 0.0, 1.0
    z, rate = 1.959964, won / played
    middle, reach = rate + z * z / (2 * played), z * math.sqrt(rate * (1 - rate) / played + z * z / (4 * played * played))
    return max(0.0, (middle - reach) / (1 + z * z / played)), min(1.0, (middle + reach) / (1 + z * z / played))


def by_chance(differences: Sequence[float], tries: int = 20000) -> float:
    """How often differences as large as these come out, on average and in either direction, if there is none, so that every sign is the toss of a coin."""
    total = abs(sum(differences)) - 1e-9
    if len(differences) <= 12:
        sums = [abs(sum(sign * value for sign, value in zip(signs, differences))) for signs in itertools.product((-1, 1), repeat=len(differences))]
        return sum(1 for value in sums if value >= total) / len(sums)
    dice = random.Random(1)
    beyond = sum(1 for _ in range(tries) if abs(sum(value if dice.random() < 0.5 else -value for value in differences)) >= total)
    return (beyond + 1) / (tries + 1)


# ---------------------------------------------------------------------------------------------------------------------
# Tables


def read_results(files: Iterable[Path]) -> list[Result]:
    """The results of some files. A line that was cut off, by a full disk or a power failure, is left out."""
    found = []
    for file in files:
        try:
            lines = file.read_text(encoding="utf-8", errors="replace").splitlines()     # The end can be missing in the middle of a letter
        except OSError as error:
            raise ToolFailure(f"{file}: {error.strerror or error}") from None
        for line in lines:
            try:
                result = json.loads(line)
            except ValueError:
                continue
            if isinstance(result, dict) and "teams" in result and "pilots" in result:
                found.append(result)
    return found


@dataclass
class Showing:
    """How one pilot did in one match."""

    pilot: str
    setting: str
    territory: str
    deal: Any
    game: int                       # Which of the results
    team: dict[str, Any]
    details: dict[str, Any]
    won: bool
    margin: float                   # Points ahead of the best other team


def showings(results: Sequence[Result]) -> list[Showing]:
    """One entry for each pilot in each match that counts. Different versions of a pilot get different names."""
    versions: defaultdict[str, set[Any]] = defaultdict(set)
    for result in results:
        for pilot in result["pilots"]:
            versions[pilot["name"]].add(pilot.get("code"))
    found = []
    for game, result in enumerate(results):
        for pilot in result["pilots"] if result["ended"] in ENDINGS else []:
            team = next((team for team in result["teams"] if team["team"] == pilot["team"]), None)
            if team is None:
                continue
            margin = team["score"] - max((other["score"] for other in result["teams"] if other is not team), default=0)
            won = result["winner"] == team["team"] if result["ended"] == "finished" else margin > 0
            name = pilot["name"] if len(versions[pilot["name"]]) == 1 else f"{pilot['name']} {pilot.get('code')}"
            found.append(Showing(name, _setting(result), pilot["territory"], result.get("deal"), game, team, pilot, won, margin))
    return found


def _setting(result: Result) -> str:
    company = f"{len(result['pilots'])} pilots and " if len(result["pilots"]) > 1 else ""
    options = sorted(result.get("options", {}).items())
    speed = result.get("speed", USUAL_SPEED)                # Players act in real time: at a quarter of the speed they act four times as often
    return f"{company}{plural(result['ai'], 'computer player')}" + "".join(f", {name} {value}" for name, value in options) + (f", speed {speed}" if speed != USUAL_SPEED else "")


COLUMNS = ("territory", "matches", "won", "95%", "score", "sd", "95% of the mean", "ahead by", "killed", "lost", "fired", "shot down", "unused", "wrecked", "units lost")


def rows_of(group: Sequence[Showing]) -> list[dict[str, Any]]:
    """A row per territory, and one for all."""
    lands = [name for name in TERRITORY_NAMES if any(showing.territory == name for showing in group)]
    rows = []
    for land in [*lands, "all"] if len(lands) > 1 else lands:
        part = [showing for showing in group if land in ("all", showing.territory)]

        def mean(value: Callable[[Showing], float]) -> float:
            return statistics.fmean(map(value, part))       # noqa: B023 - used at once

        won, score = sum(showing.won for showing in part), Spread.of([showing.team["score"] for showing in part])
        low, high = share(won, len(part))
        rows.append({
            "territory": land, "matches": len(part), "won": won, "won_low": low, "won_high": high, "score": score.mean, "sd": score.deviation,
            "low": score.low if len(part) > 1 else None, "high": score.high if len(part) > 1 else None, "ahead": mean(lambda showing: showing.margin),
            "killed": mean(lambda showing: showing.team["killed"]), "lost": mean(lambda showing: showing.team["lost"]),
            "fired": mean(lambda showing: sum(showing.details.get("fired", {}).values())), "shot_down": mean(lambda showing: showing.details.get("shot_down") or 0),
            "unused": mean(lambda showing: showing.team.get("nukes") or 0), "wrecked": mean(lambda showing: sum(showing.details.get("wrecked", {}).values())),
            "units_lost": mean(lambda showing: sum(count for kind, count in showing.details.get("lost_units", {}).items() if kind not in ("fighter", "bomber"))),
        })
    return rows


def _cells(row: dict[str, Any]) -> list[str]:
    return [row["territory"], str(row["matches"]), f"{row['won']} ({100 * row['won'] / row['matches']:.0f}%)", f"{100 * row['won_low']:.0f} to {100 * row['won_high']:.0f}%",
            f"{row['score']:.0f}", f"{row['sd']:.0f}", f"{row['low']:.0f} to {row['high']:.0f}" if row["low"] is not None else "", f"{row['ahead']:+.0f}",
            f"{row['killed']:.0f}M", f"{row['lost']:.0f}M", f"{row['fired']:.0f}", f"{row['shot_down']:.0f}", f"{row['unused']:.0f}", f"{row['wrecked']:.0f}", f"{row['units_lost']:.0f}"]


def comparisons(entries: Sequence[Showing]) -> list[dict[str, Any]]:
    """Every pilot against every other that played under the same conditions: in the same match, or from the same territory on the same deal."""
    found = []
    for setting in dict.fromkeys(entry.setting for entry in entries):
        here = [entry for entry in entries if entry.setting == setting]
        for first, second in itertools.combinations(dict.fromkeys(entry.pilot for entry in here), 2):
            for where, key in _WAYS_TO_PAIR.items():
                sides: tuple[defaultdict[Any, list[Showing]], ...] = (defaultdict(list), defaultdict(list))
                for entry in here:
                    if entry.pilot in (first, second):
                        sides[entry.pilot == second][key(entry)].append(entry)
                pairs = [pair for place in sides[0] for pair in zip(sides[0][place], sides[1].get(place, []))]
                if len(pairs) > 1:
                    differences = [later.team["score"] - earlier.team["score"] for earlier, later in pairs]
                    spread = Spread.of(differences)
                    found.append({"setting": setting, "first": first, "second": second, "where": where, "pairs": len(pairs), "difference": spread.mean, "sd": spread.deviation,
                                  "low": spread.low, "high": spread.high, "better": sum(1 for value in differences if value > 0), "worse": sum(1 for value in differences if value < 0),
                                  "won": [sum(earlier.won for earlier, _ in pairs), sum(later.won for _, later in pairs)], "chance": by_chance(differences)})
                    break
    return found


_WAYS_TO_PAIR: dict[str, Callable[[Showing], Any]] = {
    "in the same match": lambda entry: entry.game,
    "on the same deal": lambda entry: (entry.deal, entry.territory),
}


def summary(results: Sequence[Result]) -> dict[str, Any]:
    """All numbers of the tables."""
    entries = showings(results)
    groups: dict[tuple[str, str], list[Showing]] = {}
    for entry in entries:
        groups.setdefault((entry.setting, entry.pilot), []).append(entry)
    played = [result for result in results if result["ended"] in ENDINGS]
    return {
        "matches": len(results), "endings": dict(Counter(result["ended"] for result in results)), "with_trouble": sum(1 for result in results if result["trouble"]),
        "game_time": statistics.fmean(result["game_time"] for result in played) if played else 0.0,
        "real_time": statistics.fmean(result["real_time"] for result in played) if played else 0.0,
        "groups": [{"setting": setting, "pilot": pilot, "rows": rows_of(group)} for (setting, pilot), group in sorted(groups.items(), key=lambda item: item[0][0])],
        "comparisons": comparisons(entries),
    }


def describe(numbers: dict[str, Any]) -> str:
    """The tables as text."""
    lines = [f"{numbers['matches']} match{'' if numbers['matches'] == 1 else 'es'}: " + ", ".join(f"{count} {ending}" for ending, count in numbers["endings"].items())
             + f". On average {clock(numbers['game_time'])} of game time in {numbers['real_time']:.0f} s."
             + (f" {numbers['with_trouble']} with trouble, see the results file." if numbers["with_trouble"] else "")]
    setting = None
    for group in numbers["groups"]:
        if group["setting"] != setting:
            setting = group["setting"]
            lines += ["", f"== {setting}"]
        lines += ["", group["pilot"], *_table(COLUMNS, [_cells(row) for row in group["rows"]])]
    if numbers["comparisons"]:
        lines += ["", "== Differences in points"]
    for pair in numbers["comparisons"]:
        lines.append(f"{pair['second']} minus {pair['first']}, {pair['pairs']} times {pair['where']} ({pair['setting']}): {pair['difference']:+.0f}, sd {pair['sd']:.0f}, "
                     f"95% {pair['low']:+.0f} to {pair['high']:+.0f}. Better {pair['better']} times, worse {pair['worse']} times. Won {pair['won'][1]} and {pair['won'][0]}. "
                     f"Chance alone does as much in {_percent(pair['chance'])} of all cases.")
    return "\n".join([*lines, "", "killed, lost: millions of people. unused: missiles that could still have been fired at the end. wrecked: missiles that silos and submarines lost "
                                  "by hits. units lost: without aircraft."])


def _percent(rate: float) -> str:
    return f"{100 * rate:.0f}%" if rate >= 0.095 else f"{100 * rate:.1f}%" if rate >= 0.001 else "less than 0.1%"


def _table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> list[str]:
    widths = [max(len(row[column]) for row in [header, *rows]) for column in range(len(header))]
    return ["  ".join(cell.ljust(width) if column == 0 else cell.rjust(width) for column, (cell, width) in enumerate(zip(row, widths))).rstrip() for row in [header, *rows]]


def tell(result: Result) -> str:
    """One match in one line."""

    def points(team: dict[str, Any]) -> str:
        return f"{team['score']:g}" + (" won" if result["winner"] == team["team"] else "")

    ours = {pilot["team"] for pilot in result["pilots"]}
    parts = [", ".join(f"{team['pilot']} ({team['territory']}) {points(team)}" for team in result["teams"] if team["team"] in ours) or "nobody",
             ", ".join(points(team) for team in result["teams"] if team["team"] not in ours),
             f"{clock(result['game_time'])} in {result['real_time']:.0f} s", "" if result["ended"] == "finished" else result["ended"]]
    parts[1] = parts[1] and f"computer {parts[1]}"
    return " | ".join(filter(None, parts)) + "".join(f"\n    {line}" for line in result["trouble"])


# ---------------------------------------------------------------------------------------------------------------------
# The command


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        self.exit(2, f"{self.prog}: {message}\n")


def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="defcon-arena", description="Plays many real matches, several at a time, and tells how good a player is.",
                     epilog="Example: defcon-arena play --matches 30 --at-once 4 --out before.jsonl")
    parser.add_argument("--version", action="version", version=f"defcon-ai {__version__}")
    commands = parser.add_subparsers(dest="command", metavar="COMMAND", required=True)

    def add(name: str, help: str) -> argparse.ArgumentParser:
        command = commands.add_parser(name, help=help, description=help[0].upper() + help[1:] + ".")
        command.add_argument("--json", action="store_true", help="print JSON for programs")
        return command

    def add_running(command: argparse.ArgumentParser) -> None:
        command.add_argument("--at-once", type=int, default=max(1, min(4, (os.cpu_count() or 2) // 2)), metavar="N", help="matches that run at the same time (default %(default)s)")
        command.add_argument("--first-port", type=int, default=FIRST_PORT, metavar="PORT", help="the APIs of the game clients use free ports from here on (default %(default)s)")
        command.add_argument("--program", metavar="PATH", help="defcon-headless to use (or set DEFCON_HEADLESS)")
        command.add_argument("--data", metavar="DIR", help="folder of the game, with its data folder in it (or set DEFCON_DATA)")

    c = add("play", "play matches and write the results into a file")
    c.add_argument("--pilot", action="append", default=[], metavar="PILOT", help="who plays: autopilot, reflexes, idle or computer (the game's own player in our seat), with settings as in autopilot:fierceness=1 or autopilot:release=when_attacked,silos=half, with a name as "
                   'in calm=autopilot:fierceness=0, from another version of this package as in old=autopilot@FOLDER, or any program as in "claude=run:defcon-player --api {api} '
                   '--no-start". Can be given several times (default: autopilot)')
    c.add_argument("--apart", action="store_true", help="several pilots do not meet, each plays matches of its own on the same deals")
    c.add_argument("--matches", type=int, metavar="N", help="how many matches (default: 6, or all with --like)")
    c.add_argument("--ai", type=int, default=2, metavar="N", help="computer players in each match (default %(default)s)")
    c.add_argument("--territory", action="append", default=[], metavar="NAME", help="where the pilots play from, in turn (default: all six)")
    c.add_argument("--option", action="append", default=[], metavar="NAME=VALUE", help="a game option from data/gameoptions.txt")
    c.add_argument("--like", metavar="FILE", help="play the matches of an earlier results file again: the same territories, deals, options and computer players")
    c.add_argument("--speed", type=int, choices=SPEEDS[1:], default=USUAL_SPEED, help="speed of the matches (default %(default)s)")
    c.add_argument("--game-limit", type=float, default=14400.0, metavar="S", help="end a match after so many game seconds (default %(default)g)")
    c.add_argument("--real-limit", type=float, metavar="S", help="and after so many real seconds (default: what the game limit takes, and half of that again)")
    c.add_argument("--record", action="store_true", help="keep the answers of the game, about a megabyte for each match")
    c.add_argument("--out", metavar="FILE", help="the results file (default: a new one in the arena folder of defcon-ai)")
    add_running(c)

    c = add("resume", "go on with matches that were interrupted")
    c.add_argument("file", metavar="FILE", help="the results file")
    add_running(c)

    c = add("summary", "print the tables of results files")
    c.add_argument("files", nargs="+", metavar="FILE")

    c = add("pilot", "let one of the built-in pilots play the match of the game client at DEFCON_API")
    c.add_argument("kind", choices=[kind for kind in SETTINGS if kind != "computer"])
    c.add_argument("--fierceness", type=float, default=0.5, help="0 waits to be attacked, 1 strikes at once")
    c.add_argument("--seed", type=int, help="for what the rules leave to chance")
    c.add_argument("--habits", type=int, choices=(0, 1), help="whether it may use what is known about the game's own computer players")
    c.add_argument("--doctrine", type=json.loads, metavar="JSON", help='standing orders, such as {"release": "when_attacked"}')
    commands.add_parser("janitor")                          # Not for people
    return parser


def _options(pairs: Sequence[str]) -> dict[str, Any]:
    options: dict[str, Any] = {}
    for pair in pairs:
        name, equals, value = pair.partition("=")
        if not equals:
            raise ToolFailure(f"{pair} is not NAME=VALUE.")
        try:
            options[name] = float(value) if "." in value else int(value)
        except ValueError:
            options[name] = value
    return options


def _begin(arguments: argparse.Namespace) -> tuple[Arena, list[Match]]:
    """The arena and its matches, from the command line."""
    options = {"at_once": max(1, arguments.at_once), "first_port": arguments.first_port, "program": arguments.program, "data": arguments.data}
    launcher.find_program(arguments.program)                # Says at once what is missing
    if arguments.command == "resume":
        return Arena.resume(Path(arguments.file).expanduser(), **options)
    pilots = [Pilot.parse(text) for text in arguments.pilot or ["autopilot"]]
    names = [pilot.name for pilot in pilots]
    twice = [name for name in names if names.count(name) > 1]
    if twice:
        raise ToolFailure(f"Two pilots are called {twice[0]}. Give them names: --pilot old=autopilot@FOLDER --pilot new=autopilot")
    out = Path(arguments.out).expanduser() if arguments.out else None
    if out and out.exists():
        raise ToolFailure(f"{out} exists already. Give another name, or go on with it: defcon-arena resume {out}")
    setup = Setup(arguments.ai, _options(arguments.option), arguments.speed, arguments.game_limit, 0.0, arguments.record)
    if arguments.like:
        matches = _again(read_results([Path(arguments.like).expanduser()]), names, arguments.apart, setup)[:arguments.matches]
        if not matches:
            raise ToolFailure(f"--matches {arguments.matches} leaves nothing to play.")
    else:
        lands = [session.territory_name(name) for name in arguments.territory] or list(TERRITORY_NAMES)
        matches = schedule(names, max(1, arguments.matches or 6), lands, arguments.apart, math.ceil(time.time() + sum(PREPARATION) * 1.5), options["at_once"])
    players = max(len(match.seats) for match in matches) + setup.ai
    if not 2 <= players <= len(TERRITORY_NAMES):
        raise ToolFailure(f"A match has 2 to {len(TERRITORY_NAMES)} players, this would be {players}.")
    setup.real_limit = arguments.real_limit or 1.5 * arguments.game_limit / setup.speed         # Only now: the speed of an earlier file counts more than that of the command line
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
    arena = Arena(setup, pilots, out or _file_of_its_own(), **options)
    arena.prepare(matches)
    return arena, matches


def _file_of_its_own() -> Path:
    """Results by the time of day. The folder beside the file is made at once, so that another arena that a script starts in the same second takes another name."""
    place, now = launcher.home() / "arena", time.strftime("%Y-%m-%d-%H%M%S.jsonl").removesuffix(".jsonl")
    place.mkdir(parents=True, exist_ok=True)
    for number in itertools.count(1):
        out = place / f"{now}{f'-{number}' if number > 1 else ''}.jsonl"
        with contextlib.suppress(FileExistsError):
            out.with_suffix("").mkdir()
            if not out.exists():
                return out
    raise AssertionError("There is always another number.")


def _again(before: Sequence[Result], names: Sequence[str], apart: bool, setup: Setup) -> list[Match]:
    """The matches of an earlier results file, for these pilots. Takes over the conditions into the setup."""
    if not before:
        raise ToolFailure("There are no results in that file.")
    if any((result["ai"], result["options"], result["speed"]) != (before[0]["ai"], before[0]["options"], before[0]["speed"]) for result in before):
        raise ToolFailure("The matches in that file were played under different conditions.")
    setup.ai, setup.options, setup.speed = before[0]["ai"], before[0]["options"], before[0]["speed"]
    lands: list[tuple[Any, tuple[str, ...]]] = []
    played, kept = Counter[Any](), Counter[Any]()
    for result in sorted(before, key=lambda result: result["match"]):
        place, who = (result["deal"], tuple(pilot["territory"] for pilot in result["pilots"])), tuple(pilot.get("name") for pilot in result["pilots"])
        played[place, who] += 1
        if played[place, who] > kept[place]:                # There are 256 deals, so in a long run the same players get one of them twice. Others on the same deal play the same match
            kept[place] += 1
            lands.append(place)
    if any(len(places) != (1 if apart else len(names)) for _, places in lands):
        raise ToolFailure("The matches in that file had another number of pilots.")
    seats = [(deal, [(name, places[0])]) for deal, places in lands for name in names] if apart else [(deal, list(zip(names, places))) for deal, places in lands]
    return [Match(number, deal, people) for number, (deal, people) in enumerate(seats, 1)]


def _run(arguments: argparse.Namespace) -> int:
    arena, matches = _begin(arguments)
    if not arguments.json:
        print(f"{len(matches)} match{'' if len(matches) == 1 else 'es'}, {arena.at_once} at a time. Results: {arena.out}" if matches else "All matches of this plan have been played.", flush=True)
    for name in ("SIGTERM", "SIGBREAK"):                    # Whoever ends us gets the same as with Ctrl+C
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), signal.default_int_handler)
    for number, result in enumerate(arena.run(matches), 1):
        print(json.dumps(result, ensure_ascii=False, separators=(",", ":")) if arguments.json else f"[{number}/{len(matches)}] {tell(result)}", flush=True)
    if not arguments.json:
        if arena.interrupted:
            print(f"Go on later with: defcon-arena resume {arena.out}")
        if arena.out.exists():
            print("\n" + describe(summary(read_results([arena.out]))), flush=True)
    return 130 if arena.interrupted else 0


def main(words: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(words)
    if arguments.command != "pilot":                        # A pilot has UTF-8 from the arena, and may run inside an older version of the package, which does not have this
        launcher.take_every_letter()
    try:
        if arguments.command == "janitor":
            keep_tidy(sys.stdin)
            return 0
        if arguments.command == "pilot":
            with GameClient.from_environment(name=f"pilot {arguments.kind}") as client:
                fly(arguments.kind, {"fierceness": arguments.fierceness, "seed": arguments.seed, "doctrine": arguments.doctrine}, client, sys.stdout)
            return 0
        if arguments.command == "summary":
            numbers = summary(read_results([Path(file).expanduser() for file in arguments.files]))
            print(json.dumps(numbers, ensure_ascii=False) if arguments.json else describe(numbers))
            return 0
        return _run(arguments)
    except DefconError as error:
        print(f"defcon-arena: {error.message}", file=sys.stderr)
        return 3 if isinstance(error, NotReachable) else 1
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:                                 # defcon-arena summary results.jsonl | head
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0


if __name__ == "__main__":
    sys.exit(main())
