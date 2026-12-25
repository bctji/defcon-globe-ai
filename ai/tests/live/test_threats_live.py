"""Foreign missiles against the real game: does it still say what the board relies on, and does it happen as the board says?"""

from __future__ import annotations

import time
from collections import Counter

import pytest

from defcon_ai.autopilot import Autopilot
from defcon_ai.board import Board, Track
from defcon_ai.client import GameClient
from defcon_ai.errors import ApiError
from defcon_ai.models import City, Unit
from defcon_ai.report import Reporter
from defcon_ai.toolbox import Toolbox
from defcon_testkit import slow


def has_threat_board(client: GameClient) -> bool:
    return any(method["method"] == "impact" for method in client.request("help")["methods"])


def test_the_threat_board_is_part_of_the_state(shared_match: GameClient) -> None:
    """Without asking for it: the board of a seat reads the state with one request that names no sections."""
    if not has_threat_board(shared_match):
        assert shared_match.state().threats is None
        pytest.skip("this game is from before the threat board")
    threats = shared_match.state().threats
    assert threats is not None and (threats.inbound, threats.unresolved, threats.first_impact_in, threats.places) == (0, 0, None, [])
    with pytest.raises(ApiError) as refusal:
        shared_match.impact(999999)
    assert refusal.value.code == "no_such_unit"


def fly_until_defcon_1(client: GameClient) -> tuple[Board, Autopilot]:
    """The autopilot builds, so that there is radar to see something, and does nothing afterwards."""
    board = Board(client)
    pilot = Autopilot(Toolbox(board), seed=1)
    give_up = time.monotonic() + 150
    while board.refresh().defcon > 1:
        if board.state.defcon > 3:
            pilot.step()
        assert time.monotonic() < give_up, "DEFCON 1 takes 90 seconds at speed 20"
        time.sleep(0.3)
    return board, pilot


@slow
def test_an_attack_happens_as_the_board_says(match: GameClient) -> None:
    """A computer player attacks us. The board has to agree with the threat board of the game at every moment, and with the hits when they come. An older game
    has no threat board, but what is worked out here in its place has to come true all the same."""
    tells = has_threat_board(match)
    board, _ = fly_until_defcon_1(match)
    reporter, foretold = Reporter(board), dict[int, list[tuple[float, float, float]]]()         # City: when it was said, for when, and with which error
    asked, hits, looks = 0, [], 0
    give_up = time.monotonic() + 420
    while time.monotonic() < give_up and len(hits) < 8 and board.status.phase == "playing":
        board.refresh()
        threats, tracks = board.state.threats, board.incoming()
        assert tells == (threats is not None)
        if threats:
            at_ours = Counter(track.aim.id for track in tracks if isinstance(track.aim, (City, Unit)))
            assert at_ours == {place.id: place.missiles for place in threats.places}
        looks += bool(tracks)
        assert ("INCOMING MISSILES" in reporter.changes()) or not tracks
        for track in tracks:
            if track.certain and isinstance(track.aim, City) and track.impact_at is not None:
                foretold.setdefault(track.aim.id, []).append((board.time, track.impact_at, track.error or 3.0))
        known = next((track for track in tracks if track.impact and track.visible), None) if tells else None
        if known and asked < 5:
            asked += check_the_way_ahead(match, board, known)
        hits = [event for event in board.events if event.event == "city_hit" and event.data["team"] == board.me and event.data["by"] != board.me]
        time.sleep(0.2)
    assert looks and (asked or not tells), "nobody attacked us"
    assert len(hits) >= 3
    right = [event for event in hits if any(event.time - said >= 20 and abs(event.time - due) <= error + 3 for said, due, error in foretold.get(event.data["id"], []))]
    assert len(right) >= 0.8 * len(hits), f"foretold 20 seconds before: {len(right)} of {len(hits)}"


def check_the_way_ahead(client: GameClient, board: Board, track: Track) -> bool:
    """`impact` tells the same as the state, and the way to there."""
    try:
        impact = client.impact(track.id)
    except ApiError as error:                       # It has come down in between
        assert error.code == "no_such_unit"
        return False
    if not impact.path or track.impact is None or track.impact_at is None or impact.impact_in is None:
        return False
    assert impact.estimate is not None and impact.team == track.team and not impact.mine
    assert impact.path[-1].altitude == 0 and impact.path[-1].eta == impact.impact_in
    assert abs(impact.path[-1].lon - track.impact[0]) < 6 and abs(impact.path[-1].lat - track.impact[1]) < 6, "the estimate moves a little with every look"
    assert abs(board.time + impact.impact_in - track.impact_at) < 2 * (track.error or 0) + 5
    return True
