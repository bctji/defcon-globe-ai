"""Names for places. A language model knows where the Norwegian Sea is, but not what is at 67.0, 3.0.

`region_name` describes a position, `find_place` finds the position that a person or a model meant.
"""

from __future__ import annotations

import difflib
import re
from typing import Iterable, NamedTuple

from . import geo
from .worldmap import is_land


class Region(NamedTuple):
    name: str
    lon: float
    lat: float
    size: float             # Radius in degrees that the name roughly covers
    sea: bool


def _table(sea: bool, text: str) -> list[Region]:
    rows = []
    for entry in text.replace("\n", ";").split(";"):
        if entry.strip():
            name, lon, lat, size = entry.strip().rsplit(None, 3)
            rows.append(Region(name, float(lon), float(lat), float(size), sea))
    return rows


# The positions of these seas take a fleet of six ships. The game has a coarse map of its own for where ships can go, with straits
# closed and whole seas missing, and it has the last word: tests/live/test_seas_live.py asks it about every position here.

SEAS = _table(True, """
    Northwest Atlantic -52 42 9; Northeast Atlantic -20 50 10; Mid-Atlantic -37 32 12; Sargasso Sea -62 30 8
    US East Coast waters -70 33 5; Caribbean Sea -75 18 7; Tropical Atlantic -30 6 13
    Gulf of Guinea 2 -1 8; South Atlantic -15 -27 17; Southwest Atlantic -47 -42 10; Waters off Brazil -32 -19 6
    Norwegian Sea 1 67 7; Greenland Sea -6 75 7
    Waters off Portugal -15 40 5
    Denmark Strait -29 64 5; Labrador Sea -50 57 6
    Barents Sea 42 74 8; Kara Sea 76 78 7; Laptev Sea 133 78 7; East Siberian Sea 164 76 7; Arctic Ocean 0 85 11
    Beaufort Sea -139 76 8; Bering Sea -177 58 8; Sea of Okhotsk 150 50 7; Gulf of Alaska -146 54 8
    North Pacific -175 42 16; Northeast Pacific -138 38 10; US West Coast waters -129 36 5; Northwest Pacific 160 42 11
    Waters off Japan 146 35 6; East China Sea 129 29 5; Philippine Sea 134 20 9
    South China Sea 116 13 8; Western Pacific 157 12 12; Central Pacific -165 14 17; Tropical East Pacific -108 6 13
    Southeast Pacific -90 -28 17; South Pacific -135 -35 21; Coral Sea 156 -17 9; Tasman Sea 160 -38 8
    Arabian Sea 64 14 9; Bay of Bengal 89 13 7; Central Indian Ocean 77 -10 12; Southwest Indian Ocean 55 -30 11
    Western Indian Ocean 56 -4 9; Southeast Indian Ocean 100 -28 13
    Waters off South Africa 17 -40 7; Drake Passage -61 -57 6
    Java Sea 110 -8 4; Andaman Sea 93 8 4; Southern Ocean 0 -62 14; Southern Ocean 90 -58 16; Southern Ocean -110 -62 18
    Southern Ocean 180 -60 14
""")

# Seas that no ship of the game can enter. They are names for what is seen there, and never somewhere to send a fleet

CLOSED_SEAS = _table(True, """
    Gulf of Mexico -91 25 6; North Sea 3 56 4.5; Baltic Sea 19 56.5 4; Bay of Biscay -5 45.5 3.5
    Western Mediterranean 6 39.5 5; Eastern Mediterranean 28 34 6.5; Black Sea 35 43.3 4; Baffin Bay -66 73 6; Hudson Bay -85 60 6
    Sea of Japan 134 40 4.5; Yellow Sea 123 36 3.5; Mozambique Channel 41 -18 4; Red Sea 38 20 5
    Persian Gulf 51.5 27 3; Gulf of Aden 48 12.5 4
""")

