"""The least that must hold before anything else is worth testing: a client starts, says who it is, and a match can be played in."""

from __future__ import annotations

from defcon_ai.client import PROTOCOL, GameClient


def test_the_client_introduces_itself(game: GameClient) -> None:
    assert game.server is not None
    assert game.server.protocol == PROTOCOL
    assert game.status().phase == "idle"


def test_a_match_against_the_computer_begins(match: GameClient) -> None:
    status = match.status()
    assert status.phase == "playing"
    assert status.defcon == 5
    assert [seat.kind for seat in status.teams] == ["me", "cpu"]
    state = match.state("me", "cities")
    assert state.me is not None and state.me.territories == ["europe"]
    assert sum(1 for city in state.cities if city.team == state.me.team) > 0
