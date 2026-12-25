"""The commander once more, in matches that run from one minute to another: when it is asked, what it is told, what its answers do, and what they must never do. The model
is no server here: it says what the test has written down, and time passes only while somebody waits."""

from __future__ import annotations

import io
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Sequence

import pytest

from defcon_ai import logbook
from defcon_ai.autopilot import Autopilot, Reflexes
from defcon_ai.doctrine import Doctrine
from defcon_ai.errors import ConnectionLost, DefconError, RequestTimeout
from defcon_ai.player import brain, commander
from defcon_ai.player.brain import Settings
from defcon_ai.player.budget import Budget, Usage
from defcon_ai.player.commander import Commander
from defcon_ai.player.journal import Journal
from defcon_ai.player.model import Message, Reply
from defcon_ai.player.orders import Field, Question, read
from defcon_testkit import defect
from defcon_testkit.world import Clock

from .small_game import SmallGame, seat

NOTHING = {"why": "All is well.", "note": ""}
HOLD = {**NOTHING, "release": "hold"}


@dataclass
class Asked:
    """A question as the model got it."""

    at: float                       # Game time
    text: str
    answers: dict[str, Any]         # What it may answer, as JSON Schemas
    room: int | None                # Tokens for the answer

    @property
    def why(self) -> str:
        return next((line.partition(": ")[2] for line in self.text.splitlines() if line.startswith("WHY YOU ARE ASKED")), "")


class Model:
    """Gives the answers of the test, one after the other, and the last one again and again. One that is a function is called while the model thinks."""

    provider, name, sees = "nobody", "scripted", False

    def __init__(self, match: "Match", answers: Sequence[Any], effort: str | None) -> None:
        self.match, self.answers, self.effort = match, answers, effort
        self.asked: list[Asked] = []

    def context(self) -> int:
        return 0

    def ask(self, system: str, message: Message, timeout: float, schema: dict[str, Any] | None = None, most: int | None = None) -> Reply:
        self.asked.append(Asked(self.match.game.time, message.text, (schema or {})["properties"], most))
        answer = self.answers[min(len(self.asked), len(self.answers)) - 1]
        if callable(answer):
            answer = answer()
            self.match.look()
        return Reply(answer if isinstance(answer, str) else json.dumps(answer), "", [], "end", Usage(2000, 100), seconds=4.5)


class Match(Clock):
    """The small match with a commander, until `until`. Ten seconds of it go by whenever somebody waits. `plan`: what happens at which time."""

    def __init__(self, game: SmallGame, answers: Sequence[Any], until: float, plan: dict[float, Callable[[], object]] | None = None, folder: Path | None = None,
                 budget: Budget | None = None, effort: str | None = "none", **settings: Any) -> None:
        super().__init__()
        self.game, self.until, self.plan, self.begun = game, until, dict(plan or {}), self.now
        self.cockpit = seat(game)
        self.cockpit._autopilot, self.cockpit._reflexes = Autopilot(self.cockpit.toolbox), Reflexes(self.cockpit.toolbox)
        self.model, self.echo = Model(self, answers, effort), io.StringIO()
        self.journal = Journal(folder, "test", echo=self.echo)
        self.player = Commander(self.cockpit, self.model, budget or Budget(), self.journal,
                                Settings(**{"name": "Tester", "eyes_every": 0, "linger": 0.0, "min_gap": 0.0, **settings}))

    def sleep(self, seconds: float) -> None:
        super().sleep(seconds)
        if self.now - self.begun > 3600.0:
            pytest.fail("an hour later the player still waits")
        self.game.time += 10.0
        for when in [when for when in self.plan if when <= self.game.time]:
            self.plan.pop(when)()
        if self.game.time >= self.until:
            self.game.phase = "finished"
        self.look()

    def look(self) -> None:
        """What the watch of the cockpit does twice a second."""
        try:
            self.cockpit.tick()
            self.cockpit.trouble = None
        except DefconError as error:
            self.cockpit.trouble = error.message

    @property
    def asked(self) -> list[Asked]:
        """The questions of the match, without the one for a last word."""
        return [question for question in self.model.asked if question.why]

    @property
    def orders(self) -> Doctrine:
        return self.cockpit.autopilot.doctrine

    @property
    def log(self) -> str:
        return self.echo.getvalue()


