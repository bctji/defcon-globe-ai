"""What the board says about foreign missiles, held against two things: the threat board of the game, and what became of the missiles."""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import fields
from typing import Any, Callable

import pytest

from defcon_ai import geo
from defcon_ai.arsenal import WARHEADS
from defcon_ai.autopilot import Autopilot, Reflexes
from defcon_ai.board import Board, Struck, Track
from defcon_ai.models import Candidate, City, Estimate, Fleet, Impact, Missile, Record, ThreatenedPlace, Threats, Unit, Waypoint
from defcon_ai.toolbox import Toolbox
from defcon_testkit import DATA
from defcon_testkit.threats import Scene

NEWER_GAME = ("war", "lost", "mirv")


@pytest.fixture(autouse=True)
def speeds_as_before(monkeypatch: pytest.MonkeyPatch) -> None:
    """A board sets the speeds of its game."""
    for name in ("NUKE_SPEED", "BOMBER_SPEED", "FIGHTER_SPEED", "SHIP_SPEED", "SUB_SPEED"):
        monkeypatch.setattr(geo, name, getattr(geo, name))


def by_place(tracks: list[Track]) -> dict[int, list[Track]]:
    """Missiles at our cities and buildings. The threat board of the game knows no fleets."""
    places = defaultdict(list)
    for track in tracks:
        if isinstance(track.aim, (City, Unit)):
            places[track.aim.id].append(track)
    return places


# ---------------------------------------------------------------------------------------------------------------------
# The answers of the game


def unknown(kind: type[Record], data: dict[str, Any]) -> set[str]:
    return set(data) - {field.name for field in fields(kind)}


@pytest.mark.parametrize("name", NEWER_GAME)
def test_the_records_have_a_place_for_everything_that_the_game_says(name: str) -> None:
    for frame in Scene(name).frames:
        assert not unknown(Threats, frame["threats"]) and not any(unknown(ThreatenedPlace, place) for place in frame["threats"]["places"])
        for missile in frame["nukes"]:
            assert not unknown(Missile, missile)
            read = Missile.read(missile)
            if missile["estimate"] is None:
                assert read.estimate is None
                continue
            assert read.estimate is not None and not unknown(Estimate, missile["estimate"])
            assert [place.raw for place in read.estimate.places] == missile["estimate"].get("places", [])
            assert not any(unknown(Candidate, place) for place in missile["estimate"].get("places", []))


def test_the_answers_to_impact() -> None:
    answers = [Impact.read(answer) for answer in json.loads((DATA / "threats_impact.json").read_text(encoding="utf-8"))["answers"]]
    assert {answer.estimate.quality if answer.estimate else "ours" for answer in answers} == {"ours", "none", "bearing", "wide", "firm"}
    for answer in answers:
        if answer.estimate and answer.estimate.lon is None:
            assert not answer.path and answer.apogee is None and answer.impact_in is None, "too early to tell, so there is no way ahead either"
            continue
        first, last = answer.path[0], answer.path[-1]
        where = (answer.target["lon"], answer.target["lat"]) if answer.mine else (answer.estimate.lon, answer.estimate.lat)        # type: ignore[union-attr]
        assert (first.eta, last.eta, last.altitude) == (0, answer.impact_in, 0) and (last.lon, last.lat) == where
        assert [point.eta for point in answer.path] == sorted(point.eta for point in answer.path)
        assert answer.apogee and max(point.altitude for point in answer.path) <= answer.apogee + 1
    assert Waypoint.read({"lon": 1, "lat": 2, "altitude": 3, "in": 4}).eta == 4


# ---------------------------------------------------------------------------------------------------------------------
# A game with a threat board


