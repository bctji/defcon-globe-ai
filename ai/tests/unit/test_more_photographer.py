"""The photographer once more: what he does to a match that is not his own, what he counts, and what his captions claim."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from defcon_testkit import defect
from defcon_testkit.album_stage import Stage, hit
from defcon_testkit.world import Clock

from defcon_ai import album as command
from defcon_ai import photographer as photographers
from defcon_ai.album import follow
from defcon_ai.board import Board
from defcon_ai.errors import ApiError, ConnectionLost, RequestTimeout
from defcon_ai.models import Picture, State, Status
from defcon_ai.photographer import Brake, Photographer
from defcon_ai.storybook import Album, Moment

LEVELS: list[tuple[float, str, dict[str, Any]]] = [(360, "defcon", {"level": 4}), (720, "defcon", {"level": 3}), (1200, "defcon", {"level": 2}), (1800, "defcon", {"level": 1})]


@pytest.fixture(autouse=True)
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    """Nobody really waits, neither for a picture nor between two looks."""
    clock = Clock()
    for module in (command, photographers):
        monkeypatch.setattr(module, "time", clock)
    return clock


def beside(stage: Stage, folder: Path, **options: Any) -> Photographer:
    return Photographer(Board(stage), Album(folder), **options)         # type: ignore[arg-type]


def shoot(stage: Stage, folder: Path, **options: Any) -> Album:
    """The match to its end, as the command photographs it."""
    photographer = beside(stage, folder, **options)
    follow(photographer)
    photographer.finish()
    return photographer.album


def the(album: Album, kind: str) -> Moment:
    [moment] = [moment for moment in album.moments if moment.kind == kind]
    return moment


def missiles(number: int, team: int = 1) -> list[dict[str, Any]]:
    return [{"id": id, "team": team, "mine": team == 0, "lon": 40.0, "lat": 60.0, "visible": True} for id in range(number)]


# ---------------------------------------------------------------------------------------------------------------------
# A match that stands still


def test_the_match_goes_on_after_a_picture_that_did_not_work(tmp_path: Path) -> None:
    class Busy(Stage):
        def screenshot(self, *_: Any) -> Picture:
            raise RequestTimeout("The game client did not answer in time.")

    stage = Busy([])
    photographer = beside(stage, tmp_path, brake=Brake(stage, 20))      # type: ignore[arg-type]
    photographer.board.refresh()
    with pytest.raises(RequestTimeout):
        photographer.step()
    assert stage.asked == [0, 20] and stage.speed == 20


def test_a_caption_counts_what_the_picture_shows(tmp_path: Path) -> None:
    """Twenty missiles are worth a picture, and until the match stands still for it there are 35."""
    class Rising(Stage):
        def state(self, *sections: str) -> State:
            if self.now >= 200 and not self.nukes:
                self.nukes = missiles(20)
            return super().state(*sections)

        def set_speed(self, speed: int) -> None:
            super().set_speed(speed)
            self.nukes = missiles(35) if self.nukes else []

    stage = Rising([], end=300)
    sky = the(shoot(stage, tmp_path, brake=Brake(stage, 20)), "sky")    # type: ignore[arg-type]
    assert sky.trigger == "20 missiles were in the air" and sky.title == "35 missiles in the air" and sky.caption.startswith("35 missiles are in the air")


@pytest.mark.parametrize("speed", [5, 0], ids=["it got too fast", "somebody was at the door"])
@defect("photographer.py:103-118", "`go` asks for the speed that it was given when the command began, whatever the match had before the picture. Whoever plays more slowly when the "
                                   "missiles come is back at the old speed after each picture, and a match that its player has paused runs on without him")
def test_the_match_is_left_as_its_player_wanted_it(speed: int, tmp_path: Path) -> None:
    stage = Stage([])
    photographer = beside(stage, tmp_path, brake=Brake(stage, 20))      # type: ignore[arg-type]
    stage.speed = speed
    photographer.board.refresh()
    assert photographer.step() is not None and stage.speed == speed


@pytest.mark.parametrize("trouble", ["it needs four seconds", "it does not answer"])
@defect("photographer.py:106-128, 324-332", "when the game does not show within three seconds that it stands still, or does not answer, `stop` says that it does not stand, and nobody "
                                            "lets it go on when it does. At the start of a match clients were seen to be 6 and 81 seconds behind their server. The match stands still "
                                            "for ever, and the command waits for its end", at="shoot(")
def test_a_match_that_stops_late_goes_on_too(trouble: str, tmp_path: Path, clock: Clock) -> None:
    class Late(Stage):
        looks, takes_effect, wish = 0, 0.0, 20

        def set_speed(self, speed: int) -> None:
            super().set_speed(self.speed)
            self.wish, self.takes_effect = speed, clock.now + (4.0 if trouble == "it needs four seconds" else 0.0)

        def status(self) -> Status:
            self.looks += 1
            assert self.looks < 3000, "it stands still for ever"
            if self.wish != self.speed and clock.now >= self.takes_effect:
                self.speed = self.wish
                if trouble == "it does not answer" and self.speed == 0:
                    raise RequestTimeout("The game client did not answer in time.")
            return super().status()

    stage = Late(LEVELS, end=900)
    shoot(stage, tmp_path, brake=Brake(stage, 20))                      # type: ignore[arg-type]
    assert stage.now == 900


# ---------------------------------------------------------------------------------------------------------------------
# What is worth a picture, and when


def test_a_hit_is_photographed_when_its_cloud_stands(tmp_path: Path) -> None:
    album = shoot(Stage([(1930, "city_hit", hit("Moscow", 1, 9e6))], end=2300), tmp_path)
    assert 1940 <= the(album, "first").shots[0].time <= 1990


def test_a_hit_of_minutes_ago_is_counted_and_not_photographed(tmp_path: Path) -> None:
    """The photographer was away for a while, or the match is a fast one. The picture would show an empty sky over the caption."""
    album = shoot(Stage([(1930, "city_hit", hit("Moscow", 1, 9e6))], end=2300, step=200), tmp_path)
    assert not {"first", "hit"} & {moment.kind for moment in album.moments} and album.result["dead"] == 9000000


def test_a_side_fires_its_first_missile_once(tmp_path: Path) -> None:
    """The game reports launches again and again. The side that has begun the war has not opened fire later than the others."""
    script = [(when, "launch", {"team": team, "lon": 45.0, "lat": 75.0}) for when, team in ((1810, 1), (1840, 2), (2100, 1), (2200, 2))]
    album = shoot(Stage([*LEVELS, *script], end=2500), tmp_path)
    assert [moment.title for moment in album.moments if moment.kind == "launch"] == ["The first launch", "North America opens fire"]


@pytest.mark.parametrize("apart, seen", [(40, True), (80, False)])
def test_a_shield_is_three_missiles_in_ninety_seconds(apart: int, seen: bool, tmp_path: Path) -> None:
    """The caption says so."""
    script = [(500.0 + apart * n, "destroyed", {"id": 900 + n, "type": "nuke", "team": 2, "lon": 5.0, "lat": 47.0, "by": 0}) for n in range(3)]
    assert ("shield" in [moment.kind for moment in shoot(Stage(script, end=900), tmp_path).moments]) == seen


def test_the_armies_are_in_place_when_nothing_is_left_to_place(tmp_path: Path) -> None:
    """The stage has five more silos to place until 1:00, although some buildings stand from the beginning."""
    assert the(shoot(Stage([], end=300), tmp_path), "deployment").time > 60


@defect("photographer.py:245, storybook.py:233-237", "hits are told apart by the name of the city, and the game's list has 52 names twice. When the second Hyderabad is hit, it takes the "
                                                     "place of the first, on another continent and ten minutes earlier, and the pictures of that one are deleted")
def test_two_cities_of_one_name_are_two_cities(tmp_path: Path) -> None:
    class Namesakes(Stage):
        def state(self, *sections: str) -> State:
            state = super().state(*sections)
            state.cities[2].name = state.cities[3].name = "Hyderabad"
            return state

    script = [(1850, "city_hit", hit("Paris", 0, 1e5)), (1900, "city_hit", hit("Moscow", 1, 4e6)), (2500, "city_hit", hit("New York", 2, 7e6))]
    album = shoot(Namesakes(script, end=2800), tmp_path)            # type: ignore[arg-type]
    assert [moment.lon for moment in album.moments if moment.kind == "hit"] == [37.6, -74.0]


@defect("photographer.py:214-221, 514-520", "the game reports only the launches of others. If our own missiles have been in the air for half a minute, the caption says all the same that "
                                            "the first missile of the war rises now and is theirs, and goes on to count ours")
def test_whoever_fires_after_us_has_not_fired_the_first_missile(tmp_path: Path) -> None:
    class WeBegin(Stage):
        def state(self, *sections: str) -> State:
            self.nukes = missiles(3, team=0) if self.now >= 1800 else []
            return super().state(*sections)

    album = shoot(WeBegin([*LEVELS, (1830, "launch", {"team": 1, "lon": 45.0, "lat": 75.0})], end=2000), tmp_path)
    assert "Russia opens fire" in [moment.title for moment in album.moments]


@defect("photographer.py:279-280, 461", "the caption of the opening says that nothing is placed yet, and the picture is taken in the first two minutes. On the tape of a match 53 "
                                        "units stand after 1:45, and the rules of `defcon-album war` place six silos before the photographer has looked for the first time")
def test_the_first_caption_sees_what_is_placed(tmp_path: Path) -> None:
    photographer = beside(Stage([]), tmp_path)
    photographer.board.refresh()
    opening = photographer.step()
    assert opening is not None and opening.kind == "opening" and photographer.board.units("silo", "radar", "carrier")
    assert "Nothing is placed yet" not in opening.caption


@defect("photographer.py:281-286, 468-476", "at DEFCON 4 the caption says that everything is placed, although units can be placed until DEFCON 3. Whoever takes his time reads that he is "
                                            "ready with half of his ships, or with nothing at all")
def test_nobody_has_placed_everything_who_has_something_left(tmp_path: Path) -> None:
    class Slow(Stage):
        def state(self, *sections: str) -> State:
            state = super().state(*sections)
            assert state.me is not None
            state.me.units_left = {"silo": 0, "carrier": 6}
            return state

    album = shoot(Slow(LEVELS, end=500), tmp_path)
    assert not [moment.caption for moment in album.moments if "has placed everything" in moment.caption]


# ---------------------------------------------------------------------------------------------------------------------
# What a caption says


def test_the_levels_are_told_with_what_they_allow(tmp_path: Path) -> None:
    album = shoot(Stage(LEVELS, end=1900), tmp_path)
    assert [moment.caption for moment in album.moments if moment.kind == "defcon"] == [
        "DEFCON 4 since 00:06:00. Radar begins to show foreign units. Units can still be placed.",
        "DEFCON 3 since 00:12:00. Placing is over. Ships and aircraft may fight, nuclear weapons stay locked.",
        "DEFCON 2 since 00:20:00. The last quiet minutes.", "DEFCON 1 since 00:30:00. Nuclear weapons are free."]


def test_the_picture_of_the_front_shows_ships_of_two_sides(tmp_path: Path) -> None:
    """Our carrier is at 20 degrees west and 50 north, a battleship of North America at 30 west and 48 north."""
    album = shoot(Stage(LEVELS, end=1300), tmp_path)
    [front] = [shot for moment in album.moments if moment.title == "DEFCON 2" for shot in moment.shots if not shot.marks]
    assert "Where the sides are closest to each other." in front.caption
    assert abs(front.lon + 25) < 0.5 and abs(front.lat - 49) < 0.5


def test_allies_have_one_colour(tmp_path: Path) -> None:
    """The game paints alliances, not players: 0 is red and 3 is yellow."""
    class Allies(Stage):
        def status(self) -> Status:
            status = super().status()
            for seat, alliance in zip(status.teams, (3, 0, 3)):
                seat.alliance = alliance
            return status

    album = shoot(Allies([], end=100), tmp_path)
    assert "Europe (yellow), Russia (red) and North America (yellow)" in the(album, "opening").caption


def test_the_clock_that_runs_out_is_told_in_minutes(tmp_path: Path) -> None:
    album = shoot(Stage([(2000, "victory_timer", {"seconds": 2700})], end=2400), tmp_path)
    assert the(album, "timer").caption == "Only a fifth of all missiles is left. The match ends in 45 minutes."


def test_our_orders_are_drawn_only_where_the_caption_says_so(tmp_path: Path) -> None:
    """Without a list of layers the game draws them over every picture."""
    stage = Stage(LEVELS, end=900)
    album = shoot(stage, tmp_path)
    assert all(picture["layers"] is not None for picture in stage.pictures)
    assert {moment.title for moment in album.moments for shot in moment.shots if "orders" in shot.layers} == {"DEFCON 4"}


def test_what_is_left(tmp_path: Path) -> None:
    """The last words of the album: who has won, who is alive on every side, and what has become of the earth. Side 0 is a side like any other."""
    class WeWin(Stage):
        def status(self) -> Status:
            status = super().status()
            status.winner = 0 if status.phase == "finished" else None
            return status

    stage = WeWin([(500, "city_hit", hit("Moscow", 1, 9e6))], end=600)
    stage.earth.update(lights=1150, fires=19, soot=95.5, sunlight=0.47, cooling=6.3)
    assert the(shoot(stage, tmp_path), "end").caption == (
        "The war is over after 00:10:00. Europe wins. Points: North America 20, Russia 10 and Europe 0. 9.0 million people are dead. "
        "Alive are 90.0 million in Russia, 90.0 million in North America and 80.0 million in Europe. Of 2,931 cities on the map 1,150 still have light, 19 fires burn. "
        "96 megatonnes of soot let 47 percent of the sunlight through, and it is 6 degrees colder.")


@defect("photographer.py:443-451", "a seat hears of every launch, and sees only what is on its radar. Where it sees nothing `_air` does not say so, but that there is no missile: "
                                   "`The first missile of the war rises at 00:30:10 [...] No missile is in the air.`")
def test_a_missile_out_of_sight_is_in_the_air_all_the_same(tmp_path: Path) -> None:
    launch = the(shoot(Stage([(1810, "launch", {"team": 1, "lon": -51.2, "lat": 34.2})], end=1900), tmp_path), "launch")
    assert launch.caption.startswith("The first missile of the war rises at 00:30:10") and "No missile is in the air" not in launch.caption


# ---------------------------------------------------------------------------------------------------------------------
# What is counted


def test_those_who_died_in_the_last_seconds_are_counted(tmp_path: Path) -> None:
    """The match ends between two looks, and with the news of its end come the last hits."""
    class Sudden(Stage):
        def status(self) -> Status:
            status = super().status()
            if status.phase == "finished":
                self.now = self.end + 1
            return status

    album = shoot(Sudden([(500, "city_hit", hit("Moscow", 1, 9e6)), (601, "city_hit", hit("New York", 2, 2e6))], end=600), tmp_path)
    assert album.result["dead"] == 11000000 and "11.0 million people are dead." in the(album, "end").caption
    assert [event.data["city"] for event in album.diary] == ["Moscow", "New York"]


def test_the_chart_counts_our_dead_as_well(tmp_path: Path) -> None:
    """The stage has 80 million of our 100 million left, and 90 million on each of the other sides."""
    album = shoot(Stage([], end=300), tmp_path)
    assert album.curve and all({side["id"]: side["people"] for side in entry["sides"]} == {0: 80000000, 1: 90000000, 2: 90000000} for entry in album.curve)


def test_a_match_without_a_hit_ends_for_a_spectator_too(tmp_path: Path) -> None:
    """Whoever watches ends with the worst ruins, and there may be none."""
    assert the(shoot(Stage([], me=-1, end=300), tmp_path), "end").shots


@pytest.mark.parametrize("kind", ["launch", "destroyed"])
@defect("photographer.py:197, 201", "a team can be null where nobody knows whose it was. `int(None)` ends the album of a match in a traceback, while the board and the reports "
                                    "take it as it comes", raises=TypeError, at="shoot(")
def test_an_event_without_a_team_is_no_reason_to_stop(kind: str, tmp_path: Path) -> None:
    album = shoot(Stage([(100, kind, {"team": None, "type": "carrier", "lon": 4.0, "lat": 5.0, "by": None})], end=300), tmp_path)
    assert the(album, "end")


# ---------------------------------------------------------------------------------------------------------------------
# Files


def test_a_picture_takes_no_other_ones_place(tmp_path: Path) -> None:
    """In the folder may be what is left of an album that broke off, or pictures of somebody else."""
    names = [shot.file for shot in shoot(Stage([], end=300), tmp_path / "first").shots()]
    for name in names:
        file = tmp_path / "second" / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(b"of somebody else")
    album = shoot(Stage([], end=300), tmp_path / "second")
    assert len(names) > 10 and all((tmp_path / "second" / name).read_bytes() == b"of somebody else" for name in names)
    assert len(list(album.shots())) == len(names) and not {shot.file for shot in album.shots()} & set(names)


def test_the_album_is_there_while_the_match_runs(tmp_path: Path) -> None:
    """If the computer goes down now, it has all that was taken."""
    photographer = beside(Stage([]), tmp_path)
    photographer.board.refresh()
    photographer.step()
    assert [moment.kind for moment in Album.load(tmp_path).moments] == ["opening"]


def test_there_need_not_be_a_steady_series(tmp_path: Path) -> None:
    assert not shoot(Stage([], end=500), tmp_path, every=0.0).rhythm and not (tmp_path / "timelapse").exists()


def test_an_album_has_its_pages_although_the_game_is_gone(tmp_path: Path) -> None:
    class Closed(Stage):
        def status(self) -> Status:
            if self.now >= 500:
                raise ConnectionLost("The game client has closed the connection.")
            return super().status()

    photographer = beside(Closed(LEVELS), tmp_path)
    with pytest.raises(ConnectionLost):
        follow(photographer)
    photographer.finish()
    assert [moment.kind for moment in Album.load(tmp_path).moments] == ["opening", "deployment", "defcon"]
    assert "DEFCON 4" in (tmp_path / "album.html").read_text(encoding="utf-8")


@defect("photographer.py:334-346, album.py:53-60", "leaving is the usual end of an album, but not while a picture is taken, which goes on for a second every few seconds. The refusal "
                                                   "of the game then ends the command with an error, and the recording is not copied", raises=ApiError)
def test_the_player_may_leave_while_a_picture_is_taken(tmp_path: Path) -> None:
    class Leaves(Stage):
        left = False

        def status(self) -> Status:
            status = super().status()
            status.phase = "idle" if self.left else status.phase
            return status

        def screenshot(self, *arguments: Any) -> Picture:
            if self.now >= 360:
                self.left = True
                raise ApiError("There is no match.", "not_connected")
            return super().screenshot(*arguments)

    assert [moment.kind for moment in shoot(Leaves(LEVELS), tmp_path).moments] == ["opening", "deployment"]
