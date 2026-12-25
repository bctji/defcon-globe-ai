"""Pictures that the game drew, and the map of letters for whoever cannot see them."""

from __future__ import annotations

import random
import re
from types import SimpleNamespace
from typing import Any, Callable

import pytest

from defcon_ai import geo
from defcon_ai.board import Board, parse_ref
from defcon_ai.errors import ApiError
from defcon_ai.eyes import EXPLAIN_EVERY, LARGEST, LEGEND, SIZES, Eyes, colour_of, image_size, markers, text_map, visual_tokens, window
from defcon_ai.ground import spots
from defcon_ai.models import Picture
from defcon_ai.tooling import ToolFailure
from defcon_ai.worldmap import is_land
from defcon_testkit.golden import check_golden
from defcon_testkit.record import PICTURE
from defcon_testkit.server import TapeServer
from defcon_testkit.world import RecordedClient, World

Seat = Callable[..., SimpleNamespace]

LETTERS = {"silo": "S", "airbase": "A", "radar": "R", "carrier": "C", "battleship": "W", "sub": "U", "fighter": "F", "bomber": "B"}


# ---------------------------------------------------------------------------------------------------------------------
# The map of letters


@pytest.mark.parametrize("moment", ["defcon5_placed", "defcon3_fighting", "defcon1_cities_hit"])
def test_the_world_in_letters(seat: Seat, moment: str) -> None:
    check_golden(f"map/{moment}.txt", text_map(seat("match", moment).board))


def test_a_closer_look_in_letters(seat: Seat) -> None:
    here = seat("match", "defcon3_fighting")
    fleet = here.board.state.fleets[3]
    check_golden("map/closer.txt", text_map(here.board, fleet.lon, fleet.lat, 6))


def test_the_map_shows_where_we_can_build_and_start_as_long_as_there_is_something_to_place(seat: Seat) -> None:
    """In letters a player could not see whose land is whose, nor where his own waters are."""
    here = seat("match", "defcon5_empty")
    check_golden("map/defcon5_empty.txt", text_map(here.board, 10.0, 52.0, 4))
    for lon, lat, zoom in ((None, None, 1.0), (10.0, 52.0, 4.0)):
        head, _, *rows, legend = text_map(here.board, lon, lat, zoom).splitlines()
        west, east, south, north = map(int, re.findall(r"(-?\d+) to (-?\d+), latitude (-?\d+) to (-?\d+)", head)[0])
        assert legend.startswith(LEGEND) and legend.endswith("  : land where you can build  ~ water where your fleets can start")
        for letter, afloat in ((":", False), ("~", True)):
            found = [(west + (column - 4.5) * (east - west) / 100, north - (row + 0.5) * (north - south) / len(rows)) for row, line in enumerate(rows) for column, sign in enumerate(line) if sign == letter]
            ours = spots(["europe"], afloat)
            assert len(found) > 10 and all(min(geo.distance(*place, *spot) for spot in ours) < 3.5 for place in found)
            assert all(is_land(*place) != afloat for place in found if zoom == 1.0)
    assert here.board.state.me
    here.board.state.me.units_left = {"radar": 0}
    assert text_map(here.board).endswith(LEGEND) and "~" not in text_map(here.board), "nothing is left to place"



@pytest.mark.parametrize("name, moment", [("match", "defcon3_fighting"), ("match", "defcon1_cities_hit"), ("seats", "allies"), ("seats", "alone"), ("spectator", "watching"), ("worlds", "six_teams")])
def test_everything_that_is_known_is_on_the_map(seat: Seat, name: str, moment: str) -> None:
    board: Board = seat(name, moment).board
    state, found = board.state, markers(board)
    assert len(found) == sum(map(len, (state.cities, state.units, state.enemies, state.allies, state.nukes)))
    places = {(marker.lon, marker.lat, marker.symbol) for marker in found}
    for unit in state.units:
        assert (unit.lon, unit.lat, LETTERS[unit.type]) in places, "ours are capitals"
    for other in [*state.enemies, *state.allies]:
        assert (other.lon, other.lat, LETTERS[other.type].lower()) in places, "those of others are small letters"
    assert sum(marker.symbol == "*" for marker in found) == len(state.nukes)
    assert {marker.symbol.upper() for marker in found} <= set("SARCWUFB*O,"), "the letters that the legend explains"