@pytest.mark.parametrize("name", NEWER_GAME)
def test_the_board_says_what_the_threat_board_says(name: str) -> None:
    """The same places, as many missiles, the same time to the first one, and the same doubt. Also when the game has dropped a missile from `nukes`
    because our radar lost it a while ago: its threat board goes on counting it."""
    scene = Scene(name)
    for frame in scene.looks():
        shown, ours = {place["id"]: place for place in frame["threats"]["places"]}, by_place(scene.board.incoming())
        assert {id: len(group) for id, group in ours.items()} == {id: place["missiles"] for id, place in shown.items()}
        assert sum(map(len, ours.values())) == frame["threats"]["inbound"]
        for id, group in ours.items():
            assert (group[0].impact_at or 0) - frame["time"] == pytest.approx(shown[id]["impact_in"], abs=0.11)
            assert group[0].error == pytest.approx(shown[id]["impact_error"], abs=0.11)
            assert any(track.certain for track in group) is shown[id]["certain"]


def test_missiles_that_the_radar_has_lost_stay_on_the_board() -> None:
    scene, remembered = Scene("lost"), 0
    for frame in scene.looks():
        listed = {missile["id"] for missile in frame["nukes"]}
        lost = [track for track in scene.board.incoming() if track.id not in listed]
        assert all(not track.visible and (track.impact_at or 0) > frame["time"] for track in lost)
        remembered += len(lost)
    assert remembered > 3


@pytest.mark.parametrize(("name", "silent"), [("war", False), ("lost", False), ("war", True), ("before_the_board", False)])
def test_what_is_certain_is_true(name: str, silent: bool) -> None:
    """Held against what became of the missiles. Those that fly to a ruin are left out: for the game a neighbour can be the only thing that still stands near
    there, and then it calls that certain."""
    scene, right = Scene(name, silent), 0
    for frame in scene.looks():
        for track in scene.board.incoming():
            fate = scene.truth.get(track.id)
            if track.certain and track.aim and fate and fate["target"] in scene.standing:
                assert track.aim.id == fate["target"], f"missile {track.id} at {frame['time']}"
                assert track.impact_at == pytest.approx(fate["time"], abs=(track.error or 5.0) + 2.0)
                right += 1
    assert right > 10


@pytest.mark.parametrize("silent", [False, True])
def test_a_target_that_is_gone_is_not_named_any_more(silent: bool) -> None:
    scene = Scene("war", silent)
    board = scene.look_at()
    track = next(track for track in board.incoming() if isinstance(track.aim, Unit))
    assert track.aim and track.may_hit_us
    scene.frame["units"] = [unit for unit in scene.frame["units"] if unit["id"] != track.aim.id]
    scene.frame["time"] += 2
    board.refresh()
    assert board.tracks[track.id].aim is None and not board.tracks[track.id].may_hit_us


@pytest.mark.parametrize("name", ["war", "lost"])
def test_what_lies_on_the_course(name: str) -> None:
    """The course is known a minute before the first estimate. It is enough to tell which missiles can hit something of ours at all."""
    scene, told = Scene(name), 0
    for _ in scene.looks():
        for track in scene.board.incoming():
            fate = scene.truth.get(track.id)
            if track.impact is None and track.on_course is not None and fate and fate["target"] is not None:
                if fate["target"] in scene.standing:
                    assert fate["target"] in {place.id for place in track.on_course} and track.may_hit_us
                    told += 1
                assert len(track.on_course) < 9, "of 42 places"
    assert told > 3


def test_the_course_of_a_missile_that_we_have_lost_is_not_to_be_trusted() -> None:
    """The game moves it on along its way, but gives the heading of the last sighting, which can be degrees off by then. A board that is made now has not
    seen it before, so for all we know it may be for us. A board that knew it keeps what it knew."""
    scene = Scene("war")
    old = scene.look_at()
    track = next(track for track in old.incoming() if track.impact is None and track.on_course and track.visible)
    next(missile for missile in scene.frame["nukes"] if missile["id"] == track.id)["visible"] = False
    scene.frame["time"] += 2
    old.refresh()
    assert not old.tracks[track.id].visible and old.tracks[track.id].on_course == track.on_course
    new = Board(scene)                              # type: ignore[arg-type]
    new.refresh()
    assert new.tracks[track.id].on_course is None and new.tracks[track.id].may_hit_us


