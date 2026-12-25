"""What becomes of an answer in which the game leaves something open. It says null, or nothing at all, and nobody may read a number or a word into that."""

from __future__ import annotations

from typing import Any

import pytest

from defcon_ai.board import Board
from defcon_ai.doctrine import moment
from defcon_ai.models import Spot, UnitDetails
from defcon_ai.report import Reporter
from defcon_ai.toolbox import Toolbox

from .small_game import SmallGame


def board_of(game: SmallGame) -> Board:
    """A board that has looked once."""
    board = Board(game)                                 # type: ignore[arg-type]
    board.refresh()
    return board


@pytest.mark.parametrize("told", [{"state": None}, {}], ids=["null", "left out"])
def test_a_silo_whose_state_nobody_knows_is_not_told_as_firing(told: dict[str, Any]) -> None:
    """Whoever believes that it fires believes that it cannot shoot down what he sends."""
    silo = {"id": 201, "type": "silo", "team": 2, "lon": 40.0, "lat": 55.0, "visible": False}
    game = SmallGame()
    game.enemies = [{**silo, **told}]
    board = board_of(game)
    assert board.shown(2).firing == 0 and moment(board) is None
    game.enemies = [{**silo, "state": "launch"}]
    board.refresh()
    assert board.shown(2).firing == 1 and "has 1 of the 1 silos that we know ready to launch" in str(moment(board))


@pytest.mark.parametrize("told", [{"lon": None, "lat": None}, {}], ids=["null", "left out"])
def test_a_missile_of_which_it_is_too_early_to_tell_may_be_for_us(told: dict[str, Any]) -> None:
    """It has no place yet where it comes down. A zero would be one, in the Gulf of Guinea, and no danger to anybody."""
    game = SmallGame()
    game.threats = {"inbound": 0, "unresolved": 1, "first_impact_in": None, "places": []}
    game.nukes = [{"id": 301, "team": 2, "mine": False, "lon": 30.0, "lat": 56.0, "altitude": 400_000, "visible": True, "estimate": {"quality": "none", **told}}]
    assert "  1 from t2 may be for you, too early to tell" in Reporter(board_of(game)).full().splitlines()


@pytest.mark.parametrize("told", [{"range": None}, {}], ids=["null", "left out"])
def test_weapons_whose_range_is_not_told_reach_everything(told: dict[str, Any]) -> None:
    """Omsk is 40 degrees from this silo."""

    class NoRanges(SmallGame):
        def unit(self, id: int) -> UnitDetails:
            return UnitDetails.read({"id": id, "type": "silo", "states": [{"name": "launch", "left": 20, "prepare": 35, "reload": 30, **told}]})

    game = NoRanges()
    tools = Toolbox(board_of(game), confirm_for=0.0)
    assert "state launch: 20 left, reaches everywhere, first 35 s after switching" in tools.options("u1").text
    assert tools.strike(["Omsk"], 1, units=["u1"]).text.startswith("1 missile ordered from u1: c27 Omsk 1")


@pytest.mark.parametrize("told", [{"max_ships": None}, {}], ids=["null", "left out"])
def test_a_fleet_is_placed_where_nobody_says_how_many_ships_have_room(told: dict[str, Any]) -> None:
    game = SmallGame(defcon=5, time=60.0)
    game.units_left = {"battleship": 2}
    game.suggest_placement = lambda *_: [Spot.read({"lon": 20.0, "lat": 58.0, "why": "open water", **told})]           # type: ignore[attr-defined]
    game.place_fleet = lambda ships, lon, lat: 1                                                                       # type: ignore[attr-defined]
    assert Toolbox(board_of(game), confirm_for=0.0).place("fleet", ships=["battleship"]).text.startswith("Placed 1 fleet of 1 battleship: f1 ")


def test_aircraft_go_home_to_where_there_is_room_for_their_kind() -> None:
    """An airbase takes ten of each, a carrier five fighters and two bombers. The nearer of the two is full of fighters, the other of bombers."""
    game = SmallGame()
    game.units = [{"id": 21, "type": "airbase", "lon": 12.0, "lat": 48.0, "state": "bombers", "fighters": 10, "bombers": 1, "nukes": 8},
                  {"id": 22, "type": "carrier", "lon": -20.0, "lat": 45.0, "state": "bombers", "fighters": 0, "bombers": 2, "nukes": 6, "fleet": 2},
                  {"id": 30, "type": "fighter", "lon": 10.0, "lat": 47.0, "state": "attack", "fuel": 40.0},
                  {"id": 31, "type": "bomber", "lon": 10.0, "lat": 47.0, "state": "naval", "fuel": 90.0}]
    assert Toolbox(board_of(game), confirm_for=0.0).order(["u30", "u31"], "land").text == "u30 lands at u22; u31 lands at u21."
