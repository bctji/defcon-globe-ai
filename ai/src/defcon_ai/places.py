"""Names for places. A language model knows where the Norwegian Sea is, but not what is at 67.0, 3.0.

`region_name` describes a position, `find_place` finds the position that a person or a model meant.
"""

from __future__ import annotations

import difflib
import functools
import re
import unicodedata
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

# Larger areas, and all countries that the lands above do not name. Only `find_place` knows them. The first six are the territories: the middle of their cities
AREAS = _table(False, """
    North America -95 40 25; South America -67 -4 28; Europe 12 48 14; Russia 66 58 40; Southern Asia 98 32 35; Africa 17 4 28
    United States -97 39 17; Canada -100 56 18; China 108 34 17; India 79 22 10; Brazil -52 -11 14; Argentina -64 -35 12; Australia 134 -25 15; Siberia 95 61 22
    Scandinavia 15 62 8; Western Europe 3 48 8; Central Europe 13 50 7; Eastern Europe 27 51 8; Southern Europe 14 42 9; Middle East 43 32 10; Caucasus 44 42 4
    North Africa 12 30 16; East Africa 37 1 9; Central Africa 20 1 9; Southern Africa 24 -24 9; Southeast Asia 104 14 11; East Asia 116 35 13; Indonesia 113 -3 16
    England -1.5 52.5 3; Scotland -4 57 3; Wales -3.7 52.3 1.5; Portugal -8 39.5 3; Netherlands 5.5 52 2; Belgium 4.5 50.7 1.5; Luxembourg 6 49.7 1; Denmark 9.5 56 2.5
    Switzerland 8 47 2; Austria 14 47.5 3; Czech Republic 15 50 2.5; Slovakia 19.5 48.7 2; Slovenia 15 46 1; Croatia 16 45.5 3; Bosnia 18 44 2; Serbia 21 44 2.5
    Kosovo 21 42.6 1; Montenegro 19 42.7 1; Albania 20 41 1.5; North Macedonia 21.5 41.6 1; Bulgaria 25 42.7 3; Moldova 28.5 47 1.5; Lithuania 24 55.3 2; Latvia 25 57 2
    Estonia 25.5 58.7 1.5; Cyprus 33 35 1; Malta 14.4 35.9 1; Syria 38 35 3; Lebanon 36 34 1; Israel 35 31.5 1.5; Palestine 35 32 1; Jordan 36.5 31 2
    Saudi Arabia 45 24 8; Yemen 47 15.5 4; Oman 57 21 4; United Arab Emirates 54 24 2; Qatar 51.2 25.3 1; Kuwait 47.7 29.3 1; Bahrain 50.5 26 1; Armenia 45 40 1.5
    Azerbaijan 48 40.3 2; Uzbekistan 64 41.5 5; Turkmenistan 59 39 4; Kyrgyzstan 74.5 41.5 3; Tajikistan 71 39 2.5; Nepal 84 28 3; Bhutan 90.4 27.4 1; Bangladesh 90 24 2
    Sri Lanka 81 7.5 2; Burma 96 21 5; Thailand 101 15 5; Laos 103 18.5 3; Cambodia 105 12.5 2.5; Vietnam 106.5 16 7; Malaysia 102 4 3; Singapore 103.8 1.3 1
    Brunei 114.7 4.5 1; Taiwan 121 24 2; Hong Kong 114 22.3 1; East Timor 126 -9 1; Papua New Guinea 144 -6 5
    Tunisia 10 34 3; Western Sahara -13 24 3; Senegal -14.5 14.5 3; Gambia -15.5 13.4 1; Guinea-Bissau -15 12 1; Guinea -10.5 10.5 3; Sierra Leone -12 8.5 2
    Liberia -9.5 6.5 2; Ghana -1 8 3; Togo 1 8.5 2; Benin 2.3 9.5 3; Burkina Faso -1.5 12.5 3; Niger 9 17 6; Eritrea 39 15 3; Djibouti 42.5 11.7 1; South Sudan 30.5 7.5 4
    Central African Republic 20.5 6.5 4; Uganda 32.5 1.5 3; Rwanda 30 -2 1; Burundi 30 -3.4 1; Republic of the Congo 15 -1 4; Gabon 11.7 -0.7 3
    Equatorial Guinea 10.3 1.6 1; Malawi 34 -13.3 3; Lesotho 28.3 -29.6 1; Eswatini 31.5 -26.5 1; Mauritius 57.5 -20.3 1
    Chile -71 -33 14; Guatemala -90.3 15.7 2; Belize -88.6 17.2 1; Honduras -86.5 14.8 2; El Salvador -88.9 13.7 1; Nicaragua -85 12.9 2; Costa Rica -84 10 1.5
    Panama -80 8.6 2.5; Haiti -72.4 19 1; Dominican Republic -70.3 18.9 1.5; Jamaica -77.3 18.2 1; Puerto Rico -66.4 18.2 1; Trinidad and Tobago -61.3 10.6 1
    Bahamas -77 24.5 3; Guyana -59 5 3; Suriname -56 4 2; French Guiana -53 4 2
    Hawaii -156.5 20.5 3; Azores -28 38.5 3; Canary Islands -15.5 28.3 2; Cape Verde -24 15.5 2; Bermuda -64.7 32.3 1; Faroe Islands -7 62 1; Svalbard 16 78.5 4
    Falkland Islands -59 -51.7 2; Fiji 178 -18 2; New Caledonia 165.5 -21.3 2; Solomon Islands 160 -9 4; Guam 144.8 13.4 1
""")

