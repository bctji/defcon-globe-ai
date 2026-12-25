"""The darkroom once more: a stand-in for the game turns a recording into an album, and every picture is held against its caption. And scenes at the wrong place or time."""

from __future__ import annotations

import json
import re
import struct
import subprocess
import zlib
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Iterator, Sequence

import pytest
from defcon_testkit.album_stage import HITS, PLACES, SIDES, war

from defcon_ai import geo, launcher
from defcon_ai.album import main
from defcon_ai.cinema import Deed, War
from defcon_ai.darkroom import Chronicle, Scene, plan
from defcon_ai.models import Event
from defcon_ai.storybook import Album, Side
from defcon_ai.tape import Recording, Tape

NOTES = {"defcon": "marker,defcon", "launch": "marker,launch", "hit": "marker,hit", "impact": "Object_nuke,Detonate", "sunk": "Blast,KillSea"}
SHOOTERS = {"silo": "Object_silo", "sub": "Object_sub"}        # They are noted beside what they launch
PLACE = {place.name: place for place in PLACES}


class Theatre:
    """The game with a film script, as it is seen from outside. It plays a match again in which `deeds` happened: from tick 16 on, at speed 1 ten ticks in a second. It goes to
    the tick or to the hit that a shot asks for (hits are counted by how many died), and saves a picture for every step of the film, in which stands what is to be seen. From
    the south there is most to see."""

    START = 16

    def __init__(self, folder: Path, patch: pytest.MonkeyPatch, deeds: Sequence[Deed]) -> None:
        self.game, self.deeds = folder / "game", deeds
        self.settings: list[dict[str, str]] = []            # Of every film
        cities = "".join(f"{place.name:41}{place.country:40}{place.lon:12.6f}{place.lat:12.6f}{place.people:12}{place.capital:7d}\n" for place in PLACES)
        for file, words in (("prefs_default.txt", "RecordMatches = 1\nEffectsLevel = 2\n"), ("styles/red.txt", "red"), ("earth/free/cities.txt", cities)):
            (self.game / "data" / file).parent.mkdir(parents=True, exist_ok=True)
            (self.game / "data" / file).write_text(words)
        patch.setenv("DEFCON_DATA", str(self.game))
        patch.setenv("DEFCON_AI_HOME", str(folder / "home"))
        patch.setattr(launcher, "find_game", lambda explicit=None: ["/games/defcon"])
        patch.setattr(subprocess, "run", self.run)

    def run(self, command: Sequence[str], env: dict[str, str], **options: Any) -> SimpleNamespace:
        self.settings.append(dict(line.split(" = ") for line in (Path(command[-1]) / "data" / "prefs_default.txt").read_text().splitlines()))
        script = Path(env["DEFCON_FILM"]).read_text(encoding="utf-8")
        output, fps = Path(re.findall(r'^output "(.*)"$', script, re.M)[0]), int(re.findall(r"^fps (\d+)$", script, re.M)[0])
        width, height = map(int, re.findall(r"^size (\d+) (\d+)$", script, re.M)[0])
        hits = sorted((deed for deed in self.deeds if deed.what == "hit"), key=lambda deed: -deed.value)
        number, last, rows = 0, self.START - 1.0, ["frame,type,event,longitude,latitude,value"]
        for at, rank, later, words in re.findall(r"^shot \w+ at (?:tick (\d+)|hit (\d+) \+(\S+)) (.*)$", script, re.M):
            numbers = {name: float(value) for name, value in re.findall(r"(seconds|speed|azimuth|lon|lat) (\S+)", words)}
            begins = max(self.START, int(at)) if at else hits[int(rank) - 1].tick + 10 * float(later)
            for step in range(round(numbers["seconds"] * fps)):
                number, now = number + 1, begins + 10 * numbers["speed"] * step / fps
                seen = {**numbers, "tick": now, "second": step + 1, "settings": self.settings[-1], "hit": hits[int(rank) - 1]._asdict() if rank else None}
                (output / f"frame_{number:06}.png").write_bytes(picture(width, height, (250, 130, 20) if numbers.get("azimuth") == 180 else (0, 0, 60), seen))
                for deed in (deed for deed in self.deeds if last < deed.tick <= now + 1e-6):
                    rows += [f"{number},{SHOOTERS[deed.by]},LaunchNuke,{deed.lon},{deed.lat},0"] if deed.by else []
                    rows.append(f"{number},{NOTES[deed.what]},{deed.lon},{deed.lat},{deed.value}")
                last = now
        (output / "sounds.csv").write_text("\n".join(rows) + "\n")
        (output / "film.txt").write_text(f"match at tick {self.START}\n")
        return SimpleNamespace(stdout=b"", returncode=0)


