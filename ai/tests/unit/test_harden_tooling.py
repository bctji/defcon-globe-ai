"""What models send, and what is made of it. Small ones write a list as a text, `silos` for `silo` and "null" for nothing, and every refusal costs them a turn.

The rule: what leaves no doubt is understood, what can be read in two ways is refused in a sentence that says what is possible, and nothing is done otherwise than it was
written without telling the model.
"""

from __future__ import annotations

import json
import random
from typing import Annotated, Any, Literal

import pytest

from defcon_ai import doctrine
from defcon_ai.cockpit import GAME_TOOLS, Cockpit
from defcon_ai.errors import ApiError
from defcon_ai.mcp_server import all_tools
from defcon_ai.player.brain import Player
from defcon_ai.player.budget import Budget
from defcon_ai.player.journal import Journal
from defcon_ai.tooling import Doc, Outcome, Tool, ToolFailure, _bare, _FILLING, check, parameters, tools_of


def every_schema() -> dict[str, dict[str, Any]]:
    """Of all tools that models get, and of the standing orders."""
    cockpit = Cockpit(may_start=False)
    player = Player(cockpit, None, Budget(), Journal(None, "test"))
    tools = [*all_tools(cockpit), *cockpit.tools(GAME_TOOLS), *tools_of(player, ["plan", "wait"])]
    names = ["mcp " + tool.name for tool in all_tools(cockpit)] + list(GAME_TOOLS) + ["plan", "wait"]
    return {**{name: tool.schema for name, tool in zip(names, tools, strict=True)}, "orders": doctrine.schema()}


SCHEMAS = every_schema()


def heard(tool: str, arguments: Any) -> tuple[dict[str, Any], str]:
    """What arrives at the method behind a tool, and what the model is told before the answer."""
    calls: list[dict[str, Any]] = []

    def listen(**given: Any) -> Outcome:
        calls.append(given)
        return Outcome("Done.")

    answer = Tool(tool, "", SCHEMAS[tool], listen).call(arguments).text
    assert answer.endswith("Done.")
    return calls[0], answer.removesuffix("Done.").strip()


SILO = {"what": "silo", "count": 1}

