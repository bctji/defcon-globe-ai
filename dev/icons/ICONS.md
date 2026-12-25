# The size of the unit icons on the globe

Measured on the engine of preview 5b, 25 December 2026. Every number is in `table.json`, or it is computed from one that is there, and then it says so.

## In short

- **The impression is right, and it is one number.** An icon is drawn 4 degrees of the earth wide, but never wider than 16/360 (4.4%) of the picture. The flat map has the same two numbers.
- **On the flat map 4 degrees are fine, on the globe they are not**, for three reasons: at zoom 1 the globe is drawn twice as large as the map, so an icon has 28 pixels instead of 14
  (`pictures/flat-and-globe.png`); the ships of a fleet in the north stand 2.1 to 2.4 degrees apart on a sphere, not 2.8 to 3.1 as on the map, and so icons of 4 degrees lie on each other; and every icon in a picture has the
  same size, however far away it is. In one and the same match at zoom 1, 16 of 53 icons lie on another one on the flat map, and 36 of 53 on the globe.
- **Close up nothing has to change.** From zoom 2 on an icon keeps its size on the screen, and from zoom 4 on it covers 2 degrees or less.
- **Proposal: 2.5 degrees instead of 4 on the globe, counted at the distance of each unit, with a round corner.** At zoom 1 icons are 62% as large as today, at zoom 4 91%, from zoom 8 on the same
  (`pictures/curve.png`, `proposal-globe.png`, `proposal-europe.png`). The sizes to choose from are in `mockup-globe.png` and `mockup-europe.png`.
- **There is no setting for it**, but our own pictures can have smaller icons today, without a new engine: film pictures through our copy of the game's bitmaps (`remedy-europe.png`), live pictures of the globe by asking
  for a square picture instead of a wide one (`wide-and-square.png`).

## The picture that started this

"Europe under its first order" (album "Two commanders", part two) is a print of the film camera, 2560 x 1440: `shot horizon at tick 1418 ... lon 12.836 lat 48.267 azimuth 0 distance 0.62 elevation 20` (in `album.json`; the view is
built in `dispatches.py`, `around("horizon", ..., 0.62, 20)`). The camera stands 0.44 radii of the earth high and looks at the horizon. All icons have the largest size, 114 pixels. In front that is 2.1 degrees of ground, at the place
it looks at 2.9, at the horizon 4.5.

## 1. The curve

Width of the icon in pixels, and in degrees of the earth in the middle of the picture. Pictures 1280 x 720 of the API's `screenshot`, interface and marks off, the match paused, every unit alone.

**On the globe**

| zoom | pixels per degree | silo | radar | airbase | ship | city marker | radar, share of the width |
|---|---|---|---|---|---|---|---|
| 1 | 7.0 | 23.9 = 3.40° | 26.6 = 3.79° | 28.3 = 3.95° | 28.0 = 3.98° | 11.6 = 1.65° | 2.1% |
| 1.5 | 10.5 | 36.1 = 3.43° | 40.0 = 3.79° | 43.7 = 4.15° | 42.0 = 3.99° | 17.8 = 1.69° | 3.1% |
| 2 | 14.2 | 48.2 = 3.45° | 53.6 = 3.78° | 58.6 = 4.14° | 56.0 = 3.98° | 24.0 = 1.71° | 4.2% |
| 3 | 21.1 | 48.9 = 2.32° | 54.0 = 2.56° | 59.2 = 2.81° | 57.0 = 2.70° | 30.5 = 1.44° | 4.2% |
| 4 | 28.2 | 48.9 = 1.74° | 54.0 = 1.92° | 59.2 = 2.10° | 57.0 = 2.02° | 30.5 = 1.08° | 4.2% |
| 6 | 42.2 | 48.9 = 1.16° | 54.0 = 1.28° | 59.2 = 1.40° | 57.0 = 1.35° | 30.5 = 0.72° | 4.2% |
| 8 | 56.2 | 48.9 = 0.87° | 54.0 = 0.96° | 59.2 = 1.05° | 57.0 = 1.01° | 30.5 = 0.54° | 4.2% |
| 12 | 84.5 | 48.9 = 0.58° | 54.0 = 0.64° | 59.2 = 0.70° | 57.0 = 0.68° | 30.5 = 0.36° | 4.2% |
| 16 | 112.4 | 48.9 = 0.43° | 54.0 = 0.48° | 59.2 = 0.52° | 57.0 = 0.51° | 30.5 = 0.27° | 4.2% |
| 20 | 140.5 | 48.9 = 0.35° | 54.0 = 0.38° | 59.2 = 0.42° | 57.0 = 0.40° | 30.5 = 0.22° | 4.2% |

