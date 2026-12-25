"""Eyes: pictures for models that can see, and a map of letters for everybody else.

The game draws what the seat would see on the screen (`screenshot` in docs/AGENT_API.md). A client without a graphics card answers
`no_graphics`, an older one does not know the method at all. Both mean the same here: this client cannot draw, use text.
"""

from __future__ import annotations

import math
import struct
from collections import Counter
from typing import Callable, Sequence

from . import geo
from ._ground import STEP
from .board import Board
from .errors import ApiError
from .ground import spots
from .models import SHIPS, Picture
from .report import clock, plural
from .worldmap import Marker, draw, is_land, with_degrees

CANNOT_DRAW = ("no_graphics", "unknown_method")
VIEW = "map"                        # One picture of the flat map has the whole war in it. The globe hides half of it, and its grid is bent
SIZES = {"map": (1456, 728), "globe": (1280, 800)}      # What the game draws if nobody says otherwise: 1352 and 1334 tokens, see `visual_tokens`
WIDTH, HEIGHT = SIZES[VIEW]
LARGEST = 2048
EXPLAIN_EVERY = 8                   # Pictures between two captions that say how to read them: a model forgets, and conversations get cut
LAYERS = ("radar", "orders", "nukes", "people", "territory")
TEAM_COLOURS = ("31", "32", "34", "33", "35", "36")         # Red, green, blue, yellow, magenta, cyan
LEGEND = "S silo  A airbase  R radar  W battleship  C carrier  U sub  F fighter  B bomber  (small letters: not yours)  * missile  o city with 2M people or more  , smaller city  . land"
OUR_GROUND = "  : land where you can build  ~ water where your fleets can start"
SYMBOLS = ("Diamonds are cities, white discs or orange rings explosions, lines with a small missile at the end missiles in flight. A silo looks like a launcher on a ramp, and "
           "like a triangle while it fires, a radar like a dish, an airbase like a tower beside a runway. A carrier has a tower at one end, a battleship slanted guns, a "
           "submarine a comb on its back; a fighter is a small aeroplane, a bomber an arrowhead. What is drawn in grey was there when it was last seen.")
SIGNS = ('"3 IN FLIGHT" at a red sign counts your missiles on their way to it, "3 IN QUEUE" those that are ordered and not fired yet. A yellow radiation sign is where somebody has '
         "just launched a missile.")
LABELS = ("The small labels are the names you give orders with: u57 is your unit, f2 your fleet, e210 a unit of somebody else, c4 a city. Each has the colour of its team, see the "
          "list in the corner. Trust the label for that: over water red symbols look pink and green ones turquoise. The degrees of the grid are at its edges.")
# What each layer adds to the picture. Said whenever a layer was asked for, because nobody can guess it
LAYER_SAYS = {
    "radar": "The light area is what your radar sees.",
    "orders": "Red circles are what your weapons are ordered to hit, blue circles where your units are going, white lines lead to targets that still wait in the queue.",
    "nukes": "Squares mark your units that still have nuclear weapons.",
    "people": "The glow shows where people live, the brighter the more.",
    "territory": "The colours show who holds which land, and in which waters his ships can be placed."}
_SYMBOLS = {"silo": ("S", 6), "airbase": ("A", 5), "radar": ("R", 4), "carrier": ("C", 5), "battleship": ("W", 4), "sub": ("U", 5), "fighter": ("F", 2),
            "bomber": ("B", 3)}


def visual_tokens(width: int, height: int) -> int:
    """What a picture costs a model that looks at it: one token for every patch of 28 by 28 pixels.

    Claude counts like this, and resizes pictures above 1568 tokens (4784 for Claude 4.7 and later) before it looks. Other vendors count
    differently, but in the same order of magnitude, so this is also the estimate for them.
    """
    return math.ceil(width / 28) * math.ceil(height / 28)


def image_size(data: bytes) -> tuple[int, int]:
    """Width and height of a PNG, from its header. (0, 0) if it is something else."""
    if len(data) >= 24 and data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR":
        width, height = struct.unpack(">II", data[16:24])
        return int(width), int(height)
    return 0, 0


def colour_of(team: int) -> str:
    return TEAM_COLOURS[team % len(TEAM_COLOURS)] if team >= 0 else "37"


def markers(board: Board) -> list[Marker]:
    """Everything that the board knows, as letters for the map."""
    me = board.me
    found = [Marker(city.lon, city.lat, "o" if city.population >= 2e6 else ",", colour_of(city.team), 1 + (city.population >= 5e6)) for city in board.state.cities]
    things: list[tuple[str, int, float, float]] = [(unit.type, me, unit.lon, unit.lat) for unit in board.state.units]
    things += [(other.type, other.team, other.lon, other.lat) for other in [*board.state.enemies, *board.state.allies]]
    for type, team, lon, lat in things:
        symbol, rank = _SYMBOLS.get(type, ("?", 3))
        found.append(Marker(lon, lat, symbol if team == me else symbol.lower(), colour_of(team), rank + 2))
    found += [Marker(missile.lon, missile.lat, "*", colour_of(missile.team), 9) for missile in board.state.nukes]
    return found


def window(lon: float, lat: float, zoom: float) -> tuple[float, float, float, float]:
    """West, south, east and north of what a zoom shows around a position, the way `worldmap.draw` wants it."""
    if zoom <= 1:
        return -180.0, -60.0, 180.0, 85.0
    wide, high = 360.0 / zoom, 145.0 / zoom
    south = max(-89.0, min(89.0 - high, lat - high / 2))
    west = lon - wide / 2
    while west < -180.0:
        west += 360.0
    return west, south, west + wide if west + wide <= 180.0 else west + wide - 360.0, south + high


