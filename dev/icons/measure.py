#!/usr/bin/env python3
"""How large does the game draw its unit icons, at every zoom and from every distance?

    measure.py stage    hosts a match on the game client at DEFCON_API and places a silo, a radar, an airbase, one carrier and a fleet of six where each stands alone
    measure.py live     takes the pictures: globe and flat map, every subject at every zoom, and the same view moved a little (needs the stage)
    measure.py table    measures all pictures that are there and writes table.json. Needs no game

    A new engine: start a client that can draw (`defcon client start --eyes --record replays ...`), set DEFCON_API to it, move raw/live away, then stage, live, table. That is all for the globe
    and the flat map. For the film camera: side.py while the match is still there, `defcon leave`, copy the recording to raw/stage.dcrec, then film_series.py, film_series2.py, table.
    Everything lands beside this file in raw/, each folder with an index.json that says what was asked for. Needs Pillow and numpy.

What is measured. An icon is found by its colour (the red of team 0 has far more red than green in it, the sea, the coasts and the borders have not), and its edges where that
colour has half its strength, between two pixels if need be. The game draws each icon as a bitmap of 128 x 128 on a square tile, of which the radar station fills 95% in both
directions: so the box of the radar gives the size of the tile. The scale (pixels for one degree at the middle of the picture) comes from a second picture whose middle is one
or two degrees further south: how far the icon has moved.
"""

from __future__ import annotations

import json
import math
import os
import sys
import time
from pathlib import Path
from typing import Any

import numpy
from PIL import Image

HERE = Path(__file__).resolve().parent
LIVE, FILM = HERE / "raw" / "live", HERE / "raw" / "film"
ZOOMS = (1, 1.5, 2, 3, 4, 6, 8, 12, 16, 20)
FINE = (1.1, 1.25, 1.75, 2.25, 2.5, 2.75, 3.25, 3.5, 3.75, 4.5, 5, 7, 10, 14, 18)              # More zooms, for the radar only: where does the curve bend?
SIZE = (1280, 720)
SIZES = ((640, 360), (1280, 800), (720, 720), (1920, 1080), (2048, 1152))       # The API draws up to 2048 pixels a side
STAGE = {"silo": (2.0, 24.0), "radar": (13.0, 23.0), "airbase": (24.0, 22.0)}
SHIP, FLEET = (-15.0, -25.0), (58.0, -22.0)
CITY = "Khartoum"
DISTANCES = (0.05, 0.07, 0.1, 0.15, 0.2, 0.26, 0.3, 0.34, 0.42, 0.5, 0.62, 0.75, 0.9, 1.0, 1.2, 1.5, 1.8, 2.2, 2.7, 3.1, 4.0, 5.0, 7.0)      # Of the film camera, in radii of the earth
CAP = 16 / 360                                          # The largest tile, as a part of the width of the picture
SHARES = {"silo": ("sam.bmp",), "radar": ("radarstation.bmp",), "airbase": ("airbase.bmp",), "carrier": ("carrier.bmp",), "city": ("city.bmp",)}


# ---------------------------------------------------------------------------------------------------------------------
# Measuring


def red(picture: Path | Image.Image, team: int = 0) -> numpy.ndarray:
    """How much of a team's colour is in every pixel: red without green for team 0, green without red for team 1."""
    image = Image.open(picture) if isinstance(picture, Path) else picture
    pixels = numpy.asarray(image.convert("RGB")).astype(numpy.float32)
    return numpy.clip(pixels[..., 0] - pixels[..., 1] if team == 0 else pixels[..., 1] - pixels[..., 0], 0, None)


def edges(profile: numpy.ndarray, level: float) -> tuple[float, float] | None:
    """Where a profile first and last crosses a level, in pixels from the left edge of the first one, with fractions."""
    above = numpy.nonzero(profile >= level)[0]
    if not len(above):
        return None
    first, last = int(above[0]), int(above[-1])
    before = profile[first - 1] if first > 0 else 0.0
    after = profile[last + 1] if last + 1 < len(profile) else 0.0
    start = first + 0.5 - (profile[first] - level) / max(1e-6, profile[first] - before)
    end = last + 0.5 + (profile[last] - level) / max(1e-6, profile[last] - after)
    return float(start), float(end)


