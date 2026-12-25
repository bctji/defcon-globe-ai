"""What becomes of a message before it goes into the chat of the game.

The game shows latin letters only, splits long lines, takes a leading slash for a command, and once used messages as format strings.
"""

from __future__ import annotations

import random

import pytest

from defcon_ai.toolbox import CHAT_LIMIT, tidy_chat

GAME_SPLITS_AT = 120                # What the game takes as one message. Longer ones it splits by itself: measured with preview 5b

WORDS = ("peace", "war", "100%", "Moscow,", "why?", "now!", "I", "submarines", "\u2013", "\u201cyes\u201d", "caf\u00e9", "\u00fcber", "and", "/", "e.g.", "...", "don\u2019t", "\u6771\u4eac", "\u20ac5", "x" * 40)


def messages(seed: int, count: int = 1500) -> list[str]:
    dice = random.Random(seed)
    return [" ".join(dice.choice(WORDS) for _ in range(dice.randint(0, 90))) for _ in range(count)]


@pytest.mark.parametrize("text, shown", [
    ("Hello", ["Hello"]),
    ("  two   words\nand a line \t", ["two words and a line"]),
    ("50% sure", ["50 percent sure"]),
    ("\u201cPeace\u201d \u2013 don\u2019t shoot\u2026", ['"Peace" - don\'t shoot...']),
    ("Gr\u00fc\u00dfe aus M\u00fcnchen", ["Gr\u00fc\u00dfe aus M\u00fcnchen"]),
    ("\uff28\uff25\uff2c\uff2c\uff2f", ["HELLO"]),
    ("war \U0001f680 now", ["war now"]),
    ("a\x07b\x00c", ["abc"]),
    ("/quit", ["quit"]),
    ("// quit", ["quit"]),
    ("\u6771\u4eac", []),
    ("\U0001f680", []),
    ("   ", []),
    ("/", []),
    ("", []),
])
def test_messages_as_they_arrive(text: str, shown: list[str]) -> None:
    assert tidy_chat(text) == shown


def test_a_short_sentence_may_stand_alone() -> None:
    """The last word of an answer stood alone in its line, because the sentence before it was too short to end one."""
    text = "Anna, your proposal seems so noble! Let us pause this moment of reflection before we discuss the details of our alliance."
    assert len(text) > CHAT_LIMIT and tidy_chat(text) == [text[:35], text[36:]]
    long = "No. " + "word " * 80
    assert len(tidy_chat(long)[0]) > 100, "but not if there would be no room for the rest"


def test_every_line_can_be_shown() -> None:
    for text in messages(1):
        for line in tidy_chat(text):
            assert 0 < len(line) <= CHAT_LIMIT
            assert line == line.strip() and line.isprintable() and all(letter <= "\xff" for letter in line), line
            assert "%" not in line
        assert len(tidy_chat(text)) <= 3


def test_nothing_gets_lost_that_fits() -> None:
    """Up to three lines, all words arrive, in their order."""
    for text in messages(2):
        lines = tidy_chat(text)
        words = " ".join(tidy_chat(text, limit=100000)).split()
        assert " ".join(lines).split() == words[:len(" ".join(lines).split())], text
        if len(" ".join(words)) < 2 * CHAT_LIMIT * 2 // 3:
            assert " ".join(lines).split() == words


def test_long_messages_break_where_one_would_breathe() -> None:
    """After the last full stop or comma that still fits, not in the middle of a phrase."""
    first = "We will leave the North Sea by midnight, all of us, and you have my word for that."
    second = "But should a single bomber cross the Baltic then the arrangement is over and Berlin will answer."
    assert tidy_chat(f"{first} {second}") == [first, second]


def test_a_word_that_never_ends_is_cut() -> None:
    lines = tidy_chat("x" * 1000)
    assert [len(line) for line in lines] == [CHAT_LIMIT] * 3


def test_other_limits() -> None:
    assert tidy_chat("one two three four", limit=9, most=2) == ["one two", "three"]


def test_a_line_is_not_split_again_by_the_game() -> None:
    assert max(len(line) for text in messages(3) for line in tidy_chat(text)) <= GAME_SPLITS_AT


@pytest.mark.parametrize("sign", ["\uff05", "\ufe6a"], ids=["full-width", "small"])
def test_no_percent_sign_gets_through(sign: str) -> None:
    assert "%" not in "".join(tidy_chat(f"50{sign} sure"))


def test_no_line_is_a_command() -> None:
    text = "I have thought about it for a long time and here is what I say to you and to everybody else who can read this tonight. /quit is not an option"
    assert [line for line in tidy_chat(text) if line.startswith("/")] == []
