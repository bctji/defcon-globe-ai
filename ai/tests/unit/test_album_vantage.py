"""A look from anywhere at a match that is still being played. Without the game: what the camera is told, and what the text says of the picture."""

from __future__ import annotations

import math
import os
import re
import struct
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from defcon_ai import cinema, geo, launcher
from defcon_ai.cinema import CinemaError, Vantage, behind, describe, glance, vantage
from defcon_ai.models import Missile
from defcon_ai.tape import RecordedTeam, Recording

PARIS, MADRID, LISBON, BARCELONA, LONDON, NEW_YORK = (2.35, 48.85), (-3.70, 40.42), (-9.14, 38.72), (2.17, 41.38), (-0.1, 51.5), (-74.0, 40.7)
CITIES = {"Paris": PARIS, "Madrid": MADRID, "Lisbon": LISBON, "Barcelona": BARCELONA, "London": LONDON, "New York": NEW_YORK, "Norwegian Sea": (3.0, 68.0)}
KNOWN = [(name, *at, 10.0 - number) for number, (name, at) in enumerate(CITIES.items())]


def find(name: str) -> tuple[str, float, float]:
    if name not in CITIES:
        raise CinemaError(f"I do not know a place called {name}.")
    return name, *CITIES[name]


def pixel(view: Vantage, lon: float, lat: float, metres: float = 0.0) -> tuple[float, float]:
    at = view.sees(lon, lat, metres)
    assert at
    return at[0] * 1280, at[1] * 720


# ---------------------------------------------------------------------------------------------------------------------
# Where things are in the picture


def test_the_picture_that_was_measured() -> None:
    """One picture of 1280x720, taken with the film camera at lon -9.609 lat 36.161 azimuth 37.7553 elevation 10.7178 distance 0.308584. The three cities were
    measured in it by hand."""
    view = Vantage(5.0, 48.0, 637.1, geo.bearing(5.0, 48.0, -15.0, 30.0))
    view = replace(view, down=view._down_to(16.0))
    take = view.take(1217)
    assert (take.lon, take.lat) == pytest.approx((-9.609, 36.161), abs=0.001)
    assert [take.camera[name] for name in ("azimuth", "elevation", "distance")] == pytest.approx([37.7553, 10.7178, 0.308584], abs=1e-3)
    for (lon, lat), measured in ((MADRID, (573, 474)), (LISBON, (713, 388)), (BARCELONA, (263, 668))):
        assert pixel(view, lon, lat) == pytest.approx(measured, abs=2)


def test_straight_down_north_is_up_and_east_is_right() -> None:
    view = Vantage.over(*MADRID, 2000)
    assert pixel(view, *MADRID) == pytest.approx((640, 360), abs=0.5)
    assert pixel(view, *LISBON)[0] < 640 < pixel(view, *BARCELONA)[0]
    assert pixel(view, -3.7, 45.0)[1] < 360 < pixel(view, -3.7, 36.0)[1]


@pytest.mark.parametrize("south, lat", [(False, 60.0), (True, -50.0)])
def test_above_a_pole_our_own_lands_are_at_the_bottom(south: bool, lat: float) -> None:
    view = Vantage.pole(10.0, south)
    x, y = pixel(view, 10.0, lat)
    assert x == pytest.approx(640, abs=2) and y > 500
    assert pixel(view, -170.0, lat)[1] < 220


def test_what_is_near_is_in_the_middle_and_what_is_far_is_behind_the_horizon() -> None:
    near = Vantage.towards(*PARIS, *LONDON)
    assert pixel(near, *LONDON) == pytest.approx((640, 360), abs=0.5)
    far = Vantage.towards(*PARIS, *NEW_YORK)
    assert far.sees(*NEW_YORK) is None
    edge = geo.destination(*PARIS, far.heading, far.horizon - 0.01)
    assert 0.35 * 720 < pixel(far, *edge)[1] < 0.45 * 720, "Room for the missiles that come up there"


def test_nothing_is_seen_through_the_earth() -> None:
    view = Vantage.over(0.0, 0.0, 10000)
    assert view.sees(180.0, 0.0) is None
    assert view.sees(0.0, 85.0) is None, "Beyond the edge"
    assert view.sees(0.0, 85.0, 3_000_000) is None or view.sees(0.0, 85.0, 3_000_000)[1] < 0.1       # type: ignore[index]  # High enough it comes out behind it
    assert view.sees(0.0, 40.0)


def test_what_is_behind_the_camera_is_not_in_the_picture() -> None:
    view = Vantage.towards(*PARIS, *NEW_YORK)
    assert view.sees(20.0, 48.0) is None