def box(colour: numpy.ndarray, x: float, y: float, reach: float, least: float = 40.0) -> dict[str, float] | None:
    """The box around all of a colour within `reach` pixels of a point: width, height, middle, and the middle of its colour."""
    top, left = max(0, int(y - reach)), max(0, int(x - reach))
    part = colour[top:int(y + reach) + 1, left:int(x + reach) + 1]
    strong = part[part > least]
    if strong.size < 4:
        return None
    level = float(numpy.percentile(strong, 90)) / 2
    across, down = edges(part.max(axis=0), level), edges(part.max(axis=1), level)
    if not across or not down:
        return None
    mass = numpy.where(part > level / 2, part, 0)
    total = float(mass.sum())
    return {"width": across[1] - across[0], "height": down[1] - down[0], "x": left + sum(across) / 2, "y": top + sum(down) / 2,
            "colour_x": left + float((mass.sum(axis=0) * (numpy.arange(mass.shape[1]) + 0.5)).sum()) / total,
            "colour_y": top + float((mass.sum(axis=1) * (numpy.arange(mass.shape[0]) + 0.5)).sum()) / total}


def shares(graphics: Path) -> dict[str, tuple[float, float]]:
    """How much of its tile an icon fills, across and down, at half its brightness: from the bitmaps of the game."""
    found = {}
    for name, files in SHARES.items():
        pixels = numpy.asarray(Image.open(graphics / files[0]).convert("L")).astype(numpy.float32)
        across, down = edges(pixels.max(axis=0), 127.5), edges(pixels.max(axis=1), 127.5)
        assert across and down
        found[name] = ((across[1] - across[0]) / pixels.shape[1], (down[1] - down[0]) / pixels.shape[0])
    return found


# ---------------------------------------------------------------------------------------------------------------------
# The stage and the pictures


def client() -> Any:
    sys.path.insert(0, os.environ.get("DEFCON_AI_SOURCE", "ai/src"))
    from defcon_ai.client import GameClient
    from defcon_ai.client import parse_address
    host, port = parse_address(os.environ["DEFCON_API"])
    found = GameClient(host, port, name="icons")
    found.connect()
    return found


def stage() -> None:
    """A match against one computer player that stands still, with a few units of ours far from everything else."""
    game = client()
    game.host_game(max_teams=2, options={"SlowestSpeed": 0})
    time.sleep(3)
    game.add_ai(1)
    game.set_territory("africa")
    game.ready()
    game.wait_for_phase("playing", timeout=60)
    game.set_speed(1)
    time.sleep(1.5)
    for kind, (lon, lat) in STAGE.items():
        game.place(kind, lon, lat)
    game.place_fleet(["carrier"], *SHIP)
    game.place_fleet(["battleship", "carrier", "sub"] * 2, *FLEET)
    time.sleep(1.5)
    game.set_speed(0)
    time.sleep(1)
    print("The stage is set:", game.status().clock if hasattr(game.status(), "clock") else game.status().time)


def subjects(game: Any) -> dict[str, tuple[float, float]]:
    places = {**STAGE, "carrier": SHIP}
    places["city"] = next((city.lon, city.lat) for city in game.state("cities").cities if city.name == CITY)
    return places


def step(view: str, zoom: float) -> float:
    """How far the second picture looks to the south of the first: far enough to be measured, near enough to stay in the picture and at the middle of the globe."""
    return 1.0 if zoom >= 12 else 2.0 if zoom >= 4 or view == "globe" else 4.0


def live() -> None:
    """All pictures of the running client. A picture that is there already is not taken again."""
    game = client()
    LIVE.mkdir(parents=True, exist_ok=True)
    places = subjects(game)
    wanted: list[tuple[str, str, float, tuple[int, int], float]] = []
    for view in ("globe", "map"):
        for name in places:
            wanted += [(view, name, zoom, SIZE, away) for zoom in ZOOMS for away in (0.0, step(view, zoom))]
        wanted += [(view, "radar", zoom, SIZE, away) for zoom in FINE for away in (0.0, step(view, zoom))]
        wanted += [(view, "radar", zoom, size, away) for size in SIZES for zoom in (1, 2, 4, 12) for away in (0.0, step(view, zoom))]
    index = json.loads((LIVE / "index.json").read_text()) if (LIVE / "index.json").is_file() else []
    known = {entry["file"] for entry in index}
    started = time.time()
    for view, name, zoom, size, away in wanted:
        file = f"{view}_{name}_z{zoom:g}_{size[0]}x{size[1]}{f'_south{away:g}' if away else ''}.png"
        if file in known:
            continue
        lon, lat = places[name]
        picture = game.screenshot(view, lon, lat - away, zoom, *size, False, [], False)
        (LIVE / file).write_bytes(picture.image)
        index.append({"file": file, "view": view, "subject": name, "zoom": zoom, "size": list(size), "lon": lon, "lat": lat, "away": away, "shown": [picture.lon, picture.lat, picture.zoom]})
        known.add(file)
    (LIVE / "index.json").write_text(json.dumps(index, indent=0))
    print(f"{len(index)} pictures, {time.time() - started:.0f} seconds")


def guess(view: str, size: tuple[int, int], zoom: float) -> float:
    """About how many pixels one degree has at the middle of the picture: enough to know where to look."""
    return size[0] / 360 * zoom if view == "map" else size[1] * 0.0098 * zoom


