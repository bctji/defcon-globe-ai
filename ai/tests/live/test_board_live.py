"""What a board takes over from a real game client that has played before."""

from __future__ import annotations

from defcon_ai.board import Board
from defcon_ai.client import GameClient

from .conftest import _to_idle, start_match


def test_a_new_board_in_the_second_match_knows_nothing_of_the_first(game: GameClient) -> None:
    start_match(game)
    spot = game.suggest_placement("silo")[0]
    game.place("silo", spot.lon, spot.lat)
    game.wait(until=["placed"], timeout_real=10.0)
    first = Board(game)
    first.refresh()
    assert any(event.event == "placed" for event in first.events)

    _to_idle(game)
    start_match(game)
    game.wait(3.0)
    for board in (Board(game), first):
        board.refresh()
        assert board.events[0].data == {"phase": "connecting"}, "the host goes through this phase as well"
        assert [event.data["phase"] for event in board.events if event.event == "phase"] == ["connecting", "lobby", "playing"]
        assert not any(event.event == "placed" for event in board.events)