def test_out_to_sea() -> None:
    assert 200 <= Vantage.out_to_sea(-4.5, 48.4).heading <= 290            # Brest
    assert 60 <= Vantage.out_to_sea(-74.0, 40.7).heading <= 180            # New York


@pytest.mark.parametrize("metres", [100_000, 700_000, 1_200_000])
def test_behind_something_that_flies_it_is_seen_above_the_horizon(metres: float) -> None:
    view = Vantage.behind(0.0, 40.0, metres, 70.0)
    x, y = pixel(view, 0.0, 40.0, metres)
    assert x == pytest.approx(640, abs=2) and 0.18 * 720 < y < 0.6 * 720
    ahead = geo.destination(0.0, 40.0, 70.0, 3.0)
    assert pixel(view, *ahead, metres)[1] < y + 60 and view.sees(*ahead, metres)


# ---------------------------------------------------------------------------------------------------------------------
# A missile that flew on while the picture was made


def missile(done: float, arc: float = 60.0, **more: Any) -> Missile:
    """One that was fired at 0 E 40 N to the north-east, with the part `done` of its way behind it."""
    lon, lat = geo.destination(0.0, 40.0, 45.0, arc * done)
    return Missile(id=7, lon=lon, lat=lat, fraction=done, impact_in=geo.nuke_time_left(arc, done), altitude=geo.altitude(arc, done),
                   heading=(geo.bearing(lon, lat, 0.0, 40.0) + 180.0) % 360.0 if done else 45.0, **more)


def test_a_missile_is_put_back_on_its_way() -> None:
    arc, now = 60.0, 2000.0
    flown = geo.nuke_time(arc) - geo.nuke_time_left(arc, 0.6)
    before = geo.nuke_time(arc) - geo.nuke_time_left(arc, 0.2)
    view = behind(missile(0.6), now)(now - (flown - before))
    there = geo.destination(0.0, 40.0, 45.0, arc * 0.2)
    x, y = pixel(view, *there, geo.altitude(arc, 0.2))
    assert x == pytest.approx(640, abs=3) and 100 < y < 450
    assert view.goal and geo.distance(*view.goal[1:], *geo.destination(0.0, 40.0, 45.0, arc)) < 0.2, "Where it will come down"


def test_a_warhead_that_was_let_go_high_up() -> None:
    warhead = missile(0.1)
    warhead.altitude = 1_300_000.0
    assert behind(warhead, 2000.0)(1999.0).km >= 1500


def test_a_missile_that_was_not_there_yet() -> None:
    with pytest.raises(CinemaError, match="was fired .* seconds of the match after the newest picture"):
        behind(missile(0.05), 2000.0)(1800.0)


def test_a_missile_of_which_nothing_is_known() -> None:
    with pytest.raises(CinemaError, match="nobody here knows enough"):
        behind(Missile(id=7, lon=1.0, lat=2.0), 2000.0)(1990.0)


# ---------------------------------------------------------------------------------------------------------------------
# Words


def test_places_and_directions() -> None:
    assert vantage(find, "New York", "Paris").says() == ("250 km above Paris, looking west-north-west towards New York, which is 37 degrees behind the horizon")
    assert vantage(find, "London", "Paris", "low").says() == "100 km above Paris, looking north-north-west towards London"
    assert vantage(find, "the west", "Lisbon").says() == "250 km above Lisbon, looking west"
    assert vantage(find, "north-west", "Norwegian Sea", "400 km").says() == "400 km above the Norwegian Sea, looking north-west"
    assert Vantage(19.0, 56.5, 650.0, place="Baltic Sea").says() == "650 km above the Baltic Sea, looking straight down"
    assert vantage(find, "", "Madrid").says() == vantage(find, "Madrid").says() == vantage(find, "down", "Madrid").says() == "2,000 km above Madrid, looking straight down"
    assert vantage(find, "Paris", "pole").says() == "10,000 km above the North Pole, looking straight down"
    assert vantage(find, "Paris", "above the south pole", 5000).says() == "5,000 km above the South Pole, looking straight down"
    assert vantage(find, "Paris", "Paris").down == 90.0
    assert vantage(find, "sea", "Lisbon").down < 45.0


@pytest.mark.parametrize("at, stand, height, why", [("", "", None, "Say where to stand"), ("London", "Paris", "tall", '"tall" is not a height'), ("Atlantis", "Paris", None, "do not know"),
                                                    ("London", "Paris", "0", "is not a height"), ("London", "Paris", "1.2.3", "is not a height")])