def picture(width: int, height: int, colour: tuple[int, int, int], seen: dict[str, Any]) -> bytes:
    """A PNG of one colour with words in it."""
    def chunk(name: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))

    lines = (b"\x00" + bytes(colour) * width) * height
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) + chunk(b"tEXt", b"seen\x00" + json.dumps(seen).encode()) + chunk(
        b"IDAT", zlib.compress(lines)) + chunk(b"IEND", b"")


def seen_in(file: Path) -> dict[str, Any]:
    data = file.read_bytes()
    begin = data.index(b"seen\x00") + 5
    found: dict[str, Any] = json.loads(data[begin:data.index(b"IDAT") - 8])
    return found


def recording(file: Path, teams: Sequence[str] = ("Europe", "Player 1"), **more: int) -> Path:
    """The head of the recording of a match at speed 20: 3,000 ticks, two seconds of the match each."""
    def text(words: str) -> bytes:
        return bytes([len(words)]) + words.encode("latin-1")

    facts = {"StartTick": 16, "Ticks": 3016, "GameTime": 6000, "Finished": 1, "Winner": 0, "Teams": len(teams), **more}
    head = b"<" + text("Replay") + bytes([len(facts) + len(teams)]) + b"".join(text(name) + b"\x01" + struct.pack("<i", value) for name, value in facts.items())
    head += b"".join(text(f"Team{number}Name") + b"\x04" + text(name) for number, name in enumerate(teams)) + b"\x00>"
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes((b"DEFCONRC" + struct.pack("<II", 4096, len(head)) + head).ljust(4096, b"\x00"))
    return file


# ---------------------------------------------------------------------------------------------------------------------
# From a recording to an album


@pytest.fixture(scope="module")
def printed(tmp_path_factory: pytest.TempPathFactory) -> Iterator[SimpleNamespace]:
    """The album of a match that nobody has watched, under the sky of another night. Moscow and New York are hit in the same second."""
    folder = tmp_path_factory.mktemp("darkroom")
    hits = [(1000, "Moscow", 1.5e7), (1000, "New York", 8e6), (1010, "Moscow", 7e6), (1100, "Cairo", 7.5e6), (1300, "Tokyo", 5e6)]
    more = [Deed(400, "sunk", -30.0, 45.0), Deed(410, "sunk", -31.0, 46.0), *(Deed(961, "launch", lon, 51.0, by="silo") for lon in (8.5, 10.0, 11.5))]
    with pytest.MonkeyPatch.context() as patch:
        theatre = Theatre(folder, patch, war(hits, more).deeds)
        before = {file: file.read_bytes() for file in theatre.game.rglob("*") if file.is_file()}
        light = ["--sky", "1983-09-26 00:15", "--style", "red"]
        assert main(["print", str(recording(folder / "war.dcrec")), "--out", str(folder / "album"), "--size", "64x36", "--scenes", "20", "--quiet", *light]) == 0
        yield SimpleNamespace(album=Album.load(folder / "album"), theatre=theatre, folder=folder, before=before)