# The shapes of the review (runs/review/args.py), in its order, with their meaning. None: refused on purpose
SHAPES: dict[str, tuple[str, Any, dict[str, Any] | None]] = {
    "arguments packed twice": ("place", json.dumps(SILO), SILO),
    "arguments as a list of one object": ("place", [SILO], SILO),
    "arguments wrapped": ("place", {"arguments": SILO}, SILO),
    "arguments wrapped as parameters": ("place", {"parameters": SILO}, SILO),
    "number as text": ("place", {"what": "silo", "count": "1"}, SILO),
    "number in words": ("place", {"what": "silo", "count": "one"}, SILO),
    "all of them": ("place", {"what": "silo", "count": "all"}, {"what": "silo", "count": 40}),
    "plural": ("place", {"what": "silos", "count": 1}, SILO),
    "capital": ("place", {"what": "Silo", "count": 1}, SILO),
    "radar station": ("place", {"what": "radar station", "count": 1}, {"what": "radar", "count": 1}),
    "a ship as what": ("place", {"what": "battleship", "count": 3}, None),                      # One fleet of three, or three fleets?
    "submarine": ("place", {"what": "fleet", "ships": ["submarine", "submarine"]}, {"what": "fleet", "ships": ["sub", "sub"]}),
    "ships as text": ("place", {"what": "fleet", "ships": "battleship, carrier"}, {"what": "fleet", "ships": ["battleship", "carrier"]}),
    "ships as JSON text": ("place", {"what": "fleet", "ships": '["battleship", "carrier"]'}, {"what": "fleet", "ships": ["battleship", "carrier"]}),
    "ships as an object of counts": ("place", {"what": "fleet", "ships": {"battleship": 2, "carrier": 1}}, {"what": "fleet", "ships": ["battleship", "battleship", "carrier"]}),
    "near as an object": ("place", {"what": "radar", "near": {"lon": 10, "lat": 50}}, {"what": "radar", "near": "10,50"}),
    "near as a pair of numbers": ("place", {"what": "radar", "near": [10, 50]}, {"what": "radar", "near": "10,50"}),
    "near empty": ("place", {"what": "radar", "near": ""}, {"what": "radar"}),
    "near null as text": ("place", {"what": "radar", "near": "null"}, {"what": "radar"}),
    "near a city in parentheses": ("place", {"what": "radar", "near": "London (c14)"}, {"what": "radar", "near": "London (c14)"}),
    "near name and number": ("place", {"what": "radar", "near": "c14 London"}, {"what": "radar", "near": "c14 London"}),
    "near our own territory": ("place", {"what": "radar", "near": "Europe"}, {"what": "radar", "near": "Europe"}),
    "one argument more": ("place", {"what": "radar", "count": 1, "reason": "to see more"}, {"what": "radar", "count": 1}),
    "true as text": ("situation", {"full": "True"}, {"full": True}),
    "true as number": ("situation", {"full": 1}, {"full": True}),
    "wait too short": ("wait", {"seconds": 5}, {"seconds": 10}),
    "wait too long": ("wait", {"seconds": 1000}, {"seconds": 900}),
    "wait not at all": ("wait", {"seconds": 0}, {"seconds": 10}),
    "until as text": ("wait", {"until": "launch"}, {"until": ["launch"]}),
    "until several in one text": ("wait", {"until": "launch, defcon"}, {"until": ["launch", "defcon"]}),
    "until JSON text": ("wait", {"until": '["launch", "defcon"]'}, {"until": ["launch", "defcon"]}),
    "until something that there is not": ("wait", {"until": ["incoming_missile"]}, None),
    "units as text": ("order", {"units": "all silos", "action": "set_state", "state": "defend"}, {"units": ["all silos"], "action": "set_state", "state": "defend"}),
    "units as JSON text": ("order", {"units": '["all silos"]', "action": "set_state", "state": "defend"}, {"units": ["all silos"], "action": "set_state", "state": "defend"}),
    "units as Python text": ("order", {"units": "['all silos']", "action": "set_state", "state": "defend"}, {"units": ["all silos"], "action": "set_state", "state": "defend"}),
    "unit as a number": ("order", {"units": 57, "action": "set_state", "state": "defend"}, {"units": ["57"], "action": "set_state", "state": "defend"}),
    "an action that is a state": ("order", {"units": ["all silos"], "action": "launch", "target": "c30"}, None),        # Change their state, or attack?
    "targets as JSON text": ("strike", {"targets": '["c30", "c31"]'}, {"targets": ["c30", "c31"]}),
    "too many missiles": ("strike", {"targets": ["c30"], "missiles_each": 20}, {"targets": ["c30"], "missiles_each": 10}),
}


@pytest.mark.parametrize("name", SHAPES)
def test_the_shapes_of_the_review(name: str) -> None:
    tool, arguments, meaning = SHAPES[name]
    if meaning is None:
        with pytest.raises(ToolFailure):
            heard(tool, arguments)
    else:
        assert heard(tool, arguments)[0] == meaning