**On the flat map**

| zoom | pixels per degree | silo | radar | airbase | ship | city marker | radar, share of the width |
|---|---|---|---|---|---|---|---|
| 1 | 3.6 | 11.7 = 3.28° | 12.9 = 3.64° | 14.4 = 4.06° | 14.4 = 4.05° | 5.7 = 1.61° | 1.0% |
| 1.5 | 5.4 | 18.0 = 3.43° | 20.1 = 3.75° | 21.6 = 4.02° | 21.6 = 4.04° | 8.5 = 1.60° | 1.6% |
| 2 | 7.1 | 24.0 = 3.41° | 27.0 = 3.80° | 28.6 = 4.06° | 28.5 = 4.00° | 11.8 = 1.66° | 2.1% |
| 3 | 10.7 | 36.6 = 3.45° | 40.5 = 3.78° | 44.1 = 4.10° | 42.5 = 3.97° | 18.0 = 1.69° | 3.2% |
| 4 | 14.1 | 48.9 = 3.45° | 54.0 = 3.82° | 59.2 = 4.13° | 57.0 = 3.98° | 24.2 = 1.70° | 4.2% |
| 6 | 21.4 | 48.9 = 2.29° | 54.0 = 2.53° | 59.2 = 2.76° | 57.0 = 2.66° | 30.5 = 1.43° | 4.2% |
| 8 | 28.5 | 48.9 = 1.72° | 54.0 = 1.90° | 59.1 = 2.08° | 57.0 = 2.00° | 30.5 = 1.07° | 4.2% |
| 12 | 42.7 | 48.9 = 1.14° | 54.0 = 1.26° | 59.2 = 1.38° | 57.0 = 1.33° | 30.5 = 0.72° | 4.2% |
| 16 | 56.9 | 48.9 = 0.86° | 54.0 = 0.95° | 59.2 = 1.04° | 57.0 = 1.00° | 30.5 = 0.54° | 4.2% |
| 20 | 71.2 | 48.9 = 0.69° | 54.0 = 0.76° | 59.2 = 0.83° | 57.0 = 0.80° | 30.5 = 0.43° | 4.2% |

`pictures/contact-sheet.png` shows the same radar station at all these zooms, one degree always the same length.

The kinds differ only because each drawing fills its square bitmap differently (the radar 94% of the width, the ship all of it). For the square itself, the tile, one rule fits all 90 pictures of the radar with a mean error of 1.2% (17% for the
smallest, an icon of 6 pixels):

    side of the tile = min( 16/360 x width of the picture ,  4 degrees x pixels per degree )

    pixels per degree   on the flat map   zoom x width / 360
                        on the globe      zoom x height x 0.00977      (7.03 at zoom 1 in 1280 x 720)

So on a picture of 16:9 the curve bends at zoom 2.0 on the globe and at zoom 4.0 on the flat map. Before the bend an icon is as wide as 4 degrees, behind it it has a fixed size on the screen. The flat map's two numbers are those of
the original game of 2012, where the size of a unit comes from one function in degrees (`WorldObject::GetSize`).

## 2. What the size depends on

**The size of the picture: no.** An icon is a share of the picture's width, so a large picture scaled down looks the same.

| picture | radar at zoom 1 | at zoom 2 | at zoom 4 |
|---|---|---|---|
| 640 x 360 | 12.9 px = 2.02% | 26.6 = 4.15% | 26.8 = 4.19% |
| 1280 x 720 | 26.6 = 2.07% | 53.6 = 4.19% | 54.0 = 4.22% |
| 1920 x 1080 | 40.0 = 2.08% | 80.3 = 4.18% | 81.4 = 4.24% |
| 2048 x 1152 | 42.8 = 2.09% | 85.9 = 4.19% | 86.6 = 4.23% |
| 2560 x 1440 (film camera, close) | | | 108.2 = 4.23% |

