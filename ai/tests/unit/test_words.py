"""The small words that reports are made of: numbers, times, short names, quotes."""

from __future__ import annotations

import random

import pytest

from defcon_ai.board import CITY_IDS, city_ref, missiles_left, parse_ref, reaches, ref
from defcon_ai.models import Event, Unit
from defcon_ai.report import clock, millions, names, plural, quote, reach_text, read_chat, seconds


@pytest.mark.parametrize("people, text", [(0, "0.0M"), (49_999, "0.0M"), (50_001, "0.1M"), (4_400_000, "4.4M"), (99_400_000, "99.4M"), (99_500_000, "100M"), (100_000_000, "100M"), (300_000_000, "300M")])
def test_people(people: float, text: str) -> None:
    assert millions(people) == text


@pytest.mark.parametrize("value, text", [(None, "?"), (0, "0 s"), (0.4, "0 s"), (-3, "0 s"), (59.6, "60 s"), (2700, "2700 s")])
def test_seconds(value: float | None, text: str) -> None:
    assert seconds(value) == text


@pytest.mark.parametrize("time, text", [(0, "00:00:00"), (59.9, "00:00:59"), (60, "00:01:00"), (3725.5, "01:02:05"), (360000, "100:00:00")])
def test_clock(time: float, text: str) -> None:
    assert clock(time) == text


def test_one_and_many() -> None:
    assert [plural(count, "sub") for count in (0, 1, 2)] == ["0 subs", "1 sub", "2 subs"]


@pytest.mark.parametrize("range, text", [(None, "everywhere"), (180, "everywhere"), (179, "everywhere"), (45, "45 degrees"), (12.5, "12.5 degrees"), (0, "0 degrees")])
def test_reach(range: float | None, text: str) -> None:
    assert reach_text(range) == text


def test_who_reaches_what() -> None:
    assert reaches(None, 170) and reaches(180, 179.9) and reaches(45, 45) and not reaches(45, 45.1) and not reaches(0, 1)


def test_missiles_that_no_order_has_claimed() -> None:
    assert missiles_left(Unit(state="launch", nukes=10, queue=4)) == 6
    assert missiles_left(Unit(state="launch", nukes=2, queue=4)) == 0, "more orders than missiles"
    assert missiles_left(Unit(state="mirv", nukes=10, queue=4)) == 10, "those four are MIRVs"
    assert missiles_left(Unit(nukes=None)) == 0


# ---------------------------------------------------------------------------------------------------------------------
# Short names


def test_short_names_lead_back_to_the_number() -> None:
    dice = random.Random(4)
    for _ in range(1000):
        kind, id = dice.choice("ufemt"), dice.choice([0, 1, 9, 10, 57, 99999, dice.randrange(CITY_IDS)])
        assert parse_ref(ref(kind, id)) == (kind, id)
        assert parse_ref(ref(kind, id).upper()) == parse_ref(f" #{ref(kind, id)} ") == (kind, id)
        assert parse_ref(str(id)) == ("", id)
        city = CITY_IDS + id
        assert parse_ref(city_ref(city)) == parse_ref(ref(kind, city)) == parse_ref(str(city)) == ("c", city), "a number from 100000 on is a city, whatever the letter"


def test_teams_beyond_the_usual_six() -> None:
    assert parse_ref("t12") == ("t", 12) and parse_ref("t 12") == ("t", 12)


@pytest.mark.parametrize("text", ["", "u", "57u", "x57", "u57 u58", "u5.7", "unit 57", "Paris", "c-", "--5"])
def test_what_is_no_short_name(text: str) -> None:
    assert parse_ref(text) is None


def test_several_short_names() -> None:
    assert names("u", [5, 7]) == "u5 u7" and names("f", []) == ""


# ---------------------------------------------------------------------------------------------------------------------
# What others say


@pytest.mark.parametrize("text, quoted", [
    ("Hello", '"Hello"'),
    ('He said "peace"', "\"He said 'peace'\""),
    ("two\nlines\tand a tab", '"two lines and a tab"'),
    ("\x1b[31mred\x1b[0m", '"[31mred [0m"'),
    ("a\u202eb\u200bc", '"a b c"'),
    ("", '""')])
def test_foreign_words_stay_in_their_quotes(text: str, quoted: str) -> None:
    """On one line, without anything that could pass for a part of the report or do something to a terminal."""
    assert quote(text) == quoted


def test_long_words_are_cut() -> None:
    assert quote("x" * 1000) == '"' + "x" * 300 + '..."'
    assert quote("x" * 300) == '"' + "x" * 300 + '"'


@pytest.mark.parametrize("data, read", [
    ({"from": 2, "name": "Guest", "to": "public", "text": "Hi"}, (2, "all", "Hi")),
    ({"from": 2, "to": "alliance", "text": "Hi"}, (2, "the alliance", "Hi")),
    ({"from": 2, "to": "private", "text": "Hi"}, (2, "you alone", "Hi")),
    ({"from": None, "to": "public", "text": "Guest has joined the game"}, (-1, "all", "Guest has joined the game")),
    ({"team": 3, "channel": "spectators", "message": "Hi"}, (3, "spectators", "Hi")),
    ({}, (-1, "all", "")),
])
def test_who_says_what_to_whom(data: dict[str, object], read: tuple[int, str, str]) -> None:
    assert read_chat(Event("chat", 1, 0.0, dict(data))) == read


def test_a_message_without_words() -> None:
    assert read_chat(Event("chat", 1, 0.0, {"from": 2, "to": "public", "text": None}))[2] == ""
