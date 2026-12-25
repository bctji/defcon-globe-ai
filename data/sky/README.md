# The sky of the globe

`stars.txt` has the 2,887 stars brighter than magnitude 5.5, about what the eye sees under a dark sky, each with its
place, its brightness and its colour. The globe view draws them where they belong and turns them with the earth
(`source/renderer/globe/living_earth_sky.cpp`). Without the file the game draws the random stars it had before.

## Source and licence

| File | Source | SHA-256 |
|---|---|---|
| [bsc5.dat.gz](http://tdc-www.harvard.edu/catalogs/bsc5.dat.gz) | Hoffleit D., Warren Jr W.H.: *The Bright Star Catalogue, 5th Revised Ed. (Preliminary Version)*, Yale University Observatory / Astronomical Data Center, NSSDC/ADC (1991). Catalogue V/50 of the Centre de Données astronomiques de Strasbourg | `0471ced07fc241e625613baa689b2fa5f4b59fd733f731003e57d2d436036cdb` |

The catalogue was compiled at Yale University Observatory and has been handed out by NASA's Astronomical Data Center
and by the CDS for everybody to use; it comes without a licence text and without restrictions. What is taken from it
here are measurements, which nobody owns: the position of each star (right ascension and declination for the equinox
J2000), its visual magnitude and its colour index B-V. Please keep this file with the data and name the catalogue when
you pass it on.

## Contents

| File | Contents | SHA-256 |
|---|---|---|
| `stars.txt` | 2,887 stars, the brightest first | `eab9619eaef78a1e001c006250e139118616326249cafc35feaff175bef33889` |

One star per line: right ascension and declination in degrees, visual magnitude, colour index B-V. Lines that begin
with `#` are comments. Stars without a measured colour get 0.6, a little yellower than the sun's neighbours.

`tools/sky/build_stars.py` makes the file from the unpacked catalogue, and with `--check` it tells whether the file
in the tree is what the catalogue gives.

## What is not from a catalogue

- The Milky Way is 3,000 faint points scattered along the galactic equator by a formula: thickest towards the centre
  of the galaxy in Sagittarius, with a dark lane from there to Cygnus.
- Sun and moon are computed from the short formulas of the *Astronomical Almanac* (sun within 0.01 degrees, moon
  within 0.3), sidereal time from the usual linear expression. The match begins under the sky of the moment it is
  started, and the game's clock moves it on. To choose another moment, put `SkyDate = 1983.09.26.21.15` (year, month,
  day, hour, minute in universal time) into `preferences.txt`.
- The aurora stands around the geomagnetic poles of the dipole model for 2020 (80.65 N 72.68 W and 80.65 S 107.32 E).
- The city lights are the cities of `data/earth`, with suburbs, villages and roads that the game invents around them.
