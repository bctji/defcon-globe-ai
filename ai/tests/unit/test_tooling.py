"""How Python methods become tools for language models: the schema that is sent, and what is done with the arguments that come back."""

from __future__ import annotations

import dataclasses
import json
import random
from typing import Annotated, Any, Callable, Iterator, Literal

import pytest

from defcon_ai.cockpit import GAME_TOOLS, LOOKING, Cockpit
from defcon_ai.mcp_server import all_tools
from defcon_ai.places import PlaceNotFound, find_place
from defcon_ai.player.brain import MODEL_TOOLS, Player
from defcon_ai.player.budget import Budget
from defcon_ai.player.journal import Journal
from defcon_ai.player.model import tool_definitions
from defcon_ai.tooling import Doc, Outcome, Tool, ToolFailure, check, description, parameters, tools_of
from defcon_testkit import defect


class Workshop:
    """A few tools that have every kind of parameter."""

    def build(
        self,
        what: Annotated[Literal["silo", "radar"], Doc("What to build")],
        count: Annotated[int, Doc("How many", 1, 12)] = 1,
        near: Annotated[str | None, Doc("Where")] = None,
        ships: Annotated[list[Literal["sub", "carrier"]] | None, Doc("Which ships")] = None,
        share: Annotated[float, Doc("How much of it", 0, 1)] = 0.5,
        now: Annotated[bool | None, Doc("At once?")] = None,
    ) -> Outcome:
        """Builds something.

        Use it early.
        """
        return Outcome(f"{count} {what} near {near}")

    def rest(self) -> Outcome:
        """Does nothing."""
        return Outcome("Done.")


SCHEMA = parameters(Workshop.build)


# ---------------------------------------------------------------------------------------------------------------------
# The schema


def test_a_signature_becomes_a_schema() -> None:
    assert SCHEMA == {
        "type": "object",
        "properties": {
            "what": {"type": "string", "enum": ["silo", "radar"], "description": "What to build"},
            "count": {"type": "integer", "description": "How many", "minimum": 1, "maximum": 12},
            "near": {"type": "string", "description": "Where"},
            "ships": {"type": "array", "items": {"type": "string", "enum": ["sub", "carrier"]}, "description": "Which ships"},
            "share": {"type": "number", "description": "How much of it", "minimum": 0, "maximum": 1},
            "now": {"type": "boolean", "description": "At once?"},
        },
        "required": ["what"],
        "additionalProperties": False,
    }
    assert parameters(Workshop.rest) == {"type": "object", "properties": {}, "required": [], "additionalProperties": False}
    assert description(Workshop.build) == "Builds something.\n\nUse it early."


def test_what_no_model_could_fill_in_is_refused_at_once() -> None:
    def mixed(what: int | str) -> Outcome:
        return Outcome("")

    with pytest.raises(TypeError, match="cannot describe"):
        parameters(mixed)


def test_methods_become_tools_in_their_order() -> None:
    build, rest = tools_of(Workshop(), ["build", "rest"], read_only=["rest"])
    assert (build.name, build.read_only, rest.name, rest.read_only) == ("build", False, "rest", True)
    assert build.call({"what": "silo", "near": "Paris"}).text == "1 silo near Paris"
    assert rest.call(None).text == rest.call({}).text == "Done.", "no arguments may come as null"


# ---------------------------------------------------------------------------------------------------------------------
# All tools that models really get


def every_tool() -> list[Any]:
    cockpit = Cockpit(may_start=False)
    player = Player(cockpit, None, Budget(), Journal(None, "test"))
    tools: list[tuple[str, Tool]] = [("mcp", tool) for tool in all_tools(cockpit)]
    tools += [("player", tool) for tool in [*cockpit.tools(MODEL_TOOLS), *tools_of(player, ["plan", "wait"])]]
    tools += [("game", tool) for tool in cockpit.tools(GAME_TOOLS)]
    return [pytest.param(tool, id=f"{where}-{tool.name}") for where, tool in tools]