def test_what_is_no_view(at: str, stand: str, height: str | None, why: str) -> None:
    with pytest.raises(CinemaError, match=why):
        vantage(find, at, stand, height)


def test_heights() -> None:
    assert [vantage(find, "London", "Paris", height).km for height in ("satellite", " Low ", 400, "1,500 km", "900 kilometres", 5, 1e9)] == [2000, 100, 400, 1500, 900, 20, 40000]


def test_steps_as_with_the_arrow_keys() -> None:
    view = vantage(find, "west", "Lisbon")
    assert view.step("right 40").heading == pytest.approx((view.heading + 40) % 360)
    assert view.step("left").heading == pytest.approx((view.heading - 30) % 360)
    assert view.step("closer").km == view.km / 2 and view.step("farther 4, right").km == view.km * 4
    assert view.step("down 20").down == pytest.approx(view.down + 20) and view.step("down 200").down == 90.0
    high = view.step("up 60")
    assert high.down == high.horizon, "Higher than the horizon it cannot look"
    on = view.step("forward 10")
    assert geo.distance(on.lon, on.lat, view.lon, view.lat) == pytest.approx(10) and on.place == "" and on.down == pytest.approx(view.down)
    there = on.step("back 10")
    assert geo.distance(there.lon, there.lat, view.lon, view.lat) == pytest.approx(0, abs=0.01)
    assert abs(there.heading - view.heading) < 0.1
    with pytest.raises(CinemaError, match="how to move the camera"):
        view.step("please")


def test_higher_up_the_horizon_stays_where_it_was_in_the_picture() -> None:
    view = vantage(find, "west", "Lisbon")
    higher = view.step("higher 8")
    assert higher.down - higher.horizon == pytest.approx(view.down - view.horizon)


# ---------------------------------------------------------------------------------------------------------------------
# What the text says


def test_the_text_says_where_the_places_are() -> None:
    said = describe(vantage(find, "", "Madrid"), KNOWN, 2015.0, 0)
    assert said == ("00:33:35, what your own side sees, from 2,000 km above Madrid, looking straight down. From left to right: Lisbon (left), Madrid (middle), Barcelona (right).")
    assert "everything, from" in describe(vantage(find, "", "Madrid"), KNOWN, 2015.0)
    assert describe(vantage(find, "west", "Lisbon"), KNOWN, 0.0, 0).endswith("No place with a name is in the picture.")
    assert "at the horizon" in describe(Vantage.towards(*PARIS, *LISBON), KNOWN, 0.0, 0)


def test_of_a_crowd_only_the_largest_is_named() -> None:
    crowd = [("Large", 0.0, 0.0, 9.0), ("Small", 0.3, 0.3, 1.0), *((f"T{at}", at * 6.0 - 24.0, 5.0, 0.5) for at in range(9))]
    said = describe(Vantage.over(0.0, 0.0, 4000), crowd, 0.0, None)
    assert "Large" in said and "Small" not in said and said.count("(") == 7


# ---------------------------------------------------------------------------------------------------------------------
# The picture itself


