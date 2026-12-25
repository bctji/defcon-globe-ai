"""The board once more, on recorded missiles: which place a missile is really for, ours that stand next to each other in the list, flights from the other side
of the earth, and what is lost when the connection breaks at the wrong moment."""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Callable

import pytest

from defcon_ai import geo
from defcon_ai.board import Board, Sighting, Track
from defcon_ai.client import GameClient
from defcon_ai.errors import ConnectionLost
from defcon_ai.report import Reporter
from defcon_testkit import defect
from defcon_testkit.server import TapeServer, Trouble
from defcon_testkit.tape import tape
from defcon_testkit.threats import Scene

AT_THE_FLEET, AT_THE_SILO, AT_LONDON = 363, 364, 360          # Missiles of the scene "mirv"
FLEET_LINE = "  f4 fleet of 5 ships: maybe 1 in 96 s"


@pytest.fixture(autouse=True)
def speeds_as_before(monkeypatch: pytest.MonkeyPatch) -> None:
    """A board sets the speeds of its game."""
    for name in ("NUKE_SPEED", "BOMBER_SPEED", "FIGHTER_SPEED", "SHIP_SPEED", "SUB_SPEED"):
        monkeypatch.setattr(geo, name, getattr(geo, name))


@pytest.fixture
def scene() -> Scene:
    return Scene("mirv")


def report(board: Board) -> list[str]:
    return Reporter(board).full().splitlines()


def missile(scene: Scene, id: int, time: float) -> dict[str, Any]:
    """What the game says about a missile at this moment. A test may change it before the board looks."""
    found: dict[str, Any] = next(missile for frame in scene.frames if int(frame["time"]) == time for missile in frame["nukes"] if missile["id"] == id)
    return found


# ---------------------------------------------------------------------------------------------------------------------
# Our ships


def test_a_place_beside_the_ellipse_is_not_what_a_missile_is_for(scene: Scene) -> None:
    """The game names the nearest place also when it lies outside. The missile still comes down at sea, between our ships."""
    beside = next(place for place in missile(scene, AT_THE_SILO, 2102)["estimate"]["places"] if not place["inside"])
    missile(scene, AT_THE_FLEET, 2102)["estimate"]["places"] = [beside]
    board = scene.look_at(2102)
    assert board.tracks[AT_THE_FLEET].other is None
    assert FLEET_LINE in report(board)


@pytest.mark.parametrize(("degrees", "sinks"), [(1.9, True), (2.1, False)])
def test_a_missile_sinks_ships_that_are_two_degrees_away(scene: Scene, degrees: float, sinks: bool) -> None:
    frame = next(frame for frame in scene.frames if int(frame["time"]) == 2102)
    where = missile(scene, AT_THE_FLEET, 2102)["estimate"]
    for ship in (unit for unit in frame["units"] if "fleet" in unit):
        ship["lon"], ship["lat"] = where["lon"], where["lat"] - degrees
    board = scene.look_at(2102)
    assert (FLEET_LINE in report(board)) is sinks
    assert board.tracks[AT_THE_FLEET].may_hit_us is sinks


def test_a_fleet_and_a_silo_with_the_same_number_are_two_places(scene: Scene) -> None:
    """The game counts fleets and units apart, so there are such pairs in every match."""
    frame = next(frame for frame in scene.frames if int(frame["time"]) == 2102)
    for thing in [*frame["fleets"], *(unit for unit in frame["units"] if "fleet" in unit)]:
        thing["id" if "units" in thing else "fleet"] = 1
    lines = report(scene.look_at(2102))
    assert "  u1 silo with 20 missiles: 1 in 294 s" in lines and "  f1 fleet of 5 ships: maybe 1 in 96 s" in lines


# ---------------------------------------------------------------------------------------------------------------------
# MIRVs


def test_the_other_warheads_of_a_mirv_fall_near_its_target_wherever_the_middle_of_the_ellipse_is(scene: Scene) -> None:
    """The ellipse of this one is 36 degrees long, and its target can lie at either end. Here the middle is moved ten degrees along it, to Lyon. The warheads flew to
    these nine cities (the one at Glasgow was down before the radar showed it)."""
    estimate = missile(scene, AT_LONDON, 1871)["estimate"]
    assert (estimate["lon"], estimate["lat"], estimate["semi_major"]) == (-3.667, 54.031, 18.05)
    estimate["lon"], estimate["lat"] = 6.1, 46.2
    track = scene.look_at(1871).tracks[AT_LONDON]
    assert {city.name for city in track.falls_on} == {"Glasgow", "Manchester", "Hamburg", "Munich", "Paris", "Lyon", "Marseille", "Milan", "Barcelona"}


