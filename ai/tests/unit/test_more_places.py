"""Countries and islands that no map of ours shows, oceans by their full names, and minus signs that have to stay where they are."""

from __future__ import annotations

import pytest

from defcon_ai import geo
from defcon_ai.places import SEAS, PlaceNotFound, find_place, parse_position

# A town in each of them, as an atlas gives it
TOWNS = """
    United States: Kansas City -94.6 39.1; Canada: Winnipeg -97.1 49.9; China: Xi'an 108.9 34.3; India: Nagpur 79.1 21.1; Brazil: Brasilia -47.9 -15.8
    Argentina: Cordoba -64.2 -31.4; Australia: Alice Springs 133.9 -23.7; Siberia: Krasnoyarsk 92.9 56; Scandinavia: Stockholm 18.1 59.3
    Western Europe: Paris 2.4 48.9; Central Europe: Prague 14.4 50.1; Eastern Europe: Kyiv 30.5 50.5; Southern Europe: Rome 12.5 41.9; Middle East: Baghdad 44.4 33.3
    Caucasus: Tbilisi 44.8 41.7; North Africa: Tripoli 13.2 32.9; East Africa: Nairobi 36.8 -1.3; Central Africa: Kisangani 25.2 0.5
    Southern Africa: Gaborone 25.9 -24.7; Southeast Asia: Bangkok 100.5 13.8; East Asia: Jinan 117 36.7; Indonesia: Semarang 110.4 -7; England: Birmingham -1.9 52.5
    Scotland: Perth -3.4 56.4; Wales: Cardiff -3.2 51.5; Portugal: Lisbon -9.1 38.7; Netherlands: Amsterdam 4.9 52.4; Belgium: Brussels 4.4 50.8
    Luxembourg: Luxembourg 6.1 49.6; Denmark: Odense 10.4 55.4; Switzerland: Bern 7.4 46.9; Austria: Linz 14.3 48.3; Czech Republic: Prague 14.4 50.1
    Slovakia: Zilina 18.7 49.2; Slovenia: Ljubljana 14.5 46.1; Croatia: Zagreb 16 45.8; Bosnia: Sarajevo 18.4 43.9; Serbia: Belgrade 20.5 44.8
    Kosovo: Pristina 21.2 42.7; Montenegro: Podgorica 19.3 42.4; Albania: Tirana 19.8 41.3; North Macedonia: Skopje 21.4 42; Bulgaria: Plovdiv 24.7 42.1
    Moldova: Chisinau 28.9 47; Lithuania: Kaunas 23.9 54.9; Latvia: Riga 24.1 57; Estonia: Tallinn 24.8 59.4; Cyprus: Nicosia 33.4 35.2; Malta: Valletta 14.5 35.9
    Syria: Homs 36.7 34.7; Lebanon: Beirut 35.5 33.9; Israel: Jerusalem 35.2 31.8; Palestine: Ramallah 35.2 31.9; Jordan: Amman 35.9 32; Saudi Arabia: Riyadh 46.7 24.7
    Yemen: Sanaa 44.2 15.4; Oman: Muscat 58.4 23.6; United Arab Emirates: Abu Dhabi 54.4 24.5; Qatar: Doha 51.5 25.3; Kuwait: Kuwait City 48 29.4
    Bahrain: Manama 50.6 26.2; Armenia: Yerevan 44.5 40.2; Azerbaijan: Baku 49.9 40.4; Uzbekistan: Samarkand 67 39.7; Turkmenistan: Ashgabat 58.4 37.9
    Kyrgyzstan: Bishkek 74.6 42.9; Tajikistan: Dushanbe 68.8 38.5; Nepal: Kathmandu 85.3 27.7; Bhutan: Thimphu 89.6 27.5; Bangladesh: Dhaka 90.4 23.8
    Sri Lanka: Colombo 79.9 6.9; Burma: Mandalay 96.1 22; Thailand: Bangkok 100.5 13.8; Laos: Vientiane 102.6 18; Cambodia: Phnom Penh 104.9 11.6
    Vietnam: Da Nang 108.2 16.1; Malaysia: Kuala Lumpur 101.7 3.1; Singapore: Singapore 103.8 1.4; Brunei: Bandar 114.9 4.9; Taiwan: Taichung 120.7 24.1
    Hong Kong: Hong Kong 114.2 22.3; East Timor: Dili 125.6 -8.6; Papua New Guinea: Lae 147 -6.7; Tunisia: Sfax 10.8 34.7; Western Sahara: Laayoune -13.2 27.2
    Senegal: Dakar -17.4 14.7; Gambia: Banjul -16.6 13.5; Guinea-Bissau: Bissau -15.6 11.9; Guinea: Conakry -13.7 9.5; Sierra Leone: Freetown -13.2 8.5
    Liberia: Monrovia -10.8 6.3; Ghana: Kumasi -1.6 6.7; Togo: Lome 1.2 6.1; Benin: Cotonou 2.4 6.4; Burkina Faso: Ouagadougou -1.5 12.4; Niger: Agadez 8 17
    Eritrea: Asmara 38.9 15.3; Djibouti: Djibouti 43.1 11.6; South Sudan: Juba 31.6 4.9; Central African Republic: Bangui 18.6 4.4; Uganda: Kampala 32.6 0.3
    Rwanda: Kigali 30.1 -1.9; Burundi: Bujumbura 29.4 -3.4; Republic of the Congo: Brazzaville 15.3 -4.3; Gabon: Libreville 9.5 0.4; Equatorial Guinea: Bata 9.8 1.9
    Malawi: Lilongwe 33.8 -14; Lesotho: Maseru 27.5 -29.3; Eswatini: Mbabane 31.1 -26.3; Mauritius: Port Louis 57.5 -20.2; Chile: Santiago -70.7 -33.4
    Guatemala: Guatemala City -90.5 14.6; Belize: Belize City -88.2 17.5; Honduras: Tegucigalpa -87.2 14.1; El Salvador: San Salvador -89.2 13.7
    Nicaragua: Managua -86.3 12.1; Costa Rica: San Jose -84.1 9.9; Panama: Panama City -79.5 9; Haiti: Port-au-Prince -72.3 18.5
    Dominican Republic: Santo Domingo -69.9 18.5; Jamaica: Kingston -76.8 18; Puerto Rico: San Juan -66.1 18.5; Trinidad and Tobago: Port of Spain -61.5 10.7
    Bahamas: Nassau -77.3 25.1; Guyana: Georgetown -58.2 6.8; Suriname: Paramaribo -55.2 5.9; French Guiana: Cayenne -52.3 4.9; Hawaii: Honolulu -157.9 21.3
    Azores: Ponta Delgada -25.7 37.7; Canary Islands: Las Palmas -15.4 28.1; Cape Verde: Praia -23.5 14.9; Bermuda: Hamilton -64.8 32.3
    Faroe Islands: Torshavn -6.8 62; Svalbard: Longyearbyen 15.6 78.2; Falkland Islands: Stanley -57.9 -51.7; Fiji: Suva 178.4 -18.1; New Caledonia: Noumea 166.4 -22.3
    Solomon Islands: Honiara 160 -9.4; Guam: Hagatna 144.7 13.5
"""


