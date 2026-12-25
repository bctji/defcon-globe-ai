"""What a model is told about a picture: every sign that the game draws, and what has no label."""

from __future__ import annotations

from typing import Any

import pytest
from defcon_testkit.album_stage import CITY, Stage

from defcon_ai.board import Board
from defcon_ai.eyes import EXPLAIN_EVERY, LAYER_SAYS, LAYERS, Eyes
from defcon_ai.models import Picture


@pytest.fixture
def eyes() -> Eyes:
    """The eyes of Europe, which has a silo (u1), a radar (u2) and the carrier u3 in the fleet f7."""
    board = Board(Stage([]))        # type: ignore[arg-type]
    board.refresh()
    return Eyes(board)


def mark(id: int, type: str, team: int, shown: bool = True) -> dict[str, Any]:
    """As the engine sends it: `shown` is only there if a label found no room."""
    letter = {"fleet": "f", "city": "c"}.get(type, "u" if team == 0 else "e")
    return {"id": id, "label": f"{letter}{id % CITY}", "type": type, "team": team, "x": 5, "y": 5, **({} if shown else {"shown": False})}


def picture(*marks: dict[str, Any], view: str = "map") -> Picture:
    return Picture(width=1456, height=728, view=view, lon=12.0, lat=48.0, zoom=3.0, time=2055.0, marks=list(marks))


def test_the_first_caption_explains_every_sign(eyes: Eyes) -> None:
    eyes.look(12.0, 48.0, 3.0)
    text = eyes.caption(picture(mark(1, "silo", 0)))
    for sign in ("Diamonds are cities", "white discs or orange rings explosions", "like a triangle while it fires", "a radar like a dish", "drawn in grey was there when it was last seen",
                 '"3 IN FLIGHT"', '"3 IN QUEUE"', "yellow radiation sign", "Red circles are what your weapons are ordered to hit", "u57 is your unit", "Trust the label"):
        assert sign in text
    assert len(text) < 2000, "a small model has to read it, too"


def test_a_layer_is_explained_whenever_it_was_asked_for(eyes: Eyes) -> None:
    """The long explanation comes with every eighth picture. What a square around a silo means has to be said with the picture that has squares."""
    eyes.look()
    for layer in LAYERS:
        eyes.look(layers=[layer])
        text = eyes.caption(picture(mark(1, "silo", 0)))
        assert LAYER_SAYS[layer] in text and not any(LAYER_SAYS[other] in text for other in LAYERS if other != layer)
        assert "Diamonds" not in text and len(text) < 520
    eyes.look()
    assert not any(says in eyes.caption(picture(mark(1, "silo", 0))) for says in LAYER_SAYS.values()), "without a wish it is the usual one, which the long explanation has told"


def test_no_layer_is_no_layer(eyes: Eyes) -> None:
    eyes.look(layers=[])
    assert not any(says in eyes.caption(picture(mark(1, "silo", 0))) for says in LAYER_SAYS.values())


def test_what_has_no_label_is_counted(eyes: Eyes) -> None:
    """A battle at sea hides names, and a model must not take what it can read for all there is. The ships of a named fleet are not missed."""
    eyes.look()
    eyes.look()
    crowd = [mark(1, "silo", 0), mark(7, "fleet", 0), mark(3, "carrier", 0, False), mark(50, "battleship", 2, False), mark(51, "fighter", 1, False), mark(52, "fighter", 1, False),
             mark(CITY, "city", 0, False), mark(CITY + 1, "city", 0, False)]
    assert eyes.caption(picture(*crowd)).endswith("Without a label for lack of room: 2 fighters, 2 cities, 1 battleship. Zoom in to see their names.")
    crowd[1]["shown"] = False
    assert "1 carrier" in eyes.caption(picture(*crowd)), "nothing in the picture names this ship now"
    assert "Without a label" not in eyes.caption(picture(mark(1, "silo", 0), mark(2, "radar", 0)))


def test_a_clean_picture_says_nothing_about_labels(eyes: Eyes) -> None:
    for _ in range(EXPLAIN_EVERY + 1):
        eyes.look(marks=False)
        assert "label" not in eyes.caption(picture()).lower()
