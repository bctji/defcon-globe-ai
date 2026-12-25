"""What the tool `diplomacy` says is what happens. The facts were measured on the engine (docs/AGENT_API_OBSERVED.md): a ceasefire binds one side only and destroys our own missiles in
flight, computer players never vote, and nobody but an ally can be thrown out."""

from __future__ import annotations

from typing import Any

import pytest

from defcon_ai.board import Board
from defcon_ai.models import City, Event, Me, Missile, Seat, State, Status, Team
from defcon_ai.toolbox import Toolbox, conversation
from defcon_ai.tooling import ToolFailure

PARIS, CAIRO = 100013, 100066


class Game:
    port = 5030

    def __init__(self) -> None:
        self.time = 2000.0
        self.flying = 0
        self.asked: list[tuple[Any, ...]] = []

    def status(self) -> Status:
        return Status(phase="playing", team=0, defcon=1, speed=1, time=self.time, teams=[Seat(id=0, kind="me")])

    def state(self, *_: str) -> State:
        missiles = [Missile(id=900 + index, team=0, mine=True, lon=0.0, lat=0.0, target={"id": CAIRO, "type": "city", "lon": 31.0, "lat": 30.0}) for index in range(self.flying)]
        return State(time=self.time, defcon=1, me=Me(team=0), teams=[Team(id=1, name="Red", kind="human"), Team(id=2, name="Player 2", kind="cpu"), Team(id=3, name="Friend", kind="human", ally=True)],
                     cities=[City(id=CAIRO, name="Cairo", team=1, lon=31.0, lat=30.0, population=1), City(id=PARIS, name="Paris", team=0, lon=2.0, lat=49.0, population=1)], nukes=missiles)

    def events(self, *_: Any, **__: Any) -> tuple[list[Any], int]:
        return [], 0

    def ceasefire(self, team: int, on: bool = True) -> None:
        self.asked.append(("ceasefire", team, on))

    def propose(self, what: str, team: int | None = None) -> None:
        self.asked.append((what, team))


@pytest.fixture
def seat() -> tuple[Toolbox, Game]:
    game = Game()
    return Toolbox(Board(game)), game                               # type: ignore[arg-type]


def test_a_ceasefire_that_would_destroy_our_missiles_is_asked_back_once(seat: tuple[Toolbox, Game]) -> None:
    tools, game = seat
    game.flying = 3
    with pytest.raises(ToolFailure, match="3 missiles of yours are on the way to t1 Red, and a ceasefire destroys them in the air. Call this again if you want that."):
        tools.diplomacy("ceasefire", "t1")
    assert not game.asked
    assert "3 missiles on the way to him destroy themselves" in tools.diplomacy("ceasefire", "t1").text
    assert game.asked == [("ceasefire", 1, True)]


def test_the_question_is_forgotten_after_a_while(seat: tuple[Toolbox, Game]) -> None:
    tools, game = seat
    game.flying = 3
    for _ in range(2):
        with pytest.raises(ToolFailure, match="Call this again"):
            tools.diplomacy("ceasefire", "t1")
        game.time += 1000.0


def test_a_ceasefire_says_whom_it_binds(seat: tuple[Toolbox, Game]) -> None:
    tools, game = seat
    assert tools.diplomacy("ceasefire", "t1").text == "Your units hold their fire at t1 Red from now on, and your silos let his missiles through. He is not told. Say it in the chat if he shall do the same."
    assert tools.diplomacy("ceasefire", "t2").text == "Your units hold their fire at t2 Player 2 from now on, and your silos let his missiles through. He is a computer player and goes on as before."
    assert tools.diplomacy("end_ceasefire", "t1").text == "There is no ceasefire with t1 Red now. Your units fire at him.", "the game shows none, but one that was made a moment ago may not show yet"
    assert game.asked == [("ceasefire", 1, True), ("ceasefire", 2, True), ("ceasefire", 1, False)]


def test_nobody_talks_to_allies_that_he_has_not(seat: tuple[Toolbox, Game]) -> None:
    tools, game = seat
    game.said = []
    tools.client.chat = lambda text, to: game.said.append((text, to))           # type: ignore[method-assign, assignment]
    assert tools.chat("We are alone here, you and me.", "Red").text == "Said to t1 Red alone: We are alone here, you and me."
    assert tools.chat("Hello?", "t2").text.endswith("(He is a computer player and never answers.)")
    assert tools.chat("Good evening, everybody.").text == "Said to all: Good evening, everybody."
    assert tools.chat("To the end.", "allies").text == "Said to your allies alone: To the end."
    assert [to for _, to in game.said] == [1, 2, "public", "alliance"]
    text = tools.chat().text
    assert text.startswith("THE CHAT SO FAR, words of players:\n  00:33:20 you to t1 Red alone: ") and text.count("\n") == 4


@pytest.mark.parametrize("action, team, words", [("propose_alliance", "t2", "They never vote"), ("propose_kick", "t1", "only an ally can be thrown out")])
def test_what_cannot_come_to_anything_is_refused(seat: tuple[Toolbox, Game], action: Any, team: str, words: str) -> None:
    tools, game = seat
    with pytest.raises(ToolFailure, match=words):
        tools.diplomacy(action, team)
    assert not game.asked


def test_proposals_say_who_decides(seat: tuple[Toolbox, Game]) -> None:
    tools, game = seat
    assert tools.diplomacy("propose_alliance", "t1").text.startswith("t1 Red was asked whether you may join his alliance. The vote is open for a minute")
    assert tools.diplomacy("propose_kick", "t3").text.startswith("The other allies were asked whether t3 Friend shall leave the alliance. The vote is open for a minute")
    assert game.asked == [("join", 1), ("kick", 3)]


def test_a_long_message_is_one_message_again() -> None:
    """It goes out in lines of 120 letters. Three lines of one breath looked like three thoughts to the others at the table."""
    def said(text: str, seq: int, time: float = 0.0, who: int | None = 1, to: str = "public") -> Event:
        return Event(event="chat", seq=seq, time=time, data={"from": who, "name": "Red" if who is not None else None, "to": to, "text": text})

    long = "Lobby whispers do not work, so out loud: I offer each of you a truce at sea and no missile at you while a calculator"
    events = [said(long, 1), said("still has people. Who takes it?", 2), said("Blue has joined the game", 3, who=None), said("Yes.", 4), said("No.", 5), said("And to you: we shall see how that goes, my friend.", 6, to="private"),
              said("I am ours.", 7, who=0), said("Later.", 8, time=30.0, to="private")]
    assert [(event.seq, to, text) for event, _, to, text in conversation(events, me=0)] == [
        (2, "all", f"{long} still has people. Who takes it?"), (4, "all", "Yes."), (5, "all", "No."), (6, "you alone", "And to you: we shall see how that goes, my friend."), (8, "you alone", "Later.")]