def tile(box: dict[str, float], share: tuple[float, float]) -> float:
    """The side of the square on which the game draws the icon. The soft edges add half a pixel to the box."""
    return (box["width"] - 0.53) / share[0]


def live_rows(share: dict[str, tuple[float, float]]) -> list[dict[str, Any]]:
    pairs: dict[tuple[Any, ...], dict[bool, dict[str, Any]]] = {}
    for entry in json.loads((LIVE / "index.json").read_text()):
        pairs.setdefault((entry["view"], entry["subject"], tuple(entry["size"]), entry["zoom"]), {})[bool(entry["away"])] = entry
    rows = []
    for (view, name, size, zoom), pair in sorted(pairs.items()):
        about, found = guess(view, size, zoom), []
        for entry in (pair[False], pair[True]):
            lon, lat, _ = entry["shown"]
            x, y = size[0] / 2 + ((entry["lon"] - lon) * about if view == "map" else 0), size[1] / 2 - (entry["lat"] - lat) * about
            found.append(box(red(LIVE / entry["file"]), x, y, max(14, min(0.09 * size[0], 5 * about)), least=10 if name == "city" else 40))
        here, there = found
        if not here:
            rows.append({"view": view, "unit": name, "size": list(size), "zoom": zoom, "width": None})
            continue
        moved = pair[False]["shown"][1] - pair[True]["shown"][1]
        by_moving = (here["colour_y"] - there["colour_y"]) / moved if moved and there else None
        scale = by_moving or size[0] * zoom / 360           # At zoom 1 the flat map cannot move: it shows 360 degrees in the width of the picture
        rows.append({"view": view, "unit": name, "size": list(size), "zoom": zoom, "width": round(here["width"], 2), "height": round(here["height"], 2), "pixels_per_degree": round(scale, 3),
                     "scale_from": "moving the view" if by_moving else "the width of the map", "degrees_wide": round(here["width"] / scale, 2), "degrees_high": round(here["height"] / scale, 2),
                     "percent_of_the_picture": round(100 * here["width"] / size[0], 2), "tile": round(tile(here, share[name]), 1) if name in share else None})
    return rows


def film_box(file: Path, size: tuple[int, int]) -> dict[str, float] | None:
    """The radar somewhere in the middle column of a film picture."""
    colour = red(file)
    middle = size[0] // 2
    rows = numpy.nonzero((colour[:, middle - 75:middle + 75] > 118).sum(axis=1) > 0)[0]
    if not len(rows):
        return None
    group = max(numpy.split(rows, numpy.nonzero(numpy.diff(rows) > 6)[0] + 1), key=lambda part: (colour[part][:, middle - 75:middle + 75] > 118).sum())
    return box(colour, middle, (group[0] + group[-1]) / 2, max(16, (group[-1] - group[0]) / 2 + 8), least=60)


def film_rows(share: dict[str, tuple[float, float]]) -> list[dict[str, Any]]:
    rows = []
    for folder in (FILM, HERE / "raw" / "film2"):
        if not (folder / "index.json").is_file():
            continue
        entries = json.loads((folder / "index.json").read_text())
        moved = {tuple((k, v) for k, v in e.items() if k not in ("away", "file", "size")): e for e in entries if e.get("away")}
        for entry in entries:
            if entry.get("away"):
                continue
            size = tuple(entry["size"])
            here = box(red(folder / entry["file"]), size[0] / 2, size[1] / 2, 44, least=60) if entry["series"] == "above" and entry["distance"] < 3 else film_box(folder / entry["file"], size)
            row = {k: v for k, v in entry.items() if k not in ("away", "file")}
            other = moved.get(tuple((k, v) for k, v in entry.items() if k not in ("away", "file", "size")))
            if here:
                row.update(width=round(here["width"], 2), height=round(here["height"], 2), percent_of_the_picture=round(100 * here["width"] / size[0], 2), tile=round(tile(here, share["radar"]), 1), below_the_middle=round(here["y"] - size[1] / 2, 1))
                there = film_box(folder / other["file"], size) if other and entry.get("distance", 0) < 3 else None
                if there:
                    scale = (there["colour_y"] - here["colour_y"]) / other["away"]
                    row.update(pixels_per_degree=round(abs(scale), 2), degrees_wide=round(here["width"] / abs(scale), 2))
            else:
                row["width"] = None         # The radar is behind the edge of the earth, below the picture, or smaller than a neighbour
            rows.append(row)
    return rows


