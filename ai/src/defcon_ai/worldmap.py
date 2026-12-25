"""A world map for the terminal."""

from __future__ import annotations

import base64
import math
import zlib
from typing import Callable, Iterable, NamedTuple

from . import geo
from ._land import LAND

_CELLS = zlib.decompress(base64.b85decode(LAND))
STEPS = (1, 2, 5, 10, 15, 30, 45, 60)           # Degrees between two bars of the ruler

# West, south, east, north. West is greater than east where the date line is inside
VIEWS: dict[str, tuple[float, float, float, float]] = {
    "world": (-180, -60, 180, 85),
    "north_america": (-170, 15, -45, 78),
    "south_america": (-120, -58, -25, 33),
    "europe": (-32, 33, 48, 74),
    "russia": (22, 40, 192, 84),
    "south_asia": (28, -14, 152, 56),
    "africa": (-32, -40, 62, 40),
    "atlantic": (-85, -45, 20, 75),
    "pacific": (115, -45, 285, 66),
    "arctic": (-180, 50, 180, 89),
}


class Marker(NamedTuple):
    lon: float
    lat: float
    symbol: str             # One character
    colour: str = ""        # ANSI colour code such as "31", used when the map is drawn in colour
    rank: int = 0           # The highest one is drawn where several share a cell


def is_land(lon: float, lat: float) -> bool:
    """Whether a position is on land, to about a degree."""
    column = min(359, int(geo.wrap_lon(lon) + 180.0))
    row = min(179, max(0, int(90.0 - lat)))
    cell = row * 360 + column
    return bool(_CELLS[cell // 8] >> (cell % 8) & 1)


def draw(markers: Iterable[Marker], view: str | tuple[float, float, float, float] = "world", width: int = 100,
         colour: bool = False, ground: Callable[[float, float], str] | None = None) -> list[str]:
    """Lines of text: dots for land, blanks for sea, and the markers on top. `ground` can say another letter for a place (longitude, latitude)."""
    west, south, east, north = VIEWS[view] if isinstance(view, str) else view
    if east <= west:
        east += 360
    width = max(20, width)
    height = max(6, round(width * (north - south) / (east - west) * 0.5))       # Characters are twice as high as wide

    best: dict[tuple[int, int], Marker] = {}
    for marker in markers:
        lon = marker.lon
        while lon < west:
            lon += 360
        while lon >= west + 360:
            lon -= 360
        if lon > east or not south <= marker.lat <= north:
            continue
        cell = (min(height - 1, int((north - marker.lat) / (north - south) * height)),
                min(width - 1, int((lon - west) / (east - west) * width)))
        if cell not in best or marker.rank > best[cell].rank:
            best[cell] = marker

    lines = []
    for row in range(height):
        line = []
        lat = north - (row + 0.5) * (north - south) / height
        for column in range(width):
            found = best.get((row, column))
            if found:
                line.append(f"\033[1;{found.colour}m{found.symbol}\033[0m" if colour and found.colour else found.symbol)
            else:
                lon = west + (column + 0.5) * (east - west) / width
                letter = ground(lon, lat) if ground else ""
                land = letter or ("." if is_land(lon, lat) else " ")
                line.append(f"\033[2m{land}\033[0m" if colour and land != " " else land)
        lines.append("".join(line).rstrip())
    return lines


def with_degrees(lines: list[str], view: tuple[float, float, float, float], width: int = 100) -> list[str]:
    """The lines of `draw` with the latitude before each of them, and one on top where every bar stands above the degree of longitude that is written behind it."""
    west, south, east, north = view
    if east <= west:
        east += 360
    wide = (east - west) / width                # Degrees in a character
    step = next((step for step in STEPS if step / wide >= 8), STEPS[-1])
    ruler = [" "] * width
    for number in range(math.ceil(west / step), math.ceil(east / step)):        # A bar at the eastern edge would stand beside the map
        column, label = int((number * step - west) / wide + 1e-9), "|" + _degrees(geo.wrap_lon(number * step), "E", "W")
        ruler[column:column + len(label)] = label
    high = (north - south) / len(lines)
    return ["     " + "".join(ruler).rstrip(), *(f"{_degrees(north - (row + 0.5) * high, 'N', 'S'):>4} {line}".rstrip() for row, line in enumerate(lines))]


def _degrees(value: float, above: str, below: str) -> str:
    whole = round(value)
    return f"{abs(whole)}{above if whole > 0 else below if whole < 0 and whole > -180 else ''}"
