"""The seat at a recorded match: orders that outlive their target, and a match that the game does not let us leave."""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Iterator

import pytest

from defcon_ai import launcher
from defcon_ai.cockpit import Cockpit
from defcon_ai.launcher import InUse
from defcon_ai.tooling import ToolFailure
from defcon_testkit import knows
from defcon_testkit.server import TapeServer
from defcon_testkit.world import World

Serve = Callable[..., TapeServer]


@pytest.fixture
def sit(clock: object, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Callable[..., Cockpit]]:
    """A seat that starts no game client and looks at the board only when the test says so."""
    monkeypatch.setenv("DEFCON_AI_HOME", str(tmp_path / "home"))
    for name in ("DEFCON_API", "DEFCON_API_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    seats: list[Cockpit] = []

    def at(address: str | None) -> Cockpit:
        seats.append(Cockpit(address, may_start=False, interval=3600.0))
        return seats[-1]

    yield at
    for seat in seats:
        seat.close()


@knows("match")
def test_a_target_that_was_destroyed_does_not_stand_in_the_way_of_later_orders(server: Serve, sit: Callable[..., Cockpit]) -> None:
    """The silo e32 of the recorded match is destroyed after 2569 seconds, by our missiles, which is what it was named for."""
    game = server("match", "defcon1_cities_hit")
    seat = sit(game.address)
    seat.board.refresh()
    assert "First: e32 silo, then t1 Player 1." in seat.command({"first": ["e32", "t1"]})
    game.show(World.at("match", "defcon1_late"))
    seat.board.refresh()
    assert seat.board.enemy(32) is None
    answer = seat.command({"release": "hold"})
    assert "Nuclear weapons: not until this order is changed." in answer
    assert "e32 is not on the board any more" in answer and seat.autopilot.doctrine.first == ["e32", "t1"], "said, and the commander's list is his"
    assert "not on the board" not in seat.command({"first": ["t1"]})


def test_a_name_that_an_order_brings_must_be_on_the_board(server: Serve, sit: Callable[..., Cockpit]) -> None:
    game = server("match", "defcon1_late")
    seat = sit(game.address)
    seat.board.refresh()
    with pytest.raises(ToolFailure, match="I know nothing called e32"):
        seat.command({"first": ["e32"]})
    assert seat.autopilot.doctrine.first == []


def test_a_match_that_is_not_ours_to_leave_goes_on_with_its_reflexes(server: Serve, sit: Callable[..., Cockpit], monkeypatch: pytest.MonkeyPatch) -> None:
    """Somebody plays in the window of the game and has handed the match to the rules. `leave` is refused, and the watch must not end with it."""
    game = server("match", "defcon3_scouting")
    game.answers["hello"] = lambda params: {"result": {"protocol": 1, "game": "Defcon", "version": "1.6", "headless": False}}
    monkeypatch.setattr(launcher, "DEFAULT_PORT", game.port)
    seat = sit(None)
    seat.board.refresh()                # Without a connection there would be nothing to leave, and nothing would be refused
    seat.watch()
    with pytest.raises(InUse, match="theirs to leave"):
        seat.leave()
    assert seat._watch is not None and seat._watch.is_alive()


def test_a_seat_that_nobody_watched_is_not_watched_after_a_refusal_either(server: Serve, sit: Callable[..., Cockpit], monkeypatch: pytest.MonkeyPatch) -> None:
    game = server("match", "defcon3_scouting")
    game.answers["hello"] = lambda params: {"result": {"protocol": 1, "game": "Defcon", "version": "1.6", "headless": False}}
    monkeypatch.setattr(launcher, "DEFAULT_PORT", game.port)
    seat = sit(None)
    seat.board.refresh()
    with pytest.raises(InUse):
        seat.leave()
    assert seat._watch is None
