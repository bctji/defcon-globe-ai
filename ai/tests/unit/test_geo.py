"""Geometry on the globe. The formulas are held against what must be true on any sphere, at thousands of places, among them the poles and the
date line, and not against numbers that were worked out with the same formulas."""

from __future__ import annotations

import math
import random
from typing import Iterator

import pytest

from defcon_ai import geo

Point = tuple[float, float]

LONDON, NEW_YORK, SYDNEY, TOKYO = (-0.1, 51.5), (-74.0, 40.7), (151.2, -33.9), (139.7, 35.7)
NORTH_POLE, SOUTH_POLE = (0.0, 90.0), (0.0, -90.0)
SPECIAL: list[Point] = [(0.0, 0.0), (180.0, 0.0), (-180.0, 0.0), (179.99, 10.0), (-179.99, 10.0), (180.0, 60.0), (-180.0, -60.0), (45.0, 89.99), (-135.0, 89.99), (12.0, -89.99), LONDON, TOKYO]


def anywhere(seed: int, count: int = 2000) -> Iterator[random.Random]:
    """The same places in every run, spread evenly over the globe."""
    dice = random.Random(seed)
    for _ in range(count):
        yield dice


def place(dice: random.Random) -> Point:
    if dice.random() < 0.2:
        return dice.choice(SPECIAL)
    return dice.uniform(-180.0, 180.0), math.degrees(math.asin(dice.uniform(-1.0, 1.0)))


def vector(point: Point) -> tuple[float, float, float]:
    lon, lat = map(math.radians, point)
    return math.cos(lat) * math.cos(lon), math.cos(lat) * math.sin(lon), math.sin(lat)


def apart(a: Point, b: Point) -> float:
    """Degrees between two places, worked out another way than in geo.py."""
    return math.degrees(2 * math.asin(min(1.0, math.dist(vector(a), vector(b)) / 2)))


# ---------------------------------------------------------------------------------------------------------------------
# Distances and directions


@pytest.mark.parametrize("a, b, km", [(LONDON, NEW_YORK, 5570), (LONDON, SYDNEY, 16990), (TOKYO, NEW_YORK, 10850), (NORTH_POLE, SOUTH_POLE, 20015)])
def test_well_known_distances(a: Point, b: Point, km: float) -> None:
    assert geo.distance(*a, *b) * geo.KM_PER_DEGREE == pytest.approx(km, rel=0.005)


def test_distance_is_a_distance() -> None:
    for dice in anywhere(1):
        a, b, c = place(dice), place(dice), place(dice)
        there = geo.distance(*a, *b)
        assert there == pytest.approx(apart(a, b), abs=1e-5), (a, b)
        assert there == pytest.approx(geo.distance(*b, *a), abs=1e-9), (a, b)
        assert 0.0 <= there <= 180.0
        assert there <= geo.distance(*a, *c) + geo.distance(*c, *b) + 1e-9, (a, b, c)
        assert geo.distance(*a, *a) == pytest.approx(0.0, abs=1e-9), a


def test_distance_does_not_mind_the_date_line() -> None:
    assert geo.distance(179.5, 0.0, -179.5, 0.0) == pytest.approx(1.0)
    assert geo.distance(180.0, 40.0, -180.0, 40.0) == pytest.approx(0.0, abs=1e-9)
    assert geo.distance(-190.0, 10.0, 170.0, 10.0) == pytest.approx(0.0, abs=1e-9)


def test_all_meridians_meet_at_the_pole() -> None:
    for lon in range(-180, 181, 30):
        assert geo.distance(lon, 90.0, *LONDON) == pytest.approx(90.0 - LONDON[1])
        assert geo.distance(lon, 90.0, 17.0, 90.0) == pytest.approx(0.0, abs=1e-9)


@pytest.mark.parametrize("to, expected", [((0.0, 10.0), 0.0), ((10.0, 0.0), 90.0), ((0.0, -10.0), 180.0), ((-10.0, 0.0), 270.0), ((180.0, 80.0), 0.0)])
def test_bearing_counts_clockwise_from_north(to: Point, expected: float) -> None:
    assert geo.bearing(0.0, 0.0, *to) == pytest.approx(expected, abs=1e-6)


def test_bearing_across_the_date_line_is_the_short_way() -> None:
    assert geo.bearing(179.0, 0.0, -179.0, 0.0) == pytest.approx(90.0)
    assert geo.bearing(-179.0, 0.0, 179.0, 0.0) == pytest.approx(270.0)


def test_going_there_ends_there() -> None:
    """Bearing and distance to a place lead to that place."""
    for dice in anywhere(2):
        a, b = place(dice), place(dice)
        arc = geo.distance(*a, *b)
        if arc < 179.9:                             # From one end of the world every way leads to the other
            assert apart(geo.destination(*a, geo.bearing(*a, *b), arc), b) < 1e-5, (a, b)


