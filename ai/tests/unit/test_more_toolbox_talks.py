"""Other players once more: which vote is meant, who reads what is said, what a ceasefire costs, and what is left of a message when it arrives."""

from __future__ import annotations

import contextlib
import re
import unicodedata
from typing import Any

import pytest

from defcon_ai.board import Board
from defcon_ai.client import GameClient
from defcon_ai.toolbox import CHAT_LIMIT, Toolbox, tidy_chat
from defcon_ai.tooling import ToolFailure, tools_of
from defcon_testkit import defect

CAIRO, SILO = 100066, 77


class Table(GameClient):
    """The real client in a match with a person, a computer player and a friend. The game says yes to everything, and it is written down."""

    def __init__(self) -> None:
        super().__init__(name="made by hand")
        self.time, self.speed = 2000.0, 1
        self.votes: list[dict[str, Any]] = []
        self.flying: list[dict[str, Any]] = []      # What our missiles are aimed at
        self.friend = True
        self.orders: list[tuple[str, dict[str, Any]]] = []

    def request(self, method: str, params: dict[str, Any] | None = None, timeout: float | None = None) -> Any:
        if method == "status":
            return {"phase": "playing", "team": 0, "time": self.time, "defcon": 1, "speed": self.speed, "teams": [{"id": 0, "kind": "me"}]}
        if method == "state":
            return {"time": self.time, "defcon": 1, "me": {"team": 0}, "votes": self.votes,
                    "teams": [{"id": 1, "name": "Red", "kind": "human"}, {"id": 2, "name": "Player 2", "kind": "cpu"},
                              {"id": 3, "name": "Friend", "kind": "human", "ally": self.friend}],
                    "cities": [{"id": CAIRO, "name": "Cairo", "team": 1, "lon": 31.0, "lat": 30.0, "population": 15_400_000}],
                    "enemies": [{"id": SILO, "type": "silo", "team": 1, "lon": 25.0, "lat": 25.0}],
                    "nukes": [{"id": 900 + index, "team": 0, "mine": True, "lon": 0.0, "lat": 0.0, "target": target} for index, target in enumerate(self.flying)]}
        if method == "events":
            return {"events": [], "last": 0, "newest": 0}
        if method != "measure":
            self.orders.append((method, dict(params or {})))
        return {}


def seat(game: Table) -> Toolbox:
    tools = Toolbox(Board(game))
    tools.board.refresh()
    return tools


def vote(number: int, by: int, what: str = "join") -> dict[str, Any]:
    return {"vote": number, "what": what, "by": by, "alliance": 0, "yes": 0, "no": 0, "abstain": 2, "needed": 2, "seconds_left_real": 50, "my_answer": "abstain"}


# ---------------------------------------------------------------------------------------------------------------------
# Votes and alliances


@pytest.mark.parametrize("action, answer", [("vote_yes", "yes"), ("vote_no", "no")])
def test_the_only_open_vote_needs_no_number(action: Any, answer: str) -> None:
    """The first vote of a match has the number 0."""
    game = Table()
    game.votes = [vote(0, by=1)]
    assert seat(game).diplomacy(action).text == f"You voted {answer} in vote 0."
    assert game.orders == [("vote", {"vote": 0, "answer": answer})]


def test_with_two_open_votes_nobody_guesses_which_one_is_meant() -> None:
    game = Table()
    game.votes = [vote(0, by=1), vote(1, by=3, what="kick")]
    with pytest.raises(ToolFailure, match=r"Say which vote\. Open votes: 0, 1\."):
        seat(game).diplomacy("vote_yes")
    assert game.orders == []
    seat(game).diplomacy("vote_no", vote=1)
    assert game.orders == [("vote", {"vote": 1, "answer": "no"})]


def test_radar_is_shared_until_it_is_taken_back() -> None:
    game = Table()
    assert seat(game).diplomacy("share_radar", "t1").text == "t1 Red sees what your radar sees."
    assert seat(game).diplomacy("stop_sharing_radar", "t1").text == "t1 Red does not see any more what your radar sees."
    assert game.orders == [("share_radar", {"team": 1, "on": True}), ("share_radar", {"team": 1, "on": False})]


@pytest.mark.parametrize("action, team", [("leave_alliance", None), ("propose_kick", "t3")])
@defect("toolbox.py:1421-1423, 1447-1450", "whoever leaves needs nobody's consent, and to throw out the only ally neither: a second later the "
                                           "alliance is over, he may fire at us, and his radar is gone. The answer says that we asked for it, "
                                           "and of the ally that others were asked, so that a model waits for an answer that nobody gives")
