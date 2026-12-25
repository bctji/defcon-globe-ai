"""What a board knows beyond one look: a match that begins again, launches that no radar shows, magazines that get empty, and questions that the game does
not answer."""

from __future__ import annotations

import contextlib
from collections import Counter
from typing import Any

import pytest

from defcon_ai import geo
from defcon_ai.arsenal import Magazine
from defcon_ai.autopilot import Reflexes
from defcon_ai.board import Board, missiles_left
from defcon_ai.errors import ApiError, ConnectionLost
from defcon_ai.models import State, Status, Team, UnitDetails, UnitState
from defcon_ai.report import Reporter
from defcon_ai.toolbox import Toolbox
from defcon_testkit import defect

from .small_game import SmallGame

# From here a missile takes 185.7 s to London and 187.1 s to Paris, the two cities that we have. If a submarine has fired it, it may have been two degrees or 15.7 s from there
MOSCOW = {"lon": 40.0, "lat": 55.0}


@pytest.fixture(autouse=True)
def usual_speeds(monkeypatch: pytest.MonkeyPatch) -> None:
    """Whatever game was asked before, and nobody after these tests hears of theirs."""
    for name, speed in {"NUKE_SPEED": 0.2, "BOMBER_SPEED": 0.05, "FIGHTER_SPEED": 0.1, "SHIP_SPEED": 0.03, "SUB_SPEED": 0.02}.items():
        monkeypatch.setattr(geo, name, speed)


def board_of(game: SmallGame) -> Board:
    """A board that has looked once."""
    board = Board(game)                                 # type: ignore[arg-type]
    board.refresh()
    return board


def report(board: Board) -> str:
    return Reporter(board).full()


def under_attack(board: Board) -> bool:
    return Reflexes(Toolbox(board)).under_attack()


def on_radar(**more: Any) -> dict[str, Any]:
    """A missile of t2 that our radar sees."""
    return {"id": 301, "team": 2, "mine": False, "lon": 30.0, "lat": 56.0, "altitude": 400_000, "visible": True, **more}


# ---------------------------------------------------------------------------------------------------------------------
# One match after the other, and one twice


def test_a_match_that_is_played_again_from_its_beginning_brings_nothing_from_its_future() -> None:
    """The game does that when it was out of sync. A launch that is still half an hour away would call all silos back to defence until then."""
    game = SmallGame(time=1990.0)
    game.happen("launch", team=2, **MOSCOW)
    board = board_of(game)
    assert under_attack(board)
    game.time, game.defcon = 40.0, 5
    board.refresh()
    assert not under_attack(board)
    assert not board.launches and not board.events


def test_launches_that_no_radar_shows_are_told_in_the_second_match_as_well() -> None:
    """The clock begins anew, so what our radar saw at the end of the last match is no later than this launch."""
    game = SmallGame(time=4900.0)
    game.nukes = [on_radar()]
    board = board_of(game)
    game.phase, game.time, game.nukes = "lobby", 0.0, []
    for phase in ("idle", "connecting", "lobby"):
        game.happen("phase", phase=phase)
    board.refresh()
    game.phase, game.time = "playing", 1900.0
    game.happen("launch", team=2, **MOSCOW)
    board.refresh()
    assert "what t2 launched from Moscow region may be for you, in 170 to 203 s" in report(board)


# ---------------------------------------------------------------------------------------------------------------------
# Launches


def test_what_is_launched_after_our_last_radar_is_gone_is_told() -> None:
    """The game goes on showing a missile for 50 s after we have lost it. That is a memory: no radar has looked for what was launched meanwhile."""
    game = SmallGame(time=2000.0)
    game.nukes = [on_radar()]
    board = board_of(game)
    game.time = 2010.0
    game.happen("launch", team=2, **MOSCOW)
    game.time, game.nukes = 2030.0, [on_radar(visible=False, altitude=None)]
    board.refresh()
    assert "  not on your radar and you have none left: what t2 launched from Moscow region may be for you, in 150 to 183 s" in report(board).splitlines()


class OtherSeat(SmallGame):
    """The same match from the seat of t1, so that t0 is somebody else."""

    def status(self) -> Status:
        status = super().status()
        status.team = 1
        return status

    def state(self, *_: str) -> State:
        state = super().state()
        assert state.me
        state.me.team = 1
        state.teams = [Team(id=0, name="Green", kind="cpu", alliance=0), *(team for team in state.teams if team.id == 2)]
        return state


def test_team_0_is_somebody_too() -> None:
    game = OtherSeat(time=1900.0)
    game.happen("launch", team=0, lon=5.0, lat=50.0)
    game.hit(66, 3.0, by=0)
    board = board_of(game)
    assert board.me == 1 and [team.id for team in board.enemies()] == [0, 2]
    assert under_attack(board)
    assert "  t0 from France" in report(board).splitlines()
    assert board.killed() == Counter({(0, 1): 3_000_000})


# ---------------------------------------------------------------------------------------------------------------------
# What is left to fire