def test_destination_is_as_far_away_as_asked_and_on_the_map() -> None:
    for dice in anywhere(3):
        start, heading, arc = place(dice), dice.uniform(-360.0, 360.0), dice.uniform(0.0, 180.0)
        lon, lat = geo.destination(*start, heading, arc)
        assert apart(start, (lon, lat)) == pytest.approx(arc, abs=1e-5), (start, heading, arc)
        assert -180.0 <= lon <= 180.0 and -90.0 <= lat <= 90.0


def test_way_points_lie_on_the_way() -> None:
    for dice in anywhere(4):
        a, b, part = place(dice), place(dice), dice.random()
        arc = geo.distance(*a, *b)
        if arc < 179.0:
            point = geo.between(*a, *b, part)
            assert apart(a, point) == pytest.approx(arc * part, abs=1e-5), (a, b, part)
            assert apart(point, b) == pytest.approx(arc * (1 - part), abs=1e-5), (a, b, part)


def test_the_short_way_over_the_arctic() -> None:
    """From Norway to Alaska a missile flies over the pole and not along the parallel."""
    lon, lat = geo.between(20.0, 65.0, -160.0, 65.0, 0.5)
    assert lat == pytest.approx(90.0, abs=1e-6)


def test_whoever_flies_to_the_pole_arrives_there() -> None:
    """Straight north for as long as there is north. From some places rounding makes a sine of it that is larger than 1."""
    for tenth in range(-890, 900):
        assert geo.destination(20.0, tenth / 10, 0.0, 90.0 - tenth / 10)[1] == pytest.approx(90.0, abs=1e-5), tenth / 10
        assert geo.destination(20.0, tenth / 10, 180.0, 90.0 + tenth / 10)[1] == pytest.approx(-90.0, abs=1e-5), tenth / 10


@pytest.mark.parametrize("pole", [NORTH_POLE, SOUTH_POLE], ids=["north", "south"])
def test_going_there_ends_there_from_a_pole(pole: Point) -> None:
    for dice in anywhere(5, 200):
        there = place(dice)
        assert apart(geo.destination(*pole, geo.bearing(*pole, *there), geo.distance(*pole, *there)), there) < 0.01, there


def test_track_offset_tells_ahead_and_beside() -> None:
    assert geo.track_offset(0.0, 0.0, 90.0, 10.0, 0.0) == pytest.approx((10.0, 0.0), abs=1e-9)
    ahead, beside = geo.track_offset(0.0, 0.0, 90.0, 10.0, -5.0)
    assert ahead == pytest.approx(10.0, abs=0.1) and beside == pytest.approx(5.0, abs=0.1), "south is to the right of somebody who goes east"
    ahead, _ = geo.track_offset(0.0, 0.0, 90.0, -10.0, 0.0)
    assert ahead == pytest.approx(-10.0), "what lies behind is a negative way ahead"
    assert geo.track_offset(179.0, 0.0, 90.0, -179.0, 0.0) == pytest.approx((2.0, 0.0), abs=1e-9)


def test_track_offset_leads_back_to_the_place() -> None:
    """Going ahead and then turning by a right angle ends at the place."""
    for dice in anywhere(6):
        start, to, heading = place(dice), place(dice), dice.uniform(0.0, 360.0)
        ahead, beside = geo.track_offset(*start, heading, *to)
        if abs(ahead) > 179.0 or abs(beside) > 89.0 or 90.0 - abs(start[1]) < 0.1:
            continue
        corner = geo.destination(*start, heading, ahead) if ahead >= 0 else geo.destination(*start, heading + 180.0, -ahead)
        if 90.0 - abs(corner[1]) < 0.1 or apart(corner, start) < 0.01:
            continue
        on = geo.bearing(*corner, *start) + (180.0 if ahead >= 0 else 0.0)          # The heading that the way has at the corner
        turned = geo.destination(*corner, on + (90.0 if beside >= 0 else -90.0), abs(beside))
        assert apart(turned, to) < 1e-3, (start, heading, to)


# ---------------------------------------------------------------------------------------------------------------------
# Centres, directions in words, positions in words


def test_the_middle_of_places() -> None:
    assert geo.middle([]) == (0.0, 0.0)
    assert geo.middle([LONDON]) == pytest.approx(LONDON)
    lon, lat = geo.middle([(170.0, 0.0), (-170.0, 0.0)])
    assert abs(lon) == pytest.approx(180.0) and lat == pytest.approx(0.0), "the middle of the Pacific, not the Gulf of Guinea"
    assert geo.middle([(0.0, 80.0), (180.0, 80.0), (90.0, 80.0), (-90.0, 80.0)])[1] == pytest.approx(90.0)


def test_the_middle_is_equally_far_from_two_places() -> None:
    for dice in anywhere(7):
        a, b = place(dice), place(dice)
        if geo.distance(*a, *b) < 179.0:
            middle = geo.middle([a, b])
            assert apart(middle, a) == pytest.approx(apart(middle, b), abs=1e-4), (a, b)