def test_what_nobody_else_decides_is_not_said_to_be_asked(action: Any, team: str | None) -> None:
    """Seen on the engine: tests/live/test_contract_war.py, and vote 3 on the tape `seats`."""
    game = Table()
    text = seat(game).diplomacy(action, team).text
    assert len(game.orders) == 1 and game.orders[0][0] == "propose"
    assert "asked" not in text


# ---------------------------------------------------------------------------------------------------------------------
# A ceasefire


@pytest.mark.parametrize("target", [
    pytest.param({"id": SILO, "type": "silo", "lon": 25.0, "lat": 25.0}, id="a silo"), pytest.param({"id": CAIRO, "type": "city", "lon": 31.0, "lat": 30.0}, id="a city"),
    pytest.param({"lon": 25.1, "lat": 25.0}, id="the place of a silo")])
def test_a_missile_that_flies_at_him_is_worth_a_question_whatever_it_hits(target: dict[str, Any]) -> None:
    game = Table()
    game.flying = [target]
    with pytest.raises(ToolFailure, match="1 missile of yours is on the way to t1 Red, and a ceasefire destroys them in the air"):
        seat(game).diplomacy("ceasefire", "t1")
    assert game.orders == []
    assert seat(game).diplomacy("ceasefire", "t2").text.startswith("Your units hold their fire at t2 Player 2"), "it does not fly at him"


@defect("toolbox.py:1430-1433", "the question is forgotten after 300 seconds of the game, which are 15 seconds at speed 20. Whoever needs longer for a turn, as a model "
                                "at home does, is asked the same again every time, and gets no ceasefire as long as a missile of his is in the air", raises=ToolFailure, at='tools.diplomacy("ceasefire", "t1")')
def test_whoever_thinks_for_twenty_seconds_gets_his_ceasefire_all_the_same() -> None:
    game = Table()
    game.speed, game.flying = 20, [{"id": CAIRO, "type": "city", "lon": 31.0, "lat": 30.0}]
    tools = seat(game)
    with pytest.raises(ToolFailure, match="Call this again if you want that"):
        tools.diplomacy("ceasefire", "t1")
    game.time += 20 * game.speed
    tools.diplomacy("ceasefire", "t1")
    assert game.orders == [("ceasefire", {"team": 1, "on": True})]


# ---------------------------------------------------------------------------------------------------------------------
# Who reads it


@pytest.mark.parametrize("to, channel", [("all", "public"), ("allies", "alliance"), ("Allies ", "alliance"), ("t1", 1), ("Red", 1), ("red", 1)])
def test_words_go_to_those_for_whom_they_are_meant(to: str, channel: str | int) -> None:
    """Who whispers to one player, or to his allies, must not be read by everybody."""
    game = Table()
    seat(game).chat("The others must not know", to)
    assert game.orders == [("chat", {"text": "The others must not know", "to": channel})]


def test_every_line_of_a_long_message_is_sent() -> None:
    game = Table()
    first = "I have nothing against you, and my submarines are far away from your coast."
    second = "If your bombers turn round before the clock shows two thousand, they stay there, and nobody has to die for a city that he has never seen."
    said = seat(game).chat(f"{first} {second}").text
    assert [order["text"] for _, order in game.orders] == tidy_chat(f"{first} {second}") and len(game.orders) == 3
    assert said == f"Said to all: {first} {second}" == f"Said to all: {' '.join(order['text'] for _, order in game.orders)}"


@pytest.mark.parametrize("name", ["channel", "recipient"])
@defect("tooling.py:221-226, toolbox.py:1460", 'a parameter that there is not is left out, and a message without `to` goes to all. Whoever writes chat(text=..., '
                                               'channel="t1") has his secret read by the one whom it is about. The answer says so afterwards, when nothing can be taken back')
def test_a_whisper_whose_address_has_the_wrong_name_is_not_read_by_everybody(name: str) -> None:
    """Refused, or understood. What can be read in two ways is refused elsewhere, because a wrong guess may cost a match (tooling.py)."""
    game = Table()
    with contextlib.suppress(ToolFailure):
        tools_of(seat(game), ["chat"])[0].call({"text": "Let us finish Player 2 together", name: "t1"})
    assert [order["to"] for _, order in game.orders] in ([], [1])


@pytest.mark.parametrize("to, channel", [("everybody", "public"), ("Everyone", "public"), ("the allies", "alliance")])
@defect("toolbox.py:1467-1471", "any other word for all and for the allies is taken for the name of a team, and the refusal lists the teams "
                                "and not the two words that there are: There is no other team everybody. Teams: t1 Red, t2 Player 2, t3 Friend", at="in error.message")
def test_whoever_wants_to_speak_to_everybody_hears_how(to: str, channel: str) -> None:
    game = Table()
    try:
        seat(game).chat("Good evening", to)
        assert game.orders == [("chat", {"text": "Good evening", "to": channel})]
    except ToolFailure as error:
        assert "allies" in error.message and re.search(r"\ball\b", error.message)