def test_every_picture_shows_the_moment_that_its_caption_tells(printed: SimpleNamespace) -> None:
    """The match stands still while the camera waits for the cloud. The picture of a hit is one of some seconds later, and the survey knows a time to within four seconds."""
    assert [moment.title for moment in printed.album.moments] == [
        "Peace", "The fight in the Northeast Atlantic", "The last quiet minute", "The first launch", "Submarines fire in the Northeast Atlantic", "The sky is full",
        "Over the edge of the earth", "Silos open over Germany", "Moscow burns", "New York burns", "The worst minute", "Cairo burns", "Tokyo burns", "What is left", "Fallout"]
    for moment in printed.album.moments:
        [shot] = moment.shots
        seen = seen_in(printed.album.folder / shot.file)
        assert -5 <= 2 * (seen["tick"] - 16) - moment.time <= 20, f"{moment.title} at {shot.clock} shows tick {seen['tick']}"
        assert seen["second"] == 4, f"{moment.title}: the cloud has not unfolded yet"
        assert seen.get("azimuth", 180) == 180, f"{moment.title}: from another side there is more to see"


def test_every_burning_city_is_the_one_of_its_caption(printed: SimpleNamespace) -> None:
    """Moscow and New York burn in the same second, and each has a picture of its own."""
    burning = [moment for moment in printed.album.moments if moment.kind == "film-hit"]
    assert len({moment.shots[0].file for moment in burning}) == 4
    for moment in burning:
        city = PLACE[moment.title.removesuffix(" burns")]
        hit = seen_in(printed.album.folder / moment.shots[0].file)["hit"]
        assert (hit["lon"], hit["lat"]) == (pytest.approx(city.lon, abs=0.1), city.lat) and f"on {city.name}, and {hit['value'] / 1e6:.1f} million people die" in moment.caption


def test_the_light_of_the_pictures_is_the_one_that_was_asked_for(printed: SimpleNamespace) -> None:
    """The cover names the sky. Without the line EffectsLevel the game draws neither clouds nor fires, and the radiation is only drawn where the caption speaks of it."""
    for moment in printed.album.moments:
        settings = seen_in(printed.album.folder / moment.shots[0].file)["settings"]
        assert (settings["SkyDate"], settings["InterfaceStyle"], settings["EffectsLevel"]) == ("1983.09.26.00.15", "red.txt", "2"), moment.title
        assert (settings.get("RenderRadiation") == "1") is (moment.title == "Fallout"), moment.title


def test_printing_leaves_the_game_and_its_archive_alone(printed: SimpleNamespace) -> None:
    """The archive has room for fifty matches. If the game recorded what it plays for the camera, every album would push some of them out."""
    assert {settings["RecordMatches"] for settings in printed.theatre.settings} == {"0"}
    assert {file: file.read_bytes() for file in printed.theatre.game.rglob("*") if file.is_file()} == printed.before
    assert list((printed.folder / "home" / "darkroom").iterdir()) == [], "the proofs are thrown away"


