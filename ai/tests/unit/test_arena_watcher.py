"""The arena keeps account of a match with the answers of the agent API alone. Here they are written by hand, as short as they can be."""

from __future__ import annotations

from typing import Any

import pytest

from defcon_ai.arena import Pilot, Seat, Watcher

LONDON, PARIS, MOSCOW = 100001, 100002, 100003


def status(phase: str = "playing") -> dict[str, Any]:
    return {"phase": phase, "team": 0, "winner": None, "draw": False}


def unit(id: int, type: str, state: str = "defend", lon: float = 0.0, lat: float = 50.0, **more: Any) -> dict[str, Any]:
    return {"id": id, "type": type, "state": state, "lon": lon, "lat": lat, "nukes": 20 if type == "silo" else 10, "switching_in": 0, **more}


def state(time: float, units: list[dict[str, Any]] | None = None, nukes: list[dict[str, Any]] | None = None, defcon: int = 1, **stock: int) -> dict[str, Any]:
    return {
        "time": time, "defcon": defcon, "me": {"nukes": {"silo": 0, "sub": 0, "airbase": 0, "carrier": 0, "bomber": 0, **stock}}, "units": units or [], "nukes": nukes or [],
        "teams": [{"id": 1, "name": "Player 1", "territories": ["russia"], "score": 5, "population": 90_000_000, "kills": 3_000_000, "deaths": 10_000_000, "nukes": None},
                  {"id": 0, "name": "autopilot", "territories": ["europe"], "score": 17, "population": 97_000_000, "kills": 10_000_000, "deaths": 3_000_000, "nukes": 4}],
        "cities": [{"id": LONDON, "lon": 0.0, "lat": 51.5}, {"id": PARIS, "lon": 2.3, "lat": 48.9}, {"id": MOSCOW, "lon": 37.6, "lat": 55.8}],
    }


def missile(id: int, lon: float, target: int | None = MOSCOW, type: str | None = "city", mine: bool = True) -> dict[str, Any]:
    return {"id": id, "mine": mine, "lon": lon, "lat": 50.0, "target": {"id": target, "type": type} if type else None}


def event(seq: int, kind: str, time: float = 1900.0, **data: Any) -> dict[str, Any]:
    return {"seq": seq, "event": kind, "time": time, "data": data}


@pytest.fixture
def watcher() -> Watcher:
    return Watcher()


def test_missiles_are_followed_from_the_launcher_to_their_end(watcher: Watcher) -> None:
    units = [unit(1, "silo", "launch", lon=0.0), unit(2, "sub", "launch", lon=20.0), unit(3, "radar", lon=1.5)]
    watcher.look(status(), state(1800, units, silo=20, sub=10), [])
    watcher.look(status(), state(1810, units, [missile(50, 1.4), missile(51, 21.0, 77, "silo"), missile(52, 0.8), missile(9, 3.0, mine=False)], silo=18, sub=9), [])
    watcher.look(status(), state(1820, units, [missile(52, 3.0)], silo=18, sub=9), [event(1, "lost", id=50, type="nuke", by=1), event(2, "arrived", id=51, type="nuke")])
    report = watcher.report()
    assert report["stock"] == {"silo": 20, "sub": 10, "airbase": 0, "carrier": 0, "bomber": 0}
    assert report["fired"] == {"silo": 2, "sub": 1}
    assert (report["shot_down"], report["came_down"], report["in_the_air"]) == (1, {"silo": 1}, 1)
    assert (report["first_shot"], report["last_shot"]) == (1810, 1810)
    assert report["wrecked"] == {"silo": 0, "sub": 0}


