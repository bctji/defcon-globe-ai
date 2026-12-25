"""The one question that a small model gets per turn, and how its answer is read. Servers with a grammar make every answer valid. These tests are about
the others, and about models that think aloud."""

from __future__ import annotations

import json
from typing import Any

import pytest

from defcon_ai.player.brief import why_field
from defcon_ai.player.orders import Field, Question, Unreadable, find_object, read

QUESTION = Question([
    why_field(),
    Field("first", "whom to hit first", ("t1", "t2", "c25"), many=4, optional=True),
    Field("missiles", "how many", low=1, high=6, usual=3),
    Field("silos", "what silos do", ("defend", "half", "all_out"), usual="half"),
    Field("release", "when to fire", ("at_once", "when_attacked", "hold"), optional=True),
    Field("say", "a line", limit=120),
])
GOOD = {"why": "Moscow is large.", "first": ["c25", "t2"], "missiles": 4, "silos": "half", "say": "Duck."}


def test_the_schema_leaves_no_room_for_mistakes() -> None:
    schema = QUESTION.schema()
    assert schema["required"] == ["why", "missiles", "silos", "say"] and schema["additionalProperties"] is False
    assert schema["properties"]["first"]["items"]["enum"] == ["t1", "t2", "c25"]
    assert schema["properties"]["missiles"]["enum"] == [1, 2, 3, 4, 5, 6]
    assert list(schema["properties"])[0] == "why", "the reason has to come before the decision, or it explains nothing"


def test_the_words_name_every_key_and_say_which_may_be_left_out() -> None:
    words = QUESTION.words()
    assert all(f'"{name}"' in words for name in QUESTION.schema()["properties"])
    always, sometimes = words.split("only where you change an order")
    assert '"say"' in always and '"first"' not in always and '"first"' in sometimes and '"release"' in sometimes


def test_a_good_answer() -> None:
    assert read(json.dumps(GOOD), QUESTION) == (GOOD, [])


@pytest.mark.parametrize("text", [
    "```json\n{}\n```", "Here are my orders:\n{}\nGood luck!", "<think>\nCairo {{or}} Moscow?\n</think>\n\n{}", "Moscow, I think.\n</think>\n{}", '{{"answer": {}}}',
])
def test_an_answer_with_something_around_it(text: str) -> None:
    assert read(text.format(json.dumps(GOOD)), QUESTION)[0] == GOOD


@pytest.mark.parametrize("text", [
    "{'why': 'Moscow is large.', 'first': ['c25', 't2'], 'missiles': 4, 'silos': 'half', 'say': 'Duck.'}",
    '{"why": "Moscow is large.", "first": ["c25", "t2",], "missiles": 4, "silos": "half", "say": "Duck.",}',
    '{why: "Moscow is large.", first: ["c25", "t2"], missiles: 4, silos: "half", say: "Duck."}',
    '{"why": "Moscow is large.", "first": ["c25", "t2"], "missiles": 4, "silos": "half", "say": "Duck.',
    '{"why": "Moscow is large.", "first": ["c25", "t2"], "missiles": 4, "silos": "half", "say": "Duck."',
])
def test_json_with_small_mistakes(text: str) -> None:
    assert read(text, QUESTION)[0] == GOOD


@pytest.mark.parametrize("field, given, meant", [
    ("first", ["C25", "t2 (Russia)"], ["c25", "t2"]), ("first", "c25, t2", ["c25", "t2"]), ("first", "c25", ["c25"]), ("first", "none", []), ("first", ["none"], []),
    ("first", ["c25", "c25"], ["c25"]), ("missiles", "4", 4), ("missiles", 40, 6), ("missiles", 0, 1), ("missiles", "four", 3), ("silos", "ALL_OUT", "all_out"), ("silos", ["half"], "half"),
    ("say", "None", ""), ("say", None, ""), ("say", "  Duck\n now. ", "Duck now."), ("release", "hold", "hold"),
])
def test_what_was_meant(field: str, given: Any, meant: Any) -> None:
    assert read(json.dumps({**GOOD, field: given}), QUESTION)[0][field] == meant


def test_names_that_do_not_exist_are_left_out_and_reported() -> None:
    decision, remarks = read(json.dumps({**GOOD, "first": ["c25", "c99", "London"], "Silos": "half", "mood": "grim"}), QUESTION)
    assert decision["first"] == ["c25"]
    assert any("c99, London" in remark for remark in remarks) and any("mood" in remark for remark in remarks)


def test_what_is_left_out_stays_as_it_is() -> None:
    """Orders that are not in the answer are not in the decision either, so nobody takes them for a change."""
    assert read('{"silos": "half"}', QUESTION)[0] == {"why": "", "missiles": 3, "silos": "half", "say": ""}
    assert "release" not in read(json.dumps({**GOOD, "release": None}), QUESTION)[0]


@pytest.mark.parametrize("empty", [[], "", None])
def test_an_empty_list_is_no_order(empty: Any) -> None:
    """In the first real match the model wrote "no action needed yet" and "first": [], and lost its three targets."""
    assert "first" not in read(json.dumps({**GOOD, "first": empty}), QUESTION)[0]


@pytest.mark.parametrize("said", [["Atlantis"], "Atlantis", 7, ["Atlantis", "none"]])
def test_a_list_of_names_that_nobody_knows_is_no_empty_list(said: Any) -> None:
    decision, remarks = read(json.dumps({**GOOD, "first": said}), QUESTION)
    assert "first" not in decision and remarks and "cannot be first" in remarks[0]


def test_the_words_of_an_order_are_understood_as_people_write_them() -> None:
    assert read(json.dumps({**GOOD, "release": "At once"}), QUESTION)[0]["release"] == "at_once"
    assert read(json.dumps({**GOOD, "say": "No."}), QUESTION)[0]["say"] == "No.", "that is an answer"


def test_an_order_that_makes_no_sense_changes_nothing() -> None:
    decision, remarks = read(json.dumps({**GOOD, "release": "tomorrow"}), QUESTION)
    assert "release" not in decision and "release cannot be tomorrow" in remarks


@pytest.mark.parametrize("text", ["", "I will wait for the enemy to move.", "{}", "[]", '{"mood": "grim"}', "<think>\nHm. {"])
def test_an_answer_without_a_decision(text: str) -> None:
    with pytest.raises(Unreadable):
        read(text, QUESTION)


@pytest.mark.parametrize("around", ["{}", "```json\n{}\n```", "Here are my orders:\n{}\nGood luck!", "<think>\nCairo or Moscow?\n</think>\n\n{}", '<think>\nPerhaps {{"silos": "defend"}}?\n</think>\n\n{}'])
@pytest.mark.parametrize("tag", ["<think>", "</think>", "<think>no</think>", "</think><think>"])
def test_a_tag_that_is_quoted_in_an_answer_is_no_thought(tag: str, around: str) -> None:
    """Another player can type it into the chat, and a model that repeats his words would lose its whole answer, or half of it without a word about it."""
    said = {**GOOD, "why": f"Red types {tag} to confuse me."}
    assert read(around.format(json.dumps(said)), QUESTION) == (said, [])


def test_an_unfinished_thought_is_not_an_answer() -> None:
    assert find_object('<think>\nPerhaps {"fire_at": ["c25"]}, or rather') is None