def test_our_own_ships_are_mourned_too(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The events are those of the tape `match`, where two carriers of ours went down for one of theirs."""
    lost = [Event("lost", 124, 739.5, {"id": 75, "type": "carrier", "lon": -43.43, "lat": 39.08, "fleet": 5, "by": 1}),
            Event("destroyed", 133, 753.5, {"id": 110, "type": "carrier", "team": 1, "lon": -46.15, "lat": 43.51, "by": 0}),
            Event("lost", 155, 787.5, {"id": 76, "type": "carrier", "lon": -37.56, "lat": 42.36, "fleet": 5, "by": 1})]
    Theatre(tmp_path, monkeypatch, war([], [Deed(16 + round(event.time / 2), "sunk", event.data["lon"], event.data["lat"]) for event in lost]).deeds)
    album = Album(tmp_path / "album", "The war", sides=[Side(0, "Tester", ["europe"], "red", "me"), Side(1, "Player 1", ["russia"], "green", "cpu")], recording="match.dcrec")
    album.diary = [Event("defcon", 1, 362.0, {"level": 4}), *lost]
    recording(album.folder / album.recording)
    album.finish()
    assert main(["print", str(album.folder), "--size", "64x36", "--quiet"]) == 0
    [fight] = [moment for moment in Album.load(album.folder).moments if moment.kind == "film-fight"]
    assert "Russia loses a carrier." in fight.caption and "Europe loses 2 carriers." in fight.caption


# ---------------------------------------------------------------------------------------------------------------------
# Scenes, and what they say


def scene_of(kind: str, chronicle: Chronicle) -> Scene:
    return next(scene for scene in plan(chronicle, 30) if scene.kind == kind)


def test_a_caption_counts_what_its_picture_can_show() -> None:
    """The cloud over a city is gone after some seconds, and so is its label. A missile that comes down later belongs to another moment."""
    hits = [Event("city_hit", number, when, {"city": "Moscow", "by": 0, "deaths": deaths, "left": left}) for number, (when, deaths, left) in
            enumerate([(1968.0, 1.5e7, 1.6e7), (1987.0, 8e6, 8e6), (1995.0, 4e6, 4e6)])]
    assert scene_of("hit", Chronicle(war(HITS), PLACES, SIDES, [Event("defcon", 0, 362.0, {"level": 4}), *hits])).caption == \
        "A missile of Europe comes down on Moscow, and 15.0 million people die. Another one follows at 00:33:07 (8.0 million dead). 8.0 million are left."


def test_ships_that_go_down_elsewhere_are_no_part_of_a_fight() -> None:
    diary = [Event("destroyed", 1, 770.0, {"type": "carrier", "team": 1, "lon": -30.0, "lat": 45.0}),
             Event("destroyed", 2, 772.0, {"type": "sub", "team": 1, "lon": 150.0, "lat": 30.0})]
    fight = scene_of("fight", Chronicle(war(HITS, [Deed(400, "sunk", -30.0, 45.0), Deed(402, "sunk", -31.0, 45.0)]), PLACES, SIDES, diary))
    assert fight.caption.endswith(". Russia loses a carrier.")


@pytest.mark.parametrize("seen, whose", [((1, 2), "Europe"), ((1,), "Our side")])
def test_our_side_has_its_name_where_the_diary_leaves_no_doubt(seen: tuple[int, ...], whose: str) -> None:
    """Whoever has come into sight was somebody else. `by` says nothing: our own guns hit our ships as well."""
    diary = [*(Event("sighted", team, 361.0, {"type": "silo", "team": team, "lon": 90.0, "lat": 60.0}) for team in seen),
             Event("lost", 9, 770.0, {"type": "carrier", "lon": -30.0, "lat": 45.0, "by": 0})]
    sunk = [Deed(400, "sunk", -30.0, 45.0), Deed(402, "sunk", -31.0, 45.0)]
    assert scene_of("fight", Chronicle(war(HITS, sunk), PLACES, {**SIDES, 2: "Africa"}, diary)).caption.endswith(f". {whose} loses a carrier.")


def test_the_quiet_minute_is_before_the_first_missile_and_silos_are_no_submarines() -> None:
    """Twelve missiles rise from the sea off Iceland, the first at tick 930, and five from the middle of Germany."""
    scenes = plan(Chronicle(war(HITS), PLACES))
    ticks = {scene.kind: scene.tick for scene in scenes}
    assert ticks["quiet"] < 930 < ticks["launch"]
    assert [(scene.title, scene.caption, round(scene.lon), round(scene.lat)) for scene in scenes if scene.kind == "salvo"] == [
        ("Submarines fire in the Northeast Atlantic", "Submarines come up and fire: 12 missiles within moments of each other.", -19, 60),
        ("Silos open over Germany", "Silos fire: 5 missiles within moments of each other.", 10, 50)]


def test_the_full_sky_is_seen_from_where_the_missiles_are() -> None:
    """Twenty rise from the North Pacific. If there were none the camera would look at the Sahara."""
    pacific = War(Recording(Path("war.dcrec"), start_tick=16, ticks=3016, game_time=6000.0), [Deed(930 + n, "launch", -150.0 + n, 40.0) for n in range(20)])
    for kind, words in (("sky", "About 20 missiles are in the air"), ("arcs", "The same moment from the side")):
        scene = scene_of(kind, Chronicle(pacific, PLACES))
        assert geo.distance(scene.lon, scene.lat, -140.5, 40.0) < 5 and scene.caption.startswith(words)


@pytest.mark.parametrize("finished, title, words", [(True, "The end of the match", "The match is over."), (False, "Here the recording ends", "The match was not over yet.")])
def test_a_match_without_a_hit_says_whether_it_was_over(finished: bool, title: str, words: str) -> None:
    quiet = War(Recording(Path("war.dcrec"), start_tick=16, ticks=3016, game_time=6000.0, finished=finished), [Deed(930, "launch", -20.0, 60.0)])
    end = scene_of("end", Chronicle(quiet, PLACES))
    assert (end.title, end.caption) == (title, words)


def test_the_game_knows_better_than_the_film_how_many_have_died() -> None:
    """The survey sees only hits on cities, and only what is in its pictures. An unfinished recording may not have the number, and then the film has to do."""
    war_of_the_film = war(HITS)
    for counted, words in ((61_200_000, "The war has cost 61.2 million lives."), (0, "The war has cost 55.8 million lives.")):
        war_of_the_film.recording.dead = counted
        assert scene_of("end", Chronicle(war_of_the_film, PLACES)).caption.startswith(words)


def test_the_last_picture_is_of_the_end_and_not_of_what_was_recorded_after_it() -> None:
    """The players have looked at the ruins for a minute before they left."""
    over = war(HITS)
    over.tape, over.recording.ticks = Tape([(16, 20.0)]), 3616
    assert {scene.kind: scene.tick for scene in plan(Chronicle(over, PLACES)) if scene.kind in ("end", "fallout")} == {"end": 3015, "fallout": 3015}


@pytest.mark.parametrize("ticks, seconds, launches", [(100, 200.0, []), (904, 1808.0, [900, 901, 902])])
def test_no_picture_is_of_a_moment_after_the_end(ticks: int, seconds: float, launches: list[int]) -> None:
    """A match that was left after three minutes, and one whose client was ended by force when the first missiles had just risen."""
    short = War(Recording(Path("war.dcrec"), start_tick=16, ticks=16 + ticks, game_time=seconds), [Deed(16 + tick, "launch", -20.0, 60.0) for tick in launches])
    assert [(scene.title, scene.tick, scene.time) for scene in plan(Chronicle(short, PLACES)) if scene.tick > 16 + ticks or scene.time > seconds] == []


def test_a_city_that_is_hit_at_the_very_end_burns_in_the_last_picture() -> None:
    """The game cannot be asked for a moment after a hit that was not played any more. So the camera is told when and where."""
    late = War(Recording(Path("war.dcrec"), start_tick=16, ticks=3016, game_time=6000.0), [Deed(3010, "hit", 37.6, 55.8, 9e6)])
    burning = scene_of("hit", Chronicle(late, PLACES))
    assert burning.tick == 3015 and {(take.at, take.of, take.lon, take.lat) for take in burning.takes} == {("tick 3015", "", 37.6, 55.8)}


def test_the_first_launch_is_between_the_quiet_minute_and_its_picture_in_a_long_match_too() -> None:
    """A match of an hour at the table has 36,000 ticks, and a survey goes through it in steps of 23."""
    long = War(Recording(Path("war.dcrec"), start_tick=16, ticks=36016, game_time=7000.0), [Deed(20000, "launch", -20.0, 60.0)], step=23)
    ticks = {scene.kind: scene.tick for scene in plan(Chronicle(long, PLACES))}
    assert ticks["quiet"] < 20000 - 11 and ticks["launch"] > 20000 + 11


@pytest.mark.parametrize("step, late", [(4, 0), (23, 9)])
def test_every_picture_waits_as_long_as_the_survey_can_be_wrong(step: int, late: int) -> None:
    """In a match of usual length nothing waits longer than it did. The film has put the warhead for New York beside it, so the game cannot find the moment of this hit by itself."""
    deeds = [*(Deed(20000, "launch", lon, 60.0, by="silo") for lon in (-20.0, -19.0, -18.0)), Deed(21000, "hit", -71.1, 42.3, 7.5e6)]
    long = War(Recording(Path("war.dcrec"), start_tick=16, ticks=36016, game_time=18000.0), deeds, step, Tape([(16, 5.0)]))
    diary = [Event("defcon", 1, 362.0, {"level": 4}), Event("city_hit", 2, 10492.0, {"city": "New York", "deaths": 7500000})]
    ticks = {scene.kind: scene.tick for scene in plan(Chronicle(long, PLACES, SIDES, diary))}
    assert ticks == {**ticks, "quiet": 19996 - late, "launch": 20008 + late, "salvo": 20006 + late, "hit": 21008 + late, "minute": 21003 + late}


def test_the_worst_minute_has_its_first_hit_in_it() -> None:
    """By the diary 13.9 million die at 1966 s. The film says 15.0 million, two seconds later."""
    hits = [(1966.0, "Moscow", 1.39e7), (1987.0, "Moscow", 7e6), (2007.0, "Paris", 5.5e6), (2009.0, "London", 4.8e6), (2168.0, "New York", 8e6)]
    diary = [Event("defcon", 1, 362.0, {"level": 4}), *(Event("city_hit", number, when, {"city": city, "deaths": dead}) for number, (when, city, dead) in enumerate(hits, 2))]
    assert scene_of("minute", Chronicle(war(HITS), PLACES, SIDES, diary)).caption == "Within one minute cities are hit 4 times, and 31.2 million people die."


def test_the_worst_minute_is_shown_where_film_and_diary_agree_about_nothing() -> None:
    """The only hit of the war: the film has it two seconds before the diary, and with more dead."""
    diary = [Event("defcon", 1, 362.0, {"level": 4}), Event("city_hit", 2, 1970.0, {"city": "Moscow", "deaths": 1.39e7})]
    minute = scene_of("minute", Chronicle(war(HITS[:1]), PLACES, SIDES, diary))
    assert (minute.caption, round(minute.lon)) == ("One city is hit, and 13.9 million people die.", 38)


def test_a_single_hit_is_told_in_plain_words() -> None:
    assert scene_of("minute", Chronicle(war(HITS[:1]), PLACES)).caption == "One city is hit, and 15.0 million people die."


def test_the_worst_minute_is_one_that_the_recording_has() -> None:
    """The client was ended by force before the worst came. The diary went on, but of that there is no picture."""
    hits = [(1966.0, "Moscow", 1.5e7), (1987.0, "Moscow", 7e6), (2900.0, "Paris", 3e7)]
    diary = [Event("defcon", 1, 362.0, {"level": 4}), *(Event("city_hit", number, when, {"city": city, "deaths": dead}) for number, (when, city, dead) in enumerate(hits, 2))]
    minute = scene_of("minute", Chronicle(war(HITS[:2]), PLACES, SIDES, diary))
    assert (minute.caption, minute.time) == ("Within one minute cities are hit twice, and 22.0 million people die.", 1987.0)


@pytest.mark.parametrize("what, kind", [("sunk", "fight"), ("launch", "salvo")])
def test_ships_and_submarines_are_at_sea(what: str, kind: str) -> None:
    around_florida = [Deed(950 + number, what, *place, by="sub") for number, place in enumerate([(-84.5, 27.0), (-79.0, 28.0), (-80.0, 24.0)])]
    scene = scene_of(kind, Chronicle(War(Recording(Path("war.dcrec"), start_tick=16, ticks=3016, game_time=6000.0), around_florida), PLACES))
    assert scene.title in ("The fight in the Caribbean Sea", "Submarines fire in the Caribbean Sea") and "Florida" not in scene.caption
