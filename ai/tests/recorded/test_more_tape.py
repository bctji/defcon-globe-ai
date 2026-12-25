"""When the levels of a match begin, asked of two real ones. Whoever tells of a recording has nothing else to go by."""

from __future__ import annotations

import pytest

from defcon_ai.tape import DEFCON_AT
from defcon_testkit.tape import tape


@pytest.mark.parametrize("name", ["match", "russia"])
def test_the_levels_come_when_the_album_expects_them(name: str) -> None:
    begins = {event["data"]["level"]: event["time"] for event in tape(name).events if event["event"] == "defcon"}
    assert set(begins) == {4, 3, 2, 1} and {level: 0 <= when - DEFCON_AT[level] < 5 for level, when in begins.items()} == dict.fromkeys(begins, True)