@pytest.mark.parametrize("tool, arguments, meaning", [
    ("place", {"name": "place", "arguments": SILO}, SILO),
    ("place", {"arguments": json.dumps(SILO)}, SILO),
    ("situation", "", {}), ("situation", [], None), ("situation", None, {}),
    ("place", {"what": "missile silos"}, {"what": "silo"}), ("place", {"what": "Air Base"}, {"what": "airbase"}), ("place", {"what": ["radars"]}, {"what": "radar"}),
    ("place", {"what": "fleet", "ships": "2 battleships and 1 aircraft carrier"}, {"what": "fleet", "ships": ["battleship", "battleship", "carrier"]}),
    ("place", {"what": "fleet", "ships": ["3x sub"]}, {"what": "fleet", "ships": ["sub"] * 3}),
    ("place", {"what": "fleet", "ships": [["sub", "sub"]]}, {"what": "fleet", "ships": ["sub", "sub"]}),
    ("place", {"what": "fleet", "ships": "None"}, {"what": "fleet"}),
    ("place", {"what": "silo", "count": [3]}, {"what": "silo", "count": 3}),
    ("place", {"what": "radar", "near": {"latitude": "50.5", "longitude": "-10.25"}}, {"what": "radar", "near": "-10.25,50.5"}),
    ("place", {"what": "radar", "near": "[10, 50]"}, {"what": "radar", "near": "10,50"}),
    ("place", {"what": "radar", "near": [[10, 50], "Paris"]}, {"what": "radar", "near": "10,50; Paris"}),
    ("place", {"what": "radar", "near": '["c16", "c15"]'}, {"what": "radar", "near": "c16; c15"}),
    ("place", {"what": "radar", "lon": 10, "lat": 50}, {"what": "radar", "near": "10,50"}),
    ("place", {"what": "radar", "location": "Paris"}, {"what": "radar", "near": "Paris"}),
    ("strike", {"target": "c31", "missilesEach": 3}, {"targets": ["c31"], "missiles_each": 3}),
    ("strike", {"targets": "[c31, c32]", "all_out": "yes"}, {"targets": ["c31", "c32"], "all_out": True}),
    ("strike", {"targets": ["c31"], "weapons": "Submarines"}, {"targets": ["c31"], "weapons": "subs"}),
    ("order", {"unit": "u57", "action": "set state", "state": "launch"}, {"units": ["u57"], "action": "set_state", "state": "launch"}),
    ("order", {"units": ["f3"], "action": "move", "to": [3, 67], "target": "none"}, {"units": ["f3"], "action": "move", "to": "3,67"}),
    ("look", {"zoom": 3, "layers": "radar and orders", "at": "undefined"}, {"zoom": 3.0, "layers": ["radar", "orders"]}),
    ("diplomacy", {"action": "cease-fire", "team": 1}, {"action": "ceasefire", "team": "1"}),
    ("diplomacy", {"action": "End ceasefire", "team": "t1"}, {"action": "end_ceasefire", "team": "t1"}),
    ("chat", {"text": "[1, 2, 3] is my plan", "to": ""}, {"text": "[1, 2, 3] is my plan"}),
    ("plan", {"text": '{"first": "t1", "then": "wait"}'}, {"text": '{"first": "t1", "then": "wait"}'}),
])
def test_more_that_leaves_no_doubt(tool: str, arguments: Any, meaning: dict[str, Any] | None) -> None:
    if meaning is None:
        with pytest.raises(ToolFailure, match="must be a JSON object"):
            heard(tool, arguments)
    else:
        assert heard(tool, arguments) == (meaning, ""), "and there is nothing to tell about it"


# ---------------------------------------------------------------------------------------------------------------------
# What the model is told


@pytest.mark.parametrize("tool, arguments, told", [
    ("strike", {"targets": ["c1"], "missiles_each": 12}, "missiles_each was 12, the most is 10: I used 10."),
    ("wait", {"seconds": 5}, "seconds was 5, the least is 10: I used 10."),
    ("place", {"what": "silo", "count": "all"}, 'count was "all": I used 40, which is the most.'),
    ("place", {"what": "radar", "reason": "to see more"}, "There is no parameter reason, so I left it out. Parameters: {parameters}."),
    ("situation", {"x": 1, "y": 2}, "There is no parameter x, y, so I left them out. Parameters: {parameters}."),
    ("strike", {"targets": ["c1"], "missiles_each": 99, "why": "revenge"}, "There is no parameter why, so I left it out. Parameters: {parameters}. missiles_each was 99, the most is 10: "
                                                                          "I used 10."),
])
def test_what_is_not_done_as_it_was_written_is_told_first(tool: str, arguments: dict[str, Any], told: str) -> None:
    assert heard(tool, arguments)[1] == told.format(parameters=", ".join(SCHEMAS[tool]["properties"]))


def test_it_is_told_as_well_when_the_tool_fails() -> None:
    """The reason may be in what was left out."""
    def refuse(**given: Any) -> Outcome:
        raise ApiError("The spot is taken.", "invalid_position")

    tool = Tool("place", "", SCHEMAS["place"], refuse)
    with pytest.raises(ApiError) as failed:
        tool.call({"what": "silo", "size": "big"})
    parameters = ", ".join(SCHEMAS["place"]["properties"])
    assert failed.value.message == str(failed.value) == f"There is no parameter size, so I left it out. Parameters: {parameters}. The spot is taken."
    assert failed.value.code == "invalid_position"
    with pytest.raises(ToolFailure) as failed_too:
        tool.call({"type": "silo"})
    assert failed_too.value.message == f"There is no parameter type, so I left it out. Parameters: {parameters}. what is missing. It is one of: silo, radar, airbase, fleet."


