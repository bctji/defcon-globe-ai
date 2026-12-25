"""Once more what a map of letters shows and what a picture is said to show: for a model without eyes the letters are all there is, and one that sees has only our word
for what the signs of the game mean."""

from __future__ import annotations

import re
from typing import Any

import pytest

from defcon_ai.board import CITY_IDS, Board
from defcon_ai.client import GameClient
from defcon_ai.eyes import Eyes, markers, text_map
from defcon_ai.models import City, Enemy, Me, Missile, State, Unit
from defcon_testkit.album_stage import Stage


def board_with(**state: Any) -> Board:
    """We are t0."""
    board = Board(GameClient())                                 # Never connects: nothing here asks the game
    board.state = State(**{"time": 2400.0, "defcon": 1, "me": Me(team=0), **state})
    return board


def drawn(board: Board) -> list[str]:
    """The map of the world without its title, the ruler above it, the degrees at its left and the line that explains it."""
    return [line[5:] for line in text_map(board).splitlines()[2:-1]]


# ---------------------------------------------------------------------------------------------------------------------
# The map of letters


@pytest.mark.parametrize("type", ["silo", "airbase", "radar", "battleship", "carrier", "sub", "fighter", "bomber"])
def test_the_line_below_the_map_says_what_its_letters_stand_for(type: str) -> None:
    board = board_with(units=[Unit(id=1, type=type, lon=-30.0, lat=40.0)], enemies=[Enemy(id=2, type=type, team=2, lon=-30.0, lat=20.0)])
    ours, theirs = (letter for line in drawn(board) for letter in line if letter.isalpha())
    assert ours.isupper() and theirs == ours.lower()
    assert re.search(rf"(^|  ){ours} {type}  ", text_map(board).splitlines()[-1])


def test_a_missile_stands_where_it_flies() -> None:
    """A letter is 3.6 degrees wide, counted from 180 west, and a line 7.25 degrees high, counted from 85 north."""
    found = [(line.index("*"), number) for number, line in enumerate(drawn(board_with(nukes=[Missile(id=1, team=2, lon=-30.0, lat=40.0)]))) if "*" in line]
    assert found == [(41, 6)]


def test_a_missile_has_the_colour_of_whoever_has_fired_it() -> None:
    """The one that his cities have."""
    cities = [City(id=CITY_IDS + team, team=team, lon=10.0 * team, lat=50.0) for team in (0, 2)]
    found = markers(board_with(cities=cities, nukes=[Missile(id=900, team=0, mine=True, lon=-30.0), Missile(id=901, team=2, lon=-20.0)]))
    colours = {symbol: [marker.colour for marker in found if marker.symbol == symbol] for symbol in (",", "*")}
    assert colours["*"] == colours[","] and len(set(colours["*"])) == 2


def test_a_city_is_as_large_as_the_number_of_people_who_are_left_in_it() -> None:
    """Paris stands, and of Moscow, farther to the right in the same line, hardly anything is left."""
    cities = [City(id=CITY_IDS, name="Paris", team=1, lon=2.0, lat=49.0, population=11_900_000, population_start=11_900_000),
              City(id=CITY_IDS + 1, name="Moscow", team=2, lon=38.0, lat=56.0, population=100_000, population_start=13_200_000)]
    assert [letter for line in drawn(board_with(cities=cities)) for letter in line if letter not in " ."] == ["o", ","]


@pytest.mark.parametrize(("lon", "lat", "shown"), [(0.0, 52.0, "longitude -30 to 30, latitude 40 to 64"), (32.0, 0.0, "longitude 2 to 62, latitude -12 to 12")],
                         ids=["London", "Kampala"])
def test_a_closer_look_at_a_place_whose_longitude_or_latitude_is_zero(lon: float, lat: float, shown: str) -> None:
    assert text_map(board_with(), lon, lat, zoom=6.0).startswith(f"Map at 00:40:00, DEFCON 1: {shown}, north is up")


# ---------------------------------------------------------------------------------------------------------------------
# Pictures


def test_a_client_that_gets_its_window_later_is_asked_again() -> None:
    stage = Stage([], sees=False)
    board = Board(stage)                                        # type: ignore[arg-type]
    board.refresh()
    eyes = Eyes(board)
    assert eyes.look() is None and eyes.blind == "The game client runs without graphics."
    stage.sees = True
    board.refresh()
    assert eyes.look() is not None and eyes.blind is None


def test_what_flies_is_told_from_what_only_waits() -> None:
    """The game writes both next to a red sign. Whoever mixes them up sends a second strike after the first, or none at all."""
    board = Board(Stage([]))                                    # type: ignore[arg-type]
    board.refresh()
    eyes = Eyes(board)
    picture = eyes.look()
    assert picture is not None
    text = eyes.caption(picture)
    assert re.search(r'"3 IN FLIGHT"[^,"]* your missiles on their way', text) and re.search(r'"3 IN QUEUE"[^."]* ordered and not fired yet', text)
