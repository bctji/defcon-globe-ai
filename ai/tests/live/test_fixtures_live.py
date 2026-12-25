"""What conftest.py promises the tests of this folder: a match that runs as fast as it was asked to, at the port that was named, and a second client that can join it."""

from __future__ import annotations

from defcon_ai import session
from defcon_ai.client import GameClient

from .conftest import match_port, start_match
from .contract import eventually


def test_a_match_runs_as_fast_as_it_was_asked_to(game: GameClient) -> None:
    """It begins with the wish for 5, and with a client that says 20 while it catches up with the server."""
    status = start_match(game, speed=1)
    assert (status.phase, status.speed, status.speed_requests) == ("playing", 1, {str(status.team): 1})


def test_a_second_client_joins_the_match_of_the_first(game: GameClient, guest: GameClient) -> None:
    port = game.host_game("Two clients", max_teams=2)
    assert match_port() in ([], ["--port", str(port)]), "DEFCON_TEST_MATCH_PORT says where the match is"
    game.wait_for_phase("lobby")
    status = session.join(guest, f"127.0.0.1:{port}")
    assert status.phase == "lobby" and status.connection is not None and (status.connection.port, status.connection.hosting) == (port, False)
    eventually(lambda: sorted(seat.kind for seat in game.status().teams) == ["human", "me"], "the first client sees the second")


def test_the_second_client_hosts_at_a_port_of_its_own(game: GameClient, guest: GameClient) -> None:
    first, second = game.host_game("One"), guest.host_game("Another")
    assert first != second and match_port(1) in ([], ["--port", str(second)])
    for client in (game, guest):
        client.wait_for_phase("lobby")
