"""The MCP server at a real game: who comes to a match that runs already, what he is told about it, and what the game itself says to somebody who is in none."""

from __future__ import annotations

from typing import Any, Callable, Iterator

import pytest

from defcon_ai.cockpit import Cockpit
from defcon_ai.errors import DefconError
from defcon_ai.mcp_server import all_tools
from defcon_ai.toolbox import plain
from defcon_testkit import defect
from defcon_testkit.server import TapeServer

Hear = Callable[..., str]


@pytest.fixture
def hear(server: Callable[..., TapeServer], clock: Any) -> Iterator[Hear]:
    """What a model hears when it uses a tool at this moment."""
    cockpits: list[Cockpit] = []

    def use(source: str, moment: str, tool: str, **arguments: Any) -> str:
        game = server(source, moment)
        game.answers["join"] = lambda params: {"result": {}}
        cockpits.append(Cockpit(game.address, may_start=False, interval=3600.0))
        try:
            return next(entry for entry in all_tools(cockpits[-1]) if entry.name == tool).call(arguments).text
        except DefconError as error:
            return plain(error.message)                                 # As the server passes it on

    yield use
    for cockpit in cockpits:
        cockpit.close()


def test_who_comes_too_late_hears_that_he_can_only_watch(hear: Hear) -> None:
    """The game does not say so in its answer: he has no team, and every order that he gives is refused. Only who has been in this match before gets his team back."""
    late = hear("spectator", "watching", "join_match", address="10.0.0.7", player_name="Guest")
    back = hear("match", "defcon3_scouting", "join_match", address="10.0.0.7", player_name="Guest")
    assert late.startswith("This match is running already, so you can only watch it: you have no team and give no orders.") and "leave_match and host one" in late
    assert back == "You joined a match that is running already. Call situation(full=true) to see where you stand."


@defect("toolbox.py:79-99, mcp_server.py:902", "what the game says is put into the words of the tools, but not this: Call host to open one, or join to enter one. The tools are called "
        "host_match and join_match, and a small model does as it is told: There is no tool host")
def test_who_is_in_no_match_hears_of_tools_that_there_are(hear: Hear) -> None:
    assert "Use host_match or join_match" in hear("lobby", "idle", "wait")
    told = hear("lobby", "idle", "set_speed", speed=5)
    assert told.startswith("You are not in a match.")
    assert "Call host to" not in told
