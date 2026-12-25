"""One game client plays many matches and numbers its events through all of them. What a board knows ends with its match all the same."""

from __future__ import annotations

from collections import Counter
from typing import Any

import pytest

from defcon_ai import board as board_module
from defcon_ai import geo
from defcon_ai.arsenal import Magazine
from defcon_ai.board import Board
from defcon_ai.errors import ApiError, ConnectionLost, DefconError
from defcon_ai.models import Event, Me, Missile, State, Status, Team, Unit, UnitDetails, UnitState
from defcon_ai.report import Reporter

FIRST = [("phase", 0.0, {"phase": "connecting"}), ("phase", 0.0, {"phase": "lobby"}), ("phase", 0.0, {"phase": "playing"}),
         ("launch", 1830.0, {"team": 2, "lon": 40.0, "lat": 74.0}), ("lost", 1900.0, {"id": 107, "type": "silo"}), ("phase", 5000.0, {"phase": "finished"})]
BETWEEN = [("phase", 0.0, {"phase": "idle"}), ("phase", 0.0, {"phase": "connecting"}), ("phase", 0.0, {"phase": "lobby"}),
           ("chat", 0.0, {"from": 1, "to": "public", "text": "Shall we be friends?"})]
SECOND = [("phase", 0.0, {"phase": "playing"}), ("placed", 5.0, {"id": 107, "type": "silo", "lon": 7.6, "lat": 48.5})]


@pytest.fixture(autouse=True)
def speeds(monkeypatch: pytest.MonkeyPatch) -> None:
    """Nobody after these tests hears of the speeds in their matches."""
    for name in ("NUKE_SPEED", "BOMBER_SPEED", "FIGHTER_SPEED", "SHIP_SPEED", "SUB_SPEED"):
        monkeypatch.setattr(geo, name, getattr(geo, name))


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


def test_the_dead_are_counted_although_their_events_are_forgotten() -> None:
    """A long war has more events than the game and the board keep. A player saw the number of his dead go down."""
    game = Game(FIRST[2], *(("city_hit", 1900.0 + number, {"id": 100001, "team": 1, "deaths": 1_000_000, "left": 0, "by": 0}) for number in range(3)))
    board = Board(game)                                 # type: ignore[arg-type]
    board.refresh()
    for _ in range(3):
        game.happens(*[("sighted", 2000.0, {"id": 5, "type": "fighter"})] * 900)
        board.refresh()
    assert {event.event for event in board.events} == {"sighted"}
    assert board.killed() == Counter({(0, 1): 3_000_000}) and board.killed(since=3) == Counter({(0, 1): 1_000_000})
    game.happens(*BETWEEN, *SECOND)
    board.refresh()
    assert not board.killed() and not board.hits, "those were of another match"


class Faulty(Game):
    """Its connection breaks at the questions with these numbers."""

    breaks: tuple[int, ...] = ()
    answer: DefconError = ConnectionLost("The game closed the connection.")

    def events(self, since: int, limit: int) -> tuple[list[Event], int]:
        found = super().events(since, limit)
        if self.fetched in self.breaks:
            raise self.answer
        return found

    def measure(self, start: tuple[float, float], end: tuple[float, float]) -> dict[str, Any]:
        super().measure(start, end)
        if self.measured == 1:
            raise self.answer
        return {"distance": 179, "nuke_time": 1406, "bomber_time": 7160, "fighter_time": 3580, "ship_distance": 207.2, "ship_time": 13810}


def test_events_that_came_before_the_connection_broke_are_not_lost(monkeypatch: pytest.MonkeyPatch) -> None:
    game = Faulty(*FIRST[:3])
    board = Board(game)                                 # type: ignore[arg-type]
    board.refresh()
    monkeypatch.setattr(board_module, "KEPT_EVENTS", 10)
    game.happens(*(("placed", 5.0, {"id": number, "type": "radar"}) for number in range(25)))
    game.breaks = (game.fetched + 2,)
    with pytest.raises(ConnectionLost):
        board.refresh()
    board.refresh()
    assert [event.seq for event in board.events] == list(range(1, 29)), "every one of them, and once"