# What else the same places are called. The names of cities are those of the game
_CALLED = """
    Britain: UK, United Kingdom, Great Britain, British Isles; United States: US, USA, United States of America, America, the States; Russia: Russian Federation, Soviet Union, USSR
    Southern Asia: South Asia, Asia; South America: Latin America; Netherlands: Holland; Czech Republic: Czechia; Bosnia: Bosnia and Herzegovina; North Macedonia: Macedonia
    Baltic states: Baltics; Burma: Myanmar; Korea: North Korea, South Korea; Malaya and Sumatra: Malaya, Sumatra; Arabia: Arabian Peninsula; United Arab Emirates: UAE, Emirates
    Ivory Coast: Cote d'Ivoire; Congo: Democratic Republic of the Congo, DR Congo, DRC, Zaire; Eswatini: Swaziland; Trinidad and Tobago: Trinidad; Falkland Islands: Falklands; East Timor: Timor-Leste
    Russian Far East: Far East; Moscow region: Western Russia, European Russia; Caribbean Sea: Caribbean, West Indies
    New York: NYC, New York City; Washington, D.C.: DC; Los Angeles: LA; Rio De Janeiro: Rio; Addis Ababa: Addis; Kyiv: Kiev; Lviv: Lvov; Dnipro: Dnepropetrovsk
    Saint Petersburg: Leningrad; Volgograd: Stalingrad; Yekaterinburg: Ekaterinburg; Mumbai: Bombay; Kolkata: Calcutta; Chennai: Madras; Bengaluru: Bangalore
    Ho Chi Minh City: Saigon; Yangon: Rangoon; Beijing: Peking; Nanjing: Nanking
"""

# Parts of a country that lie outside of the circle which stands for it here
_FAR_PARTS = """
    United States: Alaska, Hawaii, Puerto Rico, Guam; Canada: Newfoundland, Labrador, Yukon, Arctic Canada; China: Xinjiang, Tibet, Manchuria; Russia: Chukotka, Kamchatka
    Argentina: Patagonia; Denmark: Greenland, Faroe Islands; Norway: Svalbard; Spain: Canary Islands; Portugal: Azores; Britain: Bermuda, Falkland Islands; France: French Guiana, New Caledonia
"""

TERRITORIES = {
    "north_america": "North America (USA and Canada)",
    "south_america": "South America (Mexico to Patagonia)",
    "europe": "Europe (Atlantic to Ukraine)",
    "russia": "Russia",
    "south_asia": "Southern Asia (Middle East, India, China, Japan)",
    "africa": "Africa",
}


_ASHORE = frozenset({"silo", "airbase", "radar", "city"})
_AFLOAT = frozenset({"battleship", "carrier", "sub", "fleet"})


