"""Countries and islands that no map of ours shows, oceans by their full names, and minus signs that have to stay where they are."""

from __future__ import annotations

import pytest

from defcon_ai import geo
from defcon_ai.places import SEAS, PlaceNotFound, find_place, parse_position
from defcon_testkit import defect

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


@defect("places.py:259-262", "a name of ten letters or more is taken for another one that is nine tenths like it. Where both begin with the same words, what tells one "
                             "continent from another passes for a slip of the pen: a fleet for the waters off South America sails to South Africa, and one for those "
                             "off Java to Japan")
@pytest.mark.parametrize("text, lon, lat", [("Waters off South America", -60, -20), ("Waters off South Asia", 80, 10), ("Southern America", -65, -20), ("Waters off Java", 110, -8)])
def test_a_long_name_is_not_taken_for_another_continent(text: str, lon: float, lat: float) -> None:
    """It may be refused."""
    try:
        found = find_place(text)
    except PlaceNotFound:
        return
    assert geo.distance(lon, lat, *found[1:]) < 45, found


@defect("places.py:185-187, 254-257", "Barents is understood without its Sea, but South Pacific, North Pacific and South Atlantic are not with their Ocean: the full "
                                      "names of the oceans are refused, with a list of eight seas that may have been meant")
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


@defect("places.py:238-246, 283-290", "a country is a circle around its middle, and what lies outside of it is taken for a namesake in another land. Alaska, USA is "
                                      "refused with the question whether Alaska or the United States were meant, although there is only one Alaska. So are Hawaii, "
                                      "Newfoundland and Xinjiang with their countries, and every city in Alaska")
@pytest.mark.parametrize("text", ["Alaska, USA", "Hawaii, USA", "Newfoundland, Canada", "Xinjiang, China"])
def test_what_lies_at_the_edge_of_a_country_is_in_it(text: str) -> None:
    assert find_place("Texas, USA") == find_place("Texas")
    try:
        found = find_place(text)
    except PlaceNotFound as refused:
        found = (str(refused), 0.0, 0.0)
    assert found == find_place(text.split(",")[0])


@defect("places.py:168", "the number in front of a letter is looked for without what stands before it. A minus is lost, so that 40.7N -74E is in Central Asia and not "
                         "in New York, and -12.5N is in the north. Of 48,2N 9,1E, as half of Europe writes it, only 2N 1E is left, a point in the Gulf of Guinea")
@pytest.mark.parametrize("text, meant", [("40.7N -74E", (-74.0, 40.7)), ("40.7N, -74.0E", (-74.0, 40.7)), ("-12.5N 28.3E", (28.3, -12.5)), ("48,2N 9,1E", (9.1, 48.2))])
def test_a_position_is_read_whole_or_not_at_all(text: str, meant: tuple[float, float]) -> None:
    assert parse_position("40.7N 74W") == (-74.0, 40.7)
    assert parse_position(text) in (meant, None)


@defect("places.py:164", "only a hyphen counts as a minus. Whoever writes the longer one of the typographers (U+2212) is told to give the position as "
                         "longitude,latitude, which is what he did")
def test_a_printed_minus_is_a_minus() -> None:
    assert parse_position("-74.0,40.7") == (-74.0, 40.7)
    assert parse_position("\u221274.0,40.7") == (-74.0, 40.7)