LANDS = _table(False, """
    Alaska -152 64 10; Yukon -128 63 8; Arctic Canada -95 70 14; British Columbia -123 54 6; Canadian Prairies -106 53 8
    Ontario -86 50 6; Quebec -72 51 8; Labrador -62 54 5; Newfoundland -57 48 4; US Northwest -120 46 5; California -120 37 5
    US Southwest -110 34 6; US Rockies -109 42 6; US Great Plains -99 42 6; Texas -99 31 5; US Midwest -88 41 5
    US South -87 33 6; US Northeast -75 42 5; Florida -82 28 4; Greenland -42 72 13
    Mexico -102 23 7; Central America -87 14 5; Cuba -78 21.5 5; Colombia -74 5 5; Venezuela -66 7 5; Guianas -57 4 4
    Ecuador -78 -2 3; Peru -75 -10 6; Amazonia -60 -5 8; Northeast Brazil -40 -8 6; Central Brazil -50 -14 6
    Southeast Brazil -45 -22 4; Southern Brazil -52 -28 4; Bolivia -65 -17 4; Paraguay -58 -23 3; Uruguay -56 -33 3
    Northern Chile -70 -25 5; Northern Argentina -64 -28 5; Central Argentina -63 -36 5; Patagonia -69 -46 7
    Iceland -19 65 3; Ireland -8 53 3; Britain -2 54 4; Spain -4 40 5; France 2.5 47 4.5; Low Countries 5 52 2.5
    Germany 10.5 51 4; Alps 10 47 2.5; Italy 12.5 43 4.5; Poland 19.5 52 3.5; Hungary 18.5 47.5 3; Balkans 21 43 4
    Greece 22.5 39 2.5; Romania 25 46 3; Ukraine 31 49 5; Belarus 28 53.5 3; Baltic states 25 57 3; Norway 9 62 6
    Sweden 16 62 6; Finland 26 64 5; Turkey 34 39 6
    Kola 35 67.5 4; Northwest Russia 33 60 4; Moscow region 38 56 4; Volga 48 54 6; Southern Russia 43 46 5; Urals 59 58 5
    West Siberia 73 60 9; Yamal 72 69 6; Central Siberia 98 62 11; Baikal 107 53 6; Yakutia 128 65 11
    Russian Far East 135 50 7; Chukotka 172 67 9; Kamchatka 159 56 5; Novaya Zemlya 57 74 4; Taymyr 100 74 6
    Kazakhstan 67 48 9; Central Asia 64 40 6; Iran 54 32 6; Iraq 44 33 4; Arabia 46 23 8; Levant 36 33 3; Afghanistan 66 34 4
    Pakistan 69 30 5; Northwest India 74 27 5; Central India 79 21 6; Southern India 77 12 5; Bengal 89 24 4; Tibet 88 32 8
    Xinjiang 84 41 8; Mongolia 103 47 8; Manchuria 125 45 6; North China 114 38 6; Central China 112 30 6; Sichuan 104 30 4
    South China 110 24 5; Korea 127.5 37.5 3; Japan 138 37 6; Indochina 103 16 7; Malaya and Sumatra 102 1 6
    Borneo 114 1 6; Java 110 -7 4; Philippines 122 13 6; New Guinea 141 -5 7; Western Australia 121 -26 9
    Northern Australia 134 -15 6; Eastern Australia 146 -27 10; New Zealand 172 -42 7
    Morocco -6 32 5; Algeria 3 30 8; Libya 17 28 7; Egypt 30 27 5; Mauritania -11 21 6; Mali -2 17 7; West Africa -11 10 5
    Ivory Coast -4 8 4; Nigeria 8 9 5; Chad 17 15 7; Sudan 30 14 7; Ethiopia 40 9 5; Somalia 47 6 5; Cameroon 12 4 5
    Congo 23 -2 8; Kenya 37 0 4; Tanzania 35 -6 5; Angola 18 -12 6; Zambia 28 -14 5; Mozambique 36 -17 5; Zimbabwe 30 -19 3
    Namibia 17 -22 5; Botswana 24 -22 4; South Africa 25 -30 6; Madagascar 47 -19 6; Antarctica 0 -85 25
""")