def region_name(lon: float, lat: float, of: str | None = None) -> str:
    """The best known name for a position, such as "Norwegian Sea" or "West Siberia".

    `of`: what is there, if that is known: the type of a unit, "fleet" or "city". The map of the land is exact to a degree only, and many bases are at a coast. A building
    is never in the North Sea, and a ship never in Iceland, whatever the map says. Aircraft and missiles can be anywhere, so for them it is asked.
    """
    land = of in _ASHORE or of not in _AFLOAT and is_land(lon, lat)
    return min(LANDS if land else SEAS + CLOSED_SEAS, key=lambda region: geo.distance(lon, lat, region.lon, region.lat) / region.size).name


def describe(lon: float, lat: float, of: str | None = None) -> str:
    """Name and rounded position: "Norwegian Sea 67N 3E". `of`: what is there, as for `region_name`."""
    return f"{region_name(lon, lat, of)} {geo.format_position(lon, lat)}"


_MINUS = str.maketrans(dict.fromkeys("\u2212\u2010\u2011\u2012\u2013\ufe63\uff0d", "-"))          # The minus of the typographers, and what else is printed for it


def parse_position(text: str) -> tuple[float, float] | None:
    """Reads "9.1,48.2" (longitude first, as in the game's API), "48.2N 9.1E" and "9.1E 48.2N", also with a decimal comma or a sign, as in "48,2N 9,1E" and "40.7N -74E". None if it is
    neither. Each number is read whole or not at all: what is left of it would be another place."""
    text = text.strip().translate(_MINUS)
    match = re.fullmatch(r"\(?\s*(-?\d+(?:\.\d+)?)\s*[, ]\s*(-?\d+(?:\.\d+)?)\s*\)?", text)
    if match:
        lon, lat = float(match[1]), float(match[2])
    else:
        parts = re.findall(r"(?<![\w-])(?<!\d[.,])(-?\d+(?:[.,]\d+)?)\s*\u00b0?\s*([NSEWnsew])\b", text)
        letters = "".join(letter.upper() for _, letter in parts)
        if len(parts) != 2 or not re.fullmatch(r"[NS][EW]|[EW][NS]", letters):
            return None
        values = {letter.upper(): float(number.replace(",", ".")) for number, letter in parts}
        lat = values["N"] if "N" in values else -abs(values["S"])           # -12.5S is south, whoever writes it
        lon = values["E"] if "E" in values else -abs(values["W"])
    if not (-180 <= lon <= 180 and -90 <= lat <= 90):
        raise ValueError(f"{text} is not on the globe. Longitude comes first, -180 to 180, then latitude, -90 to 90.")
    return lon, lat


class PlaceNotFound(ValueError):
    pass


_DIRECTIONS = frozenset(word + end for word in "north south east west northeast northwest southeast southwest".split() for end in ("", "ern")) | {"central", "mid"}
_SMALL_WORDS = frozenset("near around off at in by to towards close of from coast coasts city area region part republic democratic federal kingdom state people peoples s".split())
_ENDINGS = _SMALL_WORDS | frozenset("sea ocean bay strait passage waters states dc on don amur".split())      # What may be left off at the end: "Barents", "Panama", "Rostov"
_EVERYWHERE = _DIRECTIONS | _SMALL_WORDS | frozenset("sea ocean bay gulf strait waters and new saint san santa".split())      # Two names are not alike because of these
_SPELLED = {"st": "saint", "sankt": "saint", "the": ""}
_LETTERS = str.maketrans({"\u0142": "l", "\u00f8": "o", "\u0111": "d", "\u00df": "ss", "\u00e6": "ae", "\u0153": "oe", "\u0131": "i", "&": " and "})


@functools.lru_cache(maxsize=4096)
def _key(name: str) -> str:
    """A name as it can be compared with others: small letters without accents, "saint" for "St.", "uk" for "U.K.", and no "the"."""
    plain = "".join(letter for letter in unicodedata.normalize("NFKD", name.lower().translate(_LETTERS)) if not unicodedata.combining(letter))
    words: list[str] = re.findall(r"[a-z0-9]+", plain)
    spelled = " ".join(_SPELLED.get(word, word) for word in words)
    return " ".join(re.sub(r"\b(\w) (?=\w\b)", r"\1", spelled).split())