**The shape of the picture: yes**, on the globe. The largest size goes with the width, the earth with the height. In 720 x 720 the radar at zoom 2 is 30 pixels = 2.15 degrees, in 1280 x 720 it is 54 pixels = 3.78 degrees, and the earth is
the same to the pixel (`pictures/wide-and-square.png`). At zoom 1 both have 3.79 degrees.

**The place in the picture: no**, and that is the third dimension's part in it. At zoom 1 the radar is 26.5 pixels wide in the middle of the globe and 26.5 pixels wide 60 degrees away from it (`table.json`, `side`), although the ground is seen at
a slant there. In the direction of sight an icon covers 3.8 degrees in the middle, 7 at 40 degrees from it, 14 at 55 (computed from the measured scale).

**The film camera** follows the same rule. One size holds for the whole picture. It follows the height of the camera over the ground, not the distance of the unit; a longer lens from further away gives the same size for the same view.
Radar, pictures of 1280 x 720:

| camera | distance | used by the albums for | width | share | degrees where it looks |
|---|---|---|---|---|---|
| city | 0.2, 0.34, 0.54 | burning cities | 53.9 px | 4.2% | |
| horizon, elevation 20 | 0.26 | | 54.0 | 4.2% | |
| | 0.42 | | 54.0 | 4.2% | 1.9 |
| | 0.62 | our land under an order | 53.9 | 4.2% | 2.8 |
| | 0.75 | the worst minute | 54.0 | 4.2% | 3.3 |
| | 0.9 | over the edge of the earth | 53.8 | 4.2% | 3.9 |
| | 1.2 | | 43.8 | 3.4% | 4.2 |
| | 2.2 | | 26.8 | 2.1% | 4.7 |
| orbit | 1.2 | a continent | 51.9 | 4.1% | |
| planet | 1.6 | | 53.9 | 4.2% | 3.7 |
| | 3.1 | the whole earth | 31.9 | 2.5% | 4.3 |
| | 5.0 | | 21.5 | 1.7% | 4.6 |

Straight from above with a lens of 40 degrees the largest size holds up to a distance of 1.2, then the tile covers 4.0 degrees up to a distance of 2 and slowly more beyond (4.4 at 3.1, 4.7 at 7).

**Other things drawn by such a rule**

| what | far out | close up | from zoom (globe) |
|---|---|---|---|
| city marker (Khartoum; larger cities have larger ones) | 1.7° | 2.4% of the width | 2.5 |
| city name | its width grows with zoom to the power of 0.75: 36 px at zoom 1, 62 at zoom 2 ("KHARTOUM") | 101 px | 4 |
| marks of the API (`u1`, `c12`) | letters of 11 x 9 px | the same | always, in every size of picture |

Seen in degrees the city names are the largest things on the globe at zoom 1: 5.1 degrees for "KHARTOUM". On the flat map they grow on to 207 pixels at zoom 20. The marks are the only thing for which a larger picture scaled down helps.

## 3. Settings that were tried

| what | what it did to the icons |
|---|---|
| parameters of `screenshot` (`help` names no other): view, lon, lat, zoom, width, height, marks, layers, interface | only the shape of the picture matters, see above. No layer leaves the units out |
| preferences `InterfaceScale` 50, 200 and 2.0, `InterfacePopupScale` 14, `ScreenWindowDpi` 192, a larger window, `EffectsLevel` 0, `RenderLowDetailWorld` 1, `GlobeView` 0 | nothing, to a hundredth of a pixel (film camera, two views each, `raw/knobs/knobs.json`) |
| commands of the film script: distance, elevation, height, lens | the rule above, nothing of their own |
| match option `WorldScale` 200 | **exactly half**: 12.9 px at zoom 1, 26.8 close up, on the globe and the map (`raw/worldscale200.json`). But it is a rule of the match: ships and aircraft are half as fast then. Not for pictures |
| the bitmaps in `data/graphics` | **the icon is as large as it is drawn in its bitmap.** Drawn at 65% inside the same square it is 64 to 65% as large on the screen, at every zoom, on the globe and on the map |
| texts of the program with icon, size, scale, sprite | nothing else that sounds like a setting |

