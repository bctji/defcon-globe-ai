"""Aircraft of recorded matches that are called home all at once."""

from __future__ import annotations

from collections import Counter
from types import SimpleNamespace
from typing import Callable

import pytest

from defcon_ai.toolbox import ROOM
from defcon_testkit import defect, knows


@knows("match", "russia")
@pytest.mark.parametrize("source, moment", [("match", "defcon1_late"), ("russia", "defcon1_late")])
@defect("toolbox.py:1239-1240", "an aircraft that was on its way to another base counts there and not where we have just sent it, until the board looks again. Those that "
                                "turn round all get the same place: five of twenty bombers are sent to a carrier that has room for two, although other bases have room")
def test_when_all_bombers_are_called_home_no_base_gets_more_than_it_has_room_for(seat: Callable[..., SimpleNamespace], source: str, moment: str) -> None:
    here = seat(source, moment, obliging=True)
    planes, bases = {plane.id for plane in here.board.units("bomber")}, here.board.units("airbase", "carrier")
    assert len(planes) >= 20 and sum(ROOM[base.type][1] - base.bombers for base in bases) > len(planes), "there is room for all of them"
    here.tools.order(["all bombers"], "land")
    landing = {order["id"]: order["target"] for name, order in here.world.orders() if name == "land"}
    assert set(landing) == planes
    coming = Counter(landing.values())
    assert {f"u{base.id} {base.type}": f"{base.bombers} there and {coming[base.id]} more" for base in bases if base.bombers + coming[base.id] > ROOM[base.type][1]} == {}