def test_every_country_and_every_island_is_where_its_towns_are() -> None:
    """A minus that is missing sends a fleet for Hawaii to the other side of the Pacific."""
    astray = {}
    for entry in filter(str.strip, TOWNS.replace("\n", ";").split(";")):
        land, town = entry.split(":")
        name, lon, lat = town.rsplit(None, 2)
        away = geo.distance(float(lon), float(lat), *find_place(land.strip())[1:])
        if away > 7:
            astray[land.strip()] = f"{away:.0f} degrees from {name.strip()}"
    assert astray == {}


@pytest.mark.parametrize("text, lon, lat", [("Waters off South America", -60, -20), ("Waters off South Asia", 80, 10), ("Southern America", -65, -20), ("Waters off Java", 110, -8)])
def test_a_long_name_is_not_taken_for_another_continent(text: str, lon: float, lat: float) -> None:
    """It may be refused."""
    try:
        found = find_place(text)
    except PlaceNotFound:
        return
    assert geo.distance(lon, lat, *found[1:]) < 45, found


def test_an_ocean_may_be_called_an_ocean() -> None:
    oceans = [sea.name for sea in SEAS if sea.name.endswith(("Atlantic", "Pacific"))]
    assert len(oceans) >= 12 and find_place("Barents")[0] == "Barents Sea"
    refused = []
    for name in oceans:
        try:
            assert find_place(f"{name} Ocean") == find_place(name)
        except PlaceNotFound:
            refused.append(f"{name} Ocean")
    assert refused == []