@pytest.mark.parametrize("tool", every_tool())
def test_every_tool_is_described_so_that_a_model_can_use_it(tool: Tool) -> None:
    """Names, texts and types within what the vendors of models take."""
    assert tool.name.isidentifier() and len(tool.name) <= 64
    assert 40 < len(tool.description) < 1024, f"{len(tool.description)} characters"
    schema = tool.schema
    assert schema["type"] == "object" and schema["additionalProperties"] is False
    assert set(schema["required"]) <= set(schema["properties"])
    json.dumps(schema, allow_nan=False)
    for name, entry in schema["properties"].items():
        assert entry["type"] in ("string", "integer", "number", "boolean", "array"), name
        assert entry.get("description"), f"{tool.name}: {name} is not explained"
        assert entry.get("minimum", 0) <= entry.get("maximum", float("inf")), name
        inner = entry["items"] if entry["type"] == "array" else entry
        if "enum" in inner:
            assert inner["type"] == "string" and len(set(inner["enum"])) == len(inner["enum"]) > 1, name
            assert all(value == value.strip().lower() for value in inner["enum"]), f"{tool.name}: {name} is compared in small letters"


@pytest.mark.parametrize("tool", every_tool())
def test_every_schema_is_valid_json_schema(tool: Tool) -> None:
    jsonschema = pytest.importorskip("jsonschema", reason="comes with the MCP SDK")
    jsonschema.Draft202012Validator.check_schema(tool.schema)


def test_the_tools_that_only_look_are_marked() -> None:
    tools = all_tools(Cockpit(may_start=False))
    assert {tool.name for tool in tools if tool.read_only} == set(LOOKING)
    assert len({tool.name for tool in tools}) == len(tools), "no two tools have the same name"


def test_vendors_get_name_text_and_schema() -> None:
    build, = tools_of(Workshop(), ["build"])
    assert tool_definitions([build]) == [{"name": "build", "description": "Builds something.\n\nUse it early.", "schema": SCHEMA}]


# ---------------------------------------------------------------------------------------------------------------------
# Arguments


def examples(schema: dict[str, Any], dice: random.Random) -> Any:
    """Something that the schema allows."""
    if schema["type"] == "array":
        return [examples(schema["items"], dice) for _ in range(dice.randint(0, 3))]
    if schema["type"] == "string":
        return dice.choice(schema["enum"]) if "enum" in schema else dice.choice(["Paris", "c12", "", "\u00e9\u00e8 \u6771\u4eac", "a; b", "\"quoted\"", "x" * 500])
    if schema["type"] == "boolean":
        return dice.random() < 0.5
    low, high = schema.get("minimum", -1000), schema.get("maximum", 1000)
    return dice.randint(int(low), int(high)) if schema["type"] == "integer" else dice.choice([low, high, dice.uniform(low, high)])


@pytest.mark.parametrize("tool", every_tool())
def test_what_the_schema_describes_is_accepted_as_it_is(tool: Tool) -> None:
    """A model that sticks to the schema never hears a complaint, and nothing that it sent is changed."""
    dice = random.Random(tool.name)
    properties = tool.schema["properties"]
    for _ in range(100):
        arguments = {name: examples(schema, dice) for name, schema in properties.items() if name in tool.schema["required"] or dice.random() < 0.6}
        assert check(arguments, tool.schema) == arguments


def wrong(schema: dict[str, Any]) -> Iterator[Any]:
    """Things that the schema does not allow and that leave no doubt."""
    if schema["type"] == "array":
        yield from ([value] for value in wrong(schema["items"]))
        yield {"a": 1}
    elif schema["type"] == "string":
        yield from ({"a": 1}, True, [1, 2])
        if "enum" in schema:
            yield from ("nonsense", 5)
    elif schema["type"] == "boolean":
        yield from ("maybe", 7, [], {})
    else:
        yield from ("many", [], {}, True, float("nan"))
        if schema["type"] == "integer":
            yield from (1.5, "2.5")


