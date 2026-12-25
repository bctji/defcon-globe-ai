"""One game client plays many matches and numbers its events through all of them. What a board knows ends with its match all the same."""

from __future__ import annotations

from typing import Any

import pytest

from defcon_ai import geo
from defcon_ai.arsenal import Magazine
from defcon_ai.board import Board
from defcon_ai.models import Event, Missile, State, Status, Unit, UnitDetails, UnitState

FIRST = [("phase", 0.0, {"phase": "connecting"}), ("phase", 0.0, {"phase": "lobby"}), ("phase", 0.0, {"phase": "playing"}),
         ("launch", 1830.0, {"team": 2, "lon": 40.0, "lat": 74.0}), ("lost", 1900.0, {"id": 107, "type": "silo"}), ("phase", 5000.0, {"phase": "finished"})]
BETWEEN = [("phase", 0.0, {"phase": "idle"}), ("phase", 0.0, {"phase": "connecting"}), ("phase", 0.0, {"phase": "lobby"}),
           ("chat", 0.0, {"from": 1, "to": "public", "text": "Shall we be friends?"})]
SECOND = [("phase", 0.0, {"phase": "playing"}), ("placed", 5.0, {"id": 107, "type": "silo", "lon": 7.6, "lat": 48.5})]


class Game:
    """A game client with a log, as far as a board reads it."""

    def __init__(self, *log: tuple[str, float, dict[str, Any]]) -> None:
        self.log: list[Event] = []
        self.phase, self.time, self.nukes = "playing", 114.0, list[Missile]()
        self.units = list[Unit]()
        self.mirvs = 10                                 # Of each submarine
        self.measured = self.fetched = 0
        self.happens(*log)

    def happens(self, *log: tuple[str, float, dict[str, Any]]) -> None:
        self.log += [Event(event=event, seq=len(self.log) + number, time=time, data=data) for number, (event, time, data) in enumerate(log, 1)]

    def status(self) -> Status:
        return Status(phase=self.phase, time=self.time, team=0)

    def state(self) -> State:
        return State(time=self.time, nukes=self.nukes, units=self.units)

    def unit(self, id: int) -> UnitDetails:
        return UnitDetails(id=id, states=[UnitState(name="mirv", left=self.mirvs)])

    def events(self, since: int, limit: int) -> tuple[list[Event], int]:
        self.fetched += 1
        batch = [event for event in self.log if event.seq > since][:limit]
        return batch, (batch or self.log)[-1].seq

    def measure(self, start: tuple[float, float], end: tuple[float, float]) -> dict[str, Any]:
        self.measured += 1
        return {}


def words(board: Board) -> list[str]:
    return [str(event.data.get("phase") or event.event) for event in board.events]


def test_a_new_board_in_the_second_match_knows_nothing_of_the_first() -> None:
    board = Board(Game(*FIRST, *BETWEEN, *SECOND))      # type: ignore[arg-type]
    board.refresh()
    assert not board.launches
    assert words(board) == ["connecting", "lobby", "chat", "playing", "placed"]


def test_a_board_that_lives_on_forgets_the_first_match() -> None:
    game = Game(*FIRST)
    game.time, game.nukes = 1900.0, [Missile(id=301, team=2, visible=False, altitude=None)]
    board = Board(game)                                 # type: ignore[arg-type]
    board.refresh()
    board._modes["silo"] = []
    board.tracks[301].impact_at = 2000.0                # It is out of sight, but it will not come down in the next match
    assert board.launches

    game.phase, game.nukes = "lobby", []
    game.happens(*BETWEEN)
    board.refresh()
    assert not board.launches and not board.tracks and not board._modes
    game.phase, game.time = "playing", 114.0
    game.happens(*SECOND)
    board.refresh()
    assert not board.launches and not board.tracks
    assert words(board) == ["connecting", "lobby", "chat", "playing", "placed"], "what was said in the lobby belongs to the match"


def test_a_match_that_was_joined_while_it_ran_has_no_lobby() -> None:
    board = Board(Game(*FIRST, BETWEEN[0], BETWEEN[1], ("phase", 110.0, {"phase": "playing"}), ("launch", 1840.0, {"team": 1, "lon": -46.0, "lat": 28.0})))   # type: ignore[arg-type]
    board.refresh()
    assert [launch.team for launch in board.launches] == [1]


def test_a_long_match_that_has_lost_its_beginning_is_kept_whole() -> None:
    """The game remembers 2,000 events. In a match with more of them the phase "connecting" is gone, and with it everything from before."""
    game = Game(*FIRST, *BETWEEN, *SECOND, *(("arrived", 2000.0 + number, {"id": number, "type": "nuke"}) for number in range(2000)),
                ("launch", 4100.0, {"team": 1, "lon": -46.0, "lat": 28.0}))
    game.log = game.log[-2000:]
    board = Board(game)                                 # type: ignore[arg-type]
    board.refresh()
    assert len(board.events) == 2000
    assert [launch.team for launch in board.launches] == [1]


def test_the_log_is_read_in_one_request_unless_it_is_full() -> None:
    game = Game(*FIRST)
    board = Board(game)                                 # type: ignore[arg-type]
    board.refresh()
    assert len(board.events) == len(FIRST) and game.fetched == 1
    game.happens(*(("arrived", 2000.0 + number, {"id": number, "type": "nuke"}) for number in range(2000)))
    board.refresh()
    assert game.fetched == 3, "there could be more behind so many"
    assert board.events[-1].seq == len(FIRST) + 2000


def test_magazines_are_full_again_in_the_next_match() -> None:
    """The game numbers its units anew in every match, so submarine 36 of this one is not submarine 36 of the last one. Even if nobody looked in between."""
    game = Game(*FIRST)
    game.units, game.mirvs = [Unit(id=36, type="sub", state="passive", nukes=10)], 2
    board = Board(game)                                 # type: ignore[arg-type]
    board.refresh()
    assert board.stocks("sub") == Magazine(10, 2)
    game.mirvs = 10
    game.happens(*BETWEEN, *SECOND)
    board.refresh()
    assert board.stocks("sub") == Magazine(10, 10)


def test_every_match_is_asked_once_how_fast_things_move(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("NUKE_SPEED", "BOMBER_SPEED", "FIGHTER_SPEED", "SHIP_SPEED", "SUB_SPEED"):
        monkeypatch.setattr(geo, name, getattr(geo, name))
    game = Game(*BETWEEN[1:3])
    game.phase = "lobby"
    board = Board(game)                                 # type: ignore[arg-type]
    board.refresh()
    assert game.measured == 0, "the game refuses in the lobby"
    game.phase = "playing"
    board.refresh()
    board.refresh()
    assert game.measured == 1
    game.happens(*BETWEEN, *SECOND)
    board.refresh()
    board.refresh()
    assert game.measured == 2