def test_who_cannot_tell_must_refuse() -> None:
    """Without a list for the changes nobody would hear of them, so there are none."""
    schema = SCHEMAS["strike"]
    for arguments, text in (({"targets": ["c1"], "missiles_each": 12}, "missiles_each must be from 1 to 10."), ({"targets": ["c1"], "missiles_each": "all"}, 'missiles_each must be a whole number, not "all".'),
                            ({"targets": ["c1"], "why": "x"}, f"There is no parameter why. Parameters: {', '.join(schema['properties'])}.")):
        with pytest.raises(ToolFailure) as refused:
            check(arguments, schema)
        assert refused.value.message == text
    assert check({"target": "c1", "missiles_each": "three"}, schema) == {"targets": ["c1"], "missiles_each": 3}, "what only looks different is no change"
    with pytest.raises(ToolFailure, match="There is no parameter relese"):
        doctrine.Doctrine().changed({"relese": "hold"})


# ---------------------------------------------------------------------------------------------------------------------
# What is refused, and how


@pytest.mark.parametrize("tool, arguments, text", [
    ("place", {"what": "battleship", "count": 3}, 'what cannot be "battleship". It is one of: silo, radar, airbase, fleet. "battleship" is a word for ships.'),
    ("order", {"units": ["u1"], "action": "launch"}, 'action cannot be "launch". It is one of: set_state, attack, move, land, cancel.'),
    ("strike", {"targets": ["c1"], "missiles_each": 0}, "missiles_each must be from 1 to 10."),
    ("strike", {"targets": ["c1"], "missiles_each": -2}, "missiles_each must be from 1 to 10."),
    ("strike", {"targets": ["c1"], "missiles_each": 2.5}, "missiles_each must be a whole number, not 2.5."),
    ("strike", {}, "targets is missing."),
    ("diplomacy", {"action": "stop ceasefire", "team": "t1"}, 'action cannot be "stop ceasefire". It is one of: ceasefire, end_ceasefire, share_radar, stop_sharing_radar, propose_alliance, '
                                                              "leave_alliance, propose_kick, vote_yes, vote_no."),
    ("situation", {"full": "perhaps"}, 'full must be true or false, not "perhaps".'),
    ("order", {"units": {"id": 57}, "action": "cancel"}, 'units must be text, not {"id": 57}.'),
    ("chat", {"text": {"to": "all"}}, 'text must be text, not {"to": "all"}.'),
])
def test_a_refusal_says_what_was_sent_and_what_is_possible(tool: str, arguments: dict[str, Any], text: str) -> None:
    with pytest.raises(ToolFailure) as refused:
        heard(tool, arguments)
    assert refused.value.message == text


def test_nobody_gets_a_missile_who_asked_for_none() -> None:
    """A number that is too small is raised to the least that there is, but nothing at all does not become something."""
    for tool, name in (("strike", "missiles_each"), ("order", "count"), ("place", "count")):
        fine = {"strike": {"targets": ["c1"]}, "order": {"units": ["u1"], "action": "attack"}, "place": {"what": "silo"}}[tool]
        for number in (0, "0", "zero", -1):
            with pytest.raises(ToolFailure, match="must be from 1 to"):
                heard(tool, {**fine, name: number})


# ---------------------------------------------------------------------------------------------------------------------
# For all tools


@pytest.mark.parametrize("name", SCHEMAS)
def test_no_two_words_of_a_list_can_be_taken_for_each_other(name: str) -> None:
    """Otherwise one of them could never be sent in another spelling, or worse, would be taken for the other."""
    schema = SCHEMAS[name]
    assert len({_bare(parameter) for parameter in schema["properties"]}) == len(schema["properties"])
    for parameter, entry in schema["properties"].items():
        words = entry.get("items", entry).get("enum") or []
        assert len({_bare(word, _FILLING) for word in words}) == len(words), parameter
        for word in words:
            for dressed in (word.upper(), word.replace("_", " "), word.replace("_", "-").title(), f" the {word} ", word if word.endswith("s") else f"{word}s"):
                given = {parameter: dressed}
                try:
                    found = check(given, {**schema, "required": []})[parameter]
                except ToolFailure:
                    pytest.fail(f"{dressed!r} is not understood as {word}")
                assert found == ([word] if entry["type"] == "array" else word)