class Submarine(SmallGame):
    """We have one submarine, and the game says how many MIRVs are left in it."""

    def __init__(self) -> None:
        super().__init__()
        self.mirvs = 10
        self.units = [{"id": 11, "type": "sub", "lon": 20.0, "lat": 58.0, "state": "passive", "nukes": 10, "queue": 0, "life": 8, "fleet": 1}]

    def unit(self, id: int) -> UnitDetails:
        return UnitDetails(id=id, states=[UnitState(name="mirv", left=self.mirvs)])


def test_mirvs_that_were_fired_are_not_told_as_there() -> None:
    """The game is asked once about every unit, and again when it has been in the state that uses them up."""
    game = Submarine()
    board = board_of(game)
    assert board.stocks("sub") == Magazine(10, 10)
    game.units[0]["state"], game.mirvs = "mirv", 3
    board.refresh()
    game.units[0]["state"] = "passive"
    board.refresh()
    assert board.stocks("sub") == Magazine(10, 3)
    assert "NOT FIRED YET 10 missiles and 3 MIRVs in 1 sub (none in launch mode)" in report(board).splitlines()


@defect("board.py:573-575", "orders belong to the state in which they were given, but those that wait for fighters are taken off the bombers: an airbase that is about to "
                            "send three scouts, with 4 bombers and 8 missiles, counts as one that has 1 bomber ready", at="bombers_ready() == 4")
def test_scouts_that_wait_to_start_do_not_keep_the_bombers_on_the_ground() -> None:
    game = SmallGame()
    airbase = next(unit for unit in game.units if unit["type"] == "airbase")
    assert (airbase["state"], airbase["bombers"], airbase["nukes"]) == ("fighters", 4, 8)
    airbase["queue"] = 3
    board = board_of(game)
    assert board.bombers_ready() == 4
    assert "; 4 bombers with a missile on the ground" in report(board)


@defect("board.py:672-674", "MIRVs and doomsday missiles that wait are taken off the ordinary missiles, which no order has claimed. With ten MIRVs ordered from each of "
                            "two submarines the report counts 20 missiles in them, and `strike` refuses because there are none left")
def test_mirvs_that_wait_do_not_use_up_the_other_missiles() -> None:
    game = SmallGame()
    for submarine in (unit for unit in game.units if unit["type"] == "sub"):
        submarine.update(state="mirv", nukes=10, queue=10)
    board = board_of(game)
    assert board.stocks("sub").launch == 20
    assert [missiles_left(submarine) for submarine in board.units("sub")] == [10, 10]


# ---------------------------------------------------------------------------------------------------------------------
# When the game has no answer


def test_a_game_that_cannot_say_how_fast_things_move_is_played_all_the_same() -> None:
    """One from before `measure`. The speeds of the usual match hold then."""

    def refuse(*_: Any) -> dict[str, Any]:
        raise ApiError("There is no method measure.", "unknown_method")

    game = SmallGame()
    game.measure = refuse                               # type: ignore[attr-defined]
    board = Board(game)                                 # type: ignore[arg-type]
    assert board.refresh().phase == "playing" and board.units("silo")
    assert (geo.NUKE_SPEED, geo.BOMBER_SPEED, geo.SHIP_SPEED) == (0.2, 0.05, 0.03)


@defect("board.py:336-342", "a connection that breaks just when the board asks how fast things move passes for a game that does not know it. It is not asked again before "
                            "the next match, and in one with WorldScale 200 every ship and aircraft is told to arrive in half of the time that it takes")
def test_the_speeds_are_asked_for_again_after_the_connection_broke() -> None:
    answers: list[Any] = [ConnectionLost("The game closed the connection."),
                          {"distance": 179, "nuke_time": 1406, "bomber_time": 7160, "fighter_time": 3580, "ship_distance": 207.2, "ship_time": 13810}]

    def measure(*_: Any) -> dict[str, Any]:
        answer = answers.pop(0)
        if isinstance(answer, ConnectionLost):
            raise answer
        return dict(answer)

    game = SmallGame()
    game.measure = measure                              # type: ignore[attr-defined]
    board = Board(game)                                 # type: ignore[arg-type]
    with contextlib.suppress(ConnectionLost):
        board.refresh()
    board.refresh()
    assert (geo.SHIP_SPEED, geo.BOMBER_SPEED) == (0.015, 0.025)


class SiloGone(SmallGame):
    """A silo is hit just after we have looked, and who asks about it next is the first to hear of it."""

    def unit(self, id: int) -> UnitDetails:
        self.units = [unit for unit in self.units if unit["id"] != 1]
        return super().unit(id)


def test_a_silo_that_is_destroyed_while_we_plan_does_not_stop_the_strike() -> None:
    game = SiloGone()
    board = board_of(game)
    assert [silo.id for silo in board.units("silo")] == [1, 2, 3, 4]
    outcome = Toolbox(board, confirm_for=0.0).strike(["c25"], 2, units=["u2"])
    assert outcome.text.startswith("2 missiles ordered from u2: c25 Moscow 2")
    assert game.missiles() == [{"id": 2, "target": 100025}] * 2
    assert [mode.name for mode in board.modes("silo")] == ["launch", "defend"], "and the next question is asked again"