@pytest.mark.parametrize("text", ["Alaska, USA", "Hawaii, USA", "Newfoundland, Canada", "Xinjiang, China"])
def test_what_lies_at_the_edge_of_a_country_is_in_it(text: str) -> None:
    assert find_place("Texas, USA") == find_place("Texas")
    try:
        found = find_place(text)
    except PlaceNotFound as refused:
        found = (str(refused), 0.0, 0.0)
    assert found == find_place(text.split(",")[0])


@pytest.mark.parametrize("text, meant", [("40.7N -74E", (-74.0, 40.7)), ("40.7N, -74.0E", (-74.0, 40.7)), ("-12.5N 28.3E", (28.3, -12.5)), ("48,2N 9,1E", (9.1, 48.2))])
def test_a_position_is_read_whole_or_not_at_all(text: str, meant: tuple[float, float]) -> None:
    assert parse_position("40.7N 74W") == (-74.0, 40.7)
    assert parse_position(text) in (meant, None)


def test_a_printed_minus_is_a_minus() -> None:
    assert parse_position("-74.0,40.7") == (-74.0, 40.7)
    assert parse_position("\u221274.0,40.7") == (-74.0, 40.7)


@pytest.mark.parametrize("text, meant", [("(48.2N,9.1E)", (9.1, 48.2)), ("Norwegian Sea 67N 3E", (3.0, 67.0)), ("-12.5S 28E", (28.0, -12.5)), ("\u201374.0, 40.7", (-74.0, 40.7)), ("10-20N 30W", None), ("12.48,2N 9E", None)],
                         ids=["a comma between them", "as the reports write it", "south with a minus", "another dash", "a range", "three numbers in one"])
def test_only_what_is_a_position_is_read_as_one(text: str, meant: tuple[float, float] | None) -> None:
    assert parse_position(text) == meant


@pytest.mark.parametrize("text, found", [("Anchorage, USA", "Anchorage"), ("Urumqi, China", "Urumqi"), ("Anchorage, Canada", None), ("Paris, Texas", None)])
def test_a_city_at_the_edge_of_its_country_is_in_it_and_in_no_other(text: str, found: str | None) -> None:
    cities = [("Anchorage", -150.0, 61.2), ("Urumqi", 87.6, 43.8), ("Paris", 2.3, 48.8)]
    if found:
        assert find_place(text, cities)[0] == found
    else:
        with pytest.raises(PlaceNotFound):
            find_place(text, cities)


@pytest.mark.parametrize("text, name", [("Norwegain Sea", "Norwegian Sea"), ("Carribean Sea", "Caribbean Sea"), ("Phillipine Sea", "Philippine Sea"), ("Barants Sea", "Barents Sea")])
def test_a_slip_of_the_pen_is_understood_as_before(text: str, name: str) -> None:
    assert find_place(text)[0] == name
