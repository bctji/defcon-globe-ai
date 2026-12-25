"""The answers of the agent API as typed objects.

Fields may be added to the API at any time, so unknown ones are ignored here and stay readable in `raw`.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass, field, fields
from typing import Any, Mapping, TypeVar

T = TypeVar("T", bound="Record")
M = TypeVar("M", bound="Missile")

TERRITORY_NAMES = ("north_america", "south_america", "europe", "russia", "south_asia", "africa")
BUILDINGS = ("silo", "radar", "airbase")
SHIPS = ("battleship", "carrier", "sub")
AIRCRAFT = ("fighter", "bomber")
SPEEDS = (0, 1, 5, 10, 20)
EVENT_NAMES = ("phase", "defcon", "speed", "chat", "launch", "sighted", "lost", "destroyed", "city_hit", "placed", "arrived", "idle",
               "alliance", "vote", "victory_timer", "finished", "out_of_sync")


@dataclass
class Record:
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False, kw_only=True)

    @classmethod
    def read(cls: type[T], data: Mapping[str, Any]) -> T:
        """Takes over the known fields. A null keeps the default, except where the default is None anyway."""
        known = _FIELDS.get(cls) or _FIELDS.setdefault(cls, frozenset(f.name for f in fields(cls)) - {"raw"})
        return cls(**{name: value for name, value in data.items() if value is not None and name in known}, raw=dict(data))


_FIELDS: dict[type[Record], frozenset[str]] = {}        # Names of the fields of each record: a state has hundreds of records and is read twice a second


@dataclass
class Hello(Record):
    protocol: int = 0
    game: str = ""
    version: str = ""
    headless: bool = False


@dataclass
class Connection(Record):
    host: str = ""
    port: int = 0
    hosting: bool = False
    latency_real: float = 0.0
    in_sync: bool = True


@dataclass
class Seat(Record):
    """A team as `status` lists it."""

    id: int = -1
    name: str = ""
    kind: str = ""                  # me, human or cpu
    alliance: int = -1
    ready: bool = False
    territories: list[str] = field(default_factory=list)
    score: float = 0


@dataclass
class Status(Record):
    phase: str = "idle"             # idle, connecting, lobby, playing or finished
    connection: Connection | None = None
    team: int | None = None
    name: str = ""
    spectator: bool = False
    time: float = 0.0
    clock: str = ""
    defcon: int = 5
    next_defcon_in: float | None = None
    speed: float = 0
    speed_requests: dict[str, float] = field(default_factory=dict)
    speeds_allowed: list[int] = field(default_factory=list)
    teams: list[Seat] = field(default_factory=list)
    spectators: list[str] = field(default_factory=list)
    victory_timer: float | None = None
    winner: Any = None              # Id of a team
    draw: bool = False
    error: str | None = None
    can_see: bool | None = None     # Whether `screenshot` works. None: the client does not say

    @classmethod
    def read(cls, data: Mapping[str, Any]) -> "Status":
        status = super().read(data)
        if isinstance(status.connection, dict):
            status.connection = Connection.read(status.connection)
        status.teams = [Seat.read(team) for team in data.get("teams") or []]
        return status

    @property
    def other_humans(self) -> list[Seat]:
        return [seat for seat in self.teams if seat.kind == "human"]


@dataclass
class Me(Record):
    team: int = -1
    territories: list[str] = field(default_factory=list)
    units_left: dict[str, int] = field(default_factory=dict)
    credits: int | None = None
    nukes: dict[str, int] = field(default_factory=dict)
    population: int = 0
    population_start: int = 0
    score: float = 0
    kills: int = 0
    deaths: int = 0
    collateral: int = 0
    codes: bool = True


@dataclass
class Team(Record):
    id: int = -1
    name: str = ""
    kind: str = ""
    alliance: int = -1
    ally: bool = False
    ceasefire: bool | None = None   # None: we cannot know
    shares_radar: bool = False
    we_ceasefire: bool = False
    we_share_radar: bool = False
    territories: list[str] = field(default_factory=list)
    score: float = 0
    population: int = 0
    kills: int = 0
    deaths: int = 0


@dataclass
class Unit(Record):
    id: int = -1
    type: str = ""
    lon: float = 0.0
    lat: float = 0.0
    state: str = ""
    ready_in: float = 0.0
    switching_in: float = 0.0
    life: int = 0
    nukes: int | None = None
    fighters: int | None = None
    bombers: int | None = None
    radar: float = 0.0
    range: float | None = None      # None or 180 and more: anywhere
    target: Any = None
    queue: int = 0
    fleet: int | None = None
    fuel: float | None = None
    destination: Any = None
    landing: int | None = None      # The base that an aircraft is returning to
    heading: float | None = None
    speed: float | None = None

    @property
    def busy_for(self) -> float:
        """Game seconds until it can act."""
        return max(self.ready_in, self.switching_in)


@dataclass
class UnitState(Record):
    name: str = ""
    left: int = -1                  # -1 is unlimited
    range: float | None = None
    prepare: float = 0.0
    reload: float = 0.0
    defcon: int = 5
    allowed: bool = True
    reason: str | None = None


@dataclass
class UnitDetails(Unit):
    states: list[UnitState] = field(default_factory=list)

    @classmethod
    def read(cls, data: Mapping[str, Any]) -> "UnitDetails":
        unit = super().read(data)
        unit.states = [UnitState.read(state) for state in data.get("states") or []]
        return unit

    def option(self, state: str) -> UnitState | None:
        return next((option for option in self.states if option.name == state), None)


@dataclass
class Fleet(Record):
    id: int = -1
    lon: float = 0.0
    lat: float = 0.0
    units: list[int] = field(default_factory=list)
    moving: bool = False
    target: dict[str, float] | None = None
    eta: float | None = None
    speed: float = 0.0


@dataclass
class Enemy(Record):
    id: int = -1
    type: str = ""
    team: int = -1
    lon: float = 0.0
    lat: float = 0.0
    visible: bool = False
    seen_ago: float = 0.0
    state: str | None = None


@dataclass
class Place(Record):
    """A city or a building that a foreign missile can hit."""

    id: int = -1
    type: str = ""                  # city, silo, radar or airbase
    name: str | None = None         # Only cities have one
    team: int = -1
    lon: float = 0.0
    lat: float = 0.0


@dataclass
class Candidate(Place):
    inside: bool = False            # Within the ellipse. Otherwise it is only the nearest to it


@dataclass
class Estimate(Record):
    """Where a foreign missile will come down, as far as our radar can know it: in an ellipse that gets smaller while the missile flies."""

    quality: str = "none"           # none, bearing (we know its course, not how far it goes), wide or firm
    lon: float | None = None        # Middle of the ellipse. None: too early to tell
    lat: float | None = None
    semi_major: float | None = None         # Degrees
    semi_minor: float | None = None
    axis: float | None = None       # Bearing of the long axis
    places: list[Candidate] = field(default_factory=list)       # The two likeliest, best first
    places_inside: int = 0          # Also counts those that are not in `places`

    @classmethod
    def read(cls, data: Mapping[str, Any]) -> "Estimate":
        estimate = super().read(data)
        estimate.places = [Candidate.read(place) for place in data.get("places") or []]
        return estimate


@dataclass
class Missile(Record):
    """What is not known of a foreign missile is None. So is everything below `target` if the game is older than its threat board."""

    id: int = -1
    team: int = -1
    mine: bool = False
    lon: float = 0.0
    lat: float = 0.0
    altitude: float | None = None   # Metres, None if it is not on radar any more
    target: Any = None              # Of our own and of our allies': lon, lat, id, type, name
    impact_in: float | None = None
    impact_error: float | None = None       # How many seconds earlier or later it may come down
    estimate: Estimate | None = None        # Only of foreign ones
    fraction: float | None = None   # How much of its way is behind it
    mirv: bool = False              # Will split into several warheads. They are missiles of their own then
    split_in: float | None = None
    threatens: int | None = None    # What of ours it will hit, or may hit if other places are inside the ellipse as well
    state: str | None = None        # flight, split or disarm. Only of our own
    visible: bool = True
    seen_ago: float = 0.0
    heading: float | None = None
    speed: float | None = None

    @classmethod
    def read(cls: type[M], data: Mapping[str, Any]) -> M:
        missile = super().read(data)
        if isinstance(missile.estimate, dict):
            missile.estimate = Estimate.read(missile.estimate)
        return missile


@dataclass
class Waypoint(Record):
    lon: float = 0.0
    lat: float = 0.0
    altitude: float = 0.0
    eta: float = 0.0                # Seconds from now. The game calls it `in`

    @classmethod
    def read(cls, data: Mapping[str, Any]) -> "Waypoint":
        point = super().read(data)
        point.eta = float(data.get("in") or 0.0)
        return point


@dataclass
class Impact(Missile):
    """Answer of `impact`: a missile and the way ahead of it, as far as that is known."""

    path: list[Waypoint] = field(default_factory=list)      # From where it is now to where it comes down
    apogee: float | None = None

    @classmethod
    def read(cls, data: Mapping[str, Any]) -> "Impact":
        impact = super().read(data)
        impact.path = [Waypoint.read(point) for point in data.get("path") or []]
        return impact


@dataclass
class ThreatenedPlace(Place):
    """A place of ours that foreign missiles are coming to."""

    missiles: int = 0
    impact_in: float | None = None          # Of the first one
    impact_error: float | None = None
    certain: bool = False           # At least one of them can hit nothing else


@dataclass
class Threats(Record):
    """The threat board that people see: what is coming to us and our places only."""

    inbound: int = 0
    unresolved: int = 0             # On radar, but it is too early to tell where they are going
    first_impact_in: float | None = None
    places: list[ThreatenedPlace] = field(default_factory=list)

    @classmethod
    def read(cls, data: Mapping[str, Any]) -> "Threats":
        threats = super().read(data)
        threats.places = [ThreatenedPlace.read(place) for place in data.get("places") or []]
        return threats


@dataclass
class City(Record):
    id: int = -1
    name: str = ""
    team: int = -1
    lon: float = 0.0
    lat: float = 0.0
    population: int = 0
    population_start: int = 0
    capital: bool = False


@dataclass
class State(Record):
    """Answer of `state`. Sections that were not asked for are empty."""

    time: float = 0.0
    defcon: int = 5
    me: Me | None = None
    teams: list[Team] = field(default_factory=list)
    units: list[Unit] = field(default_factory=list)
    fleets: list[Fleet] = field(default_factory=list)
    allies: list[Enemy] = field(default_factory=list)       # Units of our allies that we see
    enemies: list[Enemy] = field(default_factory=list)
    nukes: list[Missile] = field(default_factory=list)
    cities: list[City] = field(default_factory=list)
    votes: list[dict[str, Any]] = field(default_factory=list)
    threats: Threats | None = None          # None: the game has no threat board yet

    @classmethod
    def read(cls, data: Mapping[str, Any]) -> "State":
        def section(kind: type[T], name: str) -> list[T]:
            return [kind.read(entry) for entry in data.get(name) or []]

        return cls(time=float(data.get("time") or 0.0), defcon=int(data.get("defcon") or 5),
                   me=Me.read(data["me"]) if data.get("me") else None,
                   teams=section(Team, "teams"), units=section(Unit, "units"), fleets=section(Fleet, "fleets"),
                   allies=section(Enemy, "allies"), enemies=section(Enemy, "enemies"), nukes=section(Missile, "nukes"), cities=section(City, "cities"),
                   votes=list(data.get("votes") or []), threats=Threats.read(data["threats"]) if data.get("threats") else None, raw=dict(data))


@dataclass
class Target(Record):
    id: int = -1
    type: str = ""
    name: str | None = None
    team: int = -1
    lon: float = 0.0
    lat: float = 0.0
    distance: float = 0.0
    odds: float = 0.0
    flight_time: float = 0.0
    population: int | None = None
    incoming: int = 0


@dataclass
class Spot(Record):
    """A suggestion of `suggest_placement`."""

    lon: float = 0.0
    lat: float = 0.0
    why: str = ""
    max_ships: int | None = None    # How large a fleet can be there


@dataclass
class Listing(Record):
    """A match that `find_games` found."""

    name: str = ""
    host: str = ""
    port: int = 0
    teams: int = 0
    max_teams: int = 0
    password: bool = False
    in_progress: bool = False
    version: str = ""


@dataclass
class Picture(Record):
    """Answer of `screenshot`: what the seat would see on the screen."""

    format: str = "png"
    width: int = 0
    height: int = 0
    data: str = ""                  # Base64
    view: str = "globe"
    lon: float = 0.0
    lat: float = 0.0
    zoom: float = 1.0
    time: float = 0.0
    marks: list[dict[str, Any]] = field(default_factory=list)       # Where the numbered things are: id, x, y

    @property
    def image(self) -> bytes:
        return base64.b64decode(self.data)

    @property
    def media_type(self) -> str:
        return f"image/{self.format or 'png'}"


@dataclass
class Event(Record):
    event: str = ""
    seq: int = 0
    time: float = 0.0
    data: dict[str, Any] = field(default_factory=dict)


@dataclass
class Waited(Record):
    reason: str = ""                # time, event, timeout or phase
    time: float = 0.0
    events: list[Event] = field(default_factory=list)
    last: int = 0                   # For `since` of the next call

    @classmethod
    def read(cls, data: Mapping[str, Any]) -> "Waited":
        waited = super().read(data)
        waited.events = [Event.read(event) for event in data.get("events") or []]
        return waited
