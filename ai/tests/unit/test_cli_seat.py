"""The command line and the seat at a game client: whose match may be left, and which orders belong to which match."""

from __future__ import annotations

import argparse
import os
from typing import Any

import pytest

from defcon_ai import cli, launcher
from defcon_ai.tooling import ToolFailure


class Stub:
    """A game client of which only the port matters, and whether it was told to leave."""

    port = 5999

    def __init__(self) -> None:
        self.left = False

    def leave(self) -> None:
        self.left = True

    def close(self) -> None:
        pass


class Somebody:
    def __init__(self, pid: int) -> None:
        self.pid = pid

    def __str__(self) -> str:
        return f"defcon-mcp (process {self.pid})"


def commands(**arguments: Any) -> tuple[cli.Commands, Stub]:
    made, stub = cli.Commands(argparse.Namespace(timeout=5.0, **arguments), cli.Printer(False, "never")), Stub()
    made._client = stub                             # type: ignore[assignment]
    return made, stub


def test_a_match_that_another_program_plays_is_not_left_by_accident(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DEFCON_API", raising=False)
    monkeypatch.setattr(launcher, "sitter", lambda port: Somebody(os.getpid() + 1))
    made, stub = commands(api=None)
    with pytest.raises(ToolFailure, match=r"defcon-mcp \(process \d+\) plays at the game client on port 5999.*--api 127.0.0.1:5999"):
        made.leave()
    assert not stub.left


def test_whoever_names_the_client_means_it(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(launcher, "sitter", lambda port: Somebody(os.getpid() + 1))
    made, stub = commands(api="127.0.0.1:5999")
    assert made.leave() == 0 and stub.left and "You left the match." in capsys.readouterr().out


def test_an_empty_seat_and_our_own_are_no_obstacle(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.delenv("DEFCON_API", raising=False)
    for there in (None, Somebody(os.getpid())):
        monkeypatch.setattr(launcher, "sitter", lambda port, there=there: there)
        made, stub = commands(api=None)
        assert made.leave() == 0 and stub.left
    capsys.readouterr()


# ---------------------------------------------------------------------------------------------------------------------
# Which match a mark is of


def mark(match: int | None, last: int, time: float, written: float, oldest: int = 1) -> dict[str, Any]:
    return {"match": match, "oldest": oldest, "last": last, "time": time, "written": written}


def test_the_same_number_is_the_same_match() -> None:
    assert cli._same_match(mark(7, 40, 0.0, 1000.0), mark(7, 900, 1800.0, 1200.0))          # From the lobby to DEFCON 1
    assert not cli._same_match(mark(7, 40, 100.0, 1000.0), mark(950, 990, 300.0, 4600.0))    # A rematch an hour later: another number


def test_a_game_client_that_was_started_anew_counts_from_one_again() -> None:
    assert not cli._same_match(mark(3, 500, 100.0, 1000.0), mark(3, 60, 200.0, 2000.0))      # The same number by chance, but fewer events than before


def test_yesterday_is_another_match() -> None:
    assert not cli._same_match(mark(7, 40, 100.0, 1000.0), mark(7, 900, 200.0, 1000.0 + cli.ORDERS_KEEP + 1))
    assert not cli._same_match(mark(7, 40, 100.0, 2000.0), mark(7, 900, 200.0, 1000.0))      # A clock that was set back


def test_a_long_match_whose_beginning_the_game_has_forgotten() -> None:
    early, late = mark(7, 40, 100.0, 1000.0), mark(None, 5000, 4000.0, 1400.0, oldest=3001)
    assert cli._same_match(early, late)                                                       # Nothing that is kept speaks of another match
    assert not cli._same_match(early, mark(None, 5000, 50.0, 1400.0, oldest=3001))           # But its clock has to have gone on
    assert not cli._same_match(early, mark(None, 5000, 20000.0, 1400.0, oldest=3001))        # And no faster than a game can run
    assert not cli._same_match(mark(7, 40, 100.0, 1000.0), mark(None, 5000, 4000.0, 1400.0, oldest=5))   # That event is still kept, and is not the last of its kind


def test_a_mark_that_cannot_be_read_is_of_no_match() -> None:
    assert not cli._same_match({"match": 7}, mark(7, 900, 200.0, 1200.0))
    assert not cli._same_match(mark(7, 40, 100.0, 1000.0), {"written": "soon"})
