"""The photographer on a stage: a scripted war, and what gets into the album."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from defcon_testkit.album_stage import CITY, Stage, hit

from defcon_ai import photographer as photographers, storybook
from defcon_ai.board import Board
from defcon_ai.photographer import Brake, Photographer
from defcon_ai.storybook import Album, AlbumError, Moment, Shot, listing, people

WAR: list[tuple[float, str, dict[str, Any]]] = [
    (360, "defcon", {"level": 4}), (400, "sighted", {"id": 50, "type": "battleship", "team": 2, "lon": -30.0, "lat": 48.0}), (720, "defcon", {"level": 3}),
    (800, "destroyed", {"id": 60, "type": "carrier", "team": 2, "lon": -30.0, "lat": 45.0, "by": 0}), (830, "lost", {"id": 61, "type": "battleship", "lon": -28.0, "lat": 46.0, "by": 2}),
    (840, "destroyed", {"id": 62, "type": "sub", "team": 2, "lon": -31.0, "lat": 46.0, "by": 0}), (1200, "defcon", {"level": 2}), (1800, "defcon", {"level": 1}),
    (1810, "launch", {"team": 1, "lon": 45.0, "lat": 75.0, "more": False}), (1840, "launch", {"team": 2, "lon": -40.0, "lat": 40.0, "more": False}),
    (1930, "city_hit", hit("Moscow", 1, 1e6, by=0)), (2000, "city_hit", hit("London", 0, 3e6, by=1)), (2020, "city_hit", hit("Paris", 0, 6e6, by=1)),
    (2300, "city_hit", hit("New York", 2, 9e6, by=0)),
    (2600, "victory_timer", {"seconds": 2700})]


def shoot(stage: Stage, folder: Path, steps: int = 400, brake: bool = True, **options: Any) -> tuple[Album, Photographer]:
    """Plays the script to its end, as `follow` does, without waiting."""
    board = Board(stage)            # type: ignore[arg-type]
    album = Album(folder)
    photographer = Photographer(board, album, Brake(stage, 20) if brake else None, **options)        # type: ignore[arg-type]
    for _ in range(steps):
        if board.refresh().phase != "playing":
            break
        photographer.step()
    photographer.finish()
    return album, photographer


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(photographers.time, "sleep", lambda seconds: None)


def kinds(album: Album) -> list[str]:
    return [moment.kind for moment in album.moments]


def test_the_album_tells_the_war_in_its_order(tmp_path: Path) -> None:
    album, _ = shoot(Stage(WAR), tmp_path)
    assert kinds(album) == ["opening", "deployment", "defcon", "contact", "defcon", "fight", "defcon", "countdown", "defcon", "launch", "launch", "first", "hit", "hit", "timer", "end"]
    assert [moment.time for moment in album.moments] == sorted(moment.time for moment in album.moments)
    assert all((tmp_path / shot.file).is_file() for shot in album.shots())


def test_every_picture_is_described(tmp_path: Path) -> None:
    album, _ = shoot(Stage(WAR), tmp_path)
    data = json.loads((tmp_path / "album.json").read_text(encoding="utf-8"))
    shots = [shot for moment in data["moments"] for shot in moment["shots"]] + data["rhythm"]
    assert len(shots) > 30
    for shot in shots:
        assert set(shot) >= {"file", "time", "clock", "defcon", "view", "lon", "lat", "zoom", "width", "height", "layers", "marks", "trigger", "caption"}
        assert shot["trigger"] and shot["caption"], shot
    assert data["seat"] == "Europe"


def test_a_pair_shows_the_same_moment(tmp_path: Path) -> None:
    """The clean picture and the one with names are taken while the match stands still, and it goes on afterwards."""
    stage = Stage(WAR)
    album, _ = shoot(stage, tmp_path)
    moment = next(moment for moment in album.moments if moment.kind == "launch")
    clean, named = moment.shots
    assert (clean.marks, named.marks) == (False, True) and clean.time == named.time
    assert all(picture["speed"] == 0 for picture in stage.pictures if picture["marks"] and picture["time"] < stage.end)
    assert stage.speed == 20


def test_the_screen_is_photographed_while_the_match_runs(tmp_path: Path) -> None:
    """A match that stands still has PAUSED written across it."""
    stage = Stage(WAR)
    shoot(stage, tmp_path)
    screens = [picture for picture in stage.pictures if picture["interface"]]
    assert screens and all(picture["speed"] > 0 for picture in screens)


@pytest.mark.parametrize("stage", [Stage(WAR, others="human"), Stage(WAR, speeds=(1, 5, 10, 20))])
def test_nobody_is_made_to_wait_who_did_not_ask_for_it(stage: Stage, tmp_path: Path) -> None:
    album, _ = shoot(stage, tmp_path)
    assert 0 not in stage.asked and len(album.moments) > 10


def test_hits_close_to_each_other_are_one_story(tmp_path: Path) -> None:
    """London and Paris are hit within seconds. The heavier one stays, and the pictures of the other are deleted."""
    album, _ = shoot(Stage(WAR), tmp_path)
    assert [moment.subject for moment in album.moments if moment.kind == "hit"] == ["Paris", "New York"]
    assert not list(tmp_path.glob("*london*"))


def test_the_first_city_has_a_place_of_its_own(tmp_path: Path) -> None:
    """However few die there, and however heavy the hits are that come after it."""
    album, _ = shoot(Stage(WAR), tmp_path)
    first = next(moment for moment in album.moments if moment.kind == "first")
    assert first.title == "The first city: Moscow" and first.caption.startswith("Moscow is hit at 00:32:10. 1.0 million people die")


def test_a_fight_is_photographed_when_it_has_developed(tmp_path: Path) -> None:
    album, _ = shoot(Stage(WAR), tmp_path)
    fight = next(moment for moment in album.moments if moment.kind == "fight")
    assert fight.time >= 860
    assert "North America loses a carrier and a sub." in fight.caption and "Europe loses a battleship." in fight.caption


@pytest.mark.parametrize("type, words", [("sub", ": a submarine in the Barents Sea has fired for Russia."), ("bomber", ": a bomber over the Barents Sea has fired for Russia."),
                                         ("carrier", " over the Barents Sea. Russia has fired it.")])
def test_the_caption_names_what_stands_where_the_missile_rises(tmp_path: Path, type: str, words: str) -> None:
    stage = Stage([(1800, "defcon", {"level": 1}), (1810, "launch", {"team": 1, "lon": 45.0, "lat": 75.0})], end=2000)
    stage.seen += [{"id": 60, "type": type, "team": 1, "lon": 46.0, "lat": 75.5, "visible": True}, {"id": 61, "type": "silo", "team": 2, "lon": 45.0, "lat": 75.0, "visible": True}]
    album, _ = shoot(stage, tmp_path)
    assert next(moment for moment in album.moments if moment.kind == "launch").caption.startswith(f"The first missile of the war rises at 00:30:10{words}")


def test_a_wreck_that_falls_on_a_city_is_no_missile(tmp_path: Path) -> None:
    """A fighter was shot down over Nizhny Novgorod in DEFCON 2. The game called it a hit, and the dead hand of that match took it for a nuclear one."""
    script = [(1210, "city_hit", {"id": CITY + 2, "city": "Moscow", "team": 1, "deaths": 1e5, "left": 1.99e7, "by": None}),
              (1220, "destroyed", {"id": 9, "type": "fighter", "team": 2, "lon": 38.0, "lat": 56.2, "by": 1}), (1800, "defcon", {"level": 1}),
              (1810, "launch", {"team": 1, "lon": 45.0, "lat": 75.0}), (1900, "city_hit", {"id": CITY + 1, "city": "Paris", "team": 0, "deaths": 6e6, "left": 5e6, "by": 1}),
              (1960, "city_hit", {"id": CITY + 2, "city": "Moscow", "team": 1, "deaths": 1e7, "left": 9.9e6, "by": 0})]
    script[1] = (1211, *script[1][1:])
    album, _ = shoot(Stage(script, end=2100), tmp_path)
    fallen = next(moment for moment in album.moments if moment.kind == "wreck")
    assert fallen.title == "A wreck falls on Moscow"
    assert fallen.caption == "The wreck of a fighter of North America falls on Moscow at 00:20:10. Russia has shot it down. 100,000 people die, 19.9 million are left."
    assert [moment.subject for moment in album.moments if moment.kind == "first"] == ["Paris"], "the first city is the first that a missile hits"
    assert next(moment.caption for moment in album.moments if moment.kind == "hit").startswith("Moscow is hit at 00:32:40. 10.0 million people die"), "and it is hit once"
    told = " ".join(passage.words for passage in storybook.story(album))
    assert "The wreck of an aircraft fell on Moscow, and 100,000 people died." in told and "2 cities were hit, and 16.0 million people died." in told


def test_captions_say_who_and_how_many(tmp_path: Path) -> None:
    album, _ = shoot(Stage(WAR), tmp_path)
    captions = {moment.subject: moment.caption for moment in album.moments}
    assert captions["Paris"].startswith("Paris is hit at 00:33:40. 6.0 million people die, 1.0 million are left. The missile came from Russia.")
    assert captions["first"].startswith("The first missile of the war rises at 00:30:10 over the Barents Sea. Russia has fired it."), "nobody has seen what fired it"
    assert "Europe (red), Russia (green) and North America (blue)" in captions["opening"]
    end = album.moments[-1].caption
    assert end.startswith("The war is over after 00:50:00. North America wins. Points: North America 20, Russia 10 and Europe 0. 19.0 million people are dead.")
    assert "Of 2,931 cities on the map 2,931 still have light." in end


def test_the_countdown_is_taken_while_the_match_runs(tmp_path: Path) -> None:
    """A match that stands still says PAUSED. And the game counts on while the picture is taken, so the caption names no second."""
    stage = Stage([(1200, "defcon", {"level": 2})], end=1900)
    album, _ = shoot(stage, tmp_path)
    countdown = next(moment for moment in album.moments if moment.kind == "countdown")
    assert 1770 <= countdown.time < 1800 and not any(letter.isdigit() for letter in countdown.caption)
    assert [picture["speed"] for picture in stage.pictures if picture["interface"] and picture["time"] < 1800] == [20]


def test_the_first_launch_comes_before_the_full_sky(tmp_path: Path) -> None:
    stage = Stage([(1800, "defcon", {"level": 1}), (1810, "launch", {"team": 1, "lon": 45.0, "lat": 75.0})], end=2000)
    stage.nukes = [{"id": n, "team": 1, "lon": 40.0, "lat": 70.0} for n in range(40)]
    board, album = Board(stage), Album(tmp_path)        # type: ignore[arg-type]
    stage.now = 1790.0
    photographer = Photographer(board, album)
    photographer._ready = True
    for _ in range(12):
        board.refresh()
        photographer.step()
    order = kinds(album)
    assert order.index("launch") < order.index("sky")


@pytest.mark.parametrize("by, seen", [(0, True), (1, False)])
def test_only_silos_in_reach_get_the_credit(by: int, seen: bool, tmp_path: Path) -> None:
    """Our silo stands in France. When Russia, which has none there, stops the missiles, nobody holds a shield over the Alps."""
    script = [(500.0 + 20 * n, "destroyed", {"id": 900 + n, "type": "nuke", "team": 2, "lon": 5.0 + n, "lat": 47.0, "by": by}) for n in range(4)]
    album, _ = shoot(Stage(script, end=900), tmp_path)
    assert ("shield" in kinds(album)) == seen
    if seen:
        assert "The silos of Europe hold the sky over" in next(moment for moment in album.moments if moment.kind == "shield").caption


def test_only_the_heaviest_hits_stay(tmp_path: Path) -> None:
    script = [(1850, "city_hit", hit("Paris", 0, 1e5))] + [(1900 + 250 * n, "city_hit", hit(city, team, deaths)) for n, (city, team, deaths) in enumerate((("London", 0, 1e6), ("Moscow", 1, 9e6), ("New York", 2, 8e6)))]
    album, photographer = shoot(Stage(script), tmp_path, keep={"hit": 2})
    assert [moment.subject for moment in album.moments if moment.kind == "hit"] == ["Moscow", "New York"]


def test_the_sky_is_photographed_again_when_it_is_much_fuller(tmp_path: Path) -> None:
    stage = Stage([], end=600)
    board, album = Board(stage), Album(tmp_path)        # type: ignore[arg-type]
    photographer = Photographer(board, album, None)
    for number in (5, 20, 25, 45, 10):
        stage.nukes = [{"id": n, "team": n % 2, "lon": n * 1.0, "lat": 50.0, "impact_in": 100.0 + n, "visible": True} for n in range(number)]
        for _ in range(10):
            board.refresh()
            photographer.step()
    skies = [moment for moment in album.moments if moment.kind == "sky"]
    assert [moment.facts["flying"] for moment in skies] == [20, 45]
    assert skies[0].caption.startswith("20 missiles are in the air as far as the radar can tell: 10 of Europe and 10 of Russia. The next one comes down in 100 seconds.")


def test_the_steady_series_keeps_its_rhythm_and_its_view(tmp_path: Path) -> None:
    stage = Stage([], end=1200)
    album, _ = shoot(stage, tmp_path, every=3.0)
    assert [shot.file for shot in album.rhythm] == [f"timelapse/{n:04}.png" for n in range(1, len(album.rhythm) + 1)]
    assert [round(shot.time / 180) for shot in album.rhythm] == list(range(len(album.rhythm))) and len(album.rhythm) == 7
    assert len({(shot.view, shot.lon, shot.lat, shot.zoom, shot.width) for shot in album.rhythm}) == 1
    assert len(album.curve) == len(album.rhythm) + 1 and album.curve[0]["sides"][0]["people"] > 0


def test_a_spectator_sees_all_sides_and_owns_nothing(tmp_path: Path) -> None:
    album, photographer = shoot(Stage(WAR, me=-1), tmp_path)
    assert album.seat == "spectator" and "contact" not in kinds(album)
    armies = next(moment for moment in album.moments if moment.kind == "deployment")
    assert armies.caption == "Placed so far, on all sides: a battleship.", "nobody tells a spectator who has something left"


def test_a_client_that_cannot_draw_is_no_use(tmp_path: Path) -> None:
    with pytest.raises(AlbumError, match="needs a game client that can draw"):
        shoot(Stage(WAR, sees=False), tmp_path)


def test_an_unknown_city_and_missing_numbers_are_no_reason_to_stop(tmp_path: Path) -> None:
    script = [(100.0, "city_hit", {"id": CITY + 77, "city": "Atlantis"}), (120.0, "destroyed", {"type": "carrier"}), (130.0, "launch", {}), (140.0, "lost", {"type": "nuke", "by": None})]
    album, _ = shoot(Stage(script, end=400), tmp_path)
    assert kinds(album)[-1] == "end"


# ---------------------------------------------------------------------------------------------------------------------
# The album by itself


def moment(kind: str, subject: str, time: float, weight: float = 1.0, lon: float = 0.0, lat: float = 50.0, file: str = "") -> Moment:
    return Moment(kind, subject, "", time, subject=subject, weight=weight, lon=lon, lat=lat, shots=[Shot(file or f"{subject}.png")])


def test_throwing_a_file_away_takes_the_picture_out_of_the_album(tmp_path: Path) -> None:
    album = Album(tmp_path, "Test")
    for name in ("a", "b"):
        (tmp_path / f"{name}.png").write_bytes(b"x")
        album.add(moment("fight", name, 100.0 if name == "a" else 5000.0))
    album.finish()
    (tmp_path / "a.png").unlink()
    again = Album.load(tmp_path)
    assert again.tidy() == 1 and [entry.subject for entry in again.moments] == ["b"]
    again.finish()
    assert "a.png" not in (tmp_path / "album.md").read_text(encoding="utf-8")


def test_an_album_comes_back_as_it_was(tmp_path: Path) -> None:
    album, _ = shoot(Stage(WAR), tmp_path)
    again = Album.load(tmp_path)
    assert again.moments == album.moments and again.sides == album.sides and again.rhythm == album.rhythm and again.result == album.result
    assert [event.seq for event in again.diary] == [event.seq for event in album.diary]


def test_an_album_of_a_later_version_can_still_be_read(tmp_path: Path) -> None:
    (tmp_path / "album.json").write_text(json.dumps({"album": 2, "title": "T", "moments": [{"kind": "hit", "title": "t", "caption": "c", "time": 1, "smell": "smoke", "shots": [{"file": "x.png", "sound": 1}]}]}))
    assert Album.load(tmp_path).moments[0].shots[0].file == "x.png"


def test_what_is_no_album_is_said_to_be_none(tmp_path: Path) -> None:
    with pytest.raises(AlbumError, match="There is no album in"):
        Album.load(tmp_path)


@pytest.mark.parametrize("number, words", [(0, "0"), (999, "999"), (850000, "850,000"), (999999, "1.0 million"), (10.12e6, "10.1 million")])
def test_people(number: float, words: str) -> None:
    assert people(number) == words


@pytest.mark.parametrize("things, words", [([], ""), (["a"], "a"), (["a", "b"], "a and b"), (["a", "b", "c"], "a, b and c")])
def test_listing(things: list[str], words: str) -> None:
    assert listing(things) == words
