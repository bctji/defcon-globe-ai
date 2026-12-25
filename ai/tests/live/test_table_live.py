"""A table at which others can talk, on the engine: two seats with the tools that language models have, and a script."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any, Iterator

import pytest

from defcon_ai import launcher
from defcon_ai.client import GameClient
from defcon_ai.cockpit import Cockpit
from defcon_ai.errors import DefconError
from defcon_ai.mcp_server import MatchTools, all_tools


def sit(port: int) -> dict[str, Any]:
    cockpit = Cockpit(f"127.0.0.1:{port}", may_start=False, program="tests")
    return {"cockpit": cockpit, **{tool.name: tool for tool in all_tools(cockpit, match_tools=MatchTools(cockpit))}}


@pytest.fixture
def table(game: GameClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[tuple[dict[str, Any], dict[str, Any]]]:
    """Marshal hosts and Envoy has joined. Both are in the lobby."""
    monkeypatch.setenv("DEFCON_AI_HOME", str(tmp_path))
    try:
        guest = launcher.start(name="Guest", port=launcher.free_port(5400), eyes=False)
    except DefconError as error:
        pytest.skip(f"no second game client can be started here: {error.message}")
    seats = sit(game.port), sit(guest.port)
    try:
        seats[0]["host_match"].call({"computer_players": 1, "player_name": "Marshal", "territory": "russia"})
        connection = game.status().connection
        assert connection is not None
        seats[1]["join_match"].call({"address": f"127.0.0.1:{connection.port}", "player_name": "Envoy", "territory": "europe"})
        yield seats
    finally:
        for seat in reversed(seats):
            seat["cockpit"].close()
        launcher.stop(guest)


def meanwhile(tool: Any, **arguments: Any) -> tuple[threading.Thread, list[str]]:
    """Calls a tool in another thread. Its answer is in the list when the thread has ended."""
    answers: list[str] = []
    thread = threading.Thread(target=lambda: answers.append(tool.call(arguments).text))
    thread.start()
    return thread, answers


def test_two_who_can_talk(table: tuple[dict[str, Any], dict[str, Any]]) -> None:
    marshal, envoy = table
    # In the lobby: a private line wakes the one who waits there, and he can answer it
    waiting, heard = meanwhile(marshal["wait"])
    time.sleep(1.5)
    assert envoy["chat"].call({"text": "Shall we leave each other alone until minute 40?", "to": "Marshal"}).text.startswith("Said to t0 Marshal alone")
    waiting.join(timeout=10)
    assert heard and 't2 Envoy to you alone: "Shall we leave each other alone until minute 40?"' in heard[0]
    marshal["chat"].call({"text": "Agreed. For now.", "to": "Envoy"})
    time.sleep(1.0)
    assert 't0 Marshal to you alone: "Agreed. For now."' in envoy["lobby"].call({"ready": True}).text
    marshal["lobby"].call({"ready": True})
    for seat, other in ((marshal, "t2 Envoy"), (envoy, "t0 Marshal")):
        text = seat["wait"].call({}).text
        assert text.startswith("The match has begun.") and f"AT THE TABLE: {other} can talk" in text and "t1 is a script of the game and never answers." in text
    client = marshal["cockpit"].client
    assert client.status().speeds_allowed == [1, 5, 10, 20], "nobody can stop the match for the others"
    # It hurries when nobody thinks
    for seat in table:
        seat["set_speed"].call({"speed": 20, "while_thinking": 1})
    time.sleep(1.0)
    assert client.status().speed == 1
    first, _ = meanwhile(envoy["wait"], seconds=400)
    time.sleep(1.5)
    assert client.status().speed == 1, "one of them still thinks"
    second, _ = meanwhile(marshal["wait"], seconds=60)
    time.sleep(1.5)
    assert client.status().speed == 20
    second.join(timeout=20)
    marshal["chat"].call({"text": "Is that how you keep a border?", "to": "all"})
    first.join(timeout=20)
    # A line comes with whatever the other one does next, once, and the whole conversation can be read again
    envoy["chat"].call({"text": "It only looks for fish.", "to": "t0"})
    time.sleep(1.5)
    assert 't2 Envoy to you alone: "It only looks for fish."' in marshal["place"].call({"what": "silo", "count": 1}).text
    said = marshal["chat"].call({}).text.splitlines()
    assert [line.split(" ", 3)[3].split(":")[0] for line in said[1:]] == ["t2 Envoy to you alone", "you to t2 Envoy alone", "you to all", "t2 Envoy to you alone"]