def test_missiles_that_split_and_those_from_silos_in_doomsday(watcher: Watcher) -> None:
    """Both come from a stock of their own that the game leaves out of its count of missiles."""
    units = [unit(1, "silo", "doomsday"), unit(2, "sub", "mirv", lon=20.0)]
    details = [{"states": [{"name": "launch", "left": 20}, {"name": "doomsday", "left": 10}]}, {"states": [{"name": "launch", "left": 10}, {"name": "mirv", "left": 10}]}, {}]
    watcher.look(status(), state(1800, units, silo=20, sub=10), [])
    watcher.count_extra(details)
    watcher.look(status(), state(1810, units, [missile(50, 1.0), missile(51, 21.0) | {"mirv": True, "altitude": 7000}], silo=20, sub=10), [])
    warheads = [missile(id, 25.0) | {"mirv": False, "altitude": 900_000, "fraction": 0.02} for id in range(60, 69)]
    watcher.look(status(), state(2000, units, [missile(51, 25.0) | {"altitude": 900_000, "fraction": 0.6}, *warheads], silo=20, sub=10), [event(1, "arrived", id=50, type="nuke")])
    watcher.count_extra([{"states": [{"name": "doomsday", "left": 9}]}, {"states": [{"name": "mirv", "left": 4}]}])
    report = watcher.report()
    assert report["fired"] == {"doomsday": 1, "mirv": 1, "split": 9}
    assert report["stock"] == {"silo": 20, "sub": 10, "airbase": 0, "carrier": 0, "bomber": 0, "doomsday": 10, "mirv": 10}
    assert (report["left"]["doomsday"], report["left"]["mirv"]) == (9, 4)
    assert report["wrecked"] == {"silo": 0, "sub": 0, "doomsday": 0, "mirv": 5}


def test_missiles_that_are_lost_with_what_carried_them(watcher: Watcher) -> None:
    watcher.look(status(), state(1800, silo=120, sub=120), [])
    watcher.look(status(), state(1900, nukes=[missile(50, 1.0)], units=[unit(1, "silo")], silo=59, sub=110), [])
    assert watcher.report()["wrecked"] == {"silo": 60, "sub": 10}


def test_a_silo_that_is_lost_counts_as_it_was_before(watcher: Watcher) -> None:
    watcher.look(status(), state(1800, [unit(1, "silo", "launch", nukes=7), unit(2, "radar")]), [])
    watcher.look(status(), state(1810), [event(1, "lost", 1808.0, id=1, type="silo", by=1), event(2, "lost", 1808.0, id=2, type="radar", by=1)])
    report = watcher.report()
    assert report["silos_lost"] == [{"time": 1808.0, "state": "launch", "missiles": 7}]
    assert report["lost_units"] == {"silo": 1, "radar": 1}


def test_our_dead_are_counted_by_how_many_silos_defended_them(watcher: Watcher) -> None:
    units = [unit(1, "silo"), unit(2, "silo", lon=5.0), unit(3, "silo", "launch"), unit(4, "silo", switching_in=100), unit(5, "silo", lon=90.0)]
    hits = [event(1, "city_hit", id=LONDON, team=0, by=1, deaths=4_000_000), event(2, "city_hit", id=PARIS, team=0, by=None, deaths=1_500_000),
            event(3, "city_hit", id=MOSCOW, team=1, by=0, deaths=5_000_000)]
    watcher.look(status(), state(1900, units), hits)
    watcher.look(status(), state(1910), [event(5, "city_hit", 1908.0, id=LONDON, team=0, by=1, deaths=2_000_000)])
    report = watcher.report()
    assert report["dead_by_cover"] == {"0": 2.0, "2": 5.5}
    assert (report["city_hits"], report["city_hits_taken"], report["first_hit_taken"]) == (1, 3, 1900.0)


def test_missiles_on_empty_cities_are_noticed(watcher: Watcher) -> None:
    watcher.look(status(), state(1800, nukes=[missile(50, 1.0), missile(51, 1.0), missile(52, 1.0, 77, "silo")]), [])
    watcher.look(status(), state(1900), [
        event(1, "arrived", 1890.0, id=50, type="nuke"), event(2, "city_hit", 1890.0, id=MOSCOW, team=1, by=0, deaths=900_000),
        event(3, "arrived", 1892.0, id=51, type="nuke"), event(4, "city_hit", 1892.0, id=MOSCOW, team=1, by=0, deaths=20_000), event(5, "arrived", 1894.0, id=52, type="nuke")])
    report = watcher.report()
    assert (report["city_hits"], report["hits_on_nobody"], report["came_down"]) == (1, 1, {"city": 2, "silo": 1})


def test_what_we_did_and_what_we_destroyed(watcher: Watcher) -> None:
    watcher.look(status(), state(700, [unit(8, "fighter"), unit(9, "bomber")], defcon=3), [event(1, "placed", 60.0, id=1, type="silo"), event(2, "placed", 61.0, id=2, type="silo")])
    watcher.look(status(), state(710, [unit(9, "bomber"), unit(10, "bomber")], defcon=3), [event(3, "destroyed", id=70, type="sub", team=1, by=0), event(4, "destroyed", id=71, type="sub", team=1, by=2)])
    report = watcher.report()
    assert report["placed"] == {"silo": 2}
    assert report["flown"] == {"fighter": 1, "bomber": 2}
    assert report["destroyed"] == {"sub": 1}
    assert watcher.defcon1 is None and watcher.timeline == []


