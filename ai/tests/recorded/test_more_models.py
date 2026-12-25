"""Answers of the real game once more: whose units are whose, who has won, and whether it knows the words that we know."""

from __future__ import annotations

import dataclasses
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

import pytest

from defcon_ai.board import Board
from defcon_ai.eyes import markers
from defcon_ai.models import Hello, Impact, Record, Spot, State, Status, Target, UnitDetails, Waypoint
from defcon_testkit import knows
from defcon_testkit.record import command
from defcon_testkit.server import TapeServer
from defcon_testkit.tape import tape


def test_our_ally_and_the_enemy_keep_their_own_units(seat: Callable[..., SimpleNamespace]) -> None:
    """t2 has just left our alliance, so that what was shown to us by a friend belongs to somebody whom we may have to shoot at."""
    board: Board = seat("seats", "betrayed").board
    assert {unit.team for unit in board.state.allies} == {1} and {enemy.team for enemy in board.state.enemies} == {2}
    drawn = {(marker.lon, marker.lat) for marker in markers(board)}
    for section in ("allies", "enemies"):
        assert {(unit["lon"], unit["lat"]) for unit in board.state.raw[section]} <= drawn


@knows("match")
@pytest.mark.parametrize(("winner", "crowns"), [(0, 1), (None, 0)])
def test_a_match_that_nobody_has_won_has_no_winner(server: Callable[..., TapeServer], capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
                                                   winner: int | None, crowns: int) -> None:
    """`defcon status` after the end. The tape has a match that team 0 has won, and here it ends in a draw as well."""
    monkeypatch.setenv("DEFCON_AI_HOME", str(tmp_path))
    game = server("match", "finished")
    status: dict[str, Any] = game.world.result("status")
    assert (status["winner"], status["draw"]) == (0, False)
    game.answers["status"] = lambda params: {"result": {**status, "winner": winner, "draw": winner is None}}
    assert command(["status", "--api", game.address]) == 0
    printed = capsys.readouterr().out
    assert "FINISHED" in printed and printed.count("WINNER") == crowns


def test_every_field_that_we_know_is_one_that_the_game_sends() -> None:
    """What is misspelt here is no error anywhere: it keeps its default for ever, and whoever asks for it believes that."""
    sent: dict[type[Record], set[str]] = defaultdict(set)

    def take(record: Record) -> None:
        sent[type(record)] |= set(record.raw)
        for field in dataclasses.fields(record):
            value = getattr(record, field.name)
            for part in value if isinstance(value, list) else [value]:
                if isinstance(part, Record):
                    take(part)

    take(Hello.read(tape("match").about["game"]))
    kinds: dict[str, type[Record]] = {"status": Status, "state": State, "unit": UnitDetails, "impact": Impact}
    lists: dict[str, tuple[str, type[Record]]] = {"targets": ("targets", Target), "suggest_placement": ("places", Spot)}
    for exchange in [*tape("match").during("defcon5_empty"), *tape("match").during("defcon1_cities_hit")]:
        if exchange.method in kinds and not exchange.refused:
            take(kinds[exchange.method].read(exchange.result))
        elif exchange.method in lists and not exchange.refused:
            section, kind = lists[exchange.method]
            for entry in exchange.result[section]:
                take(kind.read(entry))
    sent[Waypoint].add("eta")                           # The game calls it `in`, which is no name for a field
    assert len(sent) == 23
    assert {kind.__name__: missing for kind, names in sent.items() if (missing := {field.name for field in dataclasses.fields(kind)} - {"raw"} - names)} == {
        "Me": {"unit_costs"}}, "which there are only in matches where units have a price"
