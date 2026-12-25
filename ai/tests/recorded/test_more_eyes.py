"""Eyes held against what the game says: how large a picture can be, what it answers to a wish that it does not grant, whose unit has which name, and where cities lie."""

from __future__ import annotations

import re
from types import SimpleNamespace
from typing import Any, Callable

import pytest

from defcon_ai.board import Board
from defcon_ai.errors import ApiError
from defcon_ai.eyes import EXPLAIN_EVERY, Eyes
from defcon_ai.worldmap import Marker, draw
from defcon_testkit.album_stage import Stage
from defcon_testkit.record import PICTURE
from defcon_testkit.server import TapeServer
from defcon_testkit.world import World

Seat = Callable[..., SimpleNamespace]
USUAL = {"view": "map", "zoom": 1.0, "width": PICTURE[0], "height": PICTURE[1], "marks": True, "interface": False}


def test_no_picture_is_asked_for_that_is_larger_than_the_game_can_draw() -> None:
    limits = re.search(r"between (\d+) and (\d+)", World.at("pictures", "seeing").answer("screenshot", {"width": 10, "height": 10})["error"]["message"])
    assert limits is not None
    stage = Stage([])
    board = Board(stage)                                        # type: ignore[arg-type]
    board.refresh()
    Eyes(board, 5000, 5000).look()
    assert stage.pictures[-1]["size"] == (int(limits[2]), int(limits[2]))


def test_a_wish_that_the_game_refuses_is_answered_in_its_own_words(server: Callable[..., TapeServer], connect: Any) -> None:
    """Only a client that cannot draw at all is blind. This one draws the next picture."""
    game, tape = server("pictures", "seeing"), World.at("pictures", "seeing")
    refused, picture = tape.answer("screenshot", {"zoom": 99}), tape.answer("screenshot", USUAL)
    game.answers["screenshot"] = lambda params: refused if params["zoom"] > 20 else picture
    board = Board(connect(game))
    board.refresh()
    eyes = Eyes(board)
    with pytest.raises(ApiError, match="'zoom' has to be between 1 and 20"):
        eyes.look(zoom=99)
    assert eyes.blind is None and eyes.look() is not None


def test_every_caption_says_whose_unit_has_which_name(seat: Seat) -> None:
    """The names on a picture come from the game. Seven of eight captions are short, and have to say it as well."""
    here = seat("pictures", "seeing")
    eyes = Eyes(here.board, *PICTURE)
    for _ in range(EXPLAIN_EVERY):
        picture = eyes.look()
        assert picture is not None and {mark["label"][0] for mark in picture.marks if mark["type"] == "silo" and mark["team"] == here.board.me} == {"u"}
        text = eyes.caption(picture)
        assert re.search(r"\bu your unit\b|\bu57 is your unit\b", text) and re.search(r"\be somebody else's unit\b|\be210 a unit of somebody else\b", text)


def test_the_map_of_a_land_has_all_its_cities(seat: Seat) -> None:
    """Three hundred of them, fifty in each land."""
    here = seat("worlds", "six_teams")
    lands = {team.id: team.territories for team in here.board.status.teams}
    places = [(land, city) for city in here.board.state.cities for land in lands[city.team]]
    assert len(places) == 300 and len({land for land, _ in places}) == 6
    assert [f"{city.name}, {land}" for land, city in places if not any("X" in line for line in draw([Marker(city.lon, city.lat, "X")], land, 20))] == []