def test_units_are_drawn_over_cities(seat: Seat) -> None:
    """A city says less than a silo beside it, and a missile in flight is the most urgent of all."""
    ranks: dict[str, set[int]] = {}
    for marker in markers(seat("match", "defcon1_cities_hit").board):
        ranks.setdefault({"o": "city", ",": "city", "*": "missile"}.get(marker.symbol, "unit"), set()).add(marker.rank)
    assert max(ranks["city"]) < min(ranks["unit"]) and max(ranks["unit"]) < min(ranks["missile"])


def test_teams_have_colours() -> None:
    assert len({colour_of(team) for team in range(6)}) == 6
    assert colour_of(-1) not in {colour_of(team) for team in range(6)}
    assert colour_of(17) == colour_of(17 % 6), "also a team that should not be there"


def test_every_window_is_on_the_map() -> None:
    """Whatever is looked at, at whatever zoom: the window has the size that the zoom asks for, and what is looked at lies in it."""
    dice = random.Random(12)
    assert window(100, 50, 1) == (-180.0, -60.0, 180.0, 85.0), "zoom 1 is the whole world"
    for _ in range(3000):
        lon, lat, zoom = dice.choice([-180.0, 180.0, dice.uniform(-180, 180)]), dice.choice([-90.0, 90.0, dice.uniform(-90, 90)]), dice.uniform(1.001, 20)
        west, south, east, north = window(lon, lat, zoom)
        assert -180 <= west <= 180 and -180 <= east <= 180 and -89 <= south < north <= 89.001, (lon, lat, zoom)
        assert (east - west) % 360 == pytest.approx(360 / zoom, abs=1e-6) and north - south == pytest.approx(145 / zoom)
        assert (lon - west) % 360 == pytest.approx(180 / zoom, abs=1e-6), "it is in the middle"
        assert south - 1.001 <= max(-89, min(89, lat)) <= north + 1.001


# ---------------------------------------------------------------------------------------------------------------------
# Pictures


@pytest.fixture
def sight(seat: Seat) -> SimpleNamespace:
    """A seat whose client can draw, with eyes that ask for the size of the pictures on the tape."""
    here = seat("pictures", "seeing")
    here.tools.eyes = Eyes(here.board, *PICTURE)
    return here


def test_a_picture_from_the_game(sight: SimpleNamespace) -> None:
    eyes: Eyes = sight.tools.eyes
    picture = eyes.look()
    assert picture is not None and picture.view == "map" and picture.media_type == "image/png"
    assert image_size(picture.image) == (picture.width, picture.height) == PICTURE
    assert (eyes.taken, eyes.tokens) == (1, visual_tokens(*PICTURE))
    assert eyes.blind is None and eyes.can_see()


def test_the_marks_of_a_picture_are_names_that_can_be_used(sight: SimpleNamespace) -> None:
    picture = sight.tools.eyes.look()
    assert picture is not None and picture.marks
    for mark in picture.marks:
        assert 0 <= mark["x"] < picture.width and 0 <= mark["y"] < picture.height
        assert parse_ref(str(mark["id"])) is not None, mark


def test_the_tool_shows_the_picture(sight: SimpleNamespace) -> None:
    outcome = sight.tools.look(zoom=1)
    assert [picture.width for picture in outcome.pictures] == [PICTURE[0]]
    assert outcome.text.startswith("Picture at 00:00:0") and "u57 is your unit" in outcome.text
    closer = sight.tools.look("10,50", 4, "globe", ["radar"])
    assert closer.pictures[0].view == "globe" and "The earth as a globe, centred on 10E 50N, zoom 4" in closer.text


def test_the_long_explanation_comes_back_now_and_then(sight: SimpleNamespace) -> None:
    captions = []
    for _ in range(2 * EXPLAIN_EVERY + 1):
        picture = sight.tools.eyes.look()
        captions.append(len(sight.tools.eyes.caption(picture)))
    long = [index for index, length in enumerate(captions) if length == max(captions)]
    assert long == [0, EXPLAIN_EVERY, 2 * EXPLAIN_EVERY]


def test_a_model_without_eyes_gets_letters(sight: SimpleNamespace) -> None:
    sight.tools.pictures = False
    outcome = sight.tools.look()
    assert outcome.pictures == [] and outcome.text.startswith("Map at 00:00:0") and LEGEND in outcome.text


def test_a_client_that_cannot_draw_says_why_and_is_not_asked_again(seat: Seat) -> None:
    here = seat("match", "defcon3_scouting")
    outcome = here.tools.look("Paris", 5)
    assert outcome.pictures == []
    assert outcome.text.startswith("The game client runs without graphics. Here is the map as text.\nMap at 00:13:")
    assert not any(method == "screenshot" for method, _ in here.world.asked), "`status` has said it already"


