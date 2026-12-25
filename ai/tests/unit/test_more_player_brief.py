"""The brief of the commander once more, line by line: who is who, what there is to fire, what has happened and by whom, and where his words, votes
and deals go."""

from __future__ import annotations

import re
from typing import Any

import pytest

from defcon_ai.board import Board
from defcon_ai.player import brief
from defcon_ai.player.orders import Field
from defcon_ai.toolbox import Toolbox
from defcon_testkit import defect

from .small_game import SmallGame


def look(game: SmallGame) -> Board:
    board = Board(game)                                 # type: ignore[arg-type]
    board.refresh()
    return board


# ---------------------------------------------------------------------------------------------------------------------
# Who is who, and what there is to fire


def test_everybody_is_told_for_what_he_is() -> None:
    """Red is a person, and we have promised not to fire at him. Blue is a program that does not fire at us: that is his affair, and we may fire at him."""
    game = SmallGame(humans=True)
    game.teams[0].update(we_ceasefire=True, ceasefire=False)
    game.teams[1].update(kind="cpu", ceasefire=True)
    states = [(1, "launch"), (1, "launch"), (1, "defend"), (2, "defend")]
    game.enemies = [{"id": 201 + index, "type": "silo", "team": team, "lon": 20.0, "lat": 5.0, "visible": True, "state": state}
                    for index, (team, state) in enumerate(states)]
    assert brief.standing(look(game), {2: 4e6}) == [
        "YOU hold Europe: 0 points, 22 of 22 million people alive.",
        't1 "Red", a human, holds Africa, you have a ceasefire with him: 0 points, 28 of 28 million alive. He has killed none of yours. Nobody has seen him launch a missile. '
        "You have seen 3 silos of his, 2 of them fire and cannot defend him. His largest cities: c66 Cairo 15, c67 Lagos 10, c68 Durban 2 million.",
        't2 "Blue" holds Russia, enemy: 0 points, 48 of 48 million alive. He killed 4.0 million of yours. Nobody has seen him launch a missile. '
        "You have seen 1 silo of his, none of them fires. His largest cities: c25 Moscow 32, c26 Saint Petersburg 14, c27 Omsk 3 million."]


def test_the_cities_that_are_named_are_those_where_most_people_are_left() -> None:
    """Moscow was by far the largest. Four hits later there are fewer people than in Omsk."""
    game = SmallGame()
    game.people[100025] = 2_000_000
    board = look(game)
    assert brief.standing(board, {})[2].endswith("His largest cities: c26 Saint Petersburg 14, c27 Omsk 3, c25 Moscow 2 million.")
    assert [city.name for city in brief.largest(board, 2, 2)] == ["Saint Petersburg", "Omsk"], "and these are the ones that can be named in an order"


@pytest.mark.parametrize("bombers, nukes, queue, ready, told", [
    (5, 2, 0, 2, "2 bombers with a missile each."), (1, 8, 0, 1, "1 bomber with a missile each."), (3, 3, 1, 2, "2 bombers with a missile each."),
    (4, 0, 0, 0, "nothing. All your nuclear weapons are used up."), (0, 8, 0, 0, "nothing. All your nuclear weapons are used up.")])
def test_a_bomber_counts_if_there_is_a_missile_for_it(bombers: int, nukes: int, queue: int, ready: int, told: str) -> None:
    """It is all that is left here. As long as there is something (`total`), the commander is asked every few minutes what to do with it."""
    game = SmallGame()
    for unit in game.units:
        unit["nukes"] = 0
    game.units[-1].update(bombers=bombers, nukes=nukes, queue=queue)
    arsenal = brief.Arsenal.of(look(game))
    assert arsenal.total == ready and arsenal.text() == f"YOU STILL HAVE {told}"


# ---------------------------------------------------------------------------------------------------------------------
# What has happened


def test_the_news_say_who_did_what_to_whom() -> None:
    """Red is our ally. What he fires is no danger, and whom he kills is his success, not ours."""
    game = SmallGame()
    game.teams[0]["ally"] = True
    game.happen("launch", team=1)
    game.happen("launch", team=2)
    game.hit(0, 5.0, by=2)
    game.hit(25, 3.0, by=0)
    game.hit(26, 6.0, by=1)
    game.happen("lost", type="silo", id=4, by=2)
    game.happen("destroyed", type="silo", id=201, team=2, by=0)
    board = look(game)
    news = brief.news(board, 0)
    assert news == ["t2 has launched missiles", "t2 hit your city London, 5.0 million dead", "you killed 3.0 million of t2", "you lost 1 silo",
                    "you destroyed 1 silo of t2"]
    assert brief.news(board, 0, most=2) == news[:2], "where there is no room for everything, launches and hits come first"


