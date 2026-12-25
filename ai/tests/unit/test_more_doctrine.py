"""Standing orders once more: words that name nothing which can be hit, orders that contradict earlier ones, and moments at which there is nothing to ask."""

from __future__ import annotations

from typing import Any

import pytest

from defcon_ai.board import Board, Launch
from defcon_ai.client import GameClient
from defcon_ai.doctrine import FIRST_EXCHANGE, Doctrine, moment
from defcon_ai.models import Enemy, State, Status, Team
from defcon_ai.tooling import ToolFailure


@pytest.mark.parametrize("word", ["u12", "f1", "m301", "t", "c", "e"])
def test_only_what_can_be_hit_is_a_target(word: str) -> None:
    """Our own units and fleets, missiles, and a letter without its number. If such an order passed, it would hold for the whole match and do nothing."""
    for name in ("first", "spare"):
        with pytest.raises(ToolFailure, match=f'{name} takes short names from the report.*"{word}" is none'):
            Doctrine().changed({name: ["t1", word]})


@pytest.mark.parametrize("nobody", ["", " ", [""], []])
def test_every_way_to_name_nobody_takes_the_order_back(nobody: Any) -> None:
    """`defcon orders spare=` at a shell, and what small models write for "none"."""
    before = Doctrine(first=["t1"], spare=["t2"])
    assert before.changed({"spare": nobody}) == Doctrine(first=["t1"])
    assert before.changed({"first": nobody}) == Doctrine(spare=["t2"])


@pytest.mark.parametrize("before, then", [({"spare": ["t1"]}, {"first": ["t1"]}), ({"first": ["c4", "t2"]}, {"spare": ["t2"]})])
def test_nobody_is_spared_and_hit_first_by_two_orders_one_after_the_other(before: dict[str, Any], then: dict[str, Any]) -> None:
    orders = Doctrine().changed(before)
    with pytest.raises(ToolFailure, match="cannot be hit first and spared"):
        orders.changed(then)
    assert orders.changed({**{name: [] for name in before}, **then}) == Doctrine(**then), "whoever takes the other order back at the same time may"


def test_the_fiercest_keep_nothing_back() -> None:
    assert Doctrine.of_fierceness(0.6) == Doctrine.of_fierceness(1) == Doctrine(silos="all_out", doomsday="at_once")


# ---------------------------------------------------------------------------------------------------------------------
# When there is nothing to ask


def board_at(time: float, defcon: int = 1, phase: str = "playing", silos: list[str | None] | None = None, launched: float | None = None) -> Board:
    board = Board(GameClient())                                 # Never connects: nothing here asks the game
    board.status = Status(phase=phase, defcon=defcon)
    enemies = [Enemy(id=100 + number, type="silo", team=1, state=state) for number, state in enumerate(silos or [])]
    board.state = State(time=time, defcon=defcon, teams=[Team(id=1, name="Player 1", population=80_000_000)], enemies=enemies)
    if launched is not None:
        board.launches.append(Launch(1, launched, 1, 0.0, 0.0))
    return board


@pytest.mark.parametrize("phase", ["idle", "connecting", "lobby", "finished"])
def test_nobody_is_asked_for_orders_when_no_match_is_played(phase: str) -> None:
    """The board still has what it read last, and every moment comes only once: told in the lobby, it would not come again when it counts."""
    assert moment(board_at(20.0, 5, phase)) is None and moment(board_at(1900.0, 1, phase, ["launch"])) is None
    assert moment(board_at(20.0, 5)) is not None and moment(board_at(1900.0, 1, silos=["launch"])) is not None


def test_a_silo_of_which_we_only_know_the_place_is_not_said_to_fire() -> None:
    """The game does not tell the state of a silo that is only remembered."""
    assert moment(board_at(1900.0, silos=[None, "defend"])) is None
    found = moment(board_at(1900.0, silos=[None, "defend", "launch"]))
    assert found is not None and "has 1 of the 3 silos that we know ready to launch" in found.why


def test_the_first_exchange_is_no_news_any_more_after_a_while() -> None:
    first = 1820.0
    names = {time: found.name if (found := moment(board_at(first + time, launched=first))) else None for time in (FIRST_EXCHANGE - 1, FIRST_EXCHANGE, 4 * FIRST_EXCHANGE - 1, 4 * FIRST_EXCHANGE)}
    assert list(names.values()) == [None, "first_exchange_over", "first_exchange_over", None]