def side_rows(share: dict[str, tuple[float, float]]) -> list[dict[str, Any]]:
    """The radar ever further from the middle of the globe: is it drawn smaller where the globe turns away?"""
    rows = []
    for entry in json.loads((HERE / "raw" / "side" / "index.json").read_text()):
        colour = red(HERE / "raw" / "side" / entry["file"])
        middle, turn = 640, STAGE["radar"][1] - entry["shown"][1]
        radius, far = 403.0 * entry["zoom"], 2.454 / entry["zoom"]                                                      # Of the globe: pixels for one radian at its middle, and the camera's height
        rise = radius * far * math.sin(math.radians(turn)) / (far + 1 - math.cos(math.radians(turn)))
        if 360 - rise < 0:
            continue
        here = box(colour, middle, 360 - rise, 0.55 * CAP * 1280, least=25)
        alone = here and here["width"] < 1.05 * rows[0]["width"] * min(entry["zoom"], 2.03) if rows else bool(here)       # Nearer to the edge it touches the neighbours or the edge itself
        rows.append({"zoom": entry["zoom"], "degrees_from_the_middle": round(turn, 1), "width": round(here["width"], 2) if here and alone else None, "above_the_middle": round(360 - here["y"], 1) if here and alone else None})
    return rows


def rule(size: tuple[int, int], pixels_per_degree: float, degrees: float = 4.0) -> float:
    """The side of an icon's tile as the engine draws it today: four degrees of the earth, but never more than 16/360 of the picture's width."""
    return min(CAP * size[0], degrees * pixels_per_degree)


def proposed(size: tuple[int, int], pixels_per_degree: float, degrees: float = 2.5) -> float:
    """The proposal: the same largest size close up, but only two and a half degrees far out, and a round corner between the two."""
    largest, far = CAP * size[0], degrees * pixels_per_degree
    return (largest ** -4 + far ** -4) ** -0.25


def table() -> dict[str, Any]:
    share = shares(Path(os.environ.get("DEFCON_PACKAGE", ".")) / "data" / "graphics")
    found: dict[str, Any] = {"what": "Boxes of unit icons in pictures of the game. Pixels; degrees are degrees of arc of the earth at the middle of the picture. tile: the side of the square on which the icon is drawn",
                             "icon_as_part_of_its_tile": {name: [round(a, 3), round(b, 3)] for name, (a, b) in share.items()}, "live": live_rows(share), "film": film_rows(share), "side": side_rows(share)}
    for row in found["live"]:
        if row["width"] and row["unit"] != "city":
            row["rule_says"] = round(rule(tuple(row["size"]), row["pixels_per_degree"]), 1)
            row["proposal_says"] = round(proposed(tuple(row["size"]), row["pixels_per_degree"]), 1)
    for name in ("knobs/knobs.json", "worldscale200.json", "two-against-three.json", "camera.json"):
        if (HERE / "raw" / name).is_file():
            found[Path(name).stem] = json.loads((HERE / "raw" / name).read_text())
    large = HERE / "raw" / "stencils" / "frame_000008.png"          # The radar from straight above with the film camera, distance 0.2, 2560 x 1440
    if large.is_file():
        here = box(red(large), 1280, 720, 80, least=60)
        found["film_2560x1440"] = {"width": round(here["width"], 2), "percent_of_the_picture": round(100 * here["width"] / 2560, 2), "tile": round(tile(here, share["radar"]), 1)} if here else None
    for name in ("names.json", "facts.json"):                       # City names (raw/names.py), and what pictures.py has counted in the mock-ups
        if (HERE / "raw" / name).is_file():
            found[Path(name).stem] = json.loads((HERE / "raw" / name).read_text())
    off = [abs(row["tile"] / row["rule_says"] - 1) for row in found["live"] if row.get("rule_says") and row.get("tile") and row["unit"] == "radar"]
    found["rule_misses_the_radar_by_percent"] = {"mean": round(100 * sum(off) / len(off), 1), "most": round(100 * max(off), 1), "pictures": len(off)}
    (HERE / "table.json").write_text(json.dumps(found, indent=1))
    return found


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "table"
    if what == "stage":
        stage()
    elif what == "live":
        live()
    elif what == "table":
        found = table()
        print(f"{'view':6}{'unit':9}{'picture':>11}{'zoom':>6}{'width':>8}{'px/deg':>8}{'degrees':>9}{'% wide':>8}{'tile':>7}{'rule':>7}{'new':>7}")
        for row in found["live"]:
            if row["width"]:
                print(f"{row['view']:6}{row['unit']:9}{row['size'][0]:>6}x{row['size'][1]:<4}{row['zoom']:>6g}{row['width']:>8.1f}{row['pixels_per_degree']:>8.2f}{row['degrees_wide']:>9.2f}{row['percent_of_the_picture']:>8.2f}"
                      f"{row['tile'] or 0:>7.1f}{row.get('rule_says', 0):>7.1f}{row.get('proposal_says', 0):>7.1f}")
        print("The rule misses the radar by", found["rule_misses_the_radar_by_percent"])
    else:
        raise SystemExit(__doc__)
