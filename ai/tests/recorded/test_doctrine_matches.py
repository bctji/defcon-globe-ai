"""A whole recorded match under one set of standing orders, and then under another: the same board, moment by moment, and other orders for the units.

The world accepts every order (`World`, obliging), but the match goes on as it was recorded. So this shows what the autopilot wants at every stage, and
not what would have come of it: that is what the arena is for. Single orders at one moment are in test_orders_in_force.py.
"""

from __future__ import annotations

import functools
from collections import Counter
from dataclasses import dataclass
from typing import Any

import pytest

from defcon_ai import habits, toolbox
from defcon_ai.autopilot import Autopilot
from defcon_ai.board import Board
from defcon_ai.doctrine import DEAD_HAND_AFTER, Doctrine
from defcon_ai.toolbox import NUCLEAR_STATES, Toolbox
from defcon_testkit.golden import check_golden
from defcon_testkit.tape import tape
from defcon_testkit.world import Clock, RecordedClient, World

BOTH = ["match", "russia"]


@dataclass(frozen=True)
class Shot:
    """An order to fire a nuclear missile."""

    moment: str
    type: str           # What fires: silo, sub, airbase or carrier
    state: str          # In which state: launch, mirv, doomsday, or bombers
    team: int           # At whom
    target: int | None  # None: at a place where one of his silos probably stands, although nobody has seen it


class Played:
    """What the autopilot ordered from the first moment of a match to the last. `later`: new standing orders at some of the moments."""

    def __init__(self, name: str, later: dict[str, dict[str, Any]] | None = None, **orders: Any) -> None:
        self.shots: list[Shot] = []
        self.said: dict[str, list[str]] = {}
        self.scouts = 0
        self.others = 0                                             # Orders that have nothing to do with firing
        self.places: list[tuple[str, float, float]] = []            # What was placed, and where
        moments = [moment for moment in tape(name).moments if moment not in ("idle", "lobby", "second_match")]
        client = RecordedClient(World.at(name, moments[0], obliging=True))
        self.board = Board(client)
        pilot = Autopilot(Toolbox(self.board), seed=1, doctrine=Doctrine().changed(orders))
        for moment in moments:
            world = World.at(name, moment, obliging=True).put_to_sea()
            client.go_to(world)
            self.board.refresh()
            if later and moment in later:
                pilot.doctrine = pilot.doctrine.changed(later[moment])
            self.said[moment] = pilot.step()
            for method, params in world.orders():
                for order in params["orders"] if method == "batch" else [{"method": method, "params": params}]:
                    self._note(moment, order["method"], order["params"])

    def _note(self, moment: str, method: str, params: dict[str, Any]) -> None:
        if method == "place":
            self.places.append((params["type"], params["lon"], params["lat"]))
        unit = self.board.unit(params.get("id", -1))
        if method != "attack" or unit is None:
            self.others += 1
            return
        if "target" not in params and unit.type not in ("silo", "sub"):
            self.scouts += 1
            return
        aim: Any = None
        if "target" in params:
            aim = self.board.city(params["target"]) or self.board.enemy(params["target"])
        else:
            aim = next((team for team in self.board.enemies() for land in team.territories for _, *place, _ in habits.silos(land) if place == [params["lon"], params["lat"]]), None) or \
                next((city for city in self.board.state.cities if (city.lon, city.lat) == (params["lon"], params["lat"])), None)       # Nobody is left there, so the game wants the position
        assert aim is not None, "whoever is shot at is on the board"
        self.shots.append(Shot(moment, unit.type, str(unit.state), int(getattr(aim, "team", aim.id)), params.get("target")))

    def at(self, moment: str) -> list[Shot]:
        return [shot for shot in self.shots if shot.moment == moment]


