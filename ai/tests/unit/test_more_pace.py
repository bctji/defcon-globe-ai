"""The word that lets a match go on gets lost on its way."""

from __future__ import annotations

import pytest

from defcon_ai.errors import ApiError, ConnectionLost, RequestTimeout

from .test_pace import Game, paced, slept  # noqa: F401 (nobody waits for real)


class Deaf(Game):
    """It does not hear the first word after `trouble` has been set."""

    trouble: Exception | None = None
    asked = 0

    def set_speed(self, speed: int) -> None:
        self.asked += 1
        trouble, self.trouble = self.trouble, None
        if trouble:
            raise trouble
        super().set_speed(speed)


@pytest.mark.parametrize("trouble, asked, speed", [(ConnectionLost("gone"), 2, 20), (RequestTimeout("too slow"), 2, 20), (ApiError("The host has fixed the speed.", "not_permitted"), 1, 0)],
                         ids=["the connection breaks", "no answer", "a refusal"])
def test_a_match_that_stands_still_is_told_again_to_go_on(trouble: Exception, asked: int, speed: int) -> None:
    """Whoever is refused does not ask twice for the same."""
    game = Deaf()
    turn = paced(game)
    assert turn.think() and game.status().speed == 0
    game.trouble, game.asked = trouble, 0
    turn.go()
    assert game.asked == asked and game.status().speed == speed
