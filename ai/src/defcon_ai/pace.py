"""Who waits for whom: a match against nothing but computer players stands still while a language model thinks.

The game takes no orders while it is paused, so there are three speeds: 0 while the model thinks, 1 while its orders are carried out, and
the usual one while it waits for something to happen. As soon as another person plays, nothing is paused: people do not wait for a model.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from .errors import DefconError
from .models import Status

if TYPE_CHECKING:
    from .cockpit import Cockpit

PAUSED, SLOW, FAST = 0, 1, 20
PATIENCE = 3.0                          # Real seconds until the game runs at a new speed. It takes one or two of its ten steps per second


class Pace:
    """What counts is always what the match really does. The wish for a speed belongs to the seat and not to the program: whoever ends without taking a pause back
    leaves the match standing still, and the next one finds it so."""

    def __init__(self, cockpit: "Cockpit", usual: int | None = FAST) -> None:
        self.cockpit = cockpit
        cockpit.pace = self             # The seat lets the match go on when it is given up
        self.usual = usual or FAST      # The speed while the model waits
        self.still = False              # The match stands still for the model, or runs slowly for the orders in between

    def possible(self, status: Status | None = None) -> bool:
        """Whether the match may stand still: it runs, its options allow a pause, and no other person plays."""
        status = status or self.cockpit.client.status()
        return status.phase == "playing" and PAUSED in status.speeds_allowed and not status.other_humans

    def think(self) -> bool:
        """The model begins to think. True if the match stands still from now on."""
        status = self.cockpit.client.status()
        self.still = self.possible(status) and (status.speed == 0 or self._ask(PAUSED))
        return self.still

    def act(self) -> None:
        """Orders follow. Comes back when the game takes them."""
        if self.still or self._stands():
            self.still = True
            self._ask(SLOW)

    def go(self) -> None:
        """The model waits, or somebody plays who does not have to think, so the match goes on at the usual speed. In a match that may not stand still the speed is left as it
        is, because it would be that of the model's thoughts as well."""
        status = self.cockpit.client.status()
        if self.still or self.possible(status) and status.speed != self.usual:
            self.still = False
            self._ask(self.usual)

    def leave(self) -> None:
        """We get up from this seat, and the match does not wait for us any more. It goes on slowly, because nobody is at the controls until the next one comes."""
        if self.still and self._stands():
            self._ask(SLOW)
        self.still = False

    def _stands(self) -> bool:
        """Whether the match stands still for nobody but this seat, no matter which program in it has asked for that."""
        status = self.cockpit.client.status()
        return self.possible(status) and status.speed == 0

    def _ask(self, speed: int) -> bool:
        """Asks for a speed and waits until the match runs so. False if it does not: it is over, somebody else has fixed its speed, or the game takes too long."""
        client = self.cockpit.client
        try:
            client.set_speed(speed)
            began = time.monotonic()
            while (status := client.status()).phase == "playing" and (status.speed > 0) != (speed > 0):
                if time.monotonic() - began >= PATIENCE:
                    return False
                time.sleep(0.05)
            return status.phase == "playing"
        except DefconError:
            return False