def test_a_track_is_only_as_sure_as_the_game() -> None:
    """Positions and heights are exact, so we could work out the target of every missile after two looks. People at the threat board cannot, and a player in
    this seat is to know what a person in this seat knows."""
    scene = Scene("war")
    for frame in scene.looks():
        quality = {missile["id"]: missile["estimate"]["quality"] for missile in frame["nukes"] if not missile["mine"]}
        for track in scene.board.incoming():
            assert (track.impact is None) == (quality.get(track.id, "wide") in ("none", "bearing"))
            assert not track.sightings and not track.estimates
            if quality.get(track.id) == "none":
                assert track.heading is None and track.on_course is None

    for frame in scene.frames:                      # Even if the game said nothing about single missiles, it has a threat board
        for missile in frame["nukes"]:
            missile["estimate"] = None
    scene.board = Board(scene)                      # type: ignore[arg-type]
    for _ in scene.looks():
        assert all(track.impact is None for track in scene.board.incoming())


# ---------------------------------------------------------------------------------------------------------------------
# Hits that no event tells


def test_whose_missile_hit_a_building_that_still_stands() -> None:
    scene, seen = Scene("struck"), []
    for _ in scene.looks():
        seen.append(list(scene.board.struck))
    airbase, silo = Struck(5230, 28, by=1), Struck(5350, 6, by=1)
    assert seen == [[], [airbase], [airbase], [airbase, silo]]
    assert {scene.truth[id]["target"] for id in (1130, 1133)} == {28, 6}
    assert not [event for event in scene.board.events if event.event == "lost"]


def struck(change: Callable[[dict[str, Any], Board], object]) -> list[Struck]:
    """What the board makes of the second look at the airbase, if something else had happened between the two."""
    scene = Scene("struck")
    scene.frame = scene.frames[0]
    scene.board.refresh()
    scene.frame = scene.frames[1]
    change(scene.frame, scene.board)
    scene.board.refresh()
    return scene.board.struck


def test_nobody_is_blamed_for_a_hit_without_proof() -> None:
    def two_at_once(frame: dict[str, Any], board: Board) -> None:
        airbase, other = board.unit(28), board.tracks[1132]
        assert airbase
        other.impact, other.impact_at, other.visible = (airbase.lon, airbase.lat), 5228.0, True
        frame["nukes"] = [missile for missile in frame["nukes"] if missile["id"] != 1132]

    assert struck(two_at_once) == [Struck(5230, 28, None)], "two teams, and only one hit is certain"
    assert struck(lambda frame, board: board.tracks.pop(1130)) == [Struck(5230, 28, None, nuclear=None)], "our radar had not seen it"
    assert struck(lambda frame, board: setattr(board.tracks[1130], "impact_at", 5260.0)) == [Struck(5230, 28, None, nuclear=None)], "that one was shot down on its way"
    assert struck(lambda frame, board: next(unit for unit in frame["units"] if unit["id"] == 28).update(life=18)) == [], "it was shot down just before it hit"


def test_the_next_match_begins_unharmed() -> None:
    """The game gives the numbers of our buildings to others then, and those have less life from the start."""
    scene = Scene("struck")
    scene.look_at()
    scene.data["events"].append({"event": "phase", "seq": 99999, "time": 0.0, "data": {"phase": "idle"}})
    next(unit for unit in scene.frame["units"] if unit["id"] == 27)["life"] = 1
    scene.board.refresh()
    assert scene.board.struck == []


# ---------------------------------------------------------------------------------------------------------------------
# MIRVs, allies, fleets


@pytest.fixture
def scene() -> Scene:
    return Scene("mirv")


