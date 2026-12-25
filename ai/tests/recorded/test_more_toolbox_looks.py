"""The tools with which a model looks at the match, held against what the real game says of the same moment: when something begins, what a unit can do, who is left
out of a list, and what is on the map."""

from __future__ import annotations

import re
from types import SimpleNamespace
from typing import Callable

import pytest

from defcon_ai.tooling import ToolFailure
from defcon_testkit import defect, knows

Seat = Callable[..., SimpleNamespace]
NUCLEAR = {"launch", "doomsday", "mirv"}


def mixed_fleet(here: SimpleNamespace) -> str:
    """The first fleet that has battleships and carriers, and no submarines."""
    return next(f"f{fleet.id}" for fleet in here.board.state.fleets if {here.board.unit(id).type for id in fleet.units} == {"battleship", "carrier"})


# ---------------------------------------------------------------------------------------------------------------------
# What one unit can do


@pytest.mark.parametrize("name, moment", [("match", "defcon5_placed"), ("match", "defcon4_sailing"), ("match", "defcon3_fighting"), ("match", "defcon2_waiting"),
                                          ("russia", "defcon4_sailing"), ("russia", "defcon3_fighting")])
def test_what_is_not_possible_yet_begins_when_the_tool_says(seat: Seat, name: str, moment: str) -> None:
    """In every match ships and aircraft fight from 12 minutes on, and nuclear weapons fly from 30 on. The game itself would let MIRVs and doomsday missiles fly before."""
    here = seat(name, moment)
    begins: dict[str, float] = {}
    for kind in ("silo", "sub", "airbase", "carrier", "battleship"):
        for state, wait in re.findall(r"^  state (\w+): .* - NOT NOW: from DEFCON \d on, in (\d+) s$", here.tools.options(kind).text, re.MULTILINE):
            begins[state] = here.board.time + float(wait)
    fighting = {"passive", "active", "attack", "fighters", "bombers", "antisub"} if here.board.state.defcon > 3 else set()
    assert set(begins) == NUCLEAR | fighting
    assert all(when == pytest.approx(1800 if state in NUCLEAR else 720, abs=1) for state, when in begins.items()), begins


@pytest.mark.parametrize("units, state", [("all silos", "launch"), ("all silos", "doomsday"), ("all subs", "launch"), ("all subs", "mirv")])
def test_nothing_nuclear_is_ordered_in_the_last_minutes_before_defcon_1(seat: Seat, units: str, state: str) -> None:
    here = seat("match", "defcon2_waiting", obliging=True)
    with pytest.raises(ToolFailure, match="No nuclear weapons before DEFCON 1, and it is DEFCON 2."):
        here.tools.order([units], "set_state", state=state)
    assert here.world.orders() == []


def test_every_kind_of_ship_in_a_fleet_is_told_about(seat: Seat) -> None:
    """And a state counts for those that have it."""
    here = seat("match", "defcon3_fighting")
    outcome = here.tools.options(mixed_fleet(here), "bombers")
    assert re.findall(r"^u\d+ (\w+) at ", outcome.text, re.MULTILINE) == ["battleship", "carrier"]
    assert "Best targets in state attack:" in outcome.text and "Best targets in state bombers:" in outcome.text and not outcome.trouble


def test_a_submarine_is_hidden_until_its_sonar_is_on(seat: Seat) -> None:
    text = seat("match", "defcon3_fighting").tools.options("sub").text
    assert re.search(r"^  state passive: .*\. Hidden$", text, re.MULTILINE)
    assert re.search(r"^  state active: .*Sonar: finds ships and submarines, and is found$", text, re.MULTILINE)


@pytest.mark.parametrize("moment", ["defcon2_waiting", "defcon1_begins", "defcon1_incoming"])
def test_the_best_target_for_a_mirv_is_the_best_of_all(seat: Seat, moment: str) -> None:
    """Also for whoever asks for one only. The game puts first what is best for a single missile, and nine of ten warheads come down elsewhere."""
    here = seat("match", moment)
    one, many = (re.findall(r"^  (\w+) .* its warheads kill ([\d.]+)M in all", here.tools.options("sub", "mirv", limit).text, re.MULTILINE) for limit in (1, 40))
    assert len(one) == 1 and len(many) > 20
    assert one[0] == many[0] and float(one[0][1]) == max(float(people) for _, people in many)


def test_who_is_left_out_because_of_a_ceasefire_is_said(seat: Seat) -> None:
    """An ally is no target either, and nobody expects him in the list."""
    here = seat("seats", "betrayed")
    assert [(team.id, team.ally, team.we_ceasefire) for team in here.board.state.teams][:2] == [(1, True, True), (2, False, True)]
    assert here.tools.options("silo", "launch").text.endswith("\nt2 is left out, because you have a ceasefire there.")


# ---------------------------------------------------------------------------------------------------------------------
# The whole match


def test_the_first_report_says_where_fleets_can_start(seat: Seat) -> None:
    """Between the briefing and the situation, and only while there is something to place."""
    before, after = (seat("match", moment).tools.situation(full=True).text.split("\n\n") for moment in ("defcon5_empty", "defcon5_placed"))
    assert [part.split()[0] for part in before] == ["BRIEFING", "Your", "SITUATION"] and before[1].startswith("Your fleets start in your own waters: ")
    assert [part.split()[0] for part in after] == ["BRIEFING", "SITUATION"]


