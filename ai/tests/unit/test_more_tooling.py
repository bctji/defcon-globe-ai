"""What models send once more: limits of nothing, lists that only look like one, what stands twice or beside the rest, and words that are taken for something else."""

from __future__ import annotations

import dataclasses
from typing import Any

import pytest

from defcon_ai.cockpit import Cockpit
from defcon_ai.doctrine import Doctrine
from defcon_ai.mcp_server import all_tools
from defcon_ai.models import Picture
from defcon_ai.tooling import Outcome, ToolFailure
from defcon_testkit import defect

TOOLS = {tool.name: tool for tool in all_tools(Cockpit(may_start=False))}
ENDLESS = 10 ** 400                     # What comes of a model that has got stuck on the zero. JSON takes it, and so does Python


def heard(tool: str, arguments: Any) -> tuple[dict[str, Any], str]:
    """What arrives at the method behind a tool of the MCP server, and what the model is told before the answer."""
    calls: list[dict[str, Any]] = []

    def listen(**given: Any) -> Outcome:
        calls.append(given)
        return Outcome("Done.")

    told = dataclasses.replace(TOOLS[tool], function=listen).call(arguments).text
    return calls[0], told.removesuffix("Done.").strip()


# ---------------------------------------------------------------------------------------------------------------------
# What is understood


@pytest.mark.parametrize("tool, arguments, meaning", [
    pytest.param("place", {"what": "radar", "near": "{'lon': 10, 'lat': 50}"}, {"what": "radar", "near": "10,50"}, id="a place as Python writes it"),
    pytest.param("place", {"what": "radar", "Lat": 50, "Lon": 10}, {"what": "radar", "near": "10,50"}, id="Lat and Lon"),
    pytest.param("strike", {"targets": "37.6,55.7"}, {"targets": ["37.6,55.7"]}, id="a position with its comma"),
    pytest.param("strike", {"targets": "Washington, D.C."}, {"targets": ["Washington, D.C."]}, id="a city with its comma"),
    pytest.param("place", {"what": "fleet", "ships": {"battleship": 0, "sub": 2}}, {"what": "fleet", "ships": ["sub", "sub"]}, id="none of one kind"),
    pytest.param("wait", {"until": {"launch": True, "chat": False}}, {"until": ["launch"]}, id="yes and no for each event"),
    pytest.param("order", {"units": [57.0, 58.0], "action": "cancel"}, {"units": ["57", "58"], "action": "cancel"}, id="units with a decimal point"),
    pytest.param("diplomacy", {"action": "ceasefire", "team": 1.0}, {"action": "ceasefire", "team": "1"}, id="a team with a decimal point"),
])
def test_still_more_that_leaves_no_doubt(tool: str, arguments: dict[str, Any], meaning: dict[str, Any]) -> None:
    """A comma parts only words that the schema knows. Of targets the resolver knows more: whether it stands in a name, in a position, or between two of them."""
    assert heard(tool, arguments) == (meaning, ""), "and there is nothing to tell about it"


@pytest.mark.parametrize("tool, name", [("host_match", "computer_players"), ("set_speed", "speed")])
def test_a_limit_of_nothing_is_a_limit(tool: str, name: str) -> None:
    """Nobody at all is a number of opponents, and fewer than nobody is none."""
    assert TOOLS[tool].schema["properties"][name]["minimum"] == 0
    assert heard(tool, {name: 0}) == ({name: 0}, "")
    assert heard(tool, {name: -5}) == ({name: 0}, f"{name} was -5, the least is 0: I used 0.")


# ---------------------------------------------------------------------------------------------------------------------
# Nothing is lost without a word


def test_a_picture_and_bad_news_arrive_although_something_was_left_out() -> None:
    """Small models like to write down why they look."""
    picture = Picture(width=2, height=1, data="AAAA")
    look = dataclasses.replace(TOOLS["look"], function=lambda **_: Outcome("Half of the map.", trouble=True, pictures=[picture]))
    outcome = look.call({"zoom": 3, "reason": "to see more"})
    assert outcome.pictures == [picture] and outcome.trouble
    assert outcome.text == "There is no parameter reason, so I left it out. Parameters: at, zoom, view, layers, stand, height, move.\nHalf of the map."


def test_of_two_orders_in_one_call_not_only_the_first_is_carried_out() -> None:
    with pytest.raises(ToolFailure, match="The arguments must be a JSON object"):
        heard("place", [{"what": "silo", "count": 2}, {"what": "radar", "count": 3}])


def test_what_is_written_twice_is_used_once_and_told() -> None:
    given, told = heard("strike", {"target": "c31", "Targets": "c32"})
    assert given == {"targets": ["c31"]} and told.startswith("There is no parameter Targets, so I left it out.")


