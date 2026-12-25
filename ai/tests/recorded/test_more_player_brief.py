"""The brief of the commander against real matches: when the war begins and ends, what is coming and when, what is left to fire, and who destroyed whom."""

from __future__ import annotations

import re
from types import SimpleNamespace
from typing import Callable

import pytest

from defcon_ai.arsenal import Magazine
from defcon_ai.player import brief
from defcon_testkit import defect
from defcon_testkit.tape import tape
from defcon_testkit.threats import Scene

Seat = Callable[..., SimpleNamespace]


@pytest.mark.parametrize("source, moment", [("match", "defcon5_empty"), ("match", "defcon4_sailing"), ("match", "defcon3_fighting"), ("match", "defcon2_waiting"),
                                            ("russia", "defcon5_empty"), ("russia", "defcon4_sailing"), ("russia", "defcon3_fighting")])
def test_the_brief_says_when_nuclear_weapons_will_be_allowed(seat: Seat, source: str, moment: str) -> None:
    """The game only tells when the next DEFCON begins. When the war began can be looked up on the tape."""
    board = seat(source, moment).board
    begins = next(event["time"] for event in tape(source).events if event["event"] == "defcon" and event["data"]["level"] == 1)
    told = re.search(r"Nuclear weapons in about (\d+) minutes\.", brief.headline(board))
    assert told and int(told[1]) == pytest.approx((begins - board.time) / 60, abs=0.6)


def test_the_brief_says_when_the_match_will_be_over(seat: Seat) -> None:
    """The timer has just begun, and the match was over after 45 minutes and a few seconds."""
    board = seat("match", "victory_timer").board
    over = next(event["time"] for event in tape("match").events if event["event"] == "finished")
    told = re.search(r"The match ends in (\d+) minutes, and what is not fired by then was built for nothing\.", brief.headline(board))
    assert told and int(told[1]) == pytest.approx((over - board.time) / 60, abs=1.5)


def test_without_a_threat_board_the_first_hit_is_told_as_it_came() -> None:
    """An older game does not say where missiles go, so that is our own estimate. What became of each of them is known."""
    scene, looks = Scene("lost", silent=True), 0
    for _ in scene.looks():
        now = scene.board.time
        came = min(fate["time"] for fate in scene.truth.values() if fate["landed"] and fate["target"] in scene.standing and fate["time"] >= now) - now
        told = re.search(r"the first hits in (\d+) seconds", brief.incoming(scene.board))
        if now >= 3690:                                 # The radar has seen each of them for a while
            looks += 1
            assert told and int(told[1]) == pytest.approx(came, abs=5), now
    assert looks == 4


@defect("player/brief.py:132-133", "in a game without a threat board all foreign missiles are counted as COMING AT YOU, also those that are known to come down on "
                                   "somebody else")
def test_without_a_threat_board_only_what_may_be_for_us_is_counted() -> None:
    """Of these 16 missiles 11 came down on us and 3 on others. What became of two nobody knows."""
    told = re.search(r"COMING AT YOU: (\d+) missiles", brief.incoming(Scene("lost", silent=True).look_at(3750)))
    assert told and 11 <= int(told[1]) <= 13


@defect("player/brief.py:136-138", "in a game without a threat board a missile can have a fleet as its aim (board.py:365), and a fleet has no `type`: the brief cannot "
                                   "be written, and the program of the commander ends with a traceback in the middle of the war", raises=AttributeError)
def test_a_missile_at_our_fleet_does_not_end_the_match() -> None:
    assert brief.incoming(Scene("mirv", silent=True).look_at(2102)).startswith("COMING AT YOU: ")


@defect("player/brief.py:47-63", "`nukes` counts only the first magazine of silos and submarines (arsenal.py). The commander reads `nothing. All your nuclear weapons "
                                 "are used up`, although the orders `mirv` and `doomsday` are his to give, and nobody asks him any more how to go on, because "
                                 "`total` is 0 (commander.py:88)")
@pytest.mark.parametrize("source, mirvs", [("match", 80), ("russia", 110)])
def test_the_missiles_of_the_second_magazine_are_not_forgotten(seat: Seat, source: str, mirvs: int) -> None:
    """The last 45 minutes begin, and in the submarines there are MIRVs for the whole world, ten warheads each."""
    board = seat(source, "victory_timer").board
    assert board.stocks("sub") == Magazine(0, mirvs)
    arsenal = brief.Arsenal.of(board)
    assert "used up" not in arsenal.text() and str(mirvs) in arsenal.text() and arsenal.total > 0


@defect("player/brief.py:172-173, 188", "the game tells of everything that is destroyed before our eyes and says by whom, and the brief says `you destroyed` to all of "
                                        "it: a commander who has sunk nothing hears of victories, and does not hear that his enemies fight each other")
def test_only_what_we_have_destroyed_ourselves_is_told_as_ours(seat: Seat) -> None:
    """In the first 48 minutes of this match 29 ships and buildings of the others were destroyed, 8 of them by us and 21 by each other."""
    board = seat("match", "defcon1_late").board
    kinds = ("silo", "airbase", "battleship", "carrier", "sub")
    by_whom = [event.data["by"] for event in board.events if event.event == "destroyed" and event.data["type"] in kinds]
    assert (len(by_whom), by_whom.count(board.me), by_whom.count(None)) == (29, 8, 0)
    told = re.findall(r"you destroyed (\d+) ", "; ".join(brief.news(board, 0, most=99)))
    assert sum(map(int, told)) == 8


@defect("player/brief.py:176-177", "the event `alliance` also comes when an ally begins to share his radar, and when it is we who have left him. The brief makes `joined "
                                   "alliance` of all of them: the same is told twice, and t1, who has not moved, seems to have changed sides")
def test_an_alliance_is_told_when_somebody_changes_it(seat: Seat) -> None:
    """t2 was let in, shared its radar half a second later, and left again. Then we left t1, with whom we had begun."""
    news = brief.news(seat("seats", "alone").board, 0, most=99)
    assert [line for line in news if "joined" in line] == ["t2 joined alliance 0", "t2 joined alliance 1", "you joined alliance 2"]