def _within(key: str) -> list[str]:
    """What may be the name in a text, the longest first: "near coast of norway", "coast of norway", "of norway", "norway", or "london area", "london"."""
    words, forms = key.split(), [key]
    while words and (words[0] in _SMALL_WORDS or words[-1] in _SMALL_WORDS):
        del words[0 if words[0] in _SMALL_WORDS else -1]
        forms.append(" ".join(words))
    return [form for form in forms if form]


@functools.lru_cache(maxsize=1)
def _other_names() -> dict[str, str]:
    """Key of a name: key of the name in the tables."""
    entries = [entry.split(":") for entry in _CALLED.replace("\n", ";").split(";") if entry.strip()]
    oceans = {_key(f"{sea.name} Ocean"): _key(sea.name) for sea in SEAS if sea.name.endswith(("Atlantic", "Pacific"))}
    return {**oceans, **{_key(other): _key(name) for name, others in entries for other in others.split(",")}}


@functools.lru_cache(maxsize=1)
def _far_parts() -> dict[str, list[Region]]:
    """By the name of the country."""
    known = {region.name: region for region in (*LANDS, *AREAS)}
    entries = [entry.split(":") for entry in _FAR_PARTS.replace("\n", ";").split(";") if entry.strip()]
    return {country.strip(): [known[part.strip()] for part in parts.split(",")] for country, parts in entries}


def _slip_of_the_pen(one: str, other: str) -> bool:
    """Whether what differs between two long names looks like one. "Waters off South America" is nine tenths like "Waters off South Africa", and the rest is another continent."""
    mine, theirs = ([word for word in words if word not in _SMALL_WORDS] for words in (one.split(), other.split()))
    left, right = ("".join(word for word in words if word not in against) for words, against in ((mine, theirs), (theirs, mine)))
    return difflib.SequenceMatcher(None, left, right).ratio() >= 0.8


class _Atlas:
    """The tables and the cities of a match, for looking up one name."""

    def __init__(self, cities: Iterable[tuple[str, float, float]], areas: bool = True) -> None:
        """`areas`: whether areas and other names count as well."""
        self.places: dict[str, list[Region]] = {}
        for region in [*SEAS, *CLOSED_SEAS, *LANDS, *(AREAS if areas else ())]:
            self.places.setdefault(_key(region.name), [region])
        own: dict[str, list[Region]] = {}
        for name, lon, lat in cities:
            own.setdefault(_key(name), []).append(Region(name, lon, lat, 0.0, False))
        self.places.update(own)                             # A city comes before a region of the same name
        self.squeezed = {key.replace(" ", ""): key for key in self.places}
        if areas:
            self.squeezed = {**{other.replace(" ", ""): key for other, key in _other_names().items() if key in self.places}, **self.squeezed}

    def called(self, wanted: str) -> list[Region]:
        """What has this name, or is also called so. More than one if cities of a match share it."""
        found = self.places.get(self.squeezed.get(wanted.replace(" ", ""), ""), [])
        return found[:1] if all(geo.distance(found[0].lon, found[0].lat, other.lon, other.lat) < 3 for other in found) else found

    def with_country(self, wanted: str) -> list[Region]:
        """ "Paris, France", "Moscow Russia", "Birmingham, UK": the one that is in the other. Both, if none is, as in "Paris, Texas"."""
        words = wanted.split()
        for index in range(1, len(words)):
            one, other = self.called(" ".join(words[:index])), self.called(" ".join(words[index:]))
            if one and other:
                inside = [place for places, around in ((one, other), (other, one)) for place in places if _inside(place, around[0])]
                return inside[:1] if inside else [*one, *other]
        return []

    def part_of_a_land(self, wanted: str) -> list[Region]:
        """ "Northern Italy" is Italy, more or less. The east of Russia is not Russia."""
        first, _, rest = wanted.partition(" ")
        found = next(filter(None, map(self.called, _within(rest))), []) if first in _DIRECTIONS else []
        return [place for place in found if not place.sea and 0 < place.size <= 8]

    def beginning(self, wanted: str) -> list[Region]:
        """ "Washington" for "Washington, D.C.", "Barents" for the sea. Not "Porto" for "Porto Alegre", which is another city."""
        longer = [(places[0], key[len(wanted):].split()) for key, places in self.places.items() if key.startswith(wanted + " ")] if len(wanted) >= 4 else []
        return [place for place, _ in longer] if all(_ENDINGS.issuperset(rest) for _, rest in longer) else []

    def misspelt(self, wanted: str) -> list[Region]:
        """ "Norwegain Sea". Only long names, because a letter makes another city of a short one, as with Yumen and Tyumen. And never another direction."""
        close = difflib.get_close_matches(wanted, self.places, n=3, cutoff=0.9) if len(wanted) >= 10 else []
        return [self.places[key][0] for key in close if _DIRECTIONS.intersection(key.split()) == _DIRECTIONS.intersection(wanted.split()) and _slip_of_the_pen(wanted, key)]

    def find(self, text: str) -> list[Region]:
        """The place that is meant, or all that can be."""
        forms = _within(_key(text))
        steps = [(self.called, forms), (self.with_country, forms),
                 (self.called, [_key(re.split(r"[,(]", text)[0])]),             # "Chicago, Illinois" and "London (c14)", as nothing that we know contradicts it
                 (self.part_of_a_land, forms), (self.beginning, forms), (self.misspelt, forms)]
        return next((found for look, names in steps for found in map(look, names) if found), [])

    def like(self, text: str) -> list[str]:
        """Names that somebody may have meant who wrote this: those with all of its words, or those that share a telling one, or those that look like it."""
        wanted = _key(text)
        words = set(wanted.split())
        stems = tuple(word[:5] for word in words - _EVERYWHERE if len(word) >= 4)
        whole = [places[0].name for key, places in self.places.items() if words and words <= set(key.split())]
        shared = [places[0].name for key, places in self.places.items() if any(word.startswith(stems) for word in key.split())]
        alike = [self.places[key][0].name for key in difflib.get_close_matches(wanted, self.places, n=4, cutoff=0.7)] if len(shared) < 2 else []
        return sorted(set(whole or [*shared, *alike]))


