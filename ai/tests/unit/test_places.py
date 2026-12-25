"""Names for places, and places for names."""

from __future__ import annotations

import random

import pytest

from defcon_ai import geo
from defcon_ai.places import CLOSED_SEAS, LANDS, SEAS, TERRITORIES, PlaceNotFound, Region, describe, find_place, parse_position, region_name
from defcon_ai.models import TERRITORY_NAMES
from defcon_ai.worldmap import is_land
from defcon_testkit import defect

CITIES = [("London", -0.1, 51.5), ("Paris", 2.4, 48.9), ("Moscow", 37.6, 55.8), ("Washington, D.C.", -77.0, 38.9), ("N'Djamena", 15.0, 12.1), ("Rostov-On-Don", 39.7, 47.2), ("New York", -74.0, 40.8),
          ("The Hague", 4.3, 52.1), ("Saint Petersburg", 30.3, 59.9)]


# ---------------------------------------------------------------------------------------------------------------------
# The tables


@pytest.mark.parametrize("region", [*SEAS, *CLOSED_SEAS], ids=lambda region: f"{region.name} {region.lon:g}")
def test_who_was_sent_to_a_sea_is_reported_there(region: Region) -> None:
    """Whether ships can go there is asked in recorded/test_physics.py."""
    assert not is_land(region.lon, region.lat)
    assert region_name(region.lon, region.lat) == region.name


def test_lands_are_on_land() -> None:
    """To about a degree: narrow countries such as Norway or Malaya may have their middle beside the coast."""
    wet = [region.name for region in LANDS if not any(is_land(region.lon + east, region.lat + north) for east in (-2, -1, 0, 1, 2) for north in (-2, -1, 0, 1, 2))]
    assert wet == []


def test_the_tables_are_sound() -> None:
    for region in [*SEAS, *CLOSED_SEAS, *LANDS]:
        assert -180 <= region.lon <= 180 and -90 <= region.lat <= 90 and region.size > 0, region
        assert region.name == region.name.strip() and region.name.isascii(), region
    names = [region.name for region in [*SEAS, *CLOSED_SEAS, *LANDS]]
    assert {name for name in names if names.count(name) > 1} == {"Southern Ocean"}
    assert set(TERRITORIES) == set(TERRITORY_NAMES)


@pytest.mark.parametrize("lon, lat, name", [
    (3, 67, "Norwegian Sea"), (-40, 32, "Mid-Atlantic"), (2.4, 48.9, "France"), (37.6, 55.8, "Moscow region"), (-100, 40, "US Great Plains"), (0, 90, "Arctic Ocean"), (0, -90, "Antarctica"),
    (180, 0, "Central Pacific"), (-180, 0, "Central Pacific"), (179.9, 60, "Bering Sea"), (-179.9, 60, "Bering Sea"), (139, 36, "Japan"), (131, -14, "Northern Australia")])
def test_regions_that_everybody_knows(lon: float, lat: float, name: str) -> None:
    assert region_name(lon, lat) == name


def test_every_place_on_earth_has_a_name_that_fits() -> None:
    """Water is called after a sea and land after a land, and what gives the name is not at the other end of the world."""
    dice = random.Random(8)
    where = {region.name: region for region in LANDS}
    seas = {region.name for region in [*SEAS, *CLOSED_SEAS]}
    for _ in range(3000):
        lon, lat = dice.uniform(-180, 180), dice.uniform(-90, 90)
        name = region_name(lon, lat)
        assert (name in where) == is_land(lon, lat) and (name in seas) != (name in where), (lon, lat, name)
        if name in where:
            assert geo.distance(lon, lat, where[name].lon, where[name].lat) < max(35.0, 2.5 * where[name].size), (lon, lat, name)


def test_describe_has_name_and_position() -> None:
    assert describe(3.2, 66.8) == "Norwegian Sea 67N 3E"


# ---------------------------------------------------------------------------------------------------------------------
# Positions


@pytest.mark.parametrize("text, expected", [
    ("9.1,48.2", (9.1, 48.2)), ("9.1, 48.2", (9.1, 48.2)), ("(9.1, 48.2)", (9.1, 48.2)), ("-9.1 48.2", (-9.1, 48.2)), ("-73,-40", (-73.0, -40.0)), ("48.2N 9.1E", (9.1, 48.2)), ("9.1E 48.2N", (9.1, 48.2)),
    ("40s 73w", (-73.0, -40.0)), ("48\u00b0N, 9\u00b0E", (9.0, 48.0)), ("48 N 9 E", (9.0, 48.0)), ("180,90", (180.0, 90.0)), ("-180,-90", (-180.0, -90.0)), ("0N 180E", (180.0, 0.0)), ("  5,5  ", (5.0, 5.0))])
def test_positions_as_people_and_models_write_them(text: str, expected: tuple[float, float]) -> None:
    assert parse_position(text) == pytest.approx(expected)


