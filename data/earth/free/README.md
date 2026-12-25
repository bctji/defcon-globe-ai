# Free map data

The source code of DEFCON came without the files `cities.dat`, `coastlines.dat`, `coastlines-low.dat` and
`international.dat`. They belong to the original game. The files in this directory take their place, so that anybody
can build and play. **Whoever has the original files keeps using them**: the game looks for `data/earth/*.dat` first,
also inside `main.dat`, and only then here (`source/world/earthdata.cpp`).

There is one exception. When other people take part in a match, everybody's computer has to know the same cities, and
these are the only ones that everybody has. So a match with other people always uses `cities.txt`, and so does a match
against the computer that others may watch. To play alone with the original cities, set "Max Spectators" to 0.

Nothing here comes from the original game, from Google or from OpenStreetMap.

## Sources and licences

| File | Source and licence | Used for | SHA-256 |
|---|---|---|---|
| [ne_10m_land.geojson](https://raw.githubusercontent.com/nvkelso/natural-earth-vector/f1890d9f152c896d250a77557a5751a93d494776/geojson/ne_10m_land.geojson) | Natural Earth 5.1.2, scale 1:10 million, public domain | continents and islands | `1ac90796408bc6ad6911d69448485d3c4dbf2190370080368a09976e1c9f7416` |
| [ne_10m_lakes.geojson](https://raw.githubusercontent.com/nvkelso/natural-earth-vector/f1890d9f152c896d250a77557a5751a93d494776/geojson/ne_10m_lakes.geojson) | Natural Earth 5.1.2, scale 1:10 million, public domain | lakes | `2d036f53dedec578001c5c30c2959ee7d4eebc1306900fa4367c49929ec8f2d9` |
| [ne_10m_admin_0_boundary_lines_land.geojson](https://raw.githubusercontent.com/nvkelso/natural-earth-vector/f1890d9f152c896d250a77557a5751a93d494776/geojson/ne_10m_admin_0_boundary_lines_land.geojson) | Natural Earth 5.1.2, scale 1:10 million, public domain | borders | `74d9c16229c095fde65943a9919e337682f044bcebccb120764f38edf3b70f4a` |
| [ne_10m_populated_places.geojson](https://raw.githubusercontent.com/nvkelso/natural-earth-vector/f1890d9f152c896d250a77557a5751a93d494776/geojson/ne_10m_populated_places.geojson) | Natural Earth 5.1.2, scale 1:10 million, public domain | names and positions of cities, populations below 300,000 | `9b8e3de09048ef00dfc70357dbb9fa324493f214b5e0ae4daf1aa79a8d10116b` |
| [WUP2018-Excel-files.zip](https://population.un.org/wup/assets/Download/Archive/WUP2018-Excel-files.zip) | United Nations, World Urbanization Prospects: The 2018 Revision, CC BY 3.0 IGO | populations of larger cities, capitals (tables 13 and 22) | `80eb71bbabb46cb2e1599b51b16133bf28b0a99a541d72de20a1248ec6170a75` |

- [Natural Earth](https://www.naturalearthdata.com) is in the public domain.
- World Urbanization Prospects is © 2018 by United Nations, made available under the licence
  [CC BY 3.0 IGO](https://creativecommons.org/licenses/by/3.0/igo/), which allows everybody to pass it on in any form if the
  source is named and changes are mentioned: *United Nations, Department of Economic and Social Affairs, Population
  Division (2018). World Urbanization Prospects: The 2018 Revision.* The changes are listed below. Keep this file with
  the data when you pass it on.

## Contents

| File | Contents | SHA-256 |
|---|---|---|
| `cities.txt` | 2,931 cities | `e0ee60d44e161352ec3aed530347eb331581eec79e14e89d1b3b632041aa4ffb` |
| `coastlines.txt` | 2,931 lines, 80,553 points | `48fe983c931cb608ce2c0bd5e850510af310591f6af63ef6afea45d6a1befe15` |
| `coastlines-low.txt` | 380 lines, 7,817 points | `3f6cc1583889ebd0217930f5bf0cb84b3152aaa6fc108f8942edca3d8011a65b` |
| `international.txt` | 368 lines, 12,449 points | `8105d0123a8530c79d93cbdab21ec186aa2b6ae865a26fb257c886d358a4aad4` |

The formats are those of the original files, as `EarthData` reads them:

- `cities.txt` has a name and a country in columns of 40 characters, and then, from column 82, longitude, latitude,
  inhabitants and a 1 for capitals. The game cuts the lines at these columns.
- The other files are lines on the map. Each starts with a `b`, followed by one point per line, longitude and latitude in
  degrees. The last line of the file is another `b`, without which the game would lose the last line of the map.

`tools/geodata/build.py` makes all of it, including this text, and `tools/geodata/check.py` checks it.

## Coastlines and borders

- Everything comes from the most detailed map of Natural Earth, with fewer points: no line is more than 0.02 degrees (2 km)
  away from the one on that map, or 0.2 degrees in `coastlines-low.txt`. This holds for the globe and for the flat map.
  No two points are more than 3 degrees apart, because the globe draws straight lines through the ground between them.
- Islands from 25 km² and lakes from 5,000 km² are included (1,000 km² and 15,000 km² with low detail), and the Caspian Sea.
- Lines are closed, except where they reach the date line. There they end at 180 degrees east and go on at the same latitude
  at 180 degrees west. Nothing is drawn along the date line or to the south pole.
- Lines do not cross each other, and every city is on the right side of them.
- Borders are those of the countries in ISO 3166. Claims, lines of control inside a country and buffer zones are left out.
  This is a game and no statement on any dispute.

The game has a much coarser idea of land and sea of its own, `data/earth/sailable.bmp`, in which some islands do not exist:
the Philippines, Java, Sulawesi, Hokkaido, Tasmania, Svalbard and others. Ships have always sailed right across them.

## Cities

- Populations are those of whole urban areas in 2018 as estimated by the United Nations. They list all areas with more than
  300,000 people and all capitals. Smaller places have the population that Natural Earth gives, up to that limit.
- Names are the usual English ones without accents, because of the game's fonts.
- A few obvious mistakes of Natural Earth are corrected: towns with the population of a namesake, and misspelt names. They
  are listed in `tools/geodata/cities.py`.
- The game never shows two cities less than 2 degrees apart. It prefers capitals, whatever their size. That would keep
  Casablanca off the map because of Rabat, and Johannesburg because of Pretoria. So a capital has no mark if there is
  another one, or a city about twice as large (1.9 times), within that distance.
- The game ignores cities that are not on land according to its own bitmaps. Important ones that these coarse maps put into
  the sea are moved to the nearest place where the game accepts them, as listed here.

| City | Country | Moved by |
|---|---|---|
| Miami | United States of America | 59 km |
| Cape Town | South Africa | 51 km |
| Beirut | Lebanon | 33 km |
| Oran | Algeria | 31 km |
| Tripoli | Libya | 30 km |
| Tunis | Tunisia | 30 km |
| Thiruvananthapuram | India | 29 km |
| Rostov-on-Don | Russia | 29 km |
| Monrovia | Liberia | 29 km |
| Dubai | United Arab Emirates | 27 km |
| Copenhagen | Denmark | 25 km |
| Doha | Qatar | 21 km |
| Astrakhan | Russia | 19 km |
| Kozhikode | India | 19 km |
| Tel Aviv | Israel | 18 km |
| Sfax | Tunisia | 17 km |
| Jeddah | Saudi Arabia | 17 km |
| Shantou | China | 16 km |
| Porto | Portugal | 16 km |
| Bissau | Guinea Bissau | 15 km |
| Rio de Janeiro | Brazil | 14 km |
| Fortaleza | Brazil | 11 km |
| Barranquilla | Colombia | 10 km |
| Muscat | Oman | 9 km |
| Acapulco | Mexico | 9 km |
| Pointe-Noire | Republic of the Congo | 9 km |
| Luanda | Angola | 8 km |
| Bari | Italy | 8 km |
| Trujillo | Peru | 7 km |
| Dalian | China | 6 km |
| Kem | Russia | 6 km |
| Catania | Italy | 6 km |
