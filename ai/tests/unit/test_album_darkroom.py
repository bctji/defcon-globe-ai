"""Which scenes of a recorded match are printed, and what their captions say."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Sequence

import pytest
from defcon_testkit.album_stage import HITS, PLACES, SIDES, png, war

from defcon_ai import cinema, darkroom, geo
from defcon_ai.cinema import Deed, Place, Recording, Take, War
from defcon_ai.darkroom import Chronicle, clusters, plan
from defcon_ai.models import Event
from defcon_ai.tape import RecordedTeam, Tape


class Maps:
    def of(self, lon: float, lat: float) -> str:
        return "russia" if lon > 30 and lat > 50 else "europe" if -30 < lon < 30 and lat > 36 else ""


def test_every_war_gets_its_story() -> None:
    scenes = plan(Chronicle(war(HITS), PLACES), 18)
    assert sorted(scene.kind for scene in scenes) == sorted(["peace", "quiet", "launch", "salvo", "salvo", "sky", "arcs", "minute", "end", "fallout", *["hit"] * 6])
    assert [scene.tick for scene in scenes] == sorted(scene.tick for scene in scenes), "the game has to play the match again from its beginning to go back"


def test_each_city_burns_once_and_the_worst_come_first() -> None:
    scenes = [scene for scene in plan(Chronicle(war(HITS), PLACES), 13) if scene.kind == "hit"]
    assert sorted(scene.subject for scene in scenes) == ["Cairo", "Moscow", "New York"]
    moscow = next(scene for scene in scenes if scene.subject == "Moscow")
    assert moscow.takes[0].line().startswith("shot city at hit 1 +0.8 seconds 1 hit 1 speed 0.001 azimuth 0 ")
    assert moscow.caption == "A missile comes down on Moscow, and 15.0 million people die. Another one follows at 00:33:08 (7.0 million dead)."
    cairo = next(scene for scene in scenes if scene.subject == "Cairo")
    assert cairo.takes[0].of == "hit 3", "the game counts hits by how many died, and Moscow's second one is less than Cairo's"


def test_two_cities_side_by_side_are_one_picture() -> None:
    """London burns two seconds after Paris. The camera would see the same."""
    scenes = [scene for scene in plan(Chronicle(war(HITS), PLACES), 30) if scene.kind == "hit"]
    assert sorted(scene.subject for scene in scenes) == ["Cairo", "Madrid", "Moscow", "New York", "Paris", "Tokyo"]
    assert len({(scene.takes[0].camera["distance"], scene.takes[0].camera["elevation"]) for scene in scenes}) == len(darkroom.HEIGHTS), "and the camera does not always stand alike"


def test_the_first_launch() -> None:
    first = next(scene for scene in plan(Chronicle(war(HITS), PLACES), 18) if scene.kind == "launch")
    assert first.caption == f"The first missile of the war comes from a submarine in {cinema.whereabouts(-20.0, 60.0)}." and first.subject == "first"


@pytest.mark.parametrize("by, words", [("silo", "comes from a silo in Sudan"), ("bomber", "comes from a bomber over Sudan"), ("", "rises over Sudan")])
def test_who_fired_first_is_known_and_not_guessed(by: str, words: str) -> None:
    """A bomber over Sudan began the war, and the caption had made a silo of it, because a silo is what stands on land."""
    match = war(HITS)
    match.deeds.insert(0, Deed(920, "launch", 30.0, 15.0, by=by))
    assert next(scene for scene in plan(Chronicle(match, PLACES), 18) if scene.kind == "launch").caption == f"The first missile of the war {words}."


def test_a_salvo_of_bombers_is_none_of_silos() -> None:
    match = war(HITS)
    match.deeds = [deed._replace(by="bomber") if deed.by == "silo" else deed for deed in match.deeds]
    assert [scene.title[:10] for scene in plan(Chronicle(match, PLACES), 18) if scene.kind == "salvo"] == ["Submarines"]


def test_the_diary_counts_the_dead_of_the_worst_minute() -> None:
    """The film camera looks every now and then, and the match stood still in between. Whoever has watched it knows better."""
    hits = [Event("city_hit", n, 1960.0 + n, {"city": "Moscow", "deaths": 1e7}) for n in range(1, 4)] + [Event("city_hit", 9, 2100.0, {"city": "Cairo", "deaths": 5e6})]
    chronicle = Chronicle(war(HITS), PLACES, SIDES, [Event("defcon", 0, 362.0, {"level": 4}), *hits])
    assert chronicle.toll(1960, 2020) == (3, 3e7)
    assert Chronicle(war(HITS), PLACES).toll(1960, 2020) == (4, 1.5e7 + 7e6 + 5.5e6 + 4.8e6)


def test_every_missile_that_a_label_can_count_is_named() -> None:
    """The label in the picture of New York said 11.4 million, and the caption 7.4: a second missile had come down in between."""
    hits = [Event("city_hit", n, when, {"city": "Moscow", "by": 0, "deaths": deaths, "left": left}) for n, (when, deaths, left) in
            enumerate([(1950.0, 1.5e7, 1.6e7), (1958.0, 8e6, 8e6), (1968.0, 4e6, 4e6), (2100.0, 2e6, 2e6)])]
    for number, words in ((1, "A missile of Europe comes down on Moscow, and 15.0 million people die. 16.0 million are left."),
                          (2, "A missile of Europe comes down on Moscow, and 15.0 million people die. Another one follows at 00:32:38 (8.0 million dead). 8.0 million are left."),
                          (4, "A missile of Europe comes down on Moscow, and 15.0 million people die. More follow at 00:32:38 (8.0 million dead) and at 00:32:48 (4.0 million dead). 4.0 million are left.")):
        chronicle = Chronicle(war(HITS), PLACES, SIDES, hits[:number])
        assert chronicle.blow(next(deed for deed, city in chronicle.cities.items() if city == "Moscow")) == words


def test_a_recording_that_nobody_watched_names_every_missile_too() -> None:
    chronicle = Chronicle(war([(1000, "Moscow", 1.5e7), (1006, "Moscow", 7e6), (1100, "Moscow", 4e6)]), PLACES)
    assert chronicle.blow(next(deed for deed in chronicle.cities if deed.value == 1.5e7)) == \
        "A missile comes down on Moscow, and 15.0 million people die. Another one follows at 00:33:00 (7.0 million dead)."


def test_few_scenes_still_have_an_end() -> None:
    assert {"peace", "launch", "end"} <= {scene.kind for scene in plan(Chronicle(war(HITS), PLACES), 8)}


def test_the_rounding_of_the_diary_does_not_hide_a_hit() -> None:
    """The game rounds people to 100,000. Houston lost 2.4 million by the film camera, and 2.3 by the diary."""
    chronicle = Chronicle(war([(1000, "Rome", 2.38e6)]), PLACES, SIDES, [Event("city_hit", 1, 1968.0, {"city": "Rome", "by": 0, "deaths": 2300000, "left": 2700000})])
    assert "A missile of Europe comes down on Rome, and 2.3 million people die." in chronicle.blow(next(iter(chronicle.cities)))


def test_the_diary_knows_when_and_who() -> None:
    """The match stood still for a while, so the recording has more ticks than the time explains. What was seen at the time sets that right."""
    diary = [Event("city_hit", 1, 1950.0, {"city": "Moscow", "team": 1, "by": 0, "deaths": 15000000, "left": 16000000}), Event("city_hit", 2, 2100.0, {"city": "Cairo", "deaths": 7500000, "by": None})]
    chronicle = Chronicle(war(HITS), PLACES, SIDES, diary)
    moscow = next(scene for scene in plan(chronicle, 18) if scene.subject == "Moscow")
    assert moscow.caption == "A missile of Europe comes down on Moscow, and 15.0 million people die. 16.0 million are left."
    assert chronicle.clock.time(1000) == 1950.0
    assert chronicle.blow(next(deed for deed in chronicle.cities if chronicle.cities[deed] == "Cairo")) == "A missile comes down on Cairo, and 7.5 million people die."


def test_ships_are_mourned_by_their_side() -> None:
    sunk = [Deed(400, "sunk", -30.0, 45.0), Deed(410, "sunk", -31.0, 46.0), Deed(1500, "sunk", 150.0, 30.0), Deed(1510, "sunk", -29.0, 45.0)]
    diary = [Event("destroyed", 1, 770.0, {"type": "carrier", "team": 1, "lon": -30.0, "lat": 45.0}), Event("lost", 2, 775.0, {"type": "sub", "team": 0, "lon": -31.0, "lat": 46.0}),
             Event("destroyed", 3, 770.0, {"type": "fighter", "team": 1, "lon": -30.0, "lat": 45.0})]
    fights = [scene for scene in plan(Chronicle(war(HITS, sunk), PLACES, SIDES, diary), 18) if scene.kind == "fight"]
    assert len(fights) == darkroom.FIGHTS
    assert "Russia loses a carrier. Europe loses a sub." in fights[0].caption
    assert "1 ship went down here." in fights[1].caption


def test_the_war_at_sea_is_shown_before_the_missiles() -> None:
    """The largest fight is one of the last hours, with nothing to see but what is left of two fleets."""
    sunk = [Deed(400, "sunk", -30.0, 45.0), Deed(410, "sunk", -31.0, 46.0)] + [Deed(2500 + n, "sunk", 150.0, 30.0) for n in range(6)] + [Deed(2700 + n, "sunk", -29.0, 5.0) for n in range(4)]
    fights = [scene for scene in plan(Chronicle(war(HITS, sunk), PLACES), 18) if scene.kind == "fight"]
    assert [scene.tick for scene in fights] == [410, 2505]


def test_the_living_of_a_match_that_nobody_watched() -> None:
    curve = Chronicle(war(HITS), PLACES, lands=Maps(), holders={0: "europe", 1: "russia"}).curve()        # type: ignore[arg-type]
    alive = {entry["time"]: {side["id"]: side["people"] for side in entry["sides"]} for entry in curve}
    assert alive[0] == alive[1800] == {0: 10 ** 8, 1: 10 ** 8} and alive[2040] == {0: 100000000 - 5500000 - 4800000, 1: 100000000 - 22000000}
    assert max(alive) == 6000 and Chronicle(war(HITS), PLACES, holders={0: "europe"}).curve() == [], "without the maps of the game nobody knows whose they were"


def test_at_the_end_the_game_has_counted_the_dead() -> None:
    """Some die outside the cities that are hit. The head of a finished recording has them all."""
    match = war(HITS)
    match.recording = replace(match.recording, finished=True, teams=[RecordedTeam(0, dead=93_783_477), RecordedTeam(1, dead=99_999_937)])
    curve = Chronicle(match, PLACES, lands=Maps(), holders={0: "europe", 1: "russia"}).curve()          # type: ignore[arg-type]
    assert [side["people"] for side in curve[-1]["sides"]] == [6_216_523, 63] and curve[-2]["sides"][0]["people"] > 8e7


def test_the_diary_names_the_city_of_a_warhead_that_the_film_has_put_beside_it() -> None:
    """Half of New York had died of a warhead that the film noted at Boston, and the album had a burning Boston with more dead than people."""
    match = war([(1000, "New York", 7.5e6)])
    match.deeds = [deed._replace(lon=deed.lon + 2.9, lat=deed.lat + 1.6) if deed.what in ("hit", "impact") else deed for deed in match.deeds]
    match.tape = Tape(speeds=[(match.recording.start_tick, 20.0)])
    boston = Place("Boston", "USA", -71.1, 42.36, 4_700_000, False)
    when = Chronicle(match, PLACES).clock.time(1000)
    diary = [Event("city_hit", 1, when + 2, {"city": "New York", "team": 1, "deaths": 7_500_000, "left": 7e6, "by": 0})]
    scene = next(scene for scene in plan(Chronicle(match, [*PLACES, boston], SIDES, diary), 18) if scene.kind == "hit")
    assert scene.title == "New York burns" and "comes down on New York, and 7.5 million people die." in scene.caption
    assert geo.distance(scene.lon, scene.lat, -74.0, 40.7) < 1 and "lon -7" in scene.takes[0].line(), "and the camera looks at New York"
    assert next(scene for scene in plan(Chronicle(match, [*PLACES, boston], SIDES), 18) if scene.kind == "hit").title == "Boston burns", "without a diary the film is all there is"


def test_the_film_fills_in_what_nobody_has_watched() -> None:
    """The model's own log began at 43 minutes. What was before that is told by the film, and what came later by the log."""
    late = Event("city_hit", 7, 2360.0, {"city": "Tokyo", "team": 1, "deaths": 5000000, "by": 0})
    chronicle = Chronicle(war(HITS), PLACES, SIDES, [late])
    assert [event.data["city"] for event in chronicle.diary] == ["Moscow", "Moscow", "Paris", "London", "New York", "Tokyo"] and chronicle.diary[-1] is late
    assert all(event.data["film"] for event in chronicle.diary[:-1]) and chronicle.toll(1900, 2100) == (4, 1.5e7 + 7e6 + 5.5e6 + 4.8e6)
    seen = [Event("defcon", 1, 362.0, {"level": 4}), late]
    assert Chronicle(war(HITS), PLACES, SIDES, seen).diary == seen, "whoever has watched from the beginning has missed nothing"


