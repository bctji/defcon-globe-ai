"""What we can still fire: both magazines of silos and submarines, on the board and in the reports. The matches on these tapes were played without a word about
the second one, and all of it was left at the end."""

from __future__ import annotations

import re
from types import SimpleNamespace
from typing import Callable

import pytest

from defcon_ai.arsenal import Magazine
from defcon_ai.models import Unit
from defcon_testkit import knows

Seat = Callable[..., SimpleNamespace]


def line(report: str, beginning: str) -> str:
    return next(line.strip() for line in report.splitlines() if line.strip().startswith(beginning))


@knows("match")
@pytest.mark.parametrize(("name", "moment", "silos", "subs", "told"), [
    ("match", "defcon1_incoming", Magazine(48, 60), Magazine(80, 110),
     "NOT FIRED YET 102 missiles (54 with orders) and 60 doomsday missiles in 6 silos (6 in launch mode); 82 missiles (2 with orders) and 110 MIRVs in 11 subs (8 in launch mode); "
     "bombers with a missile: 30 on the ground (2 with orders), 2 in the air; in airbases and carriers 44 more missiles for bombers"),
    ("match", "defcon1_late", Magazine(0, 60), Magazine(0, 80), "NOT FIRED YET 60 doomsday missiles in 6 silos (none in launch mode); 80 MIRVs in 8 subs (none in launch mode); "
     "bombers with a missile: 2 on the ground (all with orders), 11 in the air; in airbases and carriers 30 more missiles for bombers"),
    ("match", "finished", Magazine(), Magazine(0, 40), "NEVER FIRED 40 MIRVs in 4 subs (none in launch mode)")])
def test_nobody_is_out_of_weapons_with_a_full_second_magazine(seat: Seat, name: str, moment: str, silos: Magazine, subs: Magazine, told: str) -> None:
    here = seat(name, moment)
    assert (here.board.stocks("silo"), here.board.stocks("sub")) == (silos, subs)
    assert line(here.reporter.full(), told[:9]) == told


@pytest.mark.parametrize(("name", "moment"), [("match", "defcon1_begins"), ("match", "defcon1_strike"), ("match", "defcon1_incoming"), ("match", "defcon1_cities_hit"), ("match", "defcon1_late"),
                                              ("match", "victory_timer"), ("russia", "defcon1_incoming"), ("russia", "defcon1_late"), ("russia", "victory_timer")])
def test_every_missile_is_somewhere(seat: Seat, name: str, moment: str) -> None:
    """A player read "38 missiles in 6 silos" and took the 82 others for lost. They were there and had orders."""
    here = seat(name, moment)
    told = line(here.reporter.full(), "NOT FIRED YET")

    def said(pattern: str) -> int:
        return sum(map(int, re.findall(pattern, told)))

    counted = here.board.state.me.nukes                 # By the game, and without second magazines
    assert said(r"(\d+) missiles?\b(?! for bombers)") == counted["silo"] + counted["sub"]
    assert said(r"(\d+) on the ground") + said(r"(\d+) (?:more )?missiles? for bombers") == counted["airbase"] + counted["carrier"]
    assert said(r"(\d+) in the air") == counted["bomber"]


@knows("match")
def test_the_forces_tell_both_magazines(seat: Seat) -> None:
    here = seat("match", "defcon1_late")
    report = here.reporter.full()
    assert line(report, "silos defending") == "silos defending: u3 0, u4 0, u5 0, u6 0, u7 0, u8 0 missiles, and 10 doomsday missiles each"
    assert "subs u47 u48 u49 u50: 40 MIRVs, passive" in report

    silo = here.board.units("silo")[0]
    here.board.arsenal._extra[silo.id] = 7
    assert line(here.reporter.changes(), "silos defending") == \
        "silos defending: u3 0, u4 0, u5 0, u6 0, u7 0, u8 0 missiles, and doomsday missiles: u3 7, u4 10, u5 10, u6 10, u7 10, u8 10"


def test_there_are_targets_as_long_as_there_is_anything_to_fire(seat: Seat) -> None:
    """Three submarines and all silos are empty but for their second magazines, and the best targets are listed all the same."""
    here = seat("match", "defcon1_late")
    assert "BEST TARGETS" in here.reporter.full()


@knows("match")
def test_silos_in_doomsday_mode_count_their_orders_against_the_other_magazine(seat: Seat, monkeypatch: pytest.MonkeyPatch) -> None:
    here = seat("match", "defcon1_late")
    silo = here.board.units("silo")[0]
    silo.state, silo.nukes, silo.queue, silo.ready_in, silo.switching_in = "doomsday", 20, 3, 1.0, 1.0
    monkeypatch.setattr(here.board, "magazine", lambda unit: Magazine(20, 7) if unit is silo else Magazine())
    assert line(here.reporter.full(), "silos in doomsday mode") == f"silos in doomsday mode: u{silo.id} 20 (7 free, 3 queued, next launch in 1 s) missiles, and 7 doomsday missiles"


def test_airbases_and_radars_have_no_magazine(seat: Seat) -> None:
    here = seat("match", "defcon3_scouting")
    asked = len(here.world.asked)
    assert here.board.magazine(Unit(id=1, type="airbase", state="bombers", nukes=10)) == Magazine() == here.board.stocks("radar")
    assert len(here.world.asked) == asked
