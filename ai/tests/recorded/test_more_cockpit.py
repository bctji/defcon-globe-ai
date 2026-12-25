"""The seat at a real match: orders that outlive their target, and a match that is not ours to leave."""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Iterator

import pytest

from defcon_ai import launcher
from defcon_ai.cockpit import Cockpit
from defcon_ai.launcher import InUse
from defcon_ai.tooling import ToolFailure
from defcon_testkit import defect
from defcon_testkit.server import TapeServer
from defcon_testkit.world import World

Serve = Callable[..., TapeServer]


@pytest.fixture
def sit(clock: object, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Callable[..., Cockpit]]:
    """A cockpit that starts no game client and looks at the board only when the test says so."""
    monkeypatch.setenv("DEFCON_AI_HOME", str(tmp_path / "home"))
    for name in ("DEFCON_API", "DEFCON_API_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    cockpits: list[Cockpit] = []

    def at(address: str | None) -> Cockpit:
        cockpits.append(Cockpit(address, may_start=False, interval=3600.0))
        return cockpits[-1]

    yield at
    for cockpit in cockpits:
        cockpit.close()


@defect("cockpit.py:200-203", "all names that are in force are looked up again with every order, also those that the order does not touch. Once a building that was named has been "
                              "destroyed, which is what it was named for, no order gets through any more, not even release=hold, until the commander finds out that he has to "
                              "take the dead name out", raises=ToolFailure)
def test_a_target_that_is_destroyed_does_not_stand_in_the_way_of_other_orders(server: Serve, sit: Callable[..., Cockpit]) -> None:
    """The silo e32 of the recorded match is destroyed after 2569 seconds, by our missiles."""
    game = server("match", "defcon1_cities_hit")
    cockpit = sit(game.address)
    cockpit.board.refresh()
    assert "First: e32 silo, then t1 Player 1." in cockpit.command({"first": ["e32", "t1"]})
    game.show(World.at("match", "defcon1_late"))
    cockpit.board.refresh()
    assert cockpit.board.enemy(32) is None
    assert "Nuclear weapons: not until this order is changed." in cockpit.command({"release": "hold"})


@defect("cockpit.py:177-184", "the watch is stopped before the game is asked, and nobody starts it again when that is refused: the match goes on without reflexes and without the "
                              "autopilot, although the mode still says `full`")
def test_a_match_that_is_not_ours_to_leave_is_still_watched(server: Serve, sit: Callable[..., Cockpit], monkeypatch: pytest.MonkeyPatch) -> None:
    """Somebody plays in the window of the game and has handed his match over to the rules."""
    game = server("match", "defcon3_scouting")
    game.answers["hello"] = lambda params: {"result": {"protocol": 1, "game": "Defcon", "version": "1.6", "headless": False}}
    monkeypatch.setattr(launcher, "DEFAULT_PORT", game.port)
    cockpit = sit(None)
    assert cockpit.board.refresh().phase == "playing"
    cockpit.watch()
    with pytest.raises(InUse, match="theirs to leave"):
        cockpit.leave()
    assert cockpit._watch is not None and cockpit._watch.is_alive()