def test_the_worst_minute() -> None:
    worst = next(scene for scene in plan(Chronicle(war(HITS), PLACES), 18) if scene.kind == "minute")
    assert "Within one minute cities are hit 4 times, and 32.3 million people die." in worst.caption


def test_a_match_without_a_shot_has_two_pictures() -> None:
    quiet = War(Recording(Path("x"), start_tick=16, ticks=400, game_time=700.0), [Deed(196, "defcon", 0, 0, 4)])
    assert [scene.kind for scene in plan(Chronicle(quiet, PLACES), 18)] == ["peace", "end"]


def test_a_recording_that_ends_before_the_match_does() -> None:
    """Written every half minute, and the client was ended by force. The album must not tell a war that stops in the middle as if that were the end."""
    broken = war(HITS)
    broken.recording.finished = False
    [end] = [scene for scene in plan(Chronicle(broken, PLACES), 18) if scene.kind == "end"]
    assert end.title == "Here the recording ends" and end.caption.endswith("The match was not over yet.")
    broken.recording.finished = True
    [end] = [scene for scene in plan(Chronicle(broken, PLACES), 18) if scene.kind == "end"]
    assert end.title == "What is left" and "not over" not in end.caption


def test_groups_of_deeds() -> None:
    deeds = [Deed(10, "sunk", 0, 0), Deed(12, "sunk", 1, 1), Deed(14, "sunk", 2, 0), Deed(11, "sunk", 90, 0), Deed(500, "sunk", 0, 0)]
    groups = clusters(deeds, 5, 20)
    assert [len(group) for group in groups] == [3, 1, 1] and sum(groups, []) != []
    assert clusters([], 5, 20) == []