def _inside(place: Region, area: Region) -> bool:
    """Whether a city or a smaller region is in an area. Areas are not round, so a city may be some way off, but not in the middle of another land:
    San Jose in Costa Rica is not in the United States."""
    if any(place == part or not place.size and geo.distance(place.lon, place.lat, part.lon, part.lat) <= part.size for part in _far_parts().get(area.name, ())):
        return True
    away = geo.distance(place.lon, place.lat, area.lon, area.lat)
    if place == area or place.size:
        return place == area or away + place.size / 2 <= 1.3 * area.size
    around = [land for land in (*LANDS, *AREAS) if land.size < area.size and geo.distance(place.lon, place.lat, land.lon, land.lat) <= land.size / 3] if away > area.size else []
    return away <= 2.5 * area.size + 2 and all(_inside(land, area) for land in around)


def find_place(text: str, cities: Iterable[tuple[str, float, float]] = (), exact: bool = False) -> tuple[str, float, float]:
    """Name, longitude and latitude for a city, a region, a sea or a pair of coordinates.

    Whoever asks sends somebody there. So what leaves no doubt is understood: another spelling, another common name, a city with its country. A name that only resembles
    one, or can be two places, is refused with the names that it may have been. `exact`: only names of cities and regions, as they are.
    """
    position = parse_position(text)
    if position:
        return geo.format_position(*position), *position

    atlas = _Atlas(cities, areas=not exact)
    found = atlas.called(_key(text)) if exact else atlas.find(text)
    if len(found) == 1:
        return found[0].name, found[0].lon, found[0].lat
    if len({place.name for place in found}) == 1:
        raise PlaceNotFound(f"There are {len(found)} places called {found[0].name}: {', '.join(geo.format_position(place.lon, place.lat) for place in found)}. Use one of these positions.")
    near = [] if exact else sorted(place.name for place in found) or atlas.like(text)
    if near:
        raise PlaceNotFound(f'I do not know a place called "{text}". Did you mean one of: {", ".join(near[:8])}?')
    raise PlaceNotFound(f'I do not know a place called "{text}". Use a city, a sea such as "Norwegian Sea", or longitude,latitude.')
