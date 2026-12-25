"""Whoever names a place sends somebody there, so a name must lead to the right place or be refused. It must never lead to another place without a word."""

from __future__ import annotations

import pytest

from defcon_ai import geo, places
from defcon_ai.places import AREAS, CLOSED_SEAS, LANDS, SEAS, TERRITORIES, PlaceNotFound, Region, find_place
from defcon_testkit.tape import tape

TABLES = [*SEAS, *CLOSED_SEAS, *LANDS, *AREAS]
CITIES = [("Moscow", 37.6, 55.8), ("Saint Petersburg", 30.3, 59.9), ("Kyiv", 30.5, 50.4), ("London", -0.1, 51.5), ("Birmingham", -1.9, 52.5), ("Birmingham", -86.8, 33.5), ("Paris", 2.4, 48.9), ("Berlin", 13.4, 52.5),
          ("Krakow", 19.9, 50.1), ("Sao Paulo", -46.6, -23.5), ("Bogota", -74.1, 4.6), ("Belem", -48.5, -1.4), ("Rio De Janeiro", -43.2, -22.9), ("Porto Alegre", -51.2, -30.0), ("New York", -74.0, 40.7),
          ("St. Louis", -90.2, 38.6), ("Chicago", -87.6, 41.9), ("Washington, D.C.", -77.0, 38.9), ("Mexico City", -99.1, 19.4), ("Cairo", 31.2, 30.0), ("Lagos", 3.4, 6.5), ("N'Djamena", 15.0, 12.1), ("Asmara", 38.9, 15.3),
          ("Addis Ababa", 38.7, 9.0), ("Beijing", 116.4, 39.9), ("Mumbai", 72.9, 19.1), ("Hong Kong", 114.2, 22.3), ("Xi'An", 108.9, 34.3), ("Rostov-On-Don", 39.7, 47.2), ("Tyumen", 65.5, 57.2), ("Samara", 50.2, 53.2),
          ("Harare", 31.0, -17.8), ("Monterrey", -100.3, 25.7), ("New Orleans", -90.1, 30.0), ("Vitoria", -40.3, -20.3)]


def refusal(text: str, cities: list[tuple[str, float, float]] = CITIES, exact: bool = False) -> str:
    with pytest.raises(PlaceNotFound) as refused:
        found = find_place(text, cities, exact)
        pytest.fail(f"{text} was taken for {found}")
    return str(refused.value)


# ---------------------------------------------------------------------------------------------------------------------
# The tables


@pytest.mark.parametrize("region", TABLES, ids=lambda region: f"{region.name} {region.lon:g}")
def test_every_name_is_itself_however_it_is_written(region: Region) -> None:
    name = region.name
    for text in (name, name.lower(), name.upper(), f"the {name}", name.replace(" ", "-"), name.replace("-", " "), name.replace(" the ", " ").replace(" ", ""), f" {name}. ", f"near {name}", f"around the {name}"):
        assert find_place(text)[0] == name, text
    if name != "Southern Ocean":
        assert find_place(name)[1:] == (region.lon, region.lat)


def test_no_name_is_in_two_tables() -> None:
    keys = [places._key(region.name) for region in TABLES]
    assert {key for key in keys if keys.count(key) > 1} == {"southern ocean"}
    assert all(-180 <= region.lon <= 180 and -90 <= region.lat <= 90 and region.size > 0 for region in AREAS)


def test_every_other_name_leads_to_something_that_there_is() -> None:
    known, cities = {places._key(region.name) for region in TABLES}, set()
    for other, key in places._other_names().items():
        assert other not in known, f"{other} has a place of its own"
        if key not in known:
            cities.add(key)
    assert cities == {"new york", "washington dc", "los angeles", "rio de janeiro", "addis ababa", "kyiv", "lviv", "dnipro", "saint petersburg", "volgograd", "yekaterinburg", "mumbai", "kolkata", "chennai", "bengaluru",
                      "ho chi minh city", "yangon", "beijing", "nanjing"}, "cities as the game writes them, if they are in the match"
    refusal("Bombay", [])


@pytest.mark.parametrize("code, text", TERRITORIES.items())
def test_a_territory_is_known_by_all_names_that_we_use(code: str, text: str) -> None:
    """Its code in the lobby, and the words of the briefing with and without what is in brackets."""
    middle = find_place(text)
    assert find_place(code) == find_place(code.replace("_", " ").title()) == find_place(text.split(" (")[0]) == middle


# ---------------------------------------------------------------------------------------------------------------------
# What leaves no doubt


