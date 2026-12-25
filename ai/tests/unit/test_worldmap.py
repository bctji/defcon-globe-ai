"""The map of letters and the table of land that it is drawn from."""

from __future__ import annotations

import re

import pytest

from defcon_ai.worldmap import VIEWS, Marker, draw, is_land, with_degrees

ANSI = re.compile(r"\033\[[0-9;]*m")


@pytest.mark.parametrize("lon, lat, land", [
    (2, 47, True), (-100, 40, True), (134, -25, True), (25, 10, True), (0, -85, True), (-42, 72, True), (100, 62, True),            # France ... Greenland, Siberia
    (-30, 40, False), (160, 0, False), (0, 0, False), (-140, 40, False), (75, -30, False), (0, 89, False), (28, 34, False)])        # Atlantic ... Mediterranean
def test_land_and_water(lon: float, lat: float, land: bool) -> None:
    assert is_land(lon, lat) is land


def test_about_three_tenths_of_the_earth_are_land() -> None:
    import math
    weights = {lat: math.cos(math.radians(lat + 0.5)) for lat in range(-90, 90)}
    land = sum(weight * sum(is_land(lon + 0.5, lat + 0.5) for lon in range(-180, 180)) for lat, weight in weights.items())
    assert land / (360 * sum(weights.values())) == pytest.approx(0.29, abs=0.02)


def test_the_edges_of_the_world_are_part_of_it() -> None:
    for lat in (90.0, 89.999, 60.0, 0.0, -60.0, -89.999, -90.0):
        for lon in (-180.0, 180.0, 179.999, -179.999, 360.0, -360.0, 540.0):
            assert is_land(lon, lat) in (True, False)
        assert is_land(180.0, lat) == is_land(-180.0, lat) == is_land(540.0, lat)
    assert is_land(0, -90) and not is_land(0, 90), "the south pole is on land, the north pole is not"


@pytest.mark.parametrize("view", list(VIEWS))
def test_every_view_can_be_drawn(view: str) -> None:
    west, south, east, north = VIEWS[view]
    for width in (20, 77, 160):
        lines = draw([], view, width)
        assert len(lines) == max(6, round(width * (north - south) / (east - west) * 0.5)), "a character is twice as high as wide"
        assert all(len(line) <= width and set(line) <= {".", " "} for line in lines)
        assert any("." in line for line in lines), "there is land in every view"


def test_a_map_is_never_too_small_to_read() -> None:
    lines = draw([], "world", 3)
    assert len(lines) >= 6 and max(map(len, lines)) <= 20


def found(lines: list[str], symbol: str) -> list[tuple[float, float]]:
    """Where a symbol stands, as parts of the width and the height."""
    width = 100
    return [((column + 0.5) / width, (row + 0.5) / len(lines)) for row, line in enumerate(lines) for column, letter in enumerate(line) if letter == symbol]


@pytest.mark.parametrize("lon, lat", [(0, 0), (-179.9, 80), (179.9, -59), (100, 50), (-74, 40.7), (180, 0), (-180, 0)])
def test_a_marker_stands_where_it_belongs(lon: float, lat: float) -> None:
    west, south, east, north = VIEWS["world"]
    lines = draw([Marker(lon, lat, "X")], "world", 100)
    (x, y), = found(lines, "X")
    assert x == pytest.approx(((lon - west) % 360) / (east - west), abs=0.011)
    assert y == pytest.approx((north - lat) / (north - south), abs=0.6 / len(lines))


@pytest.mark.parametrize("lon", [170, -170, 180, -180, 190])
def test_a_view_across_the_date_line(lon: float) -> None:
    """The Pacific and Russia reach over the date line, and what stands there may have its longitude from either side."""
    for view in ("pacific", "russia"):
        assert len(found(draw([Marker(lon, 60, "X")], view, 100), "X")) == 1, view


def test_a_view_that_is_given_as_a_window() -> None:
    """East may be less than west, when the date line lies between them."""
    lines = draw([Marker(-175, 0, "A"), Marker(175, 0, "B"), Marker(0, 0, "C")], (170.0, -10.0, -170.0, 10.0), 100)
    (a, _), (b, _) = *found(lines, "A"), *found(lines, "B")
    assert b < 0.5 < a
    assert found(lines, "C") == []


def test_what_lies_outside_is_not_drawn() -> None:
    assert found(draw([Marker(-74, 40.7, "X"), Marker(10, 80, "X"), Marker(10, 10, "X")], "europe", 100), "X") == []


def test_the_more_important_one_is_drawn() -> None:
    crowd = [Marker(10, 50, "a", rank=1), Marker(10, 50, "b", rank=7), Marker(10, 50, "c", rank=3), Marker(10, 50, "d", rank=7)]
    for markers in (crowd, crowd[::-1]):
        text = "".join(draw(markers, "europe", 100))
        assert ("b" in text) != ("d" in text) and "a" not in text and "c" not in text


def test_colours_are_only_paint() -> None:
    markers = [Marker(10, 50, "X", "31", 5), Marker(20, 60, "Y")]
    plain, painted = draw(markers, "europe", 60), draw(markers, "europe", 60, colour=True)
    assert [ANSI.sub("", line).rstrip() for line in painted] == plain
    assert "\033[1;31mX\033[0m" in "".join(painted)
    assert "\033" not in "".join(plain)


@pytest.mark.parametrize("view", [(-180.0, -60.0, 180.0, 85.0), (-75.0, 22.0, 15.0, 58.0), (145.0, -2.0, -155.0, 22.0), (10.0, 40.0, 28.0, 47.25)])
def test_positions_can_be_read_off_the_edges(view: tuple[float, float, float, float]) -> None:
    """A thing that stands at the degree of a bar is right under that bar, and the row it is in begins with its latitude."""
    west, south, east, north = view
    ruler, *rows = with_degrees(draw([], view), view)
    bars = [(match.start(), int(match[1]) * (-1 if match[2] == "W" else 1)) for match in re.finditer(r"\|(\d+)([EW]?)", ruler)]
    assert 5 <= len(bars) <= 14 and len(rows) == len(draw([], view))
    high = (north - south) / len(rows)
    for column, lon in bars:
        for lat in (south + 0.1, (south + north) / 2, north - 0.1):
            marked = with_degrees(draw([Marker(lon + 1e-6, lat, "X")], view), view)[1:]
            row, = (line for line in marked if "X" in line)
            assert abs(row.index("X") - column) <= 1
            said = re.match(r" *(\d+)([NS]?) ", row)
            assert said and abs(int(said[1]) * (-1 if said[2] == "S" else 1) - lat) <= high / 2 + 0.51
