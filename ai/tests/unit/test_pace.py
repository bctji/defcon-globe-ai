"""Who waits for whom: the match stands still while a model thinks, runs slowly for its orders, and fast while it waits."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from defcon_ai import pace
from defcon_ai.errors import ApiError, ConnectionLost
from defcon_ai.models import Seat, Status
from defcon_ai.pace import FAST, PATIENCE, PAUSED, SLOW, Pace


class Game:
    """A match that takes on a new speed after so many looks."""

    def __init__(self, allowed: tuple[int, ...] = (0, 1, 5, 10, 20), people: int = 0, slowness: int = 1) -> None:
        self.phase, self.speed, self.allowed, self.people, self.slowness = "playing", 5.0, allowed, people, slowness
        self.wishes: list[int] = []
        self.refuses: Exception | None = None
        self._looks = 0

    def status(self) -> Status:
        self._looks += 1
        if self.wishes and self._looks > self.slowness:
            self.speed = float(self.wishes[-1])
        return Status(phase=self.phase, speed=self.speed, speeds_allowed=list(self.allowed), teams=[Seat(id=0, kind="me"), Seat(id=1, kind="cpu"), *(Seat(id=2 + index, kind="human") for index in range(self.people))])

    def set_speed(self, speed: int) -> None:
        if self.refuses:
            raise self.refuses
        self._looks = 0
        self.wishes.append(speed)


@pytest.fixture(autouse=True)
def slept(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Nobody waits for real, but the time is counted."""
    waits: list[float] = []
    monkeypatch.setattr(pace, "time", SimpleNamespace(monotonic=lambda: 1000.0 + sum(waits), sleep=waits.append))       # Clocks do not begin at 0
    return waits


def paced(game: Game, **options: Any) -> Pace:
    return Pace(SimpleNamespace(client=game), **options)            # type: ignore[arg-type]


def test_the_speeds_are_ones_that_the_game_has() -> None:
    assert (PAUSED, SLOW, FAST) == (0, 1, 20), "it knows 0, 1, 5, 10 and 20, and refuses all others"


def test_a_turn_against_the_computer() -> None:
    """Think, act, think again, wait: 0, 1, 0, 20."""
    game = Game()
    turn = paced(game)
    assert turn.think() and turn.still and game.speed == PAUSED
    turn.act()
    assert game.speed == SLOW and turn.still, "it runs slowly for the orders, and it is still the model's turn"
    assert turn.think() and game.speed == PAUSED
    turn.go()
    assert game.speed == FAST and not turn.still
    assert game.wishes == [PAUSED, SLOW, PAUSED, FAST]


def test_thinking_twice_asks_once() -> None:
    game = Game()
    turn = paced(game)
    assert turn.think() and turn.think()
    assert game.wishes == [PAUSED]


def test_nothing_is_asked_for_when_nothing_stands_still() -> None:
    game = Game()
    game.speed = FAST
    turn = paced(game)
    turn.act()
    turn.go()
    assert game.wishes == []


def test_people_do_not_wait_for_a_model() -> None:
    game = Game(people=1)
    turn = paced(game)
    assert not turn.possible() and not turn.think()
    turn.act()
    turn.go()
    assert game.wishes == []


def test_a_match_that_may_not_be_paused() -> None:
    turn = paced(Game(allowed=(1, 5, 10, 20)))
    assert not turn.possible() and not turn.think() and not turn.still


@pytest.mark.parametrize("phase", ["idle", "lobby", "connecting", "finished"])
def test_there_must_be_a_match(phase: str) -> None:
    game = Game()
    game.phase = phase
    assert not paced(game).think() and game.wishes == []


@pytest.mark.parametrize("usual, wanted", [(None, FAST), (5, 5), (1, 1), (0, FAST)])
def test_the_usual_speed_is_a_matter_of_taste(usual: int | None, wanted: int) -> None:
    game = Game()
    turn = paced(game, usual=usual)
    turn.think()
    turn.go()
    assert game.wishes == [PAUSED, wanted]


def test_orders_wait_until_the_game_runs(slept: list[float]) -> None:
    """The game takes on a new speed a few steps later, and refuses orders until then."""
    game = Game(slowness=8)
    turn = paced(game)
    turn.think()
    waited = len(slept)
    turn.act()
    assert game.speed == SLOW and len(slept) - waited >= 7


def test_patience_has_an_end(slept: list[float]) -> None:
    game = Game(slowness=10**9)
    turn = paced(game)
    turn.think()
    assert PATIENCE - 0.001 < sum(slept) < PATIENCE + 0.2           # Before Python 3.12, sixty times 0.05 are a hair less than 3


def test_a_match_that_never_stops_does_not_stand_still() -> None:
    game = Game(slowness=10**9)
    turn = paced(game)
    assert turn.think() is (game.speed == 0)


def test_the_match_ends_while_we_ask() -> None:
    game = Game()
    turn = paced(game)
    game.set_speed = lambda speed: setattr(game, "phase", "finished")       # type: ignore[method-assign]
    turn.think()
    assert game.phase == "finished"


@pytest.mark.parametrize("trouble", [ApiError("The match is over.", "wrong_phase"), ConnectionLost("gone")])
def test_refusals_are_no_reason_to_stop(trouble: Exception) -> None:
    game = Game()
    turn = paced(game)
    game.refuses = trouble
    assert not turn.think() and not turn.still
    game.refuses = None
    assert turn.think()
    game.refuses = trouble
    turn.go()
    assert turn.still == isinstance(trouble, ConnectionLost), "nobody has heard it, so it is said again the next time"
    game.refuses = None
    turn.go()
    assert not turn.still and game.speed == FAST
