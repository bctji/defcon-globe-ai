"""Geometry on the globe, and how a missile flies in the game.

Distances are degrees of arc along the great circle, positions are longitude (east positive) and latitude.
The missile formulas are those of source/world/nuke.cpp and source/world/sphere.cpp.
"""

from __future__ import annotations

import math
from typing import Any, Mapping

KM_PER_DEGREE = 111.19
EARTH_RADIUS_M = 6371000.0

# Speeds in degrees per game second. They are no constants, because only the game knows them: versions of it differ (missiles once flew at 0.30), and so do
# matches (with the option WorldScale at 200, aircraft and ships are half as fast). `Board` asks at the beginning of every match and hands the answer to
# `take_speeds`. Until then, and if the game does not say, these hold: what the present version does in the usual match.
NUKE_SPEED = 0.20           # At the end of the flight. It starts at half of that
SHIP_SPEED = 0.03
SUB_SPEED = 0.02
BOMBER_SPEED = 0.05
FIGHTER_SPEED = 0.10

_COMPASS = ("N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW")


def wrap_lon(lon: float) -> float:
    """Longitude within [-180, 180)."""
    wrapped = (lon + 180.0) % 360.0 - 180.0
    return wrapped if wrapped < 180.0 else -180.0           # A hair west of -180 the remainder is rounded up to 360


