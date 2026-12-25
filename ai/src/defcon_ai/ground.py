"""Where each territory can build, and where its fleets can start.

The game says that only point by point (`can_place`), so it was asked once, every three degrees, and the answers are kept (`_ground.py`). What stands there already, and the room that
a formation needs, only the game knows.
"""

from __future__ import annotations

from collections.abc import Iterable

from ._ground import GROUND, LETTERS, NORTH, STEP
from .places import region_name

FEW = 3             # Points of a sea that are not worth a word


def spots(territories: Iterable[str], afloat: bool) -> list[tuple[float, float]]:
    """All points of the net on which these territories can build, or on which their fleets can start."""
    letters = {LETTERS[name].upper() if afloat else LETTERS[name] for name in territories if name in LETTERS}
    return [(float(column * STEP - 180), float(NORTH - row * STEP))
            for table in GROUND for row, line in enumerate(table.splitlines()) for column, letter in enumerate(line) if letter in letters]


def waters(territories: Iterable[str]) -> list[str]:
    """The seas in which the fleets of these territories can start, the largest first, and how far our part of each goes: "Barents Sea 72-78N 27-54E"."""
    seas: dict[str, list[tuple[float, float]]] = {}
    for lon, lat in spots(territories, afloat=True):
        seas.setdefault(region_name(lon, lat, "fleet"), []).append((lon, lat))
    return [f"{name} {_span([lat for _, lat in points], 'S', 'N')} {_span(_in_a_row([lon for lon, _ in points]), 'W', 'E')}"
            for name, points in sorted(seas.items(), key=lambda entry: -len(entry[1])) if len(points) > FEW]


def _in_a_row(lons: Iterable[float]) -> list[float]:
    """Longitudes from the west to the east, those behind the date line above 180."""
    known = sorted(set(lons))
    gaps = [(after - before, after) for before, after in zip(known, [*known[1:], known[0] + 360])]
    start = max(gaps)[1]
    return [lon if lon >= start else lon + 360 for lon in known] if start <= known[-1] else known


def _span(values: list[float], minus: str, plus: str) -> str:
    """From where to where: "72-78N", "12W-15E"."""
    ends = [(value + 180) % 360 - 180 if value > 180 else value for value in (min(values), max(values))]
    first, last = [(abs(round(end)), minus if end < 0 else plus) for end in ends]
    return f"{first[0]}{'' if first[1] == last[1] else first[1]}-{last[0]}{last[1]}"