Play = Callable[..., Match]


@pytest.fixture
def play(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Play:
    """`play(game, answer, answer, until=2500.0)` plays a match to its end."""
    monkeypatch.setenv("DEFCON_AI_HOME", str(tmp_path / "home"))

    def begin(game: SmallGame, *answers: Any, **options: Any) -> Match:
        match = Match(game, answers, **options)
        for module in (brain, commander):
            monkeypatch.setattr(module, "time", match)
        match.player.play()
        return match

    return begin


def quiet(**options: Any) -> SmallGame:
    """No silo of anybody is known, so that nothing gives an occasion but what the test does."""
    game = SmallGame(**options)
    game.enemies.clear()
    return game


def words(game: SmallGame, who: int, text: str, to: str = "public") -> Callable[[], None]:
    return lambda: game.happen("chat", **{"from": who, "to": to, "text": text})


# ---------------------------------------------------------------------------------------------------------------------
# When it is asked


@pytest.mark.parametrize("left, asked", [("silo", [3000, 3300, 3900]), ("sub", [3000, 3300, 3900]), ("airbase", [3000, 3300, 3900]), ("nothing", [3000])])
def test_it_is_asked_again_as_long_as_anything_is_left_to_fire(play: Play, left: str, asked: list[float]) -> None:
    """Five minutes after a change, ten after an answer that changed nothing."""
    game = quiet(time=3000.0)
    for unit in game.units:
        unit["nukes"] = unit["nukes"] if unit["type"] == left else 0
    assert [question.at for question in play(game, HOLD, NOTHING, until=4500.0, chat=False).asked] == asked


def test_a_player_who_never_stops_talking_does_not_keep_it_busy(play: Play) -> None:
    """At speed 20 a minute of the game is three seconds."""
    game = quiet(humans=True)
    plan = {1900.0 + 10 * number: words(game, 1, f"And {number}!") for number in range(1, 12)}
    assert [question.at for question in play(game, NOTHING, until=2050.0, plan=plan).asked] == [1900.0, 1960.0, 2020.0]


def test_a_game_that_does_not_answer_for_a_moment_is_waited_for(play: Play) -> None:
    game = quiet()

    def silence() -> None:
        raise RequestTimeout("The game did not answer status within 10 seconds.")

    plan = {2000.0: lambda: setattr(game, "status", silence), 2050.0: lambda: delattr(game, "status")}
    match = play(game, NOTHING, until=2500.0, plan=plan)
    assert game.phase == "finished" and match.asked[-1].at > 2050.0, "it is asked as before"


def test_a_game_that_is_gone_is_given_up(play: Play) -> None:
    game = quiet()

    def gone() -> None:
        raise ConnectionLost("The game closed the connection.")

    def end() -> None:
        game.status, game.connected = gone, False                       # type: ignore[method-assign, assignment]

    with pytest.raises(DefconError, match="The game client is gone: The game closed the connection."):
        play(game, NOTHING, until=2500.0, plan={2000.0: end})


@defect("player/commander.py:98-99", "the first look that fails while the connection is gone ends the match. What is raised here is a plain DefconError and none of those that `play` has "
                                     "patience with (brain.py:147), so that a game client which is away for a few seconds costs the match, although `game_patience` allows a minute",
        raises=DefconError)
def test_a_game_that_was_gone_for_a_moment_is_waited_for(play: Play) -> None:
    game = quiet()

    def gone() -> None:
        raise ConnectionLost("The game closed the connection.")

    def leave() -> None:
        game.status, game.connected = gone, False                       # type: ignore[method-assign, assignment]

    def come_back() -> None:
        del game.status
        game.connected = True

    match = play(game, NOTHING, until=2500.0, plan={2000.0: leave, 2050.0: come_back})
    assert game.phase == "finished" and match.asked[-1].at > 2050.0, "it is asked as before"


@defect("player/commander.py:92-107", "only a connection that is gone ends the pause. A game client that hangs keeps its connection and answers nothing, and the "
                                      "commander waits for it for ever. The full player gives it up after `game_patience`, a minute")
def test_a_game_that_hangs_is_given_up_too(play: Play) -> None:
    game = quiet()

    def silence() -> None:
        raise RequestTimeout("The game did not answer status within 10 seconds.")

    with pytest.raises(DefconError):
        play(game, NOTHING, until=2500.0, plan={2000.0: lambda: setattr(game, "status", silence)})


@defect("player/commander.py:86-87", "the game tells of every vote twice, when it is opened and when it is decided. The second time the model reads that there is a "
                                     "vote, too, and there is none")
def test_a_vote_that_is_over_is_no_reason_to_ask(play: Play) -> None:
    game = quiet(humans=True)
    match = play(game, NOTHING, until=2100.0, plan={2000.0: lambda: game.happen("vote", vote=0, what="kick", by=1, team=2, result="no")})
    assert "There is a vote." not in [question.why for question in match.asked]


# ---------------------------------------------------------------------------------------------------------------------
# What it is told


def test_the_brief_never_forgets_who_has_killed_our_people(play: Play) -> None:
    """The model does: it hears of the hit itself only once."""
    game = quiet(humans=True)
    game.hit(1, 4.0, by=1)
    first, second = play(game, NOTHING, until=2100.0, plan={2000.0: words(game, 2, "Hello?")}).asked
    assert "t1 hit your city Paris, 4.0 million dead" in first.text and "Paris" not in second.text
    for question in (first, second):
        red, blue = (next(line for line in question.text.splitlines() if line.startswith(team)) for team in ('t1 "Red"', 't2 "Blue"'))
        assert "He killed 4.0 million of yours." in red and "He has killed none of yours." in blue


@pytest.mark.parametrize("friendship", ["ally", "we_ceasefire"])
def test_nobody_who_is_at_peace_with_us_can_be_named_as_a_target(play: Play, friendship: str) -> None:
    game = quiet()
    game.teams[0][friendship] = True
    question = play(game, NOTHING, until=1950.0).asked[0]
    assert question.answers["first"]["items"]["enum"] == ["t2", "c25", "c26", "c27"]


@pytest.mark.parametrize("silence", [{"chat": False}, {"personality": "silent"}], ids=["no chat", "silent"])
def test_who_shall_not_talk_is_never_asked_for_a_line_and_never_says_one(play: Play, silence: dict[str, Any]) -> None:
    """Not even when somebody speaks to it, nor when the match is over."""
    game = quiet(humans=True)
    match = play(game, {**NOTHING, "say": "Duck."}, until=2100.0, plan={2000.0: words(game, 1, "Are you there?")}, **silence)
    assert len(match.asked) == 2 and not any("say" in question.answers for question in match.model.asked)
    assert game.given("chat") == []


def test_what_happens_while_it_thinks_is_told_the_next_time(play: Play) -> None:
    game = quiet(humans=True)

    def slowly() -> dict[str, Any]:
        game.time += 90.0
        words(game, 1, "Nobody there?")()
        return NOTHING

    question = play(game, slowly, NOTHING, until=2100.0).asked[1]
    assert question.why == "Another player has spoken to you." and "Nobody there?" in question.text
    assert "Your last answer took 90 seconds of it." in question.text, "of the game, in which more time goes by than for us"


@pytest.mark.parametrize("effort, thinks", [("none", False), ("high", True), (None, True)])
def test_a_model_that_thinks_first_has_room_for_its_thoughts(play: Play, effort: str | None, thinks: bool) -> None:
    room = play(quiet(), NOTHING, until=1950.0, effort=effort).asked[0].room
    assert room is not None and (room >= 4000 if thinks else room <= 1000), "one that does not stop is stopped"


def test_the_second_try_has_the_whole_question_in_it(play: Play) -> None:
    """There is no conversation, so the model remembers nothing of the first one."""
    first, second = play(quiet(), "I shall strike Moscow!", {**NOTHING, "first": ["t2"]}, until=1950.0, chat=False).asked
    assert second.text.startswith(first.text) and "Your last answer could not be used." in second.text.removeprefix(first.text)
    assert second.answers == first.answers


@defect("player/commander.py:136, brief.py:205-211", "when two players have spoken in private since the last question, both are in the brief, and the answer goes to the "
                                                     "last one. The question says `the other player`, so that what the model tells Red about Blue is read by Blue")
def test_the_question_says_who_will_read_the_answer(play: Play) -> None:
    game = quiet(humans=True)

    def both() -> None:
        words(game, 1, "Shall we both go for Blue?", to="private")()
        words(game, 2, "Truce?", to="private")()

    match = play(game, NOTHING, {**NOTHING, "say": "Yes, let us burn Blue."}, until=2050.0, plan={2000.0: both})
    assert game.given("chat") == [{0: "Yes, let us burn Blue.", 1: 2}]
    asked_for = next(line for line in match.asked[1].text.splitlines() if line.startswith('  "say": '))
    assert "t2" in asked_for or "Blue" in asked_for, asked_for


# ---------------------------------------------------------------------------------------------------------------------
# What its answers do


def test_its_orders_are_kept_beside_the_log_of_the_match(play: Play, tmp_path: Path) -> None:
    """`defcon-album` looks for them there."""
    match = play(quiet(), {**NOTHING, "first": ["t2"], "aim": "cities"}, until=1950.0, folder=tmp_path / "matches")
    assert match.journal.transcript_path is not None
    book = logbook.read(match.journal.transcript_path.with_name(f"{match.journal.transcript_path.stem}-logbook.jsonl"))
    orders = [entry for entry in book if entry["kind"] == "order"]
    assert [(entry["by"], entry["changed"]) for entry in orders] == [("model", {"first": ["t2"], "aim": "cities"})]


@defect("player/commander.py:71-72", "without a log there is no path beside it, and a logbook without a path goes into the folder `seats` of the home of this package: "
                                     "`defcon-player --no-log`, `write no files`, writes one")
def test_who_wants_no_files_gets_none(play: Play, tmp_path: Path) -> None:
    play(quiet(), {**NOTHING, "first": ["t2"]}, until=1950.0)
    assert [str(path.relative_to(tmp_path)) for path in tmp_path.rglob("*") if path.is_file()] == []


ARMED = {**HOLD, "dead_hand": "armed"}


def before_the_war() -> tuple[SmallGame, dict[float, Callable[[], object]]]:
    """A minute and a half before DEFCON 1. A hundred seconds after it, London is hit."""
    game = quiet(defcon=2, time=1700.0, humans=True)
    game.soon = 90.0

    def begin() -> None:
        game.defcon, game.soon = 1, None

    return game, {1800.0: begin, 1900.0: lambda: game.hit(0, 3.0, by=1)}


def test_an_answer_that_changes_nothing_holds_the_dead_hand_back(play: Play) -> None:
    game, plan = before_the_war()
    match = play(game, ARMED, NOTHING, until=2250.0, plan={**plan, 2150.0: words(game, 1, "Give up!")}, personality="silent")
    assert [question.at for question in match.asked] == [1700.0, 1900.0, 2150.0]
    assert "DEAD HAND" not in match.log and match.orders.release == "hold" and game.missiles() == [], "it was heard less than five minutes ago"


@defect("player/commander.py:75-90", "that the dead hand counts is told once in a match, and after an answer that changes nothing the next question can take ten "
                                     "minutes. The dead hand strikes after five: it fires everything that the commander has ordered to hold back, although he has "
                                     "answered every question at once")
def test_the_dead_hand_does_not_strike_beside_a_commander_who_answers_every_question(play: Play) -> None:
    game, plan = before_the_war()
    match = play(game, ARMED, NOTHING, until=2400.0, plan=plan, personality="silent")
    assert "DEAD HAND" not in match.log and match.orders.release == "hold" and game.missiles() == []


@pytest.mark.parametrize("said", [["Moscow"], "Blue", 2])
@defect("player/orders.py:95-99", "a list in which nothing can be understood is taken for an empty one, and that takes back the order in force. The log only says `Left "
                                  "out of the answer: Moscow cannot be first`")
def test_names_that_nobody_knows_take_no_order_back(play: Play, said: Any) -> None:
    """At DEFCON 3 only teams can be named."""
    game = quiet(defcon=3, time=1300.0, humans=True)
    match = play(game, {**NOTHING, "first": ["t2"]}, {**NOTHING, "first": said}, until=1450.0, plan={1400.0: words(game, 1, "Hello?")}, chat=False)
    assert len(match.asked) == 2 and match.orders.first == ["t2"]


@defect("player/commander.py:226", "what is in force already is taken out of the answer before its two lists are compared, so that nobody sees the contradiction. A "
                                   "model that gives the same answer again and again has t1 hit first, then spared, then hit first")
def test_a_team_in_both_lists_of_an_answer_is_in_neither_whatever_was_in_force(play: Play) -> None:
    game = quiet(humans=True)
    match = play(game, {**NOTHING, "first": ["t1"]}, {**NOTHING, "first": ["t1"], "spare": ["t1"]}, until=2050.0, plan={2000.0: words(game, 1, "Hello?")}, chat=False)
    assert len(match.asked) == 2 and (match.orders.first, match.orders.spare) == ([], [])


@defect("player/commander.py:243", "a line that was said once is never said again, not even to somebody else: the second player who asks gets no answer, and the log "
                                   "does not tell")
def test_the_same_answer_to_somebody_else_is_said_too(play: Play) -> None:
    game = quiet(humans=True)
    plan = {2000.0: words(game, 1, "Truce?", to="private"), 2100.0: words(game, 2, "Truce?", to="private")}
    play(game, NOTHING, {**NOTHING, "say": "Agreed."}, until=2150.0, plan=plan)
    assert game.given("chat") == [{0: "Agreed.", 1: 1}, {0: "Agreed.", 1: 2}]


@defect("player/orders.py:22, 121", "`no` is one of the words that mean nothing to say, also where it answers a question")
def test_a_no_is_an_answer(play: Play) -> None:
    game = quiet(humans=True)
    play(game, NOTHING, {**NOTHING, "say": "No."}, until=2050.0, plan={2000.0: words(game, 1, "Will you spare Cairo?", to="private")})
    assert game.given("chat") == [{0: "No.", 1: 1}]


def test_it_is_asked_about_a_vote_and_answers_the_one_that_it_names(play: Play) -> None:
    """The game refuses a vote without a number when two are open."""
    game = quiet(humans=True)

    def call() -> None:
        game.votes = [{"vote": 0, "what": "join", "by": 1, "alliance": 0}, {"vote": 1, "what": "kick", "by": 2, "team": 1}]
        for vote in game.votes:
            game.happen("vote", **vote, result=None)

    match = play(game, NOTHING, {**NOTHING, "deal": "vote no on 1"}, NOTHING, until=2100.0, plan={2000.0: call})
    assert match.asked[1].at == 2000.0 and match.asked[1].why == "There is a vote."
    assert game.given("vote") == [{0: 1, 1: "no"}]


def test_an_answer_without_a_note_leaves_the_one_before(play: Play) -> None:
    game = quiet(humans=True)
    plan = {2000.0: words(game, 1, "Hello?"), 2100.0: words(game, 1, "Hello?")}
    questions = play(game, {**NOTHING, "note": "Blue first, then Red."}, NOTHING, until=2150.0, plan=plan).asked
    assert len(questions) == 3 and 'YOUR NOTE from last time: "Blue first, then Red."' in questions[2].text


def test_when_the_money_is_gone_the_rules_play_on_and_nobody_is_promised_anything_else(play: Play) -> None:
    match = play(quiet(), NOTHING, until=4000.0, budget=Budget(max_tokens=3000))
    assert game_over(match) and len(match.model.asked) == 1
    assert "the budget of 3,000 tokens is used up" in match.log and "The autopilot plays the rest of the match." in match.log and "is asked again" not in match.log


def game_over(match: Match) -> bool:
    return match.game.phase == "finished" and "END The match is over after" in match.log and "Scores: " in match.log


def test_the_last_word_is_for_everybody(play: Play) -> None:
    """Also after a talk in private."""
    game = quiet(humans=True)
    play(game, NOTHING, {**NOTHING, "say": "Never."}, {"say": "Well played."}, until=2050.0, plan={2000.0: words(game, 1, "Give up?", to="private")})
    assert game.given("chat") == [{0: "Never.", 1: 1}, {0: "Well played.", 1: "public"}]


def test_a_last_word_that_nobody_can_read_does_not_spoil_the_end(play: Play) -> None:
    match = play(quiet(), NOTHING, "Good game, everybody!", until=1950.0)
    assert "THE MATCH IS OVER" in match.model.asked[-1].text and game_over(match)
    assert match.game.given("chat") == []


# ---------------------------------------------------------------------------------------------------------------------
# How they are read

QUESTION = Question([
    Field("why", "why", limit=260),
    Field("release", "when to fire", ("at_once", "when_attacked", "after_their_silos", "hold"), optional=True),
    Field("silos", "what silos do", ("defend", "half", "all_out"), optional=True),
    Field("first", "whom to hit first", ("t1", "t2", "c2", "c25"), many=4, optional=True),
])


@pytest.mark.parametrize("order, said", [("release", "hold, not at_once"), ("silos", "all_out or half"), ("release", "at_once? No: when_attacked")])
def test_an_answer_that_names_two_words_is_taken_for_neither(order: str, said: str) -> None:
    """Whoever takes the first of them fires at once where the model wanted to hold."""
    decision, remarks = read(json.dumps({"why": "", order: said}), QUESTION)
    assert decision == {"why": ""} and remarks == [f"{order} cannot be {said}"]


def test_a_city_is_not_taken_for_one_whose_number_begins_like_it() -> None:
    assert read('{"why": "", "first": ["c25 Moscow", "Prague (C2)", "c256"]}', QUESTION) == ({"why": "", "first": ["c25", "c2"]}, ["c256 cannot be first"])


def test_a_line_break_in_a_sentence_does_no_harm() -> None:
    """No JSON, but what models write when nobody holds them to a form."""
    assert read('{"why": "Moscow is large.\nAnd near.", "release": "hold"}', QUESTION) == ({"why": "Moscow is large. And near.", "release": "hold"}, [])


@pytest.mark.parametrize("order, said, meant", [("release", "at once", "at_once"), ("release", "When attacked", "when_attacked"), ("silos", "all-out", "all_out")])
@defect("player/orders.py:124-132", "the words of an order are only known with their underscore, although `Doctrine.changed` takes them with a space or a hyphen. The "
                                    "order is left out: `release cannot be at once`, says the log")
def test_the_words_of_an_order_are_understood_without_their_underscore(order: str, said: str, meant: str) -> None:
    assert read(json.dumps({"why": "", order: said}), QUESTION) == ({"why": "", order: meant}, [])