@pytest.mark.parametrize("name", ["match", "russia"])
def test_the_end_of_a_match_in_numbers(seat: Seat, name: str) -> None:
    here = seat(name, "finished")
    first, *lines = here.tools.result().splitlines()
    winner = here.board.status.winner
    assert first == f"THE MATCH IS OVER: {'you have won' if winner == here.board.me else f't{winner} {here.board.team_name(winner)} has won'}."
    teams = {"you" if team["id"] == here.board.me else f"t{team['id']} {team['name']} (computer)": team for team in here.board.state.raw["teams"]}
    told = {line.split(":")[0].strip(): [float(number) for number in re.findall(r"([\d.]+)M\b", line)] for line in lines if "points" in line}
    assert set(told) == set(teams)
    for who, team in teams.items():
        assert told[who] == pytest.approx([team[what] / 1e6 for what in ("kills", "deaths", "population")], abs=0.51), who


# ---------------------------------------------------------------------------------------------------------------------
# The map


def beyond_the_map(here: SimpleNamespace) -> list[str]:
    """Our cities that are not on the map of letters which `look` shows when nobody says where."""
    found = re.search(r"longitude (-?\d+) to (-?\d+), latitude (-?\d+) to (-?\d+), north is up", here.tools.look().text)
    assert found is not None
    west, east, south, north = map(int, found.groups())
    wide = (east - west) % 360
    assert wide, "it is not the whole earth"
    return [city.name for city in here.board.my_cities() if not ((city.lon - west) % 360 <= wide + 1 and south - 1 <= city.lat <= north + 1)]


@pytest.mark.parametrize("name, moment", [("match", "defcon3_scouting"), ("russia", "defcon3_fighting")])
def test_the_map_of_our_own_land_has_all_our_cities_on_it(seat: Seat, name: str, moment: str) -> None:
    assert beyond_the_map(seat(name, moment)) == []


# ---------------------------------------------------------------------------------------------------------------------
# Defects


@knows("worlds")
@defect("toolbox.py:542-546", "how far to zoom in is worked out from the width of the map alone, which is 360 degrees at zoom 1. It is only 145 degrees high (eyes.py:85). "
                              "Whoever holds Africa and asks for his own land gets a map without Cape Town, Durban, Casablanca and Algiers, and without what stands there")
def test_the_map_of_a_land_that_is_higher_than_wide_has_all_our_cities_on_it(seat: Seat) -> None:
    here = seat("worlds", "six_teams")
    assert here.board.state.me.territories == ["africa"]
    assert beyond_the_map(here) == []


@knows("russia")
@defect("toolbox.py:488", "that a target is out of reach is only told of ships. For the fighters of an airbase the game lists what is up to 65 degrees away, and they fall "
                          "into the sea after 45: here the two best targets are 57 and 56 degrees away, nothing is said about it, and the tool `order` then refuses them")
def test_what_no_fighter_reaches_is_not_among_the_best_targets_as_if_one_did(seat: Seat) -> None:
    text = seat("russia", "defcon3_fighting").tools.options("airbase", "fighters").text
    listed = re.findall(r"^  (e\d+) .*?: (\d+) degrees(.*)$", text, re.MULTILINE)
    assert "state fighters: 5 left, flies 45 degrees" in text and len(listed) > 5
    assert [name for name, far, more in listed if int(far) > 45 and not re.search("reach|lost|fuel", more)] == []


@knows("seats")
@defect("toolbox.py:493", "the advice how to share out MIRVs names t1, whoever that is: here our ally, and for the first guest of a match himself. If it is somebody with whom"
                          " we have a ceasefire, the next line says that he is left out")
def test_the_advice_for_mirvs_names_somebody_who_may_be_hit(seat: Seat) -> None:
    here = seat("seats", "allies")
    advised = re.search(r'strike\(\["t(\d)"\], weapons="mirv"', here.tools.options("sub", "mirv").text)
    assert here.board.is_ally(1) and advised is not None
    assert int(advised[1]) in {team.id for team in here.board.enemies()}


@knows("seats")
@defect("toolbox.py:483-485, 494-496", "a MIRV does not know of a ceasefire, and nobody says so before it is ordered. Here the answer ends with `t2 is left out, because you "
                                       "have a ceasefire there`, and the second target that it recommends is Khabarovsk: the nine other warheads all come down in cities of "
                                       "t2, from Tokyo to Beijing")
def test_a_mirv_that_breaks_a_ceasefire_is_not_recommended_in_silence(seat: Seat) -> None:
    here = seat("seats", "betrayed")
    text = here.tools.options("sub", "mirv").text
    assert "\nt2 is left out, because you have a ceasefire there" in text
    hit = {f"c{city.id - 100000}" for city in here.board.state.cities if city.team == 2} & set(re.findall(r"\bc\d+\b", text))
    assert not hit or re.search(r"t2.*(MIRV|warhead)|(MIRV|warhead).*t2", text)


@defect("toolbox.py:450", "a state that none of the ships of a fleet has is dropped without a word, and the present ones are told instead. Asked about a single ship, the tool"
                          " says that there is no such state, and which states there are")
def test_a_state_that_no_ship_of_a_fleet_has_is_not_passed_over(seat: Seat) -> None:
    here = seat("match", "defcon3_fighting")
    try:
        text = here.tools.options(mixed_fleet(here), "mirv").text
    except ToolFailure as refusal:
        text = refusal.message
    assert "mirv" in text