def test_places_that_cancel_out_have_no_middle() -> None:
    assert geo.middle([(0.0, 0.0), (180.0, 0.0)]) == (0.0, 0.0)
    assert geo.middle([NORTH_POLE, SOUTH_POLE]) == (0.0, 0.0)


@pytest.mark.parametrize("lon, wrapped", [(0.0, 0.0), (180.0, -180.0), (-180.0, -180.0), (190.0, -170.0), (-190.0, 170.0), (540.0, -180.0), (359.0, -1.0), (-359.0, 1.0)])
def test_longitudes_are_brought_home(lon: float, wrapped: float) -> None:
    assert geo.wrap_lon(lon) == pytest.approx(wrapped)


def test_longitudes_never_leave_the_map() -> None:
    assert -180.0 <= geo.wrap_lon(math.nextafter(-180.0, -181.0)) < 180.0


@pytest.mark.parametrize("heading, name", [(0, "N"), (11.2, "N"), (11.3, "NNE"), (45, "NE"), (90, "E"), (180, "S"), (270, "W"), (337.5, "NNW"), (348.8, "N"), (360, "N"), (-90, "W"), (765, "NE")])
def test_compass(heading: float, name: str) -> None:
    assert geo.compass(heading) == name


def test_compass_names_are_16_equal_parts() -> None:
    names = [geo.compass(step / 10.0) for step in range(3600)]
    assert len(set(names)) == 16
    assert all(names.count(name) == 225 for name in set(names))


@pytest.mark.parametrize("position, text", [((9.1, 48.2), "48N 9E"), ((-73.6, -0.2), "0N 74W"), ((180.0, 90.0), "90N 180E"), ((-179.7, -89.7), "90S 180W"), ((0.0, 0.0), "0N 0E"), ((-0.4, -0.4), "0N 0E"),
                                            ((-0.6, -0.6), "1S 1W")])
def test_positions_in_words(position: Point, text: str) -> None:
    assert geo.format_position(*position) == text


# ---------------------------------------------------------------------------------------------------------------------
# Missiles


def test_a_missile_starts_at_half_of_its_final_speed() -> None:
    """Flight times follow from the speed that the module describes: speed / 2 * (1 + f * f), f being the part of the way that is done."""
    for arc in (5.0, 55.0, 120.0, 180.0):
        steps = 20000
        flown = sum(arc / steps / (geo.NUKE_SPEED / 2 * (1 + ((step + 0.5) / steps) ** 2)) for step in range(steps))
        assert geo.nuke_time(arc) == pytest.approx(flown, rel=1e-6)


def test_time_left_falls_from_the_whole_flight_to_nothing() -> None:
    for arc in (10.0, 90.0, 170.0):
        left = [geo.nuke_time_left(arc, step / 100) for step in range(101)]
        assert left[0] == pytest.approx(geo.nuke_time(arc)) and left[-1] == 0.0
        assert all(later < earlier for earlier, later in zip(left, left[1:]))
        assert left[50] < left[0] * 0.5 + arc, "the second half is flown faster than the first"
    assert geo.nuke_time_left(50.0, -0.5) == geo.nuke_time(50.0) and geo.nuke_time_left(50.0, 1.5) == 0.0


def test_the_speed_tells_how_far_a_missile_is() -> None:
    for step in range(101):
        done = step / 100
        assert geo.nuke_part_done(geo.NUKE_SPEED / 2 * (1 + done * done)) == pytest.approx(done, abs=1e-6)
    assert geo.nuke_part_done(0.0) == 0.0 and geo.nuke_part_done(9.0) == 1.0


def test_a_missile_climbs_to_the_middle_of_its_way_and_falls_again() -> None:
    for arc in (3.0, 30.0, 90.0, 150.0, 179.0):
        heights = [geo.altitude(arc, step / 50) for step in range(51)]
        assert heights[0] == pytest.approx(0.0, abs=1.0) and heights[-1] == pytest.approx(0.0, abs=1.0)
        assert max(heights) == heights[25] == pytest.approx(geo.apogee(arc))
        assert all(before <= after for before, after in zip(heights[:26], heights[1:26]))
        assert heights == pytest.approx(heights[::-1], abs=1.0)
    assert geo.altitude(0.0, 0.5) == 0.0


def test_longer_flights_go_higher_up_to_a_quarter_of_the_globe() -> None:
    heights = [geo.apogee(float(arc)) for arc in range(0, 181)]
    assert heights[0] == 0.0
    assert all(lower < higher for lower, higher in zip(heights[:90], heights[1:91]))
    assert set(heights[90:]) == {heights[90]}
    assert 1.2e6 < heights[90] < 1.4e6, "about 1300 km, like a real long range missile"
