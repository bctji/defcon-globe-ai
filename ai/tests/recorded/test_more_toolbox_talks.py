"""Words and deals in recorded matches: as the first thing that a program does in a match, and from a shell, where every command is a program of its own."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

import pytest

from defcon_ai import cli
from defcon_ai import client as client_module
from defcon_ai.board import Board
from defcon_ai.toolbox import Toolbox
from defcon_ai.tooling import ToolFailure
from defcon_testkit import defect, knows
from defcon_testkit.record import command
from defcon_testkit.server import TapeServer
from defcon_testkit.world import Clock, RecordedClient, World


@defect("toolbox.py:1469-1471", "the board is only read again if it says that a match is running, and one that has never been read does not say so. A program that has just sat "
                                "down in a running match, as the MCP server after a new start, hears that there is no other team, however often it tries", raises=ToolFailure, at="You may join us")
def test_a_private_word_can_be_the_first_thing_that_somebody_does_in_a_match(clock: Clock) -> None:
    client = RecordedClient(World.at("seats", "open_vote", obliging=True))
    tools = Toolbox(Board(client))
    assert tools.chat("Hello", "all").text == "Said to all: Hello"
    tools.chat("You may join us", "t2")
    assert client.world.orders()[1:] == [("chat", {"text": "You may join us", "to": 2})]


@knows("match")
@defect("toolbox.py:1430-1433", "the toolbox remembers that it has asked, and at a shell every command has a toolbox of its own. `Call this again if you want that`, says "
                                "the answer, and the next call gets the same answer: whoever plays from a shell has no ceasefire as long as a missile of his is in the air")
def test_a_ceasefire_can_be_had_from_a_shell(server: Callable[..., TapeServer], clock: Clock, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
                                             tmp_path: Path) -> None:
    for module in (cli, client_module):
        monkeypatch.setattr(module, "time", clock)
    monkeypatch.delenv("DEFCON_API_TOKEN", raising=False)
    monkeypatch.setenv("DEFCON_AI_HOME", str(tmp_path / "home"))
    game = server("match", "defcon1_strike", obliging=True)
    assert command(["diplomacy", "ceasefire", "t1", "--api", game.address]) == 1
    printed = capsys.readouterr()
    assert "5 missiles of yours are on the way to t1 Player 1" in printed.err and "Call this again if you want that." in printed.err
    command(["diplomacy", "ceasefire", "t1", "--api", game.address])
    assert game.world.orders() == [("ceasefire", {"team": 1, "on": True})]