@pytest.mark.parametrize("name", ["t1 Red", "t3 Friend"])
@defect("resolver.py:267-277", "every answer and every report calls a team `t1 Red`. Whoever takes the name from there hears: There is no "
                               "other team t1 Red. Teams: t1 Red, t2 Player 2, t3 Friend. The same goes for the chat", raises=ToolFailure, at='tools.diplomacy("ceasefire", name)')
def test_a_team_can_be_called_as_the_tools_call_it(name: str) -> None:
    game = Table()
    tools = seat(game)
    assert name in tools.diplomacy("ceasefire", name[:2]).text
    tools.diplomacy("ceasefire", name)
    tools.chat("Good evening", name)
    assert game.orders[-1] == ("chat", {"text": "Good evening", "to": int(name[1])})


@defect("toolbox.py:1467-1477", "the game takes words for the allies also from somebody who has none, and nobody hears them. The answer is the same as always: Said to allies")
def test_whoever_has_no_allies_hears_that_nobody_has_heard_him() -> None:
    game = Table()
    assert seat(game).chat("Fire at Red now", "allies").text == "Said to allies: Fire at Red now"
    game.friend = False
    try:
        text = seat(game).chat("Fire at Red now", "allies").text
    except ToolFailure as error:
        text = error.message
    assert text != "Said to allies: Fire at Red now"


# ---------------------------------------------------------------------------------------------------------------------
# What is left of it


def test_a_line_of_exactly_120_letters_stays_one() -> None:
    line = ("We are at war, and I do not know why. " * 4)[:CHAT_LIMIT - 1] + "."
    assert len(line) == CHAT_LIMIT and tidy_chat(line) == [line]
    assert [len(part) for part in tidy_chat("x" * CHAT_LIMIT)] == [CHAT_LIMIT]


def test_a_long_sentence_breaks_at_its_comma() -> None:
    first = "Whoever fires the first missile tonight will not live to see where it comes down,"
    second = "and neither will those who stood beside him and said nothing when he did it."
    assert tidy_chat(f"{first} {second}") == [first, second]


@pytest.mark.parametrize("text, wrong", [
    pytest.param("5\u00bd minutes", "512 minutes", id="a half"), pytest.param("10\u201120 minutes", "1020 minutes", id="a hyphen that does not break"),
    pytest.param("10\u00b2 is 100", "102 is 100", id="a square"), pytest.param("\u22125 degrees", "5 degrees", id="a minus"),
    pytest.param("\u20ac5 million", "5 million", id="a currency")])
@defect("toolbox.py:1498-1499", "signs that the game cannot show are taken apart (one half into 1 and 2) or left out, and what stands beside them moves together: "
                                "5\u00bd minutes become 512, 10-20 with the hyphen that some models write become 1020. Of \u20ac5 the game itself would have made EUR5")
def test_what_is_said_in_numbers_arrives_as_the_same_numbers(text: str, wrong: str) -> None:
    said = tidy_chat(text)
    assert len(said) == 1 and all(letter <= "\xff" for letter in said[0])
    assert said != [wrong]


@pytest.mark.parametrize("text, plain", [("B\u0119dzie pok\u00f3j", "Bedzie pokoj"), ("Dvo\u0159\u00e1k", "Dvorak"), ("\u0130stanbul", "Istanbul")])
@defect("toolbox.py:1499", "letters with an accent beyond the first 256 are left out, and not only their accents: B\u0119dzie pok\u00f3j arrives as Bdzie "
                           "pok\u00f3j. Whoever plays in Polish, Czech or Turkish cannot be understood. The game itself makes plain letters of those that it knows")
def test_a_letter_loses_its_accent_and_not_itself(text: str, plain: str) -> None:
    said = tidy_chat(text)
    assert len(said) == 1
    assert "".join(letter for letter in unicodedata.normalize("NFKD", said[0]) if not unicodedata.combining(letter)) == plain


@defect("toolbox.py:1506-1509", "the first two lines end where a sentence or a part of it does, however short they are then, and what the "
                                "third has no room for is dropped. Of a message of 288 letters the end is lost, here the condition of a "
                                "promise, although three lines hold 360 and the description says that only what does not fit is dropped")
def test_what_fits_into_three_lines_arrives_whole() -> None:
    text = ("You have until midnight and not a minute longer. Every ship of yours that is still in the North Atlantic by then goes down where it lies. "
            "I will not fire at a single one of your cities tonight and not tomorrow and not on any other day that this war may last unless you fire at mine first.")
    assert len(text) == 288
    assert " ".join(tidy_chat(text)) == text