def test_the_timeline_has_a_line_every_two_minutes(watcher: Watcher) -> None:
    for time in range(1790, 2100, 10):
        watcher.look(status(), state(time, defcon=1 if time >= 1800 else 2, silo=5, sub=6, carrier=7), [])
    assert [line["time"] for line in watcher.timeline] == [1800, 1920, 2040]
    assert watcher.timeline[0] == {"time": 1800, "score": [17, 5], "alive": [97.0, 90.0], "missiles": 11}
    assert watcher.defcon1 == 1800


def test_the_end_is_what_the_game_says(watcher: Watcher) -> None:
    watcher.look(status(), state(5800), [event(1, "victory_timer", 3100.0, seconds=2700)])
    assert not watcher.over
    watcher.look(status("finished"), state(5826), [event(2, "finished", 5826.0, winner=0, draw=False, scores={"0": 18, "1": 4})])
    assert watcher.over and watcher.victory_timer == 3100.0
    first, second = watcher.teams()
    assert (first["team"], first["score"], first["alive"], first["killed"], first["lost"], first["territory"], first["nukes"]) == (0, 18, 97.0, 10.0, 3.0, "europe", 4)
    assert (second["team"], second["score"]) == (1, 4)


def test_a_pilot_that_leaves_at_the_end_does_not_take_the_result_with_it(watcher: Watcher) -> None:
    watcher.look(status(), state(5820), [])
    watcher.look({"phase": "idle", "team": None}, None, [event(9, "finished", 5826.0, winner=0, draw=False, scores={"0": 18, "1": 4})])
    assert watcher.over and watcher.me == 0
    assert [team["score"] for team in watcher.teams()] == [18, 4]


def test_events_are_asked_for_once(watcher: Watcher) -> None:
    watcher.look(status(), state(100), [event(3, "placed", type="silo"), event(4, "placed", type="silo")])
    assert watcher.last_seq == 4


def test_a_match_that_never_began(watcher: Watcher) -> None:
    assert (watcher.me, watcher.time, watcher.over, watcher.teams()) == (-1, 0.0, False, [])
    assert watcher.report()["first_shot"] is None


class Playing:
    """A game client in the middle of a match."""

    def __init__(self) -> None:
        self.time, self.mirvs = 1790.0, 10

    def request(self, method: str, params: dict[str, Any] | None = None) -> Any:
        sub = unit(1, "sub")
        return {"status": status(), "state": state(self.time, [sub], defcon=1 if self.time >= 1800 else 2, sub=10), "events": {"events": []},
                "unit": {**sub, "states": [{"name": "launch", "left": 10}, {"name": "mirv", "left": self.mirvs}]}}[method]


def test_a_match_that_is_stopped_is_counted_as_it_stands() -> None:
    """The stocks that the game leaves out of its totals are asked for one unit at a time, so only when the shooting begins and at the end. A time limit is an end, too."""
    seat, game = Seat(Pilot("me", "idle"), "europe", ""), Playing()
    seat.game = game                                        # type: ignore[assignment]
    seat.look()
    game.time = 1801.0
    seat.look()
    assert seat.watcher.report()["left"]["mirv"] == 10
    game.time, game.mirvs = 9000.0, 3
    seat.look()
    assert seat.watcher.report()["left"]["mirv"] == 10, "not at every look"
    seat.look(last=True)
    report = seat.watcher.report()
    assert report["left"]["mirv"] == 3 and report["stock"]["mirv"] == 10


def test_the_explosion_of_what_was_shot_down_is_no_hit(watcher: Watcher) -> None:
    """In 3 of 12 recorded matches the first dead of the war were killed by a fighter that fell on their city, ten minutes before DEFCON 1."""
    watcher.look(status(), state(1800, defcon=2), [event(1, "city_hit", 1224.0, id=LONDON, team=0, by=None, deaths=100_000, left=8_300_000)])
    watcher.look(status(), state(1900), [event(2, "city_hit", 1890.0, id=PARIS, team=0, by=None, deaths=4_000_000, left=4_300_000),
                                         event(3, "city_hit", 1895.0, id=LONDON, team=0, by=1, deaths=900_000, left=7_400_000)])
    report = watcher.report()
    assert (report["city_hits_taken"], report["first_hit_taken"]) == (2, 1890.0)