@pytest.mark.parametrize("code, reason", [("no_graphics", "This client can not draw pictures."), ("unknown_method", "This version of the game cannot take pictures yet.")])
def test_an_older_game_does_not_say_that_it_is_blind(server: Callable[..., TapeServer], connect: Any, code: str, reason: str) -> None:
    """No `can_see` in its status, and a refusal when it is asked. After that nobody asks again."""
    game = server("match", "defcon3_scouting")
    status = {name: value for name, value in game.world.result("status").items() if name != "can_see"}
    game.answers["status"] = lambda params: {"result": status}
    game.answers["screenshot"] = lambda params: {"error": {"code": code, "message": "This client can not draw pictures."}}
    board = Board(connect(game))
    board.refresh()
    eyes = Eyes(board)
    assert eyes.can_see() and eyes.look() is None and eyes.blind == reason
    assert not eyes.can_see() and eyes.look() is None
    assert len(game.asked("screenshot")) == 1


def test_other_refusals_are_raised(sight: SimpleNamespace) -> None:
    client: RecordedClient = sight.client
    for params in ({"view": "inside"}, {"width": 10, "height": 10}):
        with pytest.raises(ApiError) as refused:
            client.request("screenshot", params)
        assert refused.value.code == "bad_params"


def test_the_size_can_be_chosen_up_to_a_limit(server: Callable[..., TapeServer], connect: Any) -> None:
    game = server("pictures", "seeing")
    drawn = World.at("pictures", "seeing").answer("screenshot", {"view": "map", "zoom": 1.0, "width": PICTURE[0], "height": PICTURE[1], "marks": True, "interface": False})
    game.answers["screenshot"] = lambda params: drawn
    board = Board(connect(game))
    board.refresh()
    Eyes(board).look()
    Eyes(board).look(view="globe")
    Eyes(board, 5000, 5000).look()
    Eyes(board).look(width=300, height=200, marks=False)
    asked = [(params["view"], params["width"], params["height"], params["marks"]) for params in game.asked("screenshot")]
    assert asked == [("map", *SIZES["map"], True), ("globe", *SIZES["globe"], True), ("map", LARGEST, LARGEST, True), ("map", 300, 200, False)]


def test_a_game_that_leaves_out_the_size(server: Callable[..., TapeServer], connect: Any) -> None:
    """The header of the PNG knows it."""
    game = server("pictures", "seeing")
    drawn = World.at("pictures", "seeing").answer("screenshot", {"view": "map", "zoom": 1.0, "width": PICTURE[0], "height": PICTURE[1], "marks": True, "interface": False})
    del drawn["result"]["width"], drawn["result"]["height"]
    game.answers["screenshot"] = lambda params: drawn
    board = Board(connect(game))
    board.refresh()
    picture = Eyes(board).look()
    assert picture is not None and (picture.width, picture.height) == PICTURE


def test_what_a_picture_costs() -> None:
    assert visual_tokens(*SIZES["map"]) == 1352 and visual_tokens(*SIZES["globe"]) == 1334, "the numbers in the README"
    assert visual_tokens(1, 1) == 1 and visual_tokens(28, 28) == 1 and visual_tokens(29, 28) == 2


@pytest.mark.parametrize("data", [b"", b"\x89PNG", b"GIF89a" + b"\x00" * 30, b"\x89PNG\r\n\x1a\n" + b"\x00" * 30])
def test_what_is_no_png_has_no_size(data: bytes) -> None:
    assert image_size(data) == (0, 0)


def test_captions_name_the_hemisphere() -> None:
    """Without a board: only the words."""
    eyes = Eyes(Board(RecordedClient(World.at("pictures", "seeing"))))
    text = eyes.caption(Picture(width=10, height=10, view="map", lon=-73.6, lat=-40.2, zoom=2.5, time=3725.0))
    assert text == "Picture at 01:02:05: The flat map, centred on 74W 40S, zoom 2.5, 10x10 pixels, north is up."


def test_looking_at_what_is_not_there(seat: Seat) -> None:
    here = seat("match", "defcon3_scouting")
    for nowhere in ("Atlantis", "u4711", "f4711", "e4711"):
        with pytest.raises(ToolFailure):
            here.tools.look(nowhere)


def test_looking_at_an_enemy(seat: Seat) -> None:
    here = seat("match", "defcon3_scouting")
    enemy = here.board.state.enemies[0]
    west, south, east, north = window(enemy.lon, enemy.lat, 8)
    assert f"longitude {west:.0f} to {east:.0f}, latitude {south:.0f} to {north:.0f}, north is up" in here.tools.look(f"e{enemy.id}", 8).text
