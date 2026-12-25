"""The section INCOMING MISSILES at real moments, word by word as a language model reads it, and what keeps it short."""

from __future__ import annotations

import pytest

from defcon_ai import geo
from defcon_ai.board import Track
from defcon_ai.models import City
from defcon_ai.report import SHOWN_PLACES, SHOWN_WAYS, Reporter
from defcon_testkit.threats import Scene


@pytest.fixture(autouse=True)
def speeds_as_before(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("NUKE_SPEED", "BOMBER_SPEED", "FIGHTER_SPEED", "SHIP_SPEED", "SUB_SPEED"):
        monkeypatch.setattr(geo, name, getattr(geo, name))


def incoming(scene: Scene) -> str:
    section = Reporter(scene.board)._incoming()
    return "\n".join([section.title, *(line.text for line in section.lines)]) if section.lines else ""


MOMENTS: dict[tuple[str, float], str] = {
    ("war", 2790): """\
INCOMING MISSILES, your cities first, in the order of impact
  8 at you from t1 and t2, the first in 114 s; 4 from t1 may be for you, too early to tell; 3 elsewhere
  c40 Paris 1.8M: maybe 1 from t1 in 133+-82 s, or at c36 Berlin
  u2 silo: 1 from t1 in 114 s
  u5 silo with 9 missiles: 1 from t1 in 137 s
  u11 radar: 1 from t1 in 188 s
  u26 airbase with 5 missiles: 1 from t1 in 196 s
  u6 silo with 10 missiles: 1 from t1 in 245+-63 s
  u1 silo: 1 from t2 in 339+-65 s
  u15 radar: 1 from t1 in 367+-81 s
  too early to tell, but on their courses lie u11 radar, c33 Lisbon, u2 silo, c45 Hamburg, u6 silo""",
    # The one at Barcelona is not among the missiles that the game lists any more, because our radar lost it more than a minute ago
    ("lost", 3750): """\
INCOMING MISSILES, your cities first, in the order of impact
  12 at you from t2 and t1, the first in 4 s; 1 from t2 may be for you, too early to tell; 4 elsewhere
  c28 Warsaw 1.9M: 1 from t2 in 4 s
  c32 Brussels 1.2M: 1 from t2 in 9 s
  c44 Manchester 1.5M: 1 from t2 in 10 s
  c41 Istanbul 8.4M: 2 from t2 in 29 to 65 s
  c42 Barcelona 1.7M: 1 from t2 in 39+-25 s
  c49 Munich 0.9M: 1 from t1 in 49+-38 s
  c34 Kyiv 1.7M: 1 from t2 in 112 s
  u6 silo: 2 from t1 and t2 in 5 to 158 s
  u25 airbase with 1 missile: 1, maybe 2, from t1 in 57+-32 to 60 s
  too early to tell, but on its course lie c40 Paris, c37 Rome""",
    ("mirv", 1822): """\
INCOMING MISSILES, your cities first, in the order of impact
  2 from t1 may be for you, too early to tell
  2 MIRVs will split into 10 missiles each""",
    ("mirv", 1861): """\
INCOMING MISSILES, your cities first, in the order of impact
  1 MIRV at others that will hit you, too; 1 from t1 may be for you, too early to tell
  2 MIRVs will split into 10 missiles each, the first in 0 s, also for c40 Paris, c38 Madrid, c42 Barcelona, c37 Rome, c43 Milan, c46 Lyon, c48 Marseille
  too early to tell, but on its course lie c44 Manchester, c39 London, c40 Paris""",
    ("mirv", 1871): """\
INCOMING MISSILES, your cities first, in the order of impact
  1 at you from t1, in 73+-89 s; 9 from t1 may be for you, too early to tell; 1 elsewhere (1 at your allies)
  1 MIRV will split into 10 missiles in 21 s, probably also for c40 Paris, c42 Barcelona, c43 Milan, c44 Manchester, c45 Hamburg, c47 Glasgow, c46 Lyon, c48 Marseille, c49 Munich
  c39 London 9.9M: maybe 1 in 73+-89 s, or at c44 Manchester""",
    ("mirv", 2102): """\
INCOMING MISSILES, your cities first, in the order of impact
  2 at you from t1, the first in 96 s; 1 elsewhere (1 at your allies)
  u1 silo with 20 missiles: 1 in 294 s
  f4 fleet of 5 ships: maybe 1 in 96 s""",
    ("before_the_board", 3302): """\
INCOMING MISSILES, your cities first, in the order of impact
  5 at you from t2, the first in 9 s; 5 elsewhere
  u25 radar: 2 in 9 to 73 s
  u12 silo: 1 in 37 s
  u37 airbase: 2 in 61 to 99 s""",
}


@pytest.mark.parametrize(("name", "time"), MOMENTS)
def test_the_section_as_a_model_reads_it(name: str, time: float) -> None:
    scene = Scene(name)
    scene.look_at(time)
    assert incoming(scene) == MOMENTS[name, time]


def test_what_flies_by_is_told_as_no_danger_only_if_that_is_known() -> None:
    scene = Scene("war")
    scene.look_at(2790)
    board = scene.board
    away = [track for track in board.incoming() if not track.may_hit_us]
    unclear = [track for track in board.incoming() if track.may_hit_us and track.impact is None]
    board.tracks = {track.id: track for track in away}
    assert incoming(scene).splitlines()[1:] == [f"  none of the {len(away)} on your radar is for you"]
    board.tracks |= {track.id: track for track in unclear}
    assert incoming(scene).splitlines()[1] == f"  {len(unclear)} from t1 may be for you, too early to tell; {len(away)} elsewhere"


def test_what_a_hit_leaves_of_a_building() -> None:
    scene = Scene("struck")
    reporter = Reporter(scene.look_at(5220))
    assert "  damaged buildings, and how many more hits destroy them: u6 silo 2, u8 silo 1" in reporter.full().splitlines()
    scene.look_at(5350)
    assert "  damaged buildings, and how many more hits destroy them: u6 silo 1, u8 silo 1, u28 airbase 1" in reporter.changes().splitlines()


def test_a_mirv_all_the_way() -> None:
    """The threat board counts one missile until it splits, and ten afterwards. The report must not surprise anybody."""
    scene, counts = Scene("mirv"), []
    for frame in scene.looks():
        text = incoming(scene)
        waiting = sum(missile["mirv"] for missile in frame["nukes"])
        assert ("MIRV" in text) == bool(waiting)
        assert f"  {waiting} MIRV" in text or not waiting
        counts.append(sum(track.may_hit_us for track in scene.board.incoming()))
    assert counts == [2, 2, 2, 2, 10, 8, 16, 2, 1]


def test_every_report_has_it_as_long_as_something_flies() -> None:
    """It is out of date a second later, so it is never "as before"."""
    scene = Scene("war")
    reporter = Reporter(scene.board)
    texts = [reporter.changes() if number else reporter.full() for number, _ in enumerate(scene.looks())]
    assert all("INCOMING MISSILES, your cities first, in the order of impact\n  " in text for text in texts)
    for frame in scene.frames:
        frame["nukes"], frame["threats"]["places"] = [], []
    scene.board.tracks.clear()
    scene.board.refresh()
    assert "INCOMING" not in reporter.changes()


def crowded(places: int, each: int, unclear: int) -> Scene:
    scene = Scene("war")
    board = scene.look_at(2780)
    towns = [City(id=100000 + number, name=f"Town{number}", population=1_000_000, lon=number * 2.0, lat=50.0) for number in range(places)]
    board.tracks = {number: Track(number, 1 + number % 2, impact=(0.0, 0.0), impact_at=board.time + 10 + number, aim=towns[number // each], certain=True) for number in range(places * each)}
    board.tracks |= {number: Track(number, 1, heading=90.0, on_course=[*towns[number % places:number % places + 3]]) for number in range(1000, 1000 + unclear)}
    return scene


@pytest.mark.parametrize("places", [3, SHOWN_PLACES, SHOWN_PLACES + 1, 40])
def test_the_length_has_an_end(places: int) -> None:
    lines = incoming(crowded(places, 5, 60)).splitlines()
    assert len(lines) <= SHOWN_PLACES + 5
    assert lines[1].startswith(f"  {places * 5} at you from t1 and t2, the first in 10 s; 60 from t1 may be for you, too early to tell")
    assert sum(line.startswith("  c") for line in lines) == min(places, SHOWN_PLACES)
    if places > SHOWN_PLACES:
        rest = "1 place" if places == SHOWN_PLACES + 1 else f"{places - SHOWN_PLACES} places"
        assert f"  and {5 * (places - SHOWN_PLACES)} missiles at {rest} with less at stake, the first in {10 + 5 * SHOWN_PLACES} s" in lines


def test_what_is_left_out_has_the_least_at_stake() -> None:
    """Whatever is hit last, or stands at the end of the list: a large city, and a silo with all its missiles."""
    scene = crowded(30, 1, 0)
    tracks, silo = scene.board.tracks, scene.board.units("silo")[0]
    town = tracks[29].aim
    assert isinstance(town, City)
    town.population, silo.nukes = 16_000_000, 20
    tracks[28].aim = silo
    lines = incoming(scene).splitlines()
    assert lines[-3] == "  c29 Town29 16.0M: 1 from t2 in 39 s"
    assert lines[-2] == f"  u{silo.id} silo with 20 missiles: 1 from t1 in 38 s"
    assert lines[-1] == "  and 18 missiles at 18 places with less at stake, the first in 20 s"


def test_a_long_list_of_what_lies_ahead_is_left_out() -> None:
    assert "lie" in incoming(crowded(2 * SHOWN_WAYS, 1, 30))
    assert "lie" not in incoming(crowded(2 * SHOWN_WAYS + 1, 1, 30))


@pytest.mark.parametrize(("left", "error", "text"), [(23.4, 4.2, "23 s"), (23.4, None, "23 s"), (170.0, 60.0, "170+-60 s"), (170.0, 12.0, "170 s"), (40.0, 9.9, "40 s"), (40.0, 11.0, "40+-11 s"),
                                                    (-3.0, 4.0, "0 s")])
def test_an_error_is_told_where_it_matters(left: float, error: float | None, text: str) -> None:
    board = Scene("war").look_at(2780)
    assert Reporter(board)._when([Track(1, 1, impact=(0.0, 0.0), impact_at=board.time + left, error=error)]) == text
