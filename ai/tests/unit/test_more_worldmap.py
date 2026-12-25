"""The land on the map of letters: whoever reads it looks at what stands on it, and wants to know whether that is on land or at sea."""

from __future__ import annotations

import pytest

from defcon_ai.worldmap import Marker, draw, is_land

WIDTH = 160


def under(view: str, lon: float, lat: float) -> str:
    """What the map has where something stands: a dot for land, a blank for the sea."""
    marked, bare = draw([Marker(lon, lat, "X")], view, WIDTH), draw([], view, WIDTH)
    (row, column), = [(row, line.index("X")) for row, line in enumerate(marked) if "X" in line]
    return bare[row].ljust(WIDTH)[column]


@pytest.mark.parametrize("view, place, lon, lat, land", [
    ("africa", "the Sahara", 10, 25, True), ("africa", "the sea off Angola", 5, -10, False), ("africa", "the Kalahari", 23, -22, True),
    ("south_america", "the Amazon", -60, -5, True), ("south_america", "the Atlantic off Florida", -60, 28, False),
    ("europe", "Poland", 20, 52, True), ("europe", "the ocean off Spain", -20, 42, False),
    ("pacific", "Nevada", -117, 40, True), ("pacific", "Alaska", -150, 64, True), ("pacific", "the sea around Hawaii", -160, 25, False), ("pacific", "Japan", 140, 37, True),
    ("russia", "the tip of Chukotka", -174, 66, True), ("russia", "the Bering Sea", -174, 58, False), ("russia", "the Urals", 60, 58, True)])
def test_what_stands_on_a_map_has_the_right_ground_under_it(view: str, place: str, lon: float, lat: float, land: bool) -> None:
    """On both sides of the equator and of the date line."""
    assert under(view, lon, lat) == ("." if land else " "), f"{place} on the map of {view}"


def test_towns_at_an_eastern_coast_are_on_land() -> None:
    """The table is exact to a degree. Half a degree less, and all of them drown."""
    towns = {"Boston": (-71.1, 42.3), "Miami": (-80.2, 26.3), "Natal": (-35.2, -5.8), "Buenos Aires": (-58.4, -34.6), "Dublin": (-6.3, 53.3), "Maputo": (32.6, -26.0)}
    assert [name for name, (lon, lat) in towns.items() if not is_land(lon, lat)] == []