def test_a_mirv_before_and_after_it_splits(scene: Scene) -> None:
    board = scene.look_at(1831)
    london, casablanca = sorted(board.incoming(), key=lambda track: track.id)
    assert london.mirv and casablanca.mirv and london.impact is None
    assert london.may_hit_us and casablanca.may_hit_us, "where a MIRV goes nobody knows before it has split, not even if its course touches nothing of ours"
    assert london.on_course and not casablanca.on_course

    board = scene.look_at(1871)                     # Casablanca's has just split, London's has not
    london = board.tracks[london.id]
    assert london.mirv and london.aim and isinstance(london.aim, City) and london.aim.name == "London"
    assert london.splits_at == pytest.approx(1893, abs=8) and (london.impact_at or 0) > (london.splits_at or 0)
    assert not board.tracks[casablanca.id].mirv
    assert len(board.tracks) == WARHEADS + 1

    board = scene.look_at(1952)
    assert not any(track.mirv for track in board.incoming())


@pytest.mark.parametrize(("target", "before", "after", "count", "unseen"), [("London", 1902.5, 1952.5, 9, {"Glasgow"}), ("Casablanca", 1861, 1871, 7, set())])
def test_our_cities_that_a_mirv_will_hit_are_known_before_it_splits(scene: Scene, target: str, before: float, after: float, count: int, unseen: set[str]) -> None:
    """Also from one whose own target is a city of our ally. `unseen`: where one came down that was not on our radar when we looked again."""
    board = scene.look_at(before)
    track = next(track for track in board.incoming() if track.mirv and track.likeliest and track.likeliest.name == target)
    told = {city.name for city in track.falls_on}
    assert track.may_hit_us and len(track.falls_on) == count and (track.aim is None) == (target == "Casablanca")
    assert track.warheads == count + (track.aim is not None)

    known = {missile["id"] for frame in scene.frames if frame["time"] <= before for missile in frame["nukes"]}
    warheads = [missile["id"] for frame in scene.frames if frame["time"] == after for missile in frame["nukes"] if missile["id"] not in known]
    targets = {city.name for city in board.my_cities() for id in warheads if scene.truth[id]["target"] == city.id}
    assert told == targets | unseen


def test_a_mirv_that_comes_down_far_away_brings_us_nothing(scene: Scene) -> None:
    scene.board.refresh()
    track = Track(1, 1, visible=False, mirv=True, impact=(18.4, -33.9), impact_at=5000.0)       # Cape Town
    scene.board.tracks[1] = track                   # Out of sight, so the board goes on with what it knew
    scene.board.refresh()
    assert not track.falls_on and not track.may_hit_us and track.warheads == 0


def test_nobody_fires_at_his_own_alliance(scene: Scene) -> None:
    """We are allied with t2 here. If t2 were with the attacker, nothing would fall on its cities, and more on ours."""
    board = scene.look_at(1861)
    casablanca = next(track for track in board.incoming() if track.mirv and track.likeliest)
    few = len(casablanca.falls_on)
    next(team for team in scene.data["always"]["teams"] if team["id"] == 2)["alliance"] = next(team for team in scene.data["always"]["teams"] if team["id"] == 1)["alliance"]
    board.refresh()
    assert len(board.tracks[casablanca.id].falls_on) == WARHEADS - 1 > few


def test_missiles_of_an_ally_are_none_of_our_business(scene: Scene) -> None:
    allied: set[int] = set()
    for frame in scene.looks():
        allied |= {missile["id"] for missile in frame["nukes"] if missile["team"] == 2}
        assert not allied & set(scene.board.tracks)
    assert allied


def test_a_missile_at_our_ally(scene: Scene) -> None:
    board = scene.look_at(2102)
    algiers = next(track for track in board.incoming() if track.aim is None)
    assert algiers.other and algiers.other.name == "Algiers" and algiers.other.team == 2 and algiers.certain
    assert not algiers.may_hit_us


