"""Who waits for whom: a match against nothing but computer players stands still while a language model thinks.

The game takes no orders while it is paused, so there are three speeds: 0 while the model thinks, 1 while its orders are carried out, and
the usual one while it waits for something to happen. As soon as another person plays, nothing is paused: people do not wait for a model.

At a table of models nobody waits for anybody either, and a thought of forty seconds costs two hundred of the war at speed 5. But the game runs at the slowest speed that anybody asks for. So a model
can ask for a slow one while it thinks (`thinking`) and for its usual one while it waits, and if all do, the match hurries whenever nobody thinks.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from .errors import ConnectionLost, DefconError, NotReachable, RequestTimeout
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
        self.thinking: int | None = None        # The speed that it asks for while it thinks in a match that cannot stand still. None: always the usual one
        self.slowed = False             # It has asked for that

    def possible(self, status: Status | None = None) -> bool:
        """Whether the match may stand still: it runs, its options allow a pause, and no other person plays."""
        status = status or self.cockpit.client.status()
        return status.phase == "playing" and PAUSED in status.speeds_allowed and not status.other_humans

    def think(self) -> bool:
        """The model begins to think. True if the match stands still from now on."""
        status = self.cockpit.client.status()
        self.still = self.possible(status) and (status.speed == 0 or self._ask(PAUSED) is True)
        if not self.still and self.thinking is not None and status.phase == "playing" and not self.slowed:
            self.slowed = self._ask(self.thinking) is True
        return self.still

    def act(self) -> None:
        """Orders follow. Comes back when the game takes them."""
        if self.still or self._stands():
            self.still = True
            self._ask(SLOW)

    def go(self) -> None:
        """The model waits, or somebody plays who does not have to think, so the match goes on at the usual speed."""
        self.run()

    def run(self, speed: int | None = None) -> None:
        """The same at another speed, and never faster than usual: somebody who waits only a moment wants to be back in time. In a match that may not stand still the speed is left as it
        is, because it would be that of the model's thoughts as well."""
        wanted, status = min(speed or self.usual, self.usual), self.cockpit.client.status()
        # If nobody has heard it the match is still as it was, and the next call says it again
        if self.slowed:
            self.slowed = self._ask(self.usual) is None             # How short the wait is does not count here: the others have a wish, too
        elif self.still or self.possible(status) and status.speed != wanted:
            self.still = self._ask(wanted) is None

    def leave(self) -> None:
        """We get up from this seat, and the match does not wait for us any more. It goes on slowly, because nobody is at the controls until the next one comes."""
        if self.still and self._stands():
            self._ask(SLOW)
        self.still = False

    def _stands(self) -> bool:
        """Whether the match stands still for nobody but this seat, no matter which program in it has asked for that."""
        status = self.cockpit.client.status()
        return self.possible(status) and status.speed == 0

    def _ask(self, speed: int) -> bool | None:
        """Asks for a speed and waits until the match runs so. False if it does not: it is over, somebody else has fixed its speed, or the game takes too long. None if the
        game cannot be reached. A connection that only breaks is no reason to give up: the word may have got lost, and then the match would stand still for ever."""
        client, heard = self.cockpit.client, False
        began = time.monotonic()
        while True:
            try:
                if not heard:
                    client.set_speed(speed)
                    heard = True
                status = client.status()
                if status.phase != "playing":
                    return False
                if (status.speed > 0) == (speed > 0):
                    return True
            except (ConnectionLost, NotReachable, RequestTimeout):
                heard = False
            except DefconError:
                return False
            if time.monotonic() - began >= PATIENCE:
                return False if heard else None
            time.sleep(0.05)