@pytest.mark.parametrize("tool", every_tool())
def test_what_the_schema_forbids_is_refused_in_words(tool: Tool) -> None:
    """The text names the parameter, so that the model can mend it."""
    fine = {name: examples(tool.schema["properties"][name], random.Random(1)) for name in tool.schema["required"]}
    for name, schema in tool.schema["properties"].items():
        for value in wrong(schema):
            with pytest.raises(ToolFailure) as refused:
                check({**fine, name: value}, tool.schema)
            assert name in refused.value.message, f"{tool.name}({name}={value!r}): {refused.value.message}"
            assert refused.value.code == "tool_failure"


@pytest.mark.parametrize("given, understood", [
    ({"what": "Silo "}, {"what": "silo"}),
    ({"what": ["radar"]}, {"what": "radar"}),
    ({"what": "silo", "count": "3"}, {"what": "silo", "count": 3}),
    ({"what": "silo", "count": 3.0}, {"what": "silo", "count": 3}),
    ({"what": "silo", "share": "0.25"}, {"what": "silo", "share": 0.25}),
    ({"what": "silo", "ships": "sub"}, {"what": "silo", "ships": ["sub"]}),
    ({"what": "silo", "near": 57}, {"what": "silo", "near": "57"}),
    ({"what": "silo", "near": ["c1", "c2"]}, {"what": "silo", "near": "c1; c2"}),
    ({"what": "silo", "now": "TRUE"}, {"what": "silo", "now": True}),
    ({"what": "silo", "near": None, "count": None}, {"what": "silo"}),
])
def test_small_mistakes_are_forgiven(given: dict[str, Any], understood: dict[str, Any]) -> None:
    result = check(given, SCHEMA)
    assert result == understood
    assert {name: type(value) for name, value in result.items()} == {name: type(value) for name, value in understood.items()}


@pytest.mark.parametrize("arguments, complaint", [
    ({}, "what is missing."),
    ({"what": None}, "what is missing."),
    ({"what": "tank"}, 'what cannot be "tank". It is one of: silo, radar.'),
    ({"what": "silo", "color": "red", "size": 5}, "There is no parameter color, size. Parameters: what, count, near, ships, share, now."),
    ([], "The arguments must be a JSON object."),
    ("silo", "The arguments must be a JSON object."),
])
def test_complaints_say_what_to_do(arguments: Any, complaint: str) -> None:
    with pytest.raises(ToolFailure) as refused:
        check(arguments, SCHEMA)
    assert refused.value.message == complaint


def test_a_number_out_of_range() -> None:
    """Either it is refused, and the text says what is possible, or the nearest number that is possible counts."""
    for count, nearest in ((13, 12), (0, 1)):
        try:
            assert check({"what": "silo", "count": count}, SCHEMA) == {"what": "silo", "count": nearest}
        except ToolFailure as refused:
            assert refused.message == "count must be from 1 to 12."


# ---------------------------------------------------------------------------------------------------------------------
# What small models write
#
# The rule for all of it: what leaves no doubt is understood, and what can be read in two ways is refused in one sentence that names the
# parameter and the words that it takes. The shapes are from the review of the tools with models of a few billion parameters.


def understood(tool: str, arguments: Any) -> dict[str, Any]:
    """What arrives at the method behind a tool of the MCP server."""
    heard: list[dict[str, Any]] = []

    def listen(**given: Any) -> Outcome:
        heard.append(given)
        return Outcome("Done.")

    known = {entry.name: entry for entry in all_tools(Cockpit(may_start=False))}
    dataclasses.replace(known[tool], function=listen).call(arguments)
    return heard[0]


FLEET = {"what": "fleet", "ships": ["battleship", "carrier"]}