def test_a_missile_at_our_fleet(scene: Scene) -> None:
    """The threat board knows only cities and buildings, but whoever sees the globe sees his ships next to the place."""
    board = scene.look_at(2102)
    first = board.incoming()[0]
    assert isinstance(first.aim, Fleet) and first.aim.id == 4 and not first.certain and first.may_hit_us
    assert first.id not in {place["id"] for place in scene.frame["threats"]["places"]}
    for unit in scene.frame["units"]:               # The fleet sails away
        unit["lon"] -= 9.0 if "fleet" in unit else 0.0
    board.refresh()
    assert board.tracks[first.id].aim is None and not board.tracks[first.id].may_hit_us


# ---------------------------------------------------------------------------------------------------------------------
# A game from before the threat board


def test_an_older_game_is_worked_out_here() -> None:
    """With the speed that this game gives: its missiles are half as fast again as those of today."""
    scene = Scene("before_the_board")
    tracks = scene.look_at().incoming()
    assert geo.NUKE_SPEED == 0.3
    known = [track for track in tracks if track.impact is not None]
    assert len(known) >= 0.8 * len(tracks) and all(track.error is None and not track.mirv for track in tracks)
    at_ours = [track for track in known if track.id in scene.truth and scene.truth[track.id]["target"] in scene.standing]
    assert len(at_ours) >= 3
    for track in at_ours:
        assert track.aim and track.aim.id == scene.truth[track.id]["target"]
        assert track.impact_at == pytest.approx(scene.truth[track.id]["time"], abs=7.0)


def test_both_ways_lead_to_the_same_places() -> None:
    """The same minute of the same match, once as the game tells it and once worked out here, because the newer fields are missing."""
    told, own = Scene("war").look_at(), Scene("war", silent=True).look_at()
    assert own.state.threats is None and any(track.estimates for track in own.incoming()) and not any(track.estimates for track in told.incoming())
    same = [(track, own.tracks[track.id]) for track in told.incoming() if track.certain and track.aim]
    assert len(same) > 5
    for track, other in same:
        assert track.aim and other.aim and other.aim.id == track.aim.id
        assert other.impact_at == pytest.approx(track.impact_at, abs=(track.error or 0) + 4)


# ---------------------------------------------------------------------------------------------------------------------
# What the autopilot makes of it


def autopilot(board: Board) -> tuple[Reflexes, Autopilot]:
    toolbox = Toolbox(board)
    return Reflexes(toolbox), Autopilot(toolbox)


@pytest.mark.parametrize("silent", [False, True])
def test_under_attack(silent: bool) -> None:
    board = Scene("war", silent).look_at()
    reflexes, pilot = autopilot(board)
    board.launches.clear()
    assert reflexes.under_attack() and pilot._much_incoming()
    board.tracks = {id: track for id, track in board.tracks.items() if not track.may_hit_us}
    assert board.tracks and not reflexes.under_attack() and not pilot._much_incoming(), "a war among the others is no attack on us"


def test_a_launch_counts_for_as_long_as_a_missile_from_there_can_take() -> None:
    scene = Scene("war")
    board = scene.look_at(2780)
    reflexes, _ = autopilot(board)
    launch = board.launches[-1]
    board.tracks.clear()
    board.launches.clear()
    board.launches.append(launch)
    first, last = board.arrival(launch)
    assert launch.time < first < last
    board.state.time = last - 1
    assert reflexes.under_attack()
    board.state.time = last + 1
    assert not reflexes.under_attack()


def test_one_mirv_is_much() -> None:
    board = Scene("mirv").look_at(1822)
    _, pilot = autopilot(board)
    assert len(board.tracks) == 2 and pilot._much_incoming()


def test_nothing_in_the_air() -> None:
    scene = Scene("war")
    for frame in scene.frames:
        frame["nukes"], frame["threats"] = [], {"inbound": 0, "unresolved": 0, "first_impact_in": None, "places": []}
    for _ in scene.looks():
        assert scene.board.incoming() == [] and scene.board.state.threats is not None and not scene.board.state.threats.places