The game's texts speak of mods that may bring graphics, so smaller bitmaps could also be a mod. Not tried.

## 4. The proposal for the engine

**What to change.** On the globe, for each unit:

    largest = 16/360 x width of the view                          as today
    far     = 2.5 degrees x pixels per degree at this unit        today: 4 degrees, and one value for the whole picture
    side    = (largest^-4 + far^-4)^(-1/4)                        today: the smaller of the two

    pixels per degree at this unit = focal length in pixels / distance from the camera to the unit in radii of the earth / 57.3

**Why 2.5.** It is about the distance between the ships of a fleet in the north (2.1 to 2.4 degrees), so a fleet comes apart into its ships. As a share of today's size far out: 3.0 is 75%, 2.5 is 62%, 2.4 is 60%, 2.0 is 50%, 1.8 is 45%.
2.0 would give an icon as many pixels as on the flat map at zoom 1.

**What it does**, side of the tile in 1280 x 720, in the middle of the globe:

| zoom | 1 | 1.5 | 2 | 3 | 4 | 6 | 8 | 12 | 20 |
|---|---|---|---|---|---|---|---|---|---|
| today | 28.1 | 42.2 | 56.2 | 56.9 | 56.9 | 56.9 | 56.9 | 56.9 | 56.9 |
| proposal | 17.5 | 26.1 | 34.0 | 45.9 | 52.0 | 55.7 | 56.5 | 56.8 | 56.9 |
| | 62% | 62% | 60% | 81% | 91% | 98% | 99% | 100% | 100% |
| only 2.5 instead of 4 | 17.6 | 26.4 | 35.1 | 52.7 | 56.9 | 56.9 | 56.9 | 56.9 | 56.9 |

In the view of the album (`pictures/proposal-europe.png`) the nearest icons are 90% as large as today, those in the middle of Europe 77%, those at the horizon 54%.

**How many icons lie on another one** (`raw/facts.json`):

| | today | 75% | 60% | 45% | proposal |
|---|---|---|---|---|---|
| whole globe, zoom 1, 53 units | 36 | 27 | 16 | 4 | 14 |
| view of the album, 41 units | 29 | 23 | 18 | 6 | 20 |

**The smallest version** is the last line of the first table: 2.5 instead of 4 on the globe and nothing else. It puts zoom 1 to 3 right. It does not change the picture of the album: there the camera stands low, and all icons have the largest size.
For that one the distance has to be taken at each unit.

**To look at in the change** (it cannot be seen from outside): whether the spot that takes a click follows the drawn size; that the rows of missiles and aircraft under an icon follow it, too; that the flat map stays as it is. City markers and names
would be the next to look too big far out: in the mock-ups at 60% and 45% they already outweigh the units.

## 5. Our own pictures until then

**Film pictures: smaller drawings in our copy of the bitmaps.** `cinema.studio` copies the game's data into a folder of its own anyway. With the icons at 65% in that copy the same engine draws them at 65%. Before and after, both real:
`pictures/remedy-europe.png` and, with missiles in the air, `pictures/remedy-missiles.png`. Missiles, trails, cities, fallout and message boxes stay as they are. The rows of missiles and aircraft under the icons are sprites of their own and stay in
their places, which looks torn (`raw/pair_small65/frame_000001.png`), so they are left out of the far pictures.

- `cinema.py`, `studio()`: a parameter `icons: float = 1.0`. It belongs into the stamp (`now`), so that the folder is copied anew when it changes. After the copy, if it is not 1: `shrink(data / "graphics", icons)`. The function is ready in
  `smaller_bitmaps.py`, standard library only, under a second, and was run through the engine on two scenes: the pictures differ from those made with Pillow by less than 0.1 of 255.
- `darkroom.py`, `develop()`: it already goes through the scenes in two groups (`for fallout in (False, True)`). A second split by `scene.takes[0].kind in ("planet", "orbit", "horizon")`, with a studio folder of its own (`studio-far`) and
  `icons=0.65` for those. No scene mixes far cameras with `city`. It costs one more run through the match, 25 seconds here.