def distance(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    """Great-circle distance in degrees."""
    phi1, phi2, dlon = math.radians(lat1), math.radians(lat2), math.radians(lon2 - lon1)
    cross = math.hypot(math.cos(phi2) * math.sin(dlon),
                       math.cos(phi1) * math.sin(phi2) - math.sin(phi1) * math.cos(phi2) * math.cos(dlon))
    dot = math.sin(phi1) * math.sin(phi2) + math.cos(phi1) * math.cos(phi2) * math.cos(dlon)
    return math.degrees(math.atan2(cross, dot))


def bearing(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    """Direction in which the great circle leaves the first point. 0 is north, 90 is east."""
    phi1, phi2, dlon = math.radians(lat1), math.radians(lat2), math.radians(lon2 - lon1)
    east = math.sin(dlon) * math.cos(phi2)
    north = math.cos(phi1) * math.sin(phi2) - math.sin(phi1) * math.cos(phi2) * math.cos(dlon)
    return math.degrees(math.atan2(east, north)) % 360.0


def destination(lon: float, lat: float, bearing_deg: float, arc: float) -> tuple[float, float]:
    """Where you are after travelling `arc` degrees along the great circle."""
    phi, theta, delta = math.radians(lat), math.radians(bearing_deg), math.radians(arc)
    sin_phi2 = math.sin(phi) * math.cos(delta) + math.cos(phi) * math.sin(delta) * math.cos(theta)
    phi2 = math.asin(max(-1.0, min(1.0, sin_phi2)))
    dlon = math.atan2(math.sin(theta) * math.sin(delta), math.cos(phi) * math.cos(delta) - math.sin(phi) * math.sin(delta) * math.cos(theta))   # Also right at a pole
    return wrap_lon(lon + math.degrees(dlon)), math.degrees(phi2)


def between(lon1: float, lat1: float, lon2: float, lat2: float, fraction: float) -> tuple[float, float]:
    """The point that is `fraction` of the way along the great circle."""
    return destination(lon1, lat1, bearing(lon1, lat1, lon2, lat2), distance(lon1, lat1, lon2, lat2) * fraction)


def track_offset(lon: float, lat: float, heading: float, to_lon: float, to_lat: float) -> tuple[float, float]:
    """How far ahead and how far beside the great circle through (lon, lat) with this heading a point lies, in degrees."""
    arc = math.radians(distance(lon, lat, to_lon, to_lat))
    angle = math.radians(bearing(lon, lat, to_lon, to_lat) - heading)
    beside = math.asin(max(-1.0, min(1.0, math.sin(arc) * math.sin(angle))))
    ahead = math.atan2(math.sin(arc) * math.cos(angle), math.cos(arc))
    return math.degrees(ahead), math.degrees(beside)


def middle(points: list[tuple[float, float]]) -> tuple[float, float]:
    """Centre of some positions on the sphere, (0, 0) for none."""
    x = y = z = 0.0
    for lon, lat in points:
        x += math.cos(math.radians(lat)) * math.cos(math.radians(lon))
        y += math.cos(math.radians(lat)) * math.sin(math.radians(lon))
        z += math.sin(math.radians(lat))
    if abs(x) + abs(y) + abs(z) < 1e-9:
        return 0.0, 0.0
    return math.degrees(math.atan2(y, x)), math.degrees(math.atan2(z, math.hypot(x, y)))


def compass(heading: float) -> str:
    return _COMPASS[int((heading % 360.0) / 22.5 + 0.5) % 16]


def take_speeds(measured: Mapping[str, Any]) -> None:
    """Sets the speeds to what the game says: its answer to `measure` for a long way. What is not in it stays as it was."""
    global NUKE_SPEED, SHIP_SPEED, SUB_SPEED, BOMBER_SPEED, FIGHTER_SPEED

    def speed(before: float, way: str, time: str, factor: float = 1.0) -> float:
        if not measured.get(way) or not measured.get(time):
            return before
        return float(f"{factor * measured[way] / measured[time]:.3g}")          # The game rounds times to seconds, so there is no more to know

    NUKE_SPEED = speed(NUKE_SPEED, "distance", "nuke_time", 2 * math.atan(1.0))     # The way back from `nuke_time`
    BOMBER_SPEED = speed(BOMBER_SPEED, "distance", "bomber_time")
    FIGHTER_SPEED = speed(FIGHTER_SPEED, "distance", "fighter_time")
    ships = speed(SHIP_SPEED, "ship_distance", "ship_time")
    SUB_SPEED *= ships / SHIP_SPEED         # It says nothing about submarines, but they change along with the other ships
    SHIP_SPEED = ships


# ---------------------------------------------------------------------------------------------------------------------
# Missiles


def sailing_time(told: float, straight: float) -> tuple[float, str]:
    """How long a voyage takes, and what to say of it. `told`: what the game says, which plans over a coarse net and is too much whenever the way is not straight. `straight`: the time for
    the straight way. Of 22 voyages on the engine 19 took between 1.00 and 1.14 times the straight way, whatever the game had said, and that was up to twice as much; two in the high
    Arctic took 1.4 and 1.6 times. (runs/tools/lab/m3_eta.jsonl of the development folder)"""
    if told <= 1.1 * straight + 5:
        return told, f"{told:.0f} s"
    if told <= 2.2 * straight:
        return 1.08 * straight, f"about {1.08 * straight:.0f} s"
    if told <= 3.5 * straight:
        return 1.5 * straight, f"about {1.5 * straight:.0f} s, as there is no straight way"
    return told, f"up to {told:.0f} s, because it has to go a long way round"


def drag(arc: float) -> float:
    """Which part of its speed a fleet keeps when foreign warships are so many degrees away: the square of a tenth of that, and never less than a fifth. Battleships and carriers of anybody
    else count, in peace, too. Fleets of nothing but submarines are not slowed, and do not slow others. Measured on the 5b engine from 16 down to 3.9 degrees: 0.74 of full speed at 8.5,
    0.57 at 7.5, 0.43 at 6.5, 0.25 at 4.9, 0.20 from 4.4 on (runs/tools/after/drag.txt of the development folder)."""
    return max(0.2, min(1.0, (arc / 10.0) ** 2))


def nuke_time(arc: float) -> float:
    """Flight time of a missile in game seconds. It flies at speed/2 * (1 + f*f), where f is the part of the way done."""
    return arc / (NUKE_SPEED / 2) * math.atan(1.0)


def nuke_time_left(arc: float, done: float) -> float:
    """The same, for what is left of a flight over `arc` degrees of which the part `done` (0 to 1) is behind it."""
    return arc / (NUKE_SPEED / 2) * (math.atan(1.0) - math.atan(max(0.0, min(1.0, done))))


def nuke_part_done(speed: float) -> float:
    """The part of its way that a missile has behind it when it flies at this speed over the ground."""
    return math.sqrt(max(0.0, min(1.0, speed / (NUKE_SPEED / 2) - 1.0)))


def apogee(arc: float) -> float:
    """Greatest height in metres of a missile that flies `arc` degrees along the least-energy ellipse."""
    half = math.radians(min(arc, 90.0)) / 2
    return EARTH_RADIUS_M * (math.sin(half) + math.cos(half) - 1) / 2


def altitude(arc: float, done: float) -> float:
    """Height in metres of a missile that has the part `done` of its `arc` degrees behind it."""
    top = apogee(arc)
    top_radius = EARTH_RADIUS_M + top
    drop = top_radius - EARTH_RADIUS_M * math.cos(math.radians(arc / 2))
    if drop <= 0:
        return 0.0
    eccentricity = top / drop
    from_top = math.radians(arc * (done - 0.5))
    return max(0.0, top_radius * (1 - eccentricity) / (1 - eccentricity * math.cos(from_top)) - EARTH_RADIUS_M)


# ---------------------------------------------------------------------------------------------------------------------
# Text


def format_position(lon: float, lat: float) -> str:
    """48N 9E: short, and hard to get the wrong way round."""
    ns, ew = "S" if round(lat) < 0 else "N", "W" if round(lon) < 0 else "E"
    return f"{abs(round(lat))}{ns} {abs(round(lon))}{ew}"