@defect("tooling.py:111-161", "shapes that small models write all the time, and that leave no doubt, are refused or misunderstood. Every refusal costs them a turn", raises=(AssertionError, ToolFailure))
@pytest.mark.parametrize("tool, arguments, meaning", [
    ("place", '{"what": "silo", "count": 2}', {"what": "silo", "count": 2}),
    ("order", {"units": '["all silos"]', "action": "cancel"}, {"units": ["all silos"], "action": "cancel"}),
    ("place", {"what": "fleet", "ships": '["battleship", "carrier"]'}, FLEET),
    ("place", {"what": "fleet", "ships": "battleship, carrier"}, FLEET),
    ("place", {"what": "fleet", "ships": ["submarine", "submarine"]}, {"what": "fleet", "ships": ["sub", "sub"]}),
    ("place", {"what": "silos", "count": 2}, {"what": "silo", "count": 2}),
    ("place", {"what": "radar", "near": "null"}, {"what": "radar"}),
    ("wait", {"until": "launch, defcon"}, {"until": ["launch", "defcon"]}),
    ("situation", {"full": 1}, {"full": True}),
], ids=["all arguments as a text", "a list as a text", "a list of words as a text", "words with commas", "the long word", "more than one", "null as a text", "events with commas", "1 for true"])
def test_what_leaves_no_doubt_is_understood(tool: str, arguments: Any, meaning: dict[str, Any]) -> None:
    assert understood(tool, arguments) == meaning


@defect("tooling.py:131-136", "a position that is not a text is refused, or becomes a text that means two places", raises=(AssertionError, ToolFailure, PlaceNotFound))
@pytest.mark.parametrize("near", [[10, 50], {"lon": 10, "lat": 50}], ids=["a pair of numbers", "an object"])
def test_a_position_may_be_numbers(near: Any) -> None:
    assert find_place(understood("place", {"what": "radar", "near": near})["near"])[1:] == (10.0, 50.0)


@pytest.mark.parametrize("tool, arguments, parameter", [
    ("order", {"units": ["all silos"], "action": "launch"}, "action"),              # Change their state, or attack something?
    ("place", {"what": "ship"}, "what"),                                            # Which one? And ships are placed as fleets
    ("strike", {"targets": ["c1"], "weapons": "missiles"}, "weapons"),
    ("place", {"what": "fleet", "ships": ["battleship", "boat"]}, "ships"),
    ("place", {"what": "silo", "count": "a few"}, "count"),
    ("situation", {"full": "perhaps"}, "full"),
])
def test_what_can_be_read_in_two_ways_is_refused(tool: str, arguments: dict[str, Any], parameter: str) -> None:
    with pytest.raises(ToolFailure) as refused:
        understood(tool, arguments)
    text = refused.value.message
    assert parameter in text and "\n" not in text
    schema = next(entry.schema for entry in all_tools(Cockpit(may_start=False)) if entry.name == tool)["properties"][parameter]
    for word in (schema["items"] if schema["type"] == "array" else schema).get("enum", []):
        assert word in text, "the model hears which words there are"


def test_a_tool_without_parameters_says_so() -> None:
    with pytest.raises(ToolFailure, match="There is no parameter speed. Parameters: none."):
        check({"speed": 1}, parameters(Workshop.rest))


@defect("tooling.py:156", "`int(number)` of an infinite number raises an OverflowError, which reaches the model as a mistake in our program", raises=OverflowError)
@pytest.mark.parametrize("value", [json.loads("1e999"), "inf", "-Infinity"], ids=["1e999", "inf", "-Infinity"])
def test_infinitely_many_is_refused_in_words(value: Any) -> None:
    """JSON can say 1e999, and Python reads it as infinity."""
    with pytest.raises(ToolFailure):
        check({"what": "silo", "count": value}, SCHEMA)


def test_a_tool_checks_before_it_runs() -> None:
    ran: list[dict[str, Any]] = []

    def record(**arguments: Any) -> Outcome:
        ran.append(arguments)
        return Outcome("ran")

    function: Callable[..., Outcome] = record
    tool = Tool("build", "Builds.", SCHEMA, function)
    with pytest.raises(ToolFailure):
        tool.call({"what": "silo", "count": 0})
    assert ran == []
    tool.call({"what": "silo", "count": "2"})
    assert ran == [{"what": "silo", "count": 2}]
