"""Our formulas against the game's own numbers, as it gave them in recorded matches: distances, times, heights, and where ships can go.

When one of these fails after a new recording, the game has changed, and every time and distance that a language model reads is off.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Iterator

import pytest

from defcon_ai import geo
from defcon_ai.places import CLOSED_SEAS, SEAS, Region
from defcon_testkit import DATA
from defcon_testkit.tape import ENDING, tape

TAPES = sorted(path.name.removesuffix(ENDING) for path in DATA.glob(f"*{ENDING}"))


def answers(method: str) -> Iterator[tuple[dict[str, Any], dict[str, Any]]]:
    """Parameters and results of everything that was asked with this method, on all tapes."""
    for name in TAPES:
        for exchange in tape(name).exchanges:
            if exchange.method == method and not exchange.refused:
                yield exchange.params, exchange.result


def states(name: str) -> list[dict[str, Any]]:
    return [exchange.result for exchange in tape(name).exchanges if exchange.method == "state" and not exchange.params and not exchange.refused]


def turned(a: float, b: float) -> float:
    """By how many degrees two directions differ."""
    return abs((a - b + 180.0) % 360.0 - 180.0)


def test_distances_bearings_and_times() -> None:
    """`measure`, between cities, across the date line and beside the pole."""
    seen = 0
    for asked, told in answers("measure"):
        start, end = asked["from"], asked["to"]
        arc = geo.distance(start["lon"], start["lat"], end["lon"], end["lat"])
        assert arc == pytest.approx(told["distance"], abs=0.006), asked
        assert arc * geo.KM_PER_DEGREE == pytest.approx(told["km"], abs=1.0), asked
        assert geo.nuke_time(arc) == pytest.approx(told["nuke_time"], abs=0.6), asked
        assert arc / geo.BOMBER_SPEED == pytest.approx(told["bomber_time"], abs=0.6), asked
        assert arc / geo.FIGHTER_SPEED == pytest.approx(told["fighter_time"], abs=0.6), asked
        if told["ship_time"]:
            assert told["ship_distance"] / geo.SHIP_SPEED == pytest.approx(told["ship_time"], abs=2.5), asked
            assert told["ship_distance"] > arc - 0.06, "ships cannot take a shorter way than missiles"
        if arc > 0.1:
            assert turned(geo.bearing(start["lon"], start["lat"], end["lon"], end["lat"]), told["bearing"]) < 0.06, asked
        seen += 1
    assert seen > 50


def test_flight_times_of_targets() -> None:
    """What `targets` says for silos and submarines is what the reports work out by themselves for the nearest shooter."""
    seen = 0
    for name in TAPES:
        kinds = {unit["id"]: unit["type"] for state in states(name) for unit in state["units"]}
        for exchange in tape(name).exchanges:
            if exchange.method == "targets" and not exchange.refused and kinds.get(exchange.params["id"]) in ("silo", "sub") and exchange.result["state"] == "launch":
                for target in exchange.result["targets"]:
                    assert geo.nuke_time(target["distance"]) == pytest.approx(target["flight_time"], abs=1.0), (name, exchange.params, target)
                    seen += 1
    assert seen > 200


def test_ships_are_as_fast_as_we_think() -> None:
    """A fleet sails with the speed of its slowest ship: submarines are slower than the others, and a ship that is badly hit holds everybody up."""
    healthy = damaged = 0
    for name in TAPES:
        speeds: dict[int, float] = {}
        for exchange in tape(name).exchanges:
            if exchange.method == "state" and not exchange.params and not exchange.refused:
                speeds = {fleet["id"]: fleet["speed"] for fleet in exchange.result["fleets"]}
            elif exchange.method == "can_move_fleet" and not exchange.refused and exchange.result["ok"] and exchange.result["distance"] > 10 and exchange.params["fleet"] in speeds:
                speed = speeds[exchange.params["fleet"]]
                assert exchange.result["distance"] / exchange.result["eta"] == pytest.approx(speed, rel=0.05), (name, exchange.params)
                if speed in (geo.SHIP_SPEED, geo.SUB_SPEED):
                    healthy += 1
                else:
                    assert speed < geo.SUB_SPEED
                    damaged += 1
    assert healthy > 200 and healthy > 5 * damaged


def as_high_as(real: float, thought: float) -> bool:
    """Near the ends of its way the height of a missile changes by 30 km within the rounding of the fraction."""
    return real == pytest.approx(thought, rel=0.05, abs=35000.0)


@pytest.mark.parametrize("name", ["match", "russia"])
def test_missiles_fly_as_we_think(name: str) -> None:
    """Speed, time left and height of every missile of ours, at every look of a whole match, follow from how far it is on its way. The warheads of a MIRV begin their way high up, where it has split. They
    are as fast as other missiles, but come down all the time."""
    seen, heights, splitting = 0, defaultdict[int, list[tuple[float, bool]]](list), set()
    for state in states(name):
        splitting |= {missile["id"] for missile in state["nukes"] if missile["mine"] and missile["mirv"]}
        for missile in state["nukes"]:
            if not missile["mine"] or missile["state"] != "flight" or not missile["target"] or not 0.05 < missile["fraction"] < 0.95:
                continue
            left = geo.distance(missile["lon"], missile["lat"], missile["target"]["lon"], missile["target"]["lat"])
            if left < 5.0:
                continue
            arc = left / (1 - missile["fraction"])              # Rounded to a hundredth by the game, so nothing here can be exact
            assert missile["speed"] == pytest.approx(geo.NUKE_SPEED / 2 * (1 + missile["fraction"] ** 2), abs=0.005)
            assert geo.nuke_part_done(missile["speed"]) == pytest.approx(missile["fraction"], abs=0.04)
            assert missile["impact_in"] == pytest.approx(geo.nuke_time_left(arc, missile["fraction"]), rel=0.02, abs=4.0)
            assert turned(missile["heading"], geo.bearing(missile["lon"], missile["lat"], missile["target"]["lon"], missile["target"]["lat"])) < 0.5
            heights[missile["id"]].append((missile["altitude"], as_high_as(missile["altitude"], geo.altitude(arc, missile["fraction"]))))
            seen += 1
    assert seen > 300
    others = {id: [height for height, _ in looks] for id, looks in heights.items() if not all(fits for _, fits in looks)}
    assert len(heights) - len(others) > 100, "what is launched from the ground flies as high as we think"
    assert len(others) <= 10 * len(splitting), "and whatever does not is one of the ten warheads of a MIRV"
    assert all(looks == sorted(looks, reverse=True) for looks in others.values()), "which only come down"


def test_the_way_ahead_of_a_missile() -> None:
    """`impact` gives the path as points with heights and times. They lie on a great circle, and the formulas know the heights, but for warheads that come down from where a MIRV has split."""
    seen = 0
    for _, missile in answers("impact"):
        path = missile["path"]
        if not missile["mine"] or len(path) < 3:
            continue
        end = path[-1]
        ahead = geo.distance(path[0]["lon"], path[0]["lat"], end["lon"], end["lat"])
        arc = ahead / (1 - missile["fraction"]) if missile["fraction"] < 0.9 else 0.0
        fits = []
        for point in path[1:-1]:
            flown = geo.distance(path[0]["lon"], path[0]["lat"], point["lon"], point["lat"])
            assert flown + geo.distance(point["lon"], point["lat"], end["lon"], end["lat"]) == pytest.approx(ahead, abs=0.01)
            if arc > 10.0:
                fits.append(as_high_as(point["altitude"], geo.altitude(arc, missile["fraction"] + flown / arc)))
        heights = [point["altitude"] for point in path]
        assert all(fits) or heights == sorted(heights, reverse=True), missile
        seen += all(fits)
    assert seen > 20


# ---------------------------------------------------------------------------------------------------------------------
# Seas


Asked = dict[tuple[float, float], list[tuple[int, bool]]]
HOW = "If its position was changed: python -m defcon_testkit.record seas"


@pytest.fixture(scope="module")
def asked_about() -> Asked:
    """For every position that the game was asked about: how many ships the fleets had, and whether they can go there."""
    found: Asked = {}
    ships: dict[int, int] = {}
    for exchange in tape("seas").during("waiting"):
        if exchange.method == "state" and not exchange.params:
            ships = {fleet["id"]: len(fleet["units"]) for fleet in exchange.result["fleets"]}
        elif exchange.method == "can_move_fleet" and not exchange.refused:
            found.setdefault((exchange.params["lon"], exchange.params["lat"]), []).append((ships[exchange.params["fleet"]], exchange.result["ok"]))
    assert set(ships.values()) == {1, 2, 3, 4, 5, 6}
    return found


@pytest.mark.parametrize("sea", SEAS, ids=lambda sea: f"{sea.name} {sea.lon:g}")
def test_a_full_fleet_can_go_to_every_sea_that_we_offer(asked_about: Asked, sea: Region) -> None:
    """The game has a coarse map of its own for where ships can go. The comment in places.py promises that these positions take six ships."""
    answers_there = asked_about.get((sea.lon, sea.lat), [])
    assert any(ships == 6 for ships, _ in answers_there), f"The game was not asked about {sea.name} for a fleet of six. {HOW}"
    assert all(ok for _, ok in answers_there), f"{sea.name} refuses fleets"


@pytest.mark.parametrize("sea", CLOSED_SEAS, ids=lambda sea: sea.name)
def test_no_ship_can_enter_the_closed_seas(asked_about: Asked, sea: Region) -> None:
    answers_there = asked_about.get((sea.lon, sea.lat), [])
    assert answers_there, f"The game was not asked about {sea.name}. {HOW}"
    assert not any(ok for _, ok in answers_there), f"{sea.name} takes fleets, so it belongs into SEAS"