def shapes(dice: random.Random, words: list[str], depth: int = 0) -> Any:
    """Anything that JSON can hold, with a liking for what comes close."""
    kind = dice.randrange(12 if depth < 3 else 9)
    if kind < 4:
        return dice.choice([*words, "c12", "u57, u58", "Norwegian Sea", "10,50", "", "null", "all", "none of them", "[", "{'a': 1}", "[c1, c2]", '["c1", "c2"]', "3 subs", "\u6771\u4eac", "x" * 3000])
    if kind < 6:
        return dice.choice([0, 1, -1, 7, 57, 10**30, 2.5, 1e999, float("nan"), 0.0])
    if kind == 6:
        return dice.choice([True, False])
    if kind == 7:
        return None
    if kind == 8:
        return json.dumps(shapes(dice, words, depth + 1))
    if kind in (9, 10):
        return [shapes(dice, words, depth + 1) for _ in range(dice.randrange(4))]
    return {dice.choice([*words, "lon", "lat", "location", "arguments", "x"]): shapes(dice, words, depth + 1) for _ in range(dice.randrange(4))}


def fits(value: Any, schema: dict[str, Any]) -> bool:
    if schema["type"] == "array":
        return isinstance(value, list) and all(fits(entry, schema["items"]) for entry in value)
    if schema["type"] == "string":
        return isinstance(value, str) and value in schema.get("enum", [value])
    if schema["type"] == "boolean":
        return isinstance(value, bool)
    return isinstance(value, int if schema["type"] == "integer" else (int, float)) and not isinstance(value, bool) and schema.get("minimum", value) <= value <= schema.get("maximum", value)


@pytest.mark.parametrize("name", SCHEMAS)
def test_whatever_is_sent_a_tool_gets_what_its_schema_says_or_the_model_hears_why_not(name: str) -> None:
    schema, dice = SCHEMAS[name], random.Random(name)
    properties = schema["properties"]
    words = [word for entry in properties.values() for word in entry.get("items", entry).get("enum", [])] or ["yes"]
    understood = 0
    for _ in range(1500):
        given = {parameter: shapes(dice, words) for parameter in properties if dice.random() < 0.7} if dice.random() < 0.9 else shapes(dice, [*words, *properties])
        changes: list[str] = []
        try:
            result = check(given, schema, changes)
        except ToolFailure as refused:
            assert 10 < len(refused.message) < 1000 and refused.message.endswith("."), (given, refused.message)
        else:
            understood += 1
            assert set(schema["required"]) <= set(result) <= set(properties)
            assert all(fits(value, properties[parameter]) for parameter, value in result.items()), (given, result)
        assert all(change.endswith(".") for change in changes)
    assert understood > 5 or not properties, "and something is understood now and then"


# ---------------------------------------------------------------------------------------------------------------------


def test_limits_on_one_side() -> None:
    class Bench:
        def turn(self, slow: Annotated[int, Doc("How slowly", low=2)], fast: Annotated[float, Doc("How fast", high=9)] = 1, how: Annotated[Literal["left", "right"], Doc("Where to")] = "left") -> Outcome:
            """Turns something."""
            return Outcome("")

    schema, changes = parameters(Bench.turn), list[str]()
    assert check({"slow": 1, "fast": 11}, schema, changes) == {"slow": 2, "fast": 9}
    assert changes == ["slow was 1, the least is 2: I used 2.", "fast was 11, the most is 9: I used 9."]
    for arguments, text in (({"slow": 1}, "slow must be at least 2."), ({"slow": 3, "fast": 10}, "fast must be at most 9.")):
        with pytest.raises(ToolFailure) as refused:
            check(arguments, schema)
        assert refused.value.message == text
