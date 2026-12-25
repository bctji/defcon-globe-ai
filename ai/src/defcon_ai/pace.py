"""Who waits for whom: a match against nothing but computer players stands still while a language model thinks.

The game takes no orders while it is paused, so there are three speeds: 0 while the model thinks, 1 while its orders are carried out, and
the usual one while it waits for something to happen. As soon as another person plays, nothing is paused: people do not wait for a model.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from .errors import DefconError

if TYPE_CHECKING:
    from .cockpit import Cockpit

PAUSED, SLOW, FAST = 0, 1, 20
PATIENCE = 3.0                          # Real seconds until the game runs at a new speed. It takes one or two of its ten steps per second


class Pace:
    def __init__(self, cockpit: "Cockpit", usual: int | None = FAST) -> None:
        self.cockpit = cockpit
        self.usual = usual or FAST      # The speed while the model waits
        self.still = False              # The match stands still for the model, or runs slowly for the orders in between
        self._asked: int | None = None  # What we asked for last

    def possible(self) -> bool:
        """Whether the match may stand still: it runs, its options allow a pause, and no other person plays."""
        status = self.cockpit.client.status()
        return status.phase == "playing" and PAUSED in status.speeds_allowed and not status.other_humans

    def think(self) -> bool:
        """The model begins to think. True if the match stands still from now on."""
        if self.still and self._asked == PAUSED:
            return True
        self.still = self.possible() and self._ask(PAUSED)
        return self.still

    def act(self) -> None:
        """Orders follow. Comes back when the game takes them."""
        if self.still:
            self._ask(SLOW)

    def go(self) -> None:
        """The model waits, so the match goes on."""
        if self.still:
            self.still = False
            self._ask(self.usual)

    def _ask(self, speed: int) -> bool:
        client = self.cockpit.client
        try:
            client.set_speed(speed)
            self._asked = speed
            began = time.monotonic()
            while time.monotonic() - began < PATIENCE:
                status = client.status()
                if status.phase != "playing" or (status.speed > 0) == (speed > 0):
                    break
                time.sleep(0.05)
            return True
        except DefconError:             # The match is over, or somebody else has fixed its speed
            return False
