"""A seat outlives its matches, but nothing that it learned in one match may leak into the next.

The autopilot and the reflexes keep game times ("sail again at 1020 s"), and the clock of a new match starts at zero: a seat that kept them
did nothing in its second match for as long as the first one had lasted.
"""

from __future__ import annotations

from typing import Any

import pytest

from defcon_ai.cockpit import Cockpit
from defcon_ai.doctrine import Doctrine
from defcon_ai.models import Event, State, Status
from defcon_ai.tooling import ToolFailure


class FakeGame:
    """Just enough of a game client for the board to read: a phase and a clock that the test sets."""

    def __init__(self) -> None:
        self.phase, self.time = "idle", 0.0

    def status(self) -> Status:
        return Status(phase=self.phase, time=self.time, team=0, speed=1.0)

    def state(self, *sections: str) -> State:
        return State(time=self.time)

    def events(self, since: int = 0, limit: int = 100) -> tuple[list[Event], int]:
        return [], 0

    def close(self) -> None:
        pass


def seat() -> tuple[Cockpit, FakeGame, Any]:
    cockpit, game = Cockpit(may_start=False, mode="full"), FakeGame()
    cockpit._client = game                          # type: ignore[assignment]
    cockpit._renew()
    return cockpit, game, cockpit.autopilot


def remembers(cockpit: Cockpit) -> None:
    """Leaves marks of a match in everything that keeps some."""
    cockpit.autopilot._next["sail"] = 1020.0
    cockpit.autopilot._sent[3] = "Norwegian Sea"
    cockpit.toolbox.touched[57] = 990.0


def test_a_match_that_we_did_not_open_ourselves_starts_with_a_clean_slate() -> None:
    cockpit, game, first = seat()
    game.phase, game.time = "playing", 1000.0
    cockpit.tick()
    remembers(cockpit)
    game.phase = "finished"
    cockpit.tick()
    game.phase, game.time = "lobby", 0.0            # The person at the game's window opens the next one
    cockpit.tick()
    assert cockpit.autopilot is not first
    assert not cockpit.autopilot._next and not cockpit.autopilot._sent and not cockpit.toolbox.touched


def test_the_seat_is_left_alone_between_the_lobby_and_the_match() -> None:
    """Whoever plays in this seat has taken the board in hand by then."""
    cockpit, game, _ = seat()
    game.phase = "lobby"
    cockpit.tick()
    board, toolbox, autopilot = cockpit.board, cockpit.toolbox, cockpit.autopilot
    game.phase, game.time = "playing", 3.0
    cockpit.tick()
    assert (cockpit.board, cockpit.toolbox, cockpit.autopilot) == (board, toolbox, autopilot)


def test_a_clock_that_runs_backwards_is_a_new_match() -> None:
    """The watch was not looking when the old match ended and the new one began."""
    cockpit, game, first = seat()
    game.phase, game.time = "playing", 2000.0
    cockpit.tick()
    remembers(cockpit)
    game.time = 40.0
    cockpit.tick()
    assert cockpit.autopilot is not first and not cockpit.toolbox.touched


def test_the_fierceness_that_was_asked_for_survives() -> None:
    cockpit, game, _ = seat()
    cockpit.fierceness = cockpit.autopilot.fierceness = 0.9
    cockpit._renew()
    assert cockpit.autopilot.fierceness == 0.9


def test_a_seat_that_cannot_see_stays_that_way() -> None:
    cockpit, game, _ = seat()
    cockpit.toolbox.pictures = False
    cockpit._renew()
    assert cockpit.toolbox.pictures is False


def test_standing_orders_change_only_what_is_named() -> None:
    cockpit, game, _ = seat()
    told = cockpit.command({"release": "when_attacked"})
    assert told.startswith("ORDERS IN FORCE") and "Nuclear weapons" in told
    cockpit.command({"silos": "all_out"})
    assert cockpit.doctrine is not None and (cockpit.doctrine.release, cockpit.doctrine.silos) == ("when_attacked", "all_out")
    assert cockpit.autopilot.doctrine is cockpit.doctrine


def test_standing_orders_hold_in_the_next_match() -> None:
    cockpit, game, first = seat()
    cockpit.command({"release": "hold", "submarines": "home"})
    cockpit._renew()
    assert cockpit.autopilot is not first
    assert cockpit.autopilot.doctrine == Doctrine(release="hold", submarines="home")


def test_a_wrong_word_is_answered_with_the_right_ones() -> None:
    cockpit, game, _ = seat()
    with pytest.raises(ToolFailure, match="at_once.*when_attacked"):
        cockpit.command({"release": "tomorrow"})
    assert cockpit.doctrine is None                 # Nothing was changed by an order that could not be read


def test_names_that_the_board_does_not_know_are_refused_during_a_match() -> None:
    cockpit, game, _ = seat()
    game.phase, game.time = "playing", 100.0
    cockpit.tick()
    with pytest.raises(ToolFailure, match="nothing called c999"):
        cockpit.command({"first": ["c999"]})