@pytest.mark.parametrize(("answer", "asked", "speed"), [(ConnectionLost("The game closed the connection."), 2, 0.015), (ApiError("There is no method measure.", "unknown_method"), 1, 0.03)])
def test_a_match_with_other_speeds_is_not_missed_because_of_a_broken_connection(monkeypatch: pytest.MonkeyPatch, answer: DefconError, asked: int, speed: float) -> None:
    """With WorldScale 200 every ship needs twice as long. A game that does not know the question is not asked again."""
    monkeypatch.setattr(geo, "SHIP_SPEED", 0.03)
    game = Faulty(FIRST[2])
    game.answer = answer
    board = Board(game)                                 # type: ignore[arg-type]
    for _ in range(4):
        board.refresh()
    assert game.measured == asked and geo.SHIP_SPEED == pytest.approx(speed, abs=1e-4)


def test_the_reports_of_the_second_match_say_nothing_of_the_first() -> None:
    """A program plays on with the same reporter, and would tell that a ceasefire is over which was made with somebody else."""
    game = Game(*FIRST[:3])
    board = Board(game)                                 # type: ignore[arg-type]
    board.refresh()
    reporter = Reporter(board)
    board.state.teams = [Team(id=2, name="Ann", we_ceasefire=True)]
    board.state.me = Me(team=0, units_left={"silo": 3})
    board.state.defcon = 5
    assert "CEASEFIRE you hold your fire at t2" in reporter.full() and "NOT PLACED YET 3 silo" in reporter.changes()
    game.happens(*BETWEEN, *SECOND)
    board.refresh()
    board.state.teams, board.state.me, board.state.defcon = [Team(id=2, name="Bob")], Me(team=0), 5
    first = reporter.changes()
    assert not first.startswith("Only what changed") and "CEASEFIRE" not in first and "laced" not in first and 't2 "Bob"' in first
    assert reporter.changes().startswith("Only what changed")


# ---------------------------------------------------------------------------------------------------------------------
# Missiles after a long look away


class Attacked(Game):
    """Two missiles of t2 are on their way to Paris, and come down at 2,300 s. The game lists a missile for 48 s after no radar of ours sees it any more. On its threat board
    it stays until it is down."""

    listed: tuple[int, ...] = (301, 302)
    counted = 2

    def state(self) -> State:
        paris = {"id": 100001, "name": "Paris", "team": 0, "lon": 2.0, "lat": 49.0, "population": 11_900_000, "population_start": 11_900_000}
        place = {"id": 100001, "type": "city", "name": "Paris", "team": 0, "lon": 2.0, "lat": 49.0}
        nukes = [{"id": id, "team": 2, "mine": False, "lon": 30.0, "lat": 50.0, "altitude": 400_000, "visible": True, "impact_in": 2300 - self.time, "impact_error": 5, "threatens": 100001,
                  "estimate": {"quality": "firm", "lon": 2.0, "lat": 49.0, "semi_major": 0.5, "semi_minor": 0.3, "axis": 0, "places": [{**place, "inside": True}], "places_inside": 1}} for id in self.listed]
        places = [{**place, "missiles": self.counted, "impact_in": 2300 - self.time, "impact_error": 5, "certain": True}] if self.counted else []
        return State.read({"time": self.time, "defcon": 1, "nukes": nukes, "cities": [paris], "threats": {"inbound": self.counted, "unresolved": 0, "first_impact_in": None, "places": places}})


@pytest.mark.parametrize(("away", "counted", "left"), [
    (5, 1, [301]),              # It has vanished before our eyes, so it was shot down
    (60, 2, [301, 302]),        # Lost from our radar and then from the list, but it flies on
    (60, 1, [301])])            # Shot down in the meantime
def test_a_missile_that_vanished_while_nobody_looked(away: float, counted: int, left: list[int]) -> None:
    """On a busy computer a minute of the match can pass between two looks, and then a missile that was still coming was in no list any more."""
    game = Attacked(FIRST[2])
    game.time = 2000.0
    board = Board(game)                                 # type: ignore[arg-type]
    board.refresh()
    assert [track.id for track in board.incoming()] == [301, 302]
    game.time, game.listed, game.counted = 2000.0 + away, (301,), counted
    board.refresh()
    assert sorted(track.id for track in board.incoming()) == left == sorted(track.id for attack in board.attacks() for track in attack.tracks)
    game.time, game.listed, game.counted = 2301.0, (), 0
    board.refresh()
    assert not board.incoming()