# ---------------------------------------------------------------------------------------------------------------------
# A game that does not say where missiles go


@pytest.fixture(scope="module")
def on_their_way_down() -> list[list[dict[str, Any]]]:
    """Flights of more than 100 degrees, look by look, from the middle of the way on. The missiles are ours, because of those the tape knows the target."""
    seen: dict[int, dict[float, dict[str, Any]]] = defaultdict(dict)
    for exchange in tape("russia").exchanges:
        if exchange.method == "state" and not exchange.refused:
            for ours in (entry for entry in exchange.result.get("nukes") or [] if entry["mine"] and entry["state"] == "flight" and entry["target"]):
                left = geo.distance(ours["lon"], ours["lat"], ours["target"]["lon"], ours["target"]["lat"])
                if 0.5 < ours["fraction"] < 1.0 and left / (1.0 - ours["fraction"]) > 100.0:
                    seen[ours["id"]][exchange.result["time"]] = ours
    return [[{**look, "time": time} for time, look in sorted(looks.items())] for looks in seen.values() if len(looks) > 1]


def watched(flight: list[dict[str, Any]]) -> tuple[Track, list[bool]]:
    """What the board makes of it, and whether it was certain after each of its estimates."""
    track = Track(flight[0]["id"], 1)
    certain = [track.certain for look in flight if track.add(Sighting(look["time"], look["lon"], look["lat"], look["altitude"]))]
    return track, certain


def test_missiles_from_the_other_side_of_the_earth_are_understood_on_their_way_down(on_their_way_down: list[list[dict[str, Any]]]) -> None:
    """All flights of more than 90 degrees are equally high, so nothing but the times tells how long they are."""
    assert len(on_their_way_down) > 20
    for flight in on_their_way_down:
        track, _ = watched(flight)
        last = flight[-1]
        assert track.impact and geo.distance(*track.impact, last["target"]["lon"], last["target"]["lat"]) < 0.5, last["target"]["name"]
        assert track.impact_at == pytest.approx(last["time"] + last["impact_in"], abs=5.0)


def test_one_guess_is_no_certainty(on_their_way_down: list[list[dict[str, Any]]]) -> None:
    """Only the second one that says the same is."""
    said = [watched(flight)[1] for flight in on_their_way_down]
    assert not any(certain[0] for certain in said)
    assert all(all(certain[1:]) for certain in said) and sum(len(certain) > 1 for certain in said) > 15


# ---------------------------------------------------------------------------------------------------------------------
# Events


def test_what_happens_while_the_connection_is_broken_is_told_afterwards(server: Callable[..., TapeServer], connect: Callable[..., GameClient]) -> None:
    game = server("match", "defcon3_scouting", events=tape("match").events)
    game.happen(60)
    board = Board(connect(game))
    board.refresh()
    game.happen(5)
    game.trouble("events", Trouble.DROP, Trouble.DROP)                          # The client asks once more, and then it gives up
    with pytest.raises(ConnectionLost):
        board.refresh()
    board.refresh()
    assert [event.seq for event in board.events] == list(range(1, 66))


@defect("board.py:382-398", "the last event is noted while events are still being fetched. If there are so many that the board has to ask twice, and the second question fails, "
                            "the first 2,000 are thrown away and never asked for again. Whoever comes into a long war at that moment hears of nothing that was before")
def test_what_was_heard_before_the_connection_broke_is_told_afterwards(server: Callable[..., TapeServer], connect: Callable[..., GameClient]) -> None:
    game = server("match", "defcon3_scouting", events=[{**event, "seq": number} for number, event in enumerate(tape("match").events * 2, 1)])
    game.happen(2100)
    board = Board(connect(game))
    game.trouble("events", Trouble.TWICE, Trouble.DROP, Trouble.DROP)           # The first answer comes, even two times
    with pytest.raises(ConnectionLost):
        board.refresh()
    board.refresh()
    assert [event.seq for event in board.events] == list(range(101, 2101))