def test_what_has_been_told_is_no_news_any_more() -> None:
    """The next brief begins behind the last event that this one had in it. Otherwise one heavy hit would be a reason to ask again after every answer."""
    game = SmallGame(humans=True)
    game.happen("phase", phase="playing")
    game.happen("chat", **{"from": 1, "to": "public", "text": "Hello?"})
    game.hit(1, 9.0, by=2)
    board = look(game)
    told = brief.last_seq(board.events)
    assert brief.losses(board, 0) == {2: 9_000_000} and brief.spoken_to(board, 0)[0]
    assert not brief.losses(board, told) and brief.news(board, told) == [] and brief.chat(board, told) == [] and not brief.spoken_to(board, told)[0]
    game.hit(0, 1.0, by=1)
    board.refresh()
    assert brief.losses(board, told) == {1: 1_000_000} and brief.news(board, told) == ["t1 hit your city London, 1.0 million dead"]


@defect("player/brief.py:93-95, board.py:22, 584-590", "the dead are counted in the events, and the board keeps the last 2,000 of those. The tape of a match of three teams has "
                                           "1,636, so in a larger one the first exchange drops out, and the commander reads of the one who has done him the "
                                           "most harm: He has killed none of yours")
def test_what_an_enemy_has_done_is_not_forgotten_in_a_long_match() -> None:
    game = SmallGame()
    game.hit(0, 5.0, by=2)
    for _ in range(2000):
        game.happen("sighted", type="fighter", team=1)
    board = look(game)
    assert "He killed 5.0 million of yours." in brief.standing(board, brief.losses(board, 0))[2]        # type: ignore[arg-type]


# ---------------------------------------------------------------------------------------------------------------------
# Words, votes and deals


@pytest.mark.parametrize("last, to", [({"from": 1, "to": "alliance"}, "allies"), ({"from": 1, "to": "private"}, "t1"), ({"from": 2, "to": "public"}, "all")])
def test_an_answer_goes_where_the_last_word_came_from(last: dict[str, Any], to: str) -> None:
    """What is said among allies is not answered in front of everybody. The last four messages are shown, so the one that wants an answer is among them."""
    game = SmallGame(humans=True)
    game.happen("chat", **{"from": 2, "to": "private", "text": "Word 0"})
    for number in (1, 2, 3):
        game.happen("chat", **{"from": 1, "to": "public", "text": f"Word {number}"})
    game.happen("chat", **last, text="Word 4")
    board = look(game)
    assert brief.spoken_to(board, 0) == (True, to)
    assert re.findall(r"Word \d", " ".join(brief.chat(board, 0))) == ["Word 1", "Word 2", "Word 3", "Word 4"]


def test_what_the_commander_agrees_to_is_what_the_game_hears() -> None:
    """Every deal is offered in words, and carried out with the tool `diplomacy`."""
    def heard(game: SmallGame) -> dict[str, Any]:
        board, found = look(game), {}
        for words, deal in brief.deals(board).items():
            Toolbox(board).diplomacy(*deal)             # type: ignore[arg-type]
            found[words] = game.orders[-1]
        return found

    game = SmallGame(humans=True)
    game.teams[0]["we_ceasefire"] = True
    game.votes = [{"vote": 7, "what": "join", "by": 2, "alliance": 0}]
    assert heard(game) == {"vote yes on 7": ("vote", {0: 7, 1: "yes"}), "vote no on 7": ("vote", {0: 7, 1: "no"}),
                           "end ceasefire with t1": ("ceasefire", {0: 1, 1: False}), "ceasefire with t2": ("ceasefire", {0: 2, 1: True}),
                           "ask t2 for an alliance": ("propose", {0: "join", 1: 2})}
    game = SmallGame()
    game.teams[0]["ally"] = True
    assert heard(game) == {"leave the alliance": ("propose", {0: "leave"})}


@pytest.mark.parametrize("vote, whom", [({"what": "kick", "by": 1, "team": 2}, "t2"), ({"what": "join", "by": 0, "alliance": 1}, "you")],
                         ids=["somebody is to be thrown out", "we have asked"])
@defect("player/brief.py:207", "`vote 3 by t1: kick, open` does not say who is to be thrown out, and the commander has to vote yes or no on it. What he has proposed "
                               "himself is told as the wish of a t0 of whom he has never heard: nobody tells him that this is he")
def test_a_vote_says_whom_it_is_about(vote: dict[str, Any], whom: str) -> None:
    game = SmallGame(humans=True)
    game.happen("vote", vote=3, **vote, result=None)
    news = brief.news(look(game), 0)
    assert len(news) == 1 and re.search(rf"\b{whom}\b", news[0]), news


@pytest.mark.parametrize("field, answer", [
    (brief.why_field(), "Blue has opened three of his silos, nobody defends Moscow and Saint Petersburg now, and our submarines are close enough."),
    (brief.note_field(), "Submarines in the Norwegian Sea strike Saint Petersburg first, silos keep defending London, Paris and Birmingham until missiles "
                         "from Kazakhstan have arrived, and nobody breaks our ceasefire with Southern Asia."),
    (brief.say_field(True), "Gentlemen, whoever breaks this ceasefire first will find out how patient our submarines have been."),
], ids=["why", "note", "say"])
def test_an_answer_as_long_as_it_may_be_is_not_cut_off(field: Field, answer: str) -> None:
    """The question tells how many words to write, and the form cuts one that does not stop, in the middle of a word."""
    allowed = re.search(r"at most (\d+) words", field.text)
    assert allowed and len(answer.split()) == int(allowed[1]) and len(answer) <= field.schema()["maxLength"]