TERRITORIES = {
    "north_america": "North America (USA and Canada)",
    "south_america": "South America (Mexico to Patagonia)",
    "europe": "Europe (Atlantic to Ukraine)",
    "russia": "Russia",
    "south_asia": "Southern Asia (Middle East, India, China, Japan)",
    "africa": "Africa",
}


def region_name(lon: float, lat: float) -> str:
    """The best known name for a position, such as "Norwegian Sea" or "West Siberia"."""
    table = LANDS if is_land(lon, lat) else SEAS + CLOSED_SEAS
    return min(table, key=lambda region: geo.distance(lon, lat, region.lon, region.lat) / region.size).name


def describe(lon: float, lat: float) -> str:
    """Name and rounded position: "Norwegian Sea 67N 3E"."""
    return f"{region_name(lon, lat)} {geo.format_position(lon, lat)}"


def _key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", name.lower()).replace("the ", "").strip()


def parse_position(text: str) -> tuple[float, float] | None:
    """Reads "9.1,48.2" (longitude first, as in the game's API), "48.2N 9.1E" and "9.1E 48.2N". None if it is neither."""
    text = text.strip()
    match = re.fullmatch(r"\(?\s*(-?\d+(?:\.\d+)?)\s*[, ]\s*(-?\d+(?:\.\d+)?)\s*\)?", text)
    if match:
        lon, lat = float(match[1]), float(match[2])
    else:
        parts = re.findall(r"(\d+(?:\.\d+)?)\s*\u00b0?\s*([NSEWnsew])\b", text)
        letters = "".join(letter.upper() for _, letter in parts)
        if len(parts) != 2 or not re.fullmatch(r"[NS][EW]|[EW][NS]", letters):
            return None
        values = {letter.upper(): float(number) for number, letter in parts}
        lat = values["N"] if "N" in values else -values["S"]
        lon = values["E"] if "E" in values else -values["W"]
    if not (-180 <= lon <= 180 and -90 <= lat <= 90):
        raise ValueError(f"{text} is not on the globe. Longitude comes first, -180 to 180, then latitude, -90 to 90.")
    return lon, lat


class PlaceNotFound(ValueError):
    pass


def find_place(text: str, cities: Iterable[tuple[str, float, float]] = (), exact: bool = False) -> tuple[str, float, float]:
    """Name, longitude and latitude for a city, a region, a sea or a pair of coordinates. `exact`: no guessing at names that are not quite right."""
    position = parse_position(text)
    if position:
        return geo.format_position(*position), *position

    wanted = _key(text)
    known: dict[str, tuple[str, float, float]] = {}
    for region in SEAS + CLOSED_SEAS + LANDS:
        known.setdefault(_key(region.name), (region.name, region.lon, region.lat))
    for name, lon, lat in cities:
        known[_key(name)] = (name, lon, lat)

    if wanted in known:
        return known[wanted]
    if wanted and not exact:
        inside = [key for key in known if wanted in key.split() or key in wanted or key.startswith(wanted)]
        if len(inside) == 1:
            return known[inside[0]]
        close = inside or difflib.get_close_matches(wanted, known, n=1, cutoff=0.85)
        if len(close) == 1:
            return known[close[0]]
        near = inside or difflib.get_close_matches(wanted, known, n=5, cutoff=0.5)
        if near:
            names = ", ".join(sorted(known[key][0] for key in near)[:8])
            raise PlaceNotFound(f'I do not know a place called "{text}". Did you mean one of: {names}?')
    raise PlaceNotFound(f'I do not know a place called "{text}". Use a city, a sea such as "Norwegian Sea", or longitude,latitude.')