- `darkroom.py`, `series()`: `icons=0.65`, all its pictures are of the whole earth.
- `cinema.py`, `glance()`: the same for views from 2000 km up (`Vantage.km`).
- The camera `city` stays at 1: where it looks the proposal would give 94 to 100%, too (computed).

**Live pictures of the globe: square instead of wide.** From zoom 1.2 on the icons get smaller against the earth, and the earth fills the picture better.

- `eyes.py`, `SIZES["globe"]`: (1280, 800) to (1024, 1024). About as many pixels for the model as today, the earth 28% larger, and from zoom 1.8 on an icon covers 62% of the ground it covers now. This is what the look tool (`toolbox.py`) uses.
- `photographer.py`, `GLOBE`: (2048, 1280) to (1600, 1600), the same.
- These two sizes are computed from the rule. Measured was 720 x 720 against 1280 x 720 (`pictures/wide-and-square.png`): 57% at zoom 2.

**Live at zoom 1: nothing to recommend.** A client started with `--data` on a folder with smaller bitmaps does draw them (tried, `raw/crowd_small/`), but then the icons on its flat map are smaller as well, 9 pixels instead of 14.

## 6. How it was measured, and how far to trust it

- **An icon** is found by its colour, and its edges where that has half its strength, between two pixels if need be: about half a pixel. **The scale** comes from the same picture taken again 1 to 4 degrees further south: about 1%. At zoom 1 the
  flat map cannot move; there it is the width of the map, 360 degrees.
- **The stage** is a match of its own that was paused: a silo, a radar station, an airbase and a carrier, each alone, and the city Khartoum. The ships of a fleet have the size of the single carrier.
- **Measured twice**: `measure.py stage`, `live` and `table` on a fresh match gave the same 30 widths to a hundredth of a pixel.
- **The mock-ups** are not painted. The view without units is the engine's, taken before anything was placed. The icons are cut out of its pictures of single units. Their places come from a film in which every unit is a dot, or from the marks of the
  API, and their colours from the real picture. Drawn at 100% they differ from the real picture by 9 of 144 levels of brightness on average where units are, and in 7% (album) and 4% (globe) of these pixels by more than 60.
- **The geometry of the film camera** `horizon` was fitted to eight cities and hits them within 0.8 pixels: a lens of 52 degrees, aimed at a point 0.1 radii above the place it is given. `planet` has a lens of 30 degrees.

**Not measured**

- 2560 x 1440 through the API: it draws 2048 pixels at most. The film camera stood in.
- The game in its own window with a mouse, and a real Windows PC. All pictures are of `--no-window` clients and of the film camera, under Wine with software OpenGL.
- Why the film camera's icons cover slowly more than 4 degrees beyond a distance of 2, and at a slant slightly less than the rule says for its height (up to 9%).
- Aircraft and missiles in flight. Aircraft shrink with their bitmaps like the units, missiles were left alone.

## 7. Files

| file | what |
|---|---|
| `pictures/curve.png` | the measured points, the rule and the proposal, in pixels and in degrees |
| `pictures/mockup-globe.png`, `mockup-europe.png` | 100, 75, 60 and 45% side by side |
| `pictures/proposal-globe.png`, `proposal-europe.png` | today and the proposal |
| `pictures/flat-and-globe.png` | the same match on the map and on the globe, both real |
| `pictures/contact-sheet.png` | one radar station at every zoom |
| `pictures/remedy-europe.png`, `remedy-missiles.png`, `wide-and-square.png` | what we can do ourselves, before and after, all real |
| `table.json` | all measurements |
| `measure.py` | `stage` and `live` take the pictures, `table` measures them. Start a client that can draw, set `DEFCON_API`, and run it again on a new engine |
| `pictures.py`, `mockup.py`, `camera.py`, `crowd.py`, `side.py`, `shots.py`, `remedy.py`, `knobs.py`, `film_series.py`, `film_series2.py`, `film_pair.py`, `filmtry.py` | how the pictures were made. All but `measure.py table` need the game |
| `smaller_bitmaps.py` | the remedy for film pictures, ready to be taken over |
| `raw/` | the pictures that were measured |