def test_what_stands_beside_packed_arguments_is_not_lost() -> None:
    """Whether the two are put together or refused does not matter, as long as nobody believes that three silos stand where one does."""
    try:
        assert heard("place", {"arguments": {"what": "silo"}, "count": 3})[0] == {"what": "silo", "count": 3}
    except ToolFailure as refused:
        assert "arguments" in refused.message


@defect("tooling.py:126, 230-231", "`none` counts as left out also where one of a few words is wanted, and nobody is told. It says something there: a commander who "
                                   "sends mirv=none or release=none to the tool `command` reads the orders in force, which are at_once as before, and at DEFCON 1 the "
                                   "missiles fly. Every other word that there is not is refused")
@pytest.mark.parametrize("order, meant", [("mirv", "never"), ("release", "hold"), ("bombers", "stay")])
def test_none_is_an_answer_where_a_word_is_wanted(order: str, meant: str) -> None:
    with pytest.raises(ToolFailure, match=f'{order} cannot be "nothing". It is one of: '):
        Doctrine().changed({order: "nothing"})
    try:
        orders = Doctrine().changed({order: "none"})
    except ToolFailure:
        return
    assert getattr(orders, order) == meant


# ---------------------------------------------------------------------------------------------------------------------
# What is taken for something else


@defect("tooling.py:200-203, 302-303, 323-326", "a whole number of more than 308 digits does not fit into a float, and nobody catches that. The model reads that the "
                                                "tool has failed, which is not its mistake but one of the program (OverflowError: int too large to convert to float), "
                                                "and not that its number was wrong", raises=OverflowError)
@pytest.mark.parametrize("tool, arguments", [
    pytest.param("place", {"what": "silo", "count": ENDLESS}, id="a number"),
    pytest.param("place", {"what": "silo", "near": [ENDLESS, 50]}, id="a position"),
    pytest.param("order", {"units": [ENDLESS], "action": "cancel"}, id="a name"),
])
def test_a_number_that_does_not_end_is_refused_in_words(tool: str, arguments: dict[str, Any]) -> None:
    """As a text it is refused already, and so is 1e999."""
    with pytest.raises(ToolFailure, match="must be a whole number"):
        heard("place", {"what": "silo", "count": str(ENDLESS)})
    try:
        heard(tool, arguments)
    except ToolFailure as refused:
        assert len(refused.message) < 300


@defect("tooling.py:130-131, 180-181", "`missile` and `aircraft` are left out as filling, also where they are what counts. A missile base becomes a base, and that is "
                                       "an airbase: airbases stand where silos were meant, for the whole match. `aircraft lost` becomes `lost`, which is for "
                                       "everything but aircraft. And nobody tells the model that something was read into its words", at="given == meant")
@pytest.mark.parametrize("tool, arguments, meant", [
    pytest.param("place", {"what": "missile base", "count": 4}, {"what": "silo", "count": 4}, id="a missile base"),
    pytest.param("wait", {"until": ["aircraft lost"]}, None, id="lost aircraft"),
])
def test_the_word_that_counts_is_not_left_out(tool: str, arguments: dict[str, Any], meant: dict[str, Any] | None) -> None:
    try:
        given, _ = heard(tool, arguments)
    except ToolFailure as refused:
        assert "It is one of: " in refused.message
    else:
        assert given == meant


@defect("tooling.py:133, 222-226", "a name that is none is left out, and the order is carried out without it, also if it is the name that another tool has for the "
                                   "same thing. A private word to `team`, as diplomacy calls it, is said to everybody, also to the one whom it is about, and a silo "
                                   "that was wanted `at` Paris, as look calls it, stands somewhere else. The model hears it when neither can be taken back")
@pytest.mark.parametrize("tool, arguments, name, meant, other", [
    pytest.param("chat", {"text": "Let us strike t2 together.", "team": "t1"}, "to", "t1", "diplomacy", id="to whom"),
    pytest.param("place", {"what": "silo", "at": "Paris"}, "near", "Paris", "look", id="where"),
])
def test_a_name_from_another_tool_is_understood_or_refused(tool: str, arguments: dict[str, Any], name: str, meant: str, other: str) -> None:
    """What was written for no reason can be left out. What says to whom or where cannot, if the order is one that nobody can take back."""
    assert set(arguments) - set(TOOLS[tool].schema["properties"]) <= set(TOOLS[other].schema["properties"]), "models know it from the other tool"
    try:
        given, _ = heard(tool, arguments)
    except ToolFailure:
        return
    assert given.get(name) == meant
