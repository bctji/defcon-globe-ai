"""The tools that a model uses, against the engine: what they say has happened is what the game shows afterwards."""

from __future__ import annotations

import threading
import time
from typing import Any, Iterator

import pytest

from defcon_ai import geo
from defcon_ai.board import Board
from defcon_ai.client import GameClient
from defcon_ai.cockpit import Cockpit
from defcon_ai.mcp_server import MatchTools, all_tools
from defcon_ai.models import BUILDINGS
from defcon_ai.toolbox import BETWEEN_BUILDINGS, NOT_THERE, Toolbox
from defcon_ai.tooling import ToolFailure


@pytest.fixture
def seat(game: GameClient) -> Iterator[dict[str, Any]]:
    """The tools of the MCP server, for a client that is in no match."""
    cockpit = Cockpit(f"127.0.0.1:{game.port}", may_start=False, program="tests")
    own = MatchTools(cockpit)
    try:
        yield {"cockpit": cockpit, "own": own, **{tool.name: tool for tool in all_tools(cockpit, match_tools=own)}}
    finally:
        cockpit.stop_watch()
        cockpit._client = None if cockpit._client is None else cockpit._client.close()      # type: ignore[func-returns-value]


def into_a_match(seat: dict[str, Any], **arguments: Any) -> str:
    seat["host_match"].call({"computer_players": 1, "territory": "europe", **arguments})
    seat["lobby"].call({"ready": True})
    for _ in range(4):
        text: str = seat["wait"].call({}).text
        if text.startswith("The match has begun."):
            return text
    raise AssertionError(text)


# ---------------------------------------------------------------------------------------------------------------------
# Placing and sailing


def test_what_is_placed_stands_where_the_answer_says(match: GameClient) -> None:
    """Two silos near Paris were one: the game accepts a building exactly five degrees from another, and never builds it."""
    match.set_speed(1)
    tools = Toolbox(Board(match))
    for what, count, near in (("silo", 2, "Paris"), ("airbase", 4, "-3.7,40.4"), ("silo", 4, "Moscow; 30,46"), ("radar", 7, None)):
        text = tools.place(what, count, near).text                              # type: ignore[arg-type]
        told = text.partition("Placed ")[2].partition(". Still to place")[0]
        time.sleep(1.0)
        tools.board.refresh()
        standing = {f"u{unit.id}": unit for unit in tools.board.units(what)}
        assert all(name in standing for name in told.replace(",", " ").replace(":", " ").split() if name[0] == "u" and name[1:].isdigit()), text
        if near == "-3.7,40.4":
            assert all(geo.distance(unit.lon, unit.lat, -3.7, 40.4) <= 10 for unit in standing.values()), "within ten degrees, or refused"
        if near == "Paris":
            assert len(standing) == 2 and min(geo.distance(unit.lon, unit.lat, 2.35, 48.86) for unit in standing.values()) < NOT_THERE
    buildings = tools.board.units(*BUILDINGS)
    assert min(geo.distance(a.lon, a.lat, b.lon, b.lat) for a in buildings for b in buildings if a is not b) >= BETWEEN_BUILDINGS - 0.05


def test_no_two_fleets_sail_to_one_point_unless_they_are_told_to(match: GameClient) -> None:
    match.set_speed(1)
    tools = Toolbox(Board(match))
    tools.place("fleet", 8, None, ["battleship"])
    tools.order(["all fleets"], "move", to="Northeast Atlantic")

    def goals() -> list[tuple[float, float]]:
        time.sleep(0.5)
        tools.board.refresh()
        return [(fleet.target["lon"], fleet.target["lat"]) if fleet.moving and fleet.target else (fleet.lon, fleet.lat) for fleet in tools.board.state.fleets]

    apart = goals()
    assert len(apart) == 8 and min(geo.distance(*a, *b) for index, a in enumerate(apart) for b in apart[index + 1:]) >= 3.9
    names = [f"f{fleet.id}" for fleet in tools.board.state.fleets][:2]
    text = tools.order(names, "move", to="-30,45").text
    assert goals()[:2] == [(-30.0, 45.0)] * 2 and "Close together will be" in text


# ---------------------------------------------------------------------------------------------------------------------
# The server


def test_a_match_with_three_computer_players(seat: dict[str, Any]) -> None:
    text = seat["host_match"].call({"computer_players": 3, "territory": "europe"}).text
    assert text.count("(computer)") == 3 and seat["cockpit"].client.status().phase == "lobby"


def test_orders_that_arrive_together_take_turns(seat: dict[str, Any]) -> None:
    """Clients may call several tools at once, and the match stands still between two calls. The game refuses orders while it does."""
    into_a_match(seat)
    answers: list[str] = []

    def call(arguments: dict[str, Any]) -> None:
        try:
            answers.append(seat["place"].call(arguments).text)
        except ToolFailure as error:
            answers.append(f"REFUSED {error.message}")

    calls = [threading.Thread(target=call, args=(arguments,)) for arguments in (
        {"what": "silo", "count": 6}, {"what": "radar", "count": 7}, {"what": "airbase", "count": 4}, {"what": "fleet", "count": 3, "ships": ["sub"] * 4})]
    for thread in calls:
        thread.start()
    for thread in calls:
        thread.join()
    assert len(answers) == 4 and not [text for text in answers if "REFUSED" in text or "paused" in text], answers


def test_time_stands_still_but_for_the_waits(seat: dict[str, Any]) -> None:
    into_a_match(seat)
    client = seat["cockpit"].client
    before = client.status().time
    time.sleep(1.5)
    assert client.status().time == before, "the model thinks"
    text = seat["wait"].call({"seconds": 60}).text
    after = client.status().time
    assert text.startswith("60 game seconds have passed.") and 60 <= after - before <= 66
    time.sleep(1.0)
    assert client.status().time == after


def test_a_wait_that_was_given_up_does_not_hold_up_the_next(seat: dict[str, Any]) -> None:
    """Somebody pressed Escape. The match ran on at 20x with nobody in it, and the next wait failed after 35 seconds."""
    into_a_match(seat)
    waiting = threading.Thread(target=lambda: seat["wait"].call({"seconds": 3000, "until": ["finished"]}))
    waiting.start()
    time.sleep(1.0)
    seat["own"].give_up()
    time.sleep(0.5)
    client = seat["cockpit"].client
    stopped = client.status().time
    began = time.monotonic()
    seat["wait"].call({"seconds": 20})
    assert time.monotonic() - began < 8 and client.status().time - stopped < 100
    waiting.join(timeout=10)
    assert not waiting.is_alive()


def test_a_commander_gives_orders_and_gets_a_brief(seat: dict[str, Any]) -> None:
    into_a_match(seat)
    orders = seat["command"].call({"submarines": "home", "dead_hand": "armed"}).text
    assert orders.startswith("ORDERS IN FORCE") and "hidden near home" in orders and 'autopilot(mode="full")' in orders
    assert "runs on by itself now, at 20x" in seat["autopilot"].call({"mode": "full"}).text
    text = seat["wait"].call({"seconds": 60}).text
    assert "BRIEF at 00:0" in text and "YOU hold Europe" in text and len(text) < 2500
    seat["wait"].call({"seconds": 60})
    left = seat["cockpit"].client.state("me").me.units_left
    assert not any(left.values()), "the rules have placed everything meanwhile"