def text_map(board: Board, lon: float | None = None, lat: float | None = None, zoom: float = 1.0, width: int = 100) -> str:
    """The map as lines of letters, with a line on top that says what it shows and one below that explains the letters."""
    view = window(lon if lon is not None else 0.0, lat if lat is not None else 0.0, zoom if lon is not None and lat is not None else 1.0)
    west, south, east, north = view
    title = f"Map at {clock(board.time)}, DEFCON {board.state.defcon}: longitude {west:.0f} to {east:.0f}, latitude {south:.0f} to {north:.0f}, north is up. " \
            "Every row begins with its latitude, and every bar in the first line stands above its longitude"
    ours = _our_ground(board)
    return "\n".join([title, *with_degrees(draw(markers(board), view, width, ground=ours), view, width), LEGEND + (OUR_GROUND if ours else "")])


def _our_ground(board: Board) -> Callable[[float, float], str] | None:
    """As long as there is something to place: where we can build, and where our fleets can start. That is known for every third degree, and between them it is a guess."""
    me = board.state.me
    if not me or board.state.defcon < 4 or not any(me.units_left.values()):
        return None
    land, water = (set(spots(me.territories, afloat)) for afloat in (False, True))

    def letter(lon: float, lat: float) -> str:
        spot = (geo.wrap_lon(float(STEP * round(lon / STEP))), float(STEP * round(lat / STEP)))
        return ":" if spot in land and is_land(lon, lat) else "~" if spot in water and not is_land(lon, lat) else ""

    return letter


class Eyes:
    """Takes pictures for one seat, and remembers whether that works at all and what the pictures have cost."""

    def __init__(self, board: Board, width: int | None = None, height: int | None = None) -> None:
        self.board = board
        self.width, self.height = width and min(width, LARGEST), height and min(height, LARGEST)       # None: what suits the view
        self.blind: str | None = None           # Why the client cannot draw, once it has said so
        self.taken = 0
        self.tokens = 0                         # Estimate for all pictures so far, see `visual_tokens`
        self.layers: tuple[str, ...] | None = None              # What was asked for with the last picture

    def can_see(self) -> bool:
        """Whether asking for a picture is worth a try. A client can get its window later, so `status` has the last word."""
        if self.board.status.can_see is not None:
            return bool(self.board.status.can_see)
        return self.blind is None

    def look(self, lon: float | None = None, lat: float | None = None, zoom: float = 1.0, view: str = VIEW, layers: Sequence[str] | None = None,
             marks: bool = True, interface: bool = False, width: int | None = None, height: int | None = None) -> Picture | None:
        """A picture, or None if the client cannot draw: `blind` says why. Other refusals are raised."""
        if not self.can_see():
            self.blind = self.blind or "The game client runs without graphics."
            return None
        try:
            usual = SIZES.get(view, SIZES[VIEW])
            picture = self.board.client.screenshot(view, lon, lat, zoom, width or self.width or usual[0], height or self.height or usual[1], marks, layers, interface)
        except ApiError as error:
            if error.code not in CANNOT_DRAW:
                raise
            self.blind = error.message if error.code == "no_graphics" else "This version of the game cannot take pictures yet."
            return None
        self.blind = None
        self.layers = None if layers is None else tuple(layers)
        if not picture.width or not picture.height:
            picture.width, picture.height = image_size(picture.image)
        self.taken += 1
        self.tokens += visual_tokens(picture.width, picture.height)
        return picture

    def caption(self, picture: Picture) -> str:
        """What a model needs to know to read the picture, and to give orders to what it sees. The long version comes with the first picture and then now and then."""
        what = "The earth as a globe" if picture.view == "globe" else "The flat map"
        east = f"{abs(picture.lon):.0f}{'E' if picture.lon >= 0 else 'W'}"
        north = f"{abs(picture.lat):.0f}{'N' if picture.lat >= 0 else 'S'}"
        about = f"Picture at {clock(picture.time)}: {what}, centred on {east} {north}, zoom {picture.zoom:g}, {picture.width}x{picture.height} pixels, north is up."
        long = self.taken % EXPLAIN_EVERY == 1
        parts = [about]
        if long:
            parts += ["It shows what your seat sees, nothing more.", SYMBOLS, SIGNS]
        parts += [LAYER_SAYS[layer] for layer in (self.layers if self.layers is not None else ("orders",) if long else ()) if layer in LAYER_SAYS]
        if picture.marks:
            parts += [LABELS if long else "Labels: u your unit, f your fleet, e somebody else's unit, c city.", self.unlabelled(picture)]
        return " ".join(filter(None, parts))

    def unlabelled(self, picture: Picture) -> str:
        """What had no room for its label. The ships of a fleet that has its own are not missed."""
        named = {mark.get("id") for mark in picture.marks if mark.get("type") == "fleet" and mark.get("shown") is not False}
        sailing = {unit.id for unit in self.board.state.units if unit.fleet in named} if named else set()
        missing = Counter(str(mark.get("type")) for mark in picture.marks if mark.get("shown") is False and not (mark.get("type") in SHIPS and mark.get("id") in sailing))
        if not missing:
            return ""
        things = ", ".join(f"{count} cities" if thing == "city" and count > 1 else plural(count, thing) for thing, count in missing.most_common())
        return f"Without a label for lack of room: {things}. Zoom in to see their names."