@pytest.mark.parametrize("text, name", [
    ("S\u00e3o Paulo", "Sao Paulo"), ("BOGOT\u00c1", "Bogota"), ("Krak\u00f3w", "Krakow"), ("Bel\u00e9m", "Belem"),
    ("St. Petersburg", "Saint Petersburg"), ("St Petersburg", "Saint Petersburg"), ("Saint-Petersburg", "Saint Petersburg"), ("Sankt Petersburg", "Saint Petersburg"), ("Saint Louis", "St. Louis"), ("St Louis", "St. Louis"),
    ("Washington", "Washington, D.C."), ("Washington DC", "Washington, D.C."), ("Ndjamena", "N'Djamena"), ("Xian", "Xi'An"), ("Hong-Kong", "Hong Kong"), ("Rostov", "Rostov-On-Don"), ("Rio", "Rio De Janeiro"),
    ("Rio de Janiero", "Rio De Janeiro"), ("Addis Abeba", "Addis Ababa"), ("NYC", "New York"), ("New York City", "New York"), ("Kiev", "Kyiv"), ("Bombay", "Mumbai"), ("Peking", "Beijing"),
    ("city of London", "London"), ("London area", "London"), ("near Moscow", "Moscow"), ("London (c14)", "London"), ("Chicago, Illinois", "Chicago"),
    ("Moscow, Russia", "Moscow"), ("Russia, Moscow", "Moscow"), ("Paris France", "Paris"), ("London, UK", "London"), ("London (England)", "London"), ("Berlin, Germany", "Berlin"), ("Cairo, Egypt", "Cairo"), ("Lagos, Nigeria", "Lagos"),
    ("Asmara, Eritrea", "Asmara"), ("Beijing, China", "Beijing"), ("Mumbai, India", "Mumbai"), ("New York, USA", "New York"),
    ("UK", "Britain"), ("U.K.", "Britain"), ("Great Britain", "Britain"), ("USA", "United States"), ("the U.S.", "United States"), ("United States of America", "United States"), ("USSR", "Russia"), ("Asia", "Southern Asia"),
    ("C\u00f4te d\u2019Ivoire", "Ivory Coast"), ("Myanmar", "Burma"), ("Democratic Republic of the Congo", "Congo"), ("Kingdom of Saudi Arabia", "Saudi Arabia"), ("Northern Italy", "Italy"), ("the north of Norway", "Norway"),
    ("Barents", "Barents Sea"), ("Black", "Black Sea"), ("Hudson", "Hudson Bay"), ("Norwegain Sea", "Norwegian Sea"), ("Phillipine Sea", "Philippine Sea"), ("US East Coast", "US East Coast waters"),
])
def test_another_spelling_or_another_name_of_the_same_place(text: str, name: str) -> None:
    assert find_place(text, CITIES)[0] == name


def test_the_country_says_which_of_two_cities_is_meant() -> None:
    assert find_place("Birmingham, UK", CITIES)[1:] == (-1.9, 52.5) and find_place("Birmingham, USA", CITIES)[1:] == (-86.8, 33.5)
    assert refusal("Birmingham") == "There are 2 places called Birmingham: 52N 2W, 34N 87W. Use one of these positions."


# ---------------------------------------------------------------------------------------------------------------------
# What does


@pytest.mark.parametrize("text, offered", [
    ("North Atlantic", ["Northeast Atlantic", "Northwest Atlantic"]), ("Mediterranean", ["Eastern Mediterranean", "Western Mediterranean"]), ("Mediterranean Sea", ["Eastern Mediterranean", "Western Mediterranean"]),
    ("China Sea", ["East China Sea", "South China Sea"]), ("Baltic", ["Baltic Sea", "Baltic states"]), ("Indian Ocean", ["Central Indian Ocean", "Southwest Indian Ocean"]), ("Paris, Texas", ["Paris", "Texas"]),
    ("Iran Iraq", ["Iran", "Iraq"]), ("Eastern Russia", ["Russia", "Russian Far East"]), ("Sea of Norway", ["Norway"]), ("Okhotsk", ["Sea of Okhotsk"]), ("Moskow", ["Moscow"]),
])
def test_what_can_be_two_places_is_refused_with_both(text: str, offered: list[str]) -> None:
    message = refusal(text)
    assert message.startswith(f'I do not know a place called "{text}". Did you mean one of: ') and all(name in message for name in offered)


@pytest.mark.parametrize("text", ["Yumen", "Samarra", "Harar", "Victoria", "Monterey", "Kindia", "Arica", "Porto", "York", "Orleans", "Cape Coast", "San Luis", "Port of Spain", "Tirana", "Man", "New Mexico", "New England",
                                  "East London", "Southwest Pacific", "Northwest Indian Ocean", "Southeast Atlantic", "Holy Land", "Georgia"])
def test_a_real_name_that_we_do_not_know_is_not_taken_for_one_that_is_nearly_the_same(text: str) -> None:
    """Most of them are cities of the game that are not in every match, a letter or a word away from one that is."""
    refusal(text)


@pytest.mark.parametrize("text", ["", " ", "the", "of", "near", "(", ",", ", Russia", "?!", "Atlantis", "x" * 5000, "\u6771\u4eac"])
def test_what_is_no_name_at_all(text: str) -> None:
    if text == ", Russia":
        assert find_place(text, CITIES)[0] == "Russia"
    else:
        refusal(text)