@pytest.fixture(autouse=True)
def _nobody_waits(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(toolbox, "time", Clock())


@functools.cache
def usual(name: str) -> Played:
    """The match without any orders. Several tests compare with it."""
    return Played(name)


@pytest.mark.parametrize("name", BOTH)
def test_without_orders_it_fights(name: str) -> None:
    """What the tests below take away or change has to be there first."""
    shots = usual(name).shots
    assert len(shots) > 50 and {shot.team for shot in shots} == {1, 2} and usual(name).others > 0
    assert {(shot.type, shot.state) for shot in shots} <= {("sub", "launch"), ("sub", "mirv"), ("silo", "launch"), ("silo", "doomsday"), ("airbase", "bombers"), ("carrier", "bombers")}
    assert all(shot.moment.startswith("defcon1") or shot.moment == "victory_timer" for shot in shots), "nothing before DEFCON 1"


@pytest.mark.parametrize("name", BOTH)
def test_hold_fires_nothing_in_the_whole_match(name: str) -> None:
    held = Played(name, release="hold")
    assert held.shots == []
    assert held.others > 0, "it plays on otherwise"


@pytest.mark.parametrize("name", BOTH)
@pytest.mark.parametrize("spared, other", [("t1", 2), ("t2", 1)])
def test_who_is_spared_is_never_aimed_at(name: str, spared: str, other: int) -> None:
    assert {shot.team for shot in Played(name, spare=[spared]).shots} == {other}


@pytest.mark.parametrize("name", BOTH)
@pytest.mark.parametrize("first", [1, 2])
def test_who_comes_first_is_hit_first(name: str, first: int) -> None:
    """In the first strike, magazine by magazine: nobody else before the one who was named has had all that is worth it."""
    played = Played(name, first=[f"t{first}"], bombers="stay")
    strike = played.at(played.shots[0].moment)
    for magazine in {(shot.type, shot.state) for shot in strike}:
        teams = [shot.team == first for shot in strike if (shot.type, shot.state) == magazine]
        assert teams == sorted(teams, reverse=True), magazine
    assert strike[0].team == first


@pytest.mark.parametrize("name", BOTH)
def test_magazines_that_are_forbidden_stay_full(name: str) -> None:
    shots = Played(name, mirv="never", doomsday="never").shots
    assert shots and not {shot.state for shot in shots} & {"mirv", "doomsday"}


def test_silos_that_defend_do_not_fire() -> None:
    """Until the end is near. Here the last word is to go on defending."""
    for name in BOTH:
        assert not any(shot.type == "silo" for shot in Played(name, silos="defend", doomsday="never", ending="keep_defending").shots)


def test_silos_that_shall_all_fire_do() -> None:
    """ "all_out: all fire", and doomsday missiles "at_once: fire them first". Also with the usual MIRVs, of which each counts as ten hits: there was a time when no
    city was worth another missile after them, and in a real match with these orders the silos burned with 174 of their 180 missiles."""
    begin = Counter(shot.state for shot in Played("match", silos="all_out", doomsday="at_once").at("defcon1_begins") if shot.type == "silo")
    assert begin["doomsday"] >= 30, "as long as anything is worth one of those that are out within seconds"
    begin = Counter(shot.state for shot in Played("match", silos="all_out", doomsday="never").at("defcon1_begins") if shot.type == "silo")
    assert begin == {"launch": 120}, "and the six silos are emptied"


def test_the_dead_hand_strikes_back_for_whoever_is_not_there() -> None:
    """The commander has said "hold", and armed it. Our cities burn, and nothing is heard from him."""
    hit = next(event["time"] for event in tape("match").events if event["event"] == "city_hit" and event["data"]["team"] == 0)
    times = {moment: World.at("match", moment).result("state")["time"] for moment in tape("match").moments if moment not in ("idle", "lobby")}
    armed = Played("match", release="hold", dead_hand="armed")
    guilty = {event["data"]["by"] for event in tape("match").events if event["event"] == "city_hit" and event["data"]["team"] == 0 and event["time"] < times["defcon1_late"]}
    assert armed.shots and {shot.team for shot in armed.shots} <= guilty
    assert all(times[shot.moment] > hit + DEAD_HAND_AFTER for shot in armed.shots)
    assert any("DEAD HAND" in text for text in armed.said[armed.shots[0].moment])


@pytest.mark.parametrize("name", BOTH)
def test_aircraft_that_are_told_to_stay_do(name: str) -> None:
    grounded = Played(name, fighters="stay", bombers="stay")
    assert grounded.scouts == 0 and {shot.type for shot in grounded.shots} <= {"sub", "silo"} and grounded.shots


def test_who_waits_to_be_attacked_fires_after_the_first_launch() -> None:
    """In this match the first missile of somebody else came a few seconds after DEFCON 1 had begun."""
    first = next(event["time"] for event in tape("match").events if event["event"] == "launch" and event["data"]["team"] != 0)
    times = {moment: World.at("match", moment).result("state")["time"] for moment in tape("match").moments if moment not in ("idle", "lobby")}
    assert times["defcon1_begins"] < first < times["defcon1_strike"]
    assert {shot.moment for shot in usual("match").shots if times[shot.moment] < first} == {"defcon1_begins"}, "the others do not wait"
    patient = Played("match", release="when_attacked").shots
    assert patient and all(times[shot.moment] > first for shot in patient)


@pytest.mark.parametrize("name", BOTH)
def test_orders_can_be_changed_in_the_middle(name: str) -> None:
    """Hold until late in the war, and then only against one of them."""
    changed = Played(name, release="hold", later={"defcon1_late": {"release": "at_once", "spare": ["t2"]}})
    assert changed.shots and {shot.moment for shot in changed.shots} <= {"defcon1_late", "victory_timer"} and {shot.team for shot in changed.shots} == {1}


def test_nuclear_orders_do_not_change_where_things_are_built() -> None:
    assert usual("match").places == Played("match", silos="all_out", mirv="never").places != []


def test_the_same_match_twice_is_the_same() -> None:
    """Otherwise nothing of this would mean anything."""
    assert Played("match").shots == usual("match").shots


def test_what_is_ordered_at_every_stage() -> None:
    """To be read when the rules of the autopilot have changed: what it does differently now, for a few sets of orders."""
    parts = []
    for title, orders in (("no orders", {}), ("wait, and then hit t2 only", {"release": "when_attacked", "spare": ["t1"]}), ("everything at once, cities first", {"silos": "all_out", "doomsday": "at_once", "mirv": "never", "aim": "cities"})):
        played = Played("match", **orders)
        parts.append(f"### {title}: {orders}")
        for moment, said in played.said.items():
            shots = Counter(f"{shot.type} {shot.state} at t{shot.team}" for shot in played.at(moment))
            parts.append("\n".join([f"{moment}: {', '.join(f'{number} x {what}' for what, number in sorted(shots.items())) or 'no shot'}", *(f"  {text}" for text in said)]))
    check_golden("doctrines.txt", "\n".join(parts))


def test_every_nuclear_state_was_looked_at() -> None:
    """If the game gets another kind of nuclear weapon, `Shot` and the tests above have to know it."""
    assert {state for states in NUCLEAR_STATES.values() for state in states} == {"launch", "mirv", "doomsday"}