def recorded(ticks: int = 3582, **more: int) -> bytes:
    facts = {"StartTick": 16, "Ticks": ticks, "GameTime": ticks // 2, "Teams": 0, **more}
    body = b"<" + bytes([6]) + b"Replay" + bytes([len(facts)]) + b"".join(bytes([len(name)]) + name.encode() + b"\x01" + struct.pack("<i", value) for name, value in facts.items())
    body += b"\x00>"
    return (b"DEFCONRC" + struct.pack("<II", 4096, len(body)) + body).ljust(4096, b"\0")


@pytest.fixture
def film(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """The game's camera, which only writes down what it was asked for."""
    asked: list[dict[str, Any]] = []

    def shoot(recording: Path, takes: Any, folder: Path, size: tuple[int, int], data: Path | None = None, timeout: float = 0.0) -> list[Path]:
        asked.append({"recording": recording.read_bytes(), "lines": [take.line() for take in takes], "size": size, "folder": folder, "data": data})
        files = [folder / f"frame_{at:06}.png" for at in range(len(takes))]
        for at, file in enumerate(files):
            file.write_bytes(b"picture %d" % at)
        return files

    monkeypatch.setattr(launcher, "home", lambda: tmp_path / "home")
    monkeypatch.setattr(cinema, "film", shoot)
    monkeypatch.setattr(cinema, "studio", lambda folder, **more: asked.append({"studio": folder.name, **more}) or folder)
    return asked


def live(tmp_path: Path, data: bytes, age: float = 0.0) -> Path:
    file = tmp_path / "match.dcrec"
    file.write_bytes(data)
    os.utime(file, (time.time() - age,) * 2)
    return file


def test_a_glance_at_the_newest_moment(tmp_path: Path, film: list[dict[str, Any]]) -> None:
    file = live(tmp_path, recorded())
    found = glance(file, 2, [vantage(find, "London", "Paris"), lambda moment: Vantage.over(0.0, moment / 100)], (640, 360), KNOWN, wait=0.0)
    setup, shot = film
    assert setup == {"studio": "studio-glance-2", "living": False, "settings": cinema.PLAIN}
    assert [picture.image for picture in found] == [b"picture 0", b"picture 1"] and shot["size"] == (640, 360) and shot["recording"] == recorded()
    assert all(re.match(r"shot city at tick 3581 seconds 1 lon .* eyes 2$", line) for line in shot["lines"]), "The last one, with our own eyes"
    moment = found[0].time
    assert moment == 1791.0, "What the head says: my own arithmetic may be off"
    assert f"lat {moment / 100:.3f}" in shot["lines"][1]
    assert found[0].text.startswith("00:29:51") and "London (middle)" in found[0].text
    assert not shot["folder"].exists() and file.exists(), "It leaves nothing behind"


def test_whoever_may_see_everything(tmp_path: Path, film: list[dict[str, Any]]) -> None:
    glance(live(tmp_path, recorded()), None, [Vantage.pole(10.0)], known=KNOWN, wait=0.0)
    assert film[0]["studio"] == "studio-glance-all" and "eyes" not in film[1]["lines"][0]
    assert glance(live(tmp_path, recorded()), None, []) == []


def test_it_waits_for_a_recording_that_is_about_to_be_written(tmp_path: Path, film: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch) -> None:
    file = live(tmp_path, recorded(), age=26.0)
    slept: list[float] = []

    def sleep(seconds: float) -> None:
        slept.append(seconds)
        if len(slept) == 3:
            live(tmp_path, recorded(4000))

    monkeypatch.setattr(cinema.time, "sleep", sleep)
    glance(file, 0, [Vantage.pole(10.0)], known=KNOWN)
    assert len(slept) == 3 and "at tick 3999" in film[1]["lines"][0]


@pytest.mark.parametrize("age, wait", [(5.0, 8.0), (26.0, 0.0), (300.0, 8.0)])
def test_it_does_not_wait_for_long_or_for_a_match_that_is_over(tmp_path: Path, film: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch, age: float, wait: float) -> None:
    monkeypatch.setattr(cinema.time, "sleep", lambda seconds: pytest.fail("It waited"))
    glance(live(tmp_path, recorded(), age), 0, [Vantage.pole(10.0)], known=KNOWN, wait=wait)


def test_a_file_that_is_just_being_written_is_read_again(tmp_path: Path, film: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch) -> None:
    file = live(tmp_path, b"DEFC")
    monkeypatch.setattr(cinema.time, "sleep", lambda seconds: live(tmp_path, recorded()) and None)
    assert glance(file, 0, [Vantage.pole(10.0)], known=KNOWN, wait=0.0)[0].image == b"picture 0"


@pytest.mark.parametrize("data, why", [(b"DEFC", "is not a recorded match"), (recorded(16), "still empty")])
def test_a_file_that_stays_unreadable(tmp_path: Path, film: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch, data: bytes, why: str) -> None:
    monkeypatch.setattr(cinema.time, "sleep", lambda seconds: None)
    with pytest.raises(CinemaError, match=why):
        glance(live(tmp_path, data), 0, [Vantage.pole(10.0)], known=KNOWN, wait=0.0)
    assert not film and not list((tmp_path / "home").glob("glance-*"))
    with pytest.raises(CinemaError, match="There is no recording"):
        glance(tmp_path / "none.dcrec", 0, [Vantage.pole(10.0)])


@pytest.mark.parametrize("ticks, sides, measured", [(4518, 3, 5.7), (7500, 3, 15.0), (3674, 6, 10.7), (7274, 6, 37.3), (10771, 6, 43.7)])
def test_what_a_glance_costs(ticks: int, sides: int, measured: float) -> None:
    told = cinema.glance_cost(Recording(Path("x"), start_tick=16, ticks=ticks, teams=[RecordedTeam(at) for at in range(sides)]))
    assert measured / 1.7 < told < measured * 1.7


def test_the_lens_is_the_one_that_was_measured() -> None:
    assert 2 * math.degrees(math.atan(0.5 / cinema.LENS)) == pytest.approx(43.8, abs=0.1)
