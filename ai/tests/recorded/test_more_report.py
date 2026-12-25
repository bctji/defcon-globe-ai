"""The report held against what else the tapes know: how long the game itself takes for a way, and how many missiles of ours are really in the air."""

from __future__ import annotations

import re
from types import SimpleNamespace
from typing import Callable

import pytest

from defcon_ai.board import LONG_WAY
from defcon_ai.models import Event
from defcon_ai.report import summarise_events
from defcon_testkit import defect
from defcon_testkit.tape import tape

Seat = Callable[..., SimpleNamespace]


@pytest.mark.parametrize(("name", "moment", "others"), [("match", "defcon5_empty", 2), ("russia", "defcon5_empty", 2), ("worlds", "six_teams", 5)])
def test_the_times_in_the_briefing_are_those_of_the_game(seat: Seat, name: str, moment: str, others: int) -> None:
    """Missiles, bombers and ships take as long for a degree as the game itself measures."""
    here = seat(name, moment)
    measured = here.client.measure(*LONG_WAY)
    ways = re.findall(r"centre (\d+) degrees from yours: missiles take (\d+) s, bombers (\d+) s, ships (\d+) s", here.reporter.briefing())
    assert len(ways) == others
    for arc, missiles, bombers, ships in ways:
        told = [int(missiles) / int(arc), int(bombers) / int(arc), int(ships) / int(arc)]
        assert told == pytest.approx([measured["nuke_time"] / measured["distance"], measured["bomber_time"] / measured["distance"], measured["ship_time"] / measured["ship_distance"]], rel=0.02)


@defect("report.py:385", "only the twelve targets with most missiles are named, and nothing says that there are more, as the lists of aircraft, cities and events do: 86 of the 143 missiles "
                         "in the air here are on their way to 34 targets that the report does not mention. Whoever plans the next strike may hit them a second time")
def test_all_our_missiles_in_the_air_are_accounted_for(seat: Seat) -> None:
    here = seat("russia", "defcon1_incoming")
    ours = [missile for missile in here.world.result("state")["nukes"] if missile["mine"] and missile["target"]]
    line = next(line for line in here.reporter.full().splitlines() if line.startswith("  your missiles in the air: "))
    told = sum(int(number) for number in re.findall(r"(\d+) to ", line))
    assert told == len(ours) or re.search(r"\bmore\b", line), f"{told} of {len(ours)}"


@defect("report.py:531-534", "every `alliance` event is told as somebody joining. When we leave, the game sends one for each of the others, who are where they were: "
                             "the report says that our former ally has joined an alliance, and not that he may shoot at us now")
def test_whoever_stays_where_he_was_has_not_joined_an_alliance(seat: Seat) -> None:
    here = seat("seats", "alone")
    parted = next(event for event in tape("seats").events if event["event"] == "alliance" and event["data"]["team"] == 1)
    assert parted["data"]["ally"] is False and here.world.result("state")["teams"][1]["alliance"] == 0
    assert not any("joined" in line for line in summarise_events([Event.read(parted)], here.board))


@defect("report.py:299-308", "from DEFCON 1 on, whoever only watches is told that he is out of nuclear weapons")
def test_who_only_watches_is_not_told_of_weapons_of_his_own(seat: Seat) -> None:
    here = seat("spectator", "watching")
    here.board.state.defcon = here.board.status.defcon = 1
    assert not here.board.units() and "you" not in here.reporter.full()


@defect("report.py:162-163", "the end of a match is an event, and events are told once. Whoever asks for the full report after that reads `DEFCON 1 | speed paused` and what has not been fired "
                             "yet, as if the match only stood still")
def test_a_match_that_is_over_is_over_in_every_full_report(seat: Seat) -> None:
    reporter = seat("match", "finished").reporter
    assert "  the match is over, you win" in reporter.full().splitlines()
    assert re.search(r"\b(over|finished|ended|won)\b", reporter.full())