def test_the_side_that_shows_most_is_printed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Three positions of the camera: at the empty sea, at a burning city, and at a single ship."""
    looks = {0.0: lambda x, y: (0, 0, 60), 90.0: lambda x, y: (255, 130, 20) if (x // 4 + y // 4) % 3 == 0 else (0, 0, 60), 180.0: lambda x, y: (20, 230, 20) if x < 4 and y < 4 else (0, 0, 60)}
    asked: list[list[Take]] = []

    def film(recording: Path, takes: Sequence[Take], folder: Path, size: tuple[int, int], data: Path) -> list[Path]:
        folder.mkdir(parents=True, exist_ok=True)
        asked.append(list(takes))
        files = []
        for number, take in enumerate(takes):
            files.append(folder / f"{len(asked)}-{number}.png")
            files[-1].write_bytes(png(64, 36, looks[float(take.camera.get("azimuth", 0))]))
        return files

    monkeypatch.setattr(cinema, "film", film)
    takes = [Take("city", "hit 1", camera={"azimuth": float(azimuth)}) for azimuth in (0, 90, 180)]
    scene = darkroom.Scene("hit", "Moscow burns", "", 1000, takes)
    assert darkroom.scout(tmp_path / "war.dcrec", [scene], tmp_path / "proofs", tmp_path) == [takes[1]]
    assert asked[0][0].seconds == darkroom.UNFOLD - 1 and len(asked[0]) == 4, "the first look only waits for the cloud"