def test_exact_means_the_names_as_they_are() -> None:
    """For taking a list of places apart: "Beijing, China" is one place and not two."""
    assert find_place("norwegian sea", CITIES, exact=True)[0] == "Norwegian Sea" and find_place("Mexico City", CITIES, exact=True)[0] == "Mexico City"
    for text in ("UK", "China", "Washington", "Norwegain Sea", "Moscow, Russia", "near Moscow"):
        assert "Did you mean" not in refusal(text, exact=True)


@pytest.mark.parametrize("text, where", [("San Jose, USA", (-84.1, 9.9)), ("Panama City, United States", (-79.5, 9.0)), ("London, Canada", (-0.1, 51.5)), ("Athens, USA", (23.7, 38.0)), ("Los Angeles, Chile", (-118.2, 34.0))])
def test_a_namesake_in_another_country_is_not_the_one_that_was_meant(text: str, where: tuple[float, float]) -> None:
    """The one that was meant is not in this match. The other is in the middle of another land, or far away."""
    name, _, country = text.partition(", ")
    message = refusal(text, [(name, *where)])
    assert name in message and find_place(country)[0] in message
    assert find_place(name, [(name, *where)])[1:] == where


@pytest.mark.parametrize("name, country, lon, lat", [("Harbin", "China", 126.6, 45.8), ("Urumqi", "China", 87.6, 43.8), ("Lubumbashi", "DR Congo", 27.5, -11.7), ("Strasbourg", "France", 7.8, 48.6), ("Anadyr", "Russia", 177.5, 64.7),
                                                     ("El Paso", "USA", -106.5, 31.8), ("Tijuana", "Mexico", -117.0, 32.5), ("Halifax", "Canada", -63.6, 44.6), ("Punta Arenas", "Chile", -70.9, -53.2)])
def test_a_city_at_the_edge_of_its_country(name: str, country: str, lon: float, lat: float) -> None:
    assert find_place(f"{name}, {country}", [(name, lon, lat)]) == (name, lon, lat)


def test_a_city_in_an_area_that_is_not_round() -> None:
    """Russia is thought of as a circle around the Urals, and Vladivostok belongs to it."""
    assert find_place("Vladivostok, Russia", [("Vladivostok", 131.9, 43.1)])[0] == "Vladivostok"
    assert find_place("Seattle, USA", [("Seattle", -122.3, 47.6)])[0] == "Seattle" and find_place("Mexicali, Mexico", [("Mexicali", -115.5, 32.7)])[0] == "Mexicali"
    assert geo.distance(131.9, 43.1, 66, 58) > 35


# ---------------------------------------------------------------------------------------------------------------------
# What stands there decides between land and water


@pytest.mark.parametrize("lon, lat, what, name", [(-4.4, 57.7, "airbase", "Britain"), (-23.9, 64.5, "radar", "Iceland"), (14.7, 38.5, "silo", "Italy"), (30.2, 45.5, "silo", "Ukraine"), (73.4, 70.0, "airbase", "Yamal"),
                                                  (-15.3, 65.2, "carrier", "Norwegian Sea"), (120.4, 17.4, "sub", "South China Sea"), (48.0, 80.6, "fleet", "Arctic Ocean"), (-0.1, 51.5, "city", "Britain")])
def test_a_building_is_on_land_and_a_ship_at_sea(lon: float, lat: float, what: str, name: str) -> None:
    """Positions of the recorded matches. The map of the land is exact to a degree, and has some of them on the wrong side of the coast."""
    assert places.region_name(lon, lat, what) == name and places.describe(lon, lat, what).startswith(f"{name} ")


@pytest.mark.parametrize("what", [None, "fighter", "bomber", "nuke", "something new"])
def test_what_can_be_anywhere_is_named_by_the_map(what: str | None) -> None:
    assert places.region_name(-23.9, 64.5, what) == places.region_name(-23.9, 64.5) == "Denmark Strait"
    assert places.region_name(-19.0, 65.0, what) == "Iceland"


def test_every_building_and_every_ship_of_the_recorded_matches() -> None:
    lands, seas = {region.name for region in LANDS}, {region.name for region in [*SEAS, *CLOSED_SEAS]}
    seen, moved = 0, 0
    for name in ("match", "russia", "seas", "tools", "worlds"):
        for state in (exchange.result for exchange in tape(name).exchanges if exchange.method == "state" and isinstance(exchange.result, dict)):
            for thing in [*(state.get("units") or []), *(state.get("enemies") or [])]:
                kind = thing["type"]
                if kind in ("silo", "airbase", "radar", "battleship", "carrier", "sub"):
                    seen += 1
                    moved += places.region_name(thing["lon"], thing["lat"], kind) != places.region_name(thing["lon"], thing["lat"])
                    assert places.region_name(thing["lon"], thing["lat"], kind) in (lands if kind in ("silo", "airbase", "radar") else seas)
    assert seen > 2000 and moved > 100, "the type matters"
