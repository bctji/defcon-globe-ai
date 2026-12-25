"""Was it a nuclear weapon? Whatever is shot down explodes, too, and that kills people and buildings from DEFCON 3 on: `Board.nuclear`.

recorded/data/blasts.json has every hit on a city of twelve matches that killed no more than such an explosion can, 19 of 2,542, with what the game told of the places nearby, and the
three that once set off a dead hand in DEFCON 2: fighters that were shot down over Delhi, Nizhny Novgorod and Voronezh ("perimeter").
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from defcon_ai import geo
from defcon_ai.board import Board, Struck
from defcon_ai.models import City, Event, State, Status, Unit
from defcon_testkit import DATA

CASES = json.loads((DATA / "blasts.json").read_text(encoding="utf-8"))
NAMES = [f"{case['city']['name']} {case['from']}".replace("matches/", "") for case in CASES]
WHAT = {"nuclear": True, "blast": False, "unknown": None}


class Game:
    """Knows its log up to a moment, and one city."""

    def __init__(self, events: list[dict[str, Any]], city: dict[str, Any] | None = None, defcon: int = 1, now: float = 1e9) -> None:
        self.log = [Event.read({"seq": number, **event}) for number, event in enumerate(events, 1)]
        self.cities, self.units = [City(**city)] if city else [], list[Unit]()
        self.defcon, self.now = defcon, now

    def status(self) -> Status:
        return Status(phase="playing", team=0, time=self.now)

    def state(self) -> State:
        return State(time=self.now, defcon=self.defcon, cities=self.cities, units=[Unit(**vars(unit)) for unit in self.units])

    def events(self, since: int, limit: int) -> tuple[list[Event], int]:
        found = [event for event in self.log if event.seq > since and event.time <= self.now][:limit]
        return found, found[-1].seq if found else since

    def measure(self, *_: Any) -> dict[str, Any]:
        return {}


def board_of(game: Game) -> Board:
    board = Board(game)                                 # type: ignore[arg-type]
    board.refresh()
    return board


def hit_of(case: dict[str, Any]) -> Event:
    return next(Event.read(event) for event in case["events"] if event["seq"] == case["hit"])


@pytest.mark.parametrize("case", CASES, ids=NAMES)
def test_what_hit_the_city(case: dict[str, Any]) -> None:
    board, hit = board_of(Game(case["events"], case["city"], case["defcon"])), hit_of(case)
    assert board.nuclear(hit) == WHAT[case["real"]]
    if case["real"] == "blast":
        kill = board.blast(hit)
        assert kill and kill.data["type"] in ("fighter", "bomber", "nuke")
        far = geo.distance(case["city"]["lon"], case["city"]["lat"], kill.data["lon"], kill.data["lat"])
        people = hit.data["deaths"] + hit.data["left"]
        most, least = (people * 0.15 * max(0.0, 1 - max(0.0, place) / 0.6) for place in (far - 0.2, far + 0.2))         # It has flown on since
        assert least - 50_000 <= hit.data["deaths"] <= most + 50_000, "15 in 100 over the middle of the city, nobody 0.6 degrees away"


@pytest.mark.parametrize("case", CASES, ids=NAMES)
def test_whoever_asks_at_once_is_never_told_something_wrong(case: dict[str, Any]) -> None:
    """The kill is told one step later. From DEFCON 1 on nobody can know before."""
    hit = hit_of(case)
    told = board_of(Game(case["events"], case["city"], case["defcon"], now=hit.time)).nuclear(hit)
    assert told == (False if case["defcon"] > 1 else True if hit.data["by"] is not None else None)


def test_whoever_dies_in_masses_dies_of_a_nuclear_weapon() -> None:
    """Also if nobody knows whose it was, and whatever was shot down there at that moment."""
    city = {"id": 100034, "name": "Kyiv", "team": 0, "lon": 30.5, "lat": 50.4}
    wreck = {"event": "destroyed", "time": 2300.0, "data": {"id": 7, "type": "bomber", "team": 1, "lon": 30.5, "lat": 50.4, "by": 0}}
    for deaths, left, nuclear in ((1_600_000, 1_600_000, True), (600_000, 2_600_000, True), (500_000, 2_700_000, False), (100_000, 200_000, True), (100_000, 300_000, False)):
        hit = {"event": "city_hit", "time": 2298.0, "data": {"id": 100034, "city": "Kyiv", "team": 0, "deaths": deaths, "left": left, "by": None}}
        board = board_of(Game([{"event": "defcon", "time": 1800.0, "data": {"level": 1}}, hit, wreck], city))
        assert board.nuclear(board.events[1]) is nuclear, (deaths, left)


def test_before_defcon_1_only_if_somebody_was_heard_launching() -> None:
    """MIRVs and doomsday missiles can fly from the first minute on."""
    city = {"id": 100039, "name": "London", "team": 0, "lon": 0.0, "lat": 51.5}
    hit = {"event": "city_hit", "time": 900.0, "data": {"id": 100039, "city": "London", "team": 0, "deaths": 300_000, "left": 9_600_000, "by": None}}
    level = {"event": "defcon", "time": 720.0, "data": {"level": 3}}
    assert board_of(Game([level, hit], city, defcon=3)).nuclear(Event.read(hit)) is False
    launch = {"event": "launch", "time": 500.0, "data": {"team": 1, "lon": -30.0, "lat": 40.0}}
    assert board_of(Game([launch, level, hit], city, defcon=3)).nuclear(Event.read(hit)) is None
    war = {"event": "defcon", "time": 1800.0, "data": {"level": 1}}
    assert board_of(Game([level, hit, war], city, defcon=1)).nuclear(Event.read(hit)) is False, "what counts is the time of the hit"


# ---------------------------------------------------------------------------------------------------------------------
# Buildings. These events are from the tape "match" and from two other matches


def told(asked: dict[str, Any], *others: dict[str, Any], defcon: int = 1) -> bool | None:
    return board_of(Game(sorted([asked, *others], key=lambda event: event["time"]), defcon=defcon)).nuclear(Event.read(asked))


STATION = {"event": "lost", "time": 1475.5, "data": {"id": 15, "type": "radar", "lon": -18.14, "lat": 63.5, "by": 0}}
FIGHTER = {"event": "destroyed", "time": 1475.5, "data": {"id": 301, "type": "fighter", "team": 1, "lon": -17.03, "lat": 63.49, "by": 0}}
SILO = {"event": "lost", "time": 3270.0, "data": {"id": 2, "type": "silo", "lon": 7.64, "lat": 48.5, "by": 1}}
THEIR_SILO = {"event": "destroyed", "time": 3459.5, "data": {"id": 33, "type": "silo", "team": 1, "lon": -81.39, "lat": 37.67, "by": None}}


def test_a_building_dies_of_what_falls_on_it() -> None:
    """In DEFCON 2 our guns shot down a fighter over our radar station at the Denmark Strait, and the game says that we destroyed the station. The same happened to
    t3, and at DEFCON 1 to a silo of ours that shot down a missile right over itself."""
    assert told(STATION, FIGHTER, defcon=2) is False
    assert told(STATION) is False, "nobody fires at his own"
    assert told({"event": "destroyed", "time": 1532.0, "data": {"id": 43, "type": "radar", "team": 3, "lon": -39.14, "lat": -10.01, "by": 3}}, defcon=2) is False
    missile = {"event": "destroyed", "time": 6124.6, "data": {"id": 759, "type": "nuke", "team": 3, "lon": 7.56, "lat": 48.46, "by": 0}}
    assert told({**SILO, "time": 6124.6, "data": {**SILO["data"], "by": 0}}, missile) is False


def test_a_building_dies_of_a_nuclear_weapon() -> None:
    assert told(SILO) is True
    bomber = {"event": "lost", "time": 3270.0, "data": {"id": 80, "type": "bomber", "lon": 7.8, "lat": 48.5, "by": 1}}
    assert told(SILO, bomber) is False, "t1 has shot down our bomber over it"
    assert told(SILO, {**bomber, "data": {**bomber["data"], "by": None}}) is True, "a nuclear weapon takes along whatever flies there, and the game names nobody for that"


def test_nobody_knows_who_destroyed_a_foreign_silo_unless_it_was_we() -> None:
    assert told(THEIR_SILO) is None
    ours = {"event": "arrived", "time": 3457.5, "data": {"id": 900, "type": "nuke", "lon": -81.4, "lat": 37.7}}
    assert told(THEIR_SILO, ours) is True, "it goes one step after the missile"
    assert told(THEIR_SILO, {**ours, "time": 3400.0}) is None


def test_other_things_are_another_question() -> None:
    assert told({**SILO, "data": {**SILO["data"], "type": "carrier"}}) is None and told({"event": "defcon", "time": 2.0, "data": {"level": 5}}) is None
    assert told({**SILO, "data": {**SILO["data"], "lon": None}}) is None


@pytest.mark.parametrize(("defcon", "wreck", "expected"), [(1, True, Struck(2510.0, 5, 0, nuclear=False)), (1, False, Struck(2510.0, 5, None, nuclear=None)), (2, False, Struck(2510.0, 5, None, nuclear=False))])
def test_a_silo_that_still_stands(defcon: int, wreck: bool, expected: Struck) -> None:
    """Our silo shot down the missile right over itself, and the explosion cost it a fifth of its life."""
    missile = {"event": "destroyed", "time": 2504.0, "data": {"id": 700, "type": "nuke", "team": 1, "lon": 10.1, "lat": 50.0, "by": 0}}
    game = Game([missile] if wreck else [], defcon=defcon, now=2500.0)
    game.units = [Unit(id=5, type="silo", lon=10.0, lat=50.0, life=45, state="defend")]
    board = board_of(game)
    game.now, game.units[0].life = 2510.0, 35
    board.refresh()
    assert board.struck == [expected]