@pytest.mark.parametrize("text", ["", "Paris", "48N", "48N 50N", "9E 10E", "12", "1,2,3", "9.1", "N E", "48.2X 9.1Y", "12 South Street 5 East Road"])
def test_what_is_no_position(text: str) -> None:
    assert parse_position(text) is None


@pytest.mark.parametrize("text", ["48.2,91", "181,0", "-181,0", "0,-90.5", "91N 0E", "0N 181E"])
def test_positions_that_do_not_exist(text: str) -> None:
    with pytest.raises(ValueError, match="not on the globe. Longitude comes first"):
        parse_position(text)


def test_what_a_report_says_can_be_given_back() -> None:
    """A position from a report, used in an order, leads to within a degree of where it was."""
    dice = random.Random(9)
    for _ in range(2000):
        lon, lat = dice.uniform(-180, 180), dice.uniform(-90, 90)
        text = geo.format_position(lon, lat)
        back = parse_position(text)
        assert back is not None and geo.distance(lon, lat, *back) < 0.75, (lon, lat, text)


# ---------------------------------------------------------------------------------------------------------------------
# Names


@pytest.mark.parametrize("region", [*SEAS, *CLOSED_SEAS, *LANDS], ids=lambda region: f"{region.name} {region.lon:g}")
def test_every_region_is_found_by_its_name(region: Region) -> None:
    name, lon, lat = find_place(region.name)
    assert name == region.name
    if name != "Southern Ocean":                    # Four places have this name, and it leads to the first of them
        assert (lon, lat) == (region.lon, region.lat)
    assert find_place(f"  the {region.name.upper()} ")[0] == region.name


@pytest.mark.parametrize("name, lon, lat", CITIES)
def test_every_city_is_found_by_its_name(name: str, lon: float, lat: float) -> None:
    for text in (name, name.lower(), f" {name} "):
        assert find_place(text, CITIES) == (name, lon, lat)


@pytest.mark.parametrize("text, name", [("Washington", "Washington, D.C."), ("washington dc", "Washington, D.C."), ("Ndjamena", "N'Djamena"), ("Rostov", "Rostov-On-Don"), ("rostov on don", "Rostov-On-Don"), ("Hague", "The Hague"),
                                        ("St Petersburg", "Saint Petersburg"), ("London, UK", "London"), ("Norwegain Sea", "Norwegian Sea"), ("the coast of Norway", "Norway"), ("Paris, France", "Paris")])
def test_names_that_are_not_quite_right(text: str, name: str) -> None:
    if text == "Paris, France":                     # A city and a land in one text: nobody can tell which is meant, and we say so
        with pytest.raises(PlaceNotFound, match="Did you mean one of: France, Paris"):
            find_place(text, CITIES)
    else:
        assert find_place(text, CITIES)[0] == name


def test_a_city_comes_before_a_region_of_the_same_name() -> None:
    assert find_place("Quebec", [("Quebec", -71.2, 46.8)]) == ("Quebec", -71.2, 46.8)


def test_positions_count_as_names() -> None:
    assert find_place("9.1,48.2") == ("48N 9E", 9.1, 48.2)
    with pytest.raises(ValueError, match="not on the globe"):
        find_place("9.1,98.2")


@pytest.mark.parametrize("text", ["", "   ", "the", "?!", "Atlantis", "xyzzy", "\u6771\u4eac"])
def test_places_that_do_not_exist(text: str) -> None:
    with pytest.raises(PlaceNotFound, match="I do not know a place called"):
        find_place(text, CITIES)


def test_a_name_that_fits_several_places_is_asked_back() -> None:
    with pytest.raises(PlaceNotFound, match=r"Did you mean one of: .*East China Sea.*South China Sea"):
        find_place("China Sea")
    with pytest.raises(PlaceNotFound):
        find_place("Norwegain Sea", exact=True)


@defect("places.py:146-153", "names are found inside of other words, and two letters are enough for a beginning, so that a city that is not in the match becomes some other place without a word")
@pytest.mark.parametrize("name, lon, lat", [("Tirana", 19.8, 41.3), ("Perugia", 12.4, 43.1), ("Mykolaiv", 32.0, 46.97), ("Akola", 77.0, 20.7), ("Cali", -76.5, 3.4), ("Fort-de-France", -61.1, 14.6),
                                            ("Port of Spain", -61.5, 10.7), ("Man", -7.5, 7.4), ("UK", -2.0, 54.0)], ids=lambda value: value if isinstance(value, str) else "")
def test_an_unknown_name_never_becomes_another_place(name: str, lon: float, lat: float) -> None:
    """Tirana has "iran" in it, Perugia "peru", Mykolaiv "kola", and Ukraine begins like the UK. An order to go there must fail, or lead there."""
    try:
        found = find_place(name)
    except PlaceNotFound:
        return
    assert geo.distance(lon, lat, *found[1:]) < 10, f"{name} was taken for {found[0]}, {geo.distance(lon, lat, *found[1:]):.0f} degrees away"
