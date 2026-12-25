"""`defcon autopilot` and the person who commands it from a second window with `defcon orders`.

The loop is run here with a board that plays for a few looks and a pilot whose dead hand strikes when the test says so. What is real: the file of
the orders, its time stamp, the logbook, and every line of the loop."""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
from pathlib import Path
from typing import Any, Callable

import pytest

from defcon_ai import cli, launcher, logbook
from defcon_ai.board import Board
from defcon_ai.doctrine import Doctrine
from defcon_ai.models import City, Event, Seat, State, Status
from defcon_ai.tooling import ToolFailure


class Game:
    """Just enough of a game client for a board: a match that is played for so many looks and is over then."""

    port = 5999

    def __init__(self, looks: int, speed: float = 1.0) -> None:
        self.looks, self.speed, self.time = looks, speed, 100.0
        self.before_look: dict[int, Callable[[], None]] = {}        # What happens between two looks of the loop: somebody types in another window
        self.look = 0

    def status(self) -> Status:
        return Status(phase="playing" if self.look <= self.looks else "finished", time=self.time, team=0, speed=self.speed, defcon=1,
                      teams=[Seat(id=0, name="Tester", kind="me"), Seat(id=1, name="Red Star", kind="cpu"), Seat(id=2, name="Blue Sky", kind="cpu")])

    def state(self, *sections: str) -> State:
        return State(time=self.time, defcon=1, cities=[City(id=100031, name="Moscow", team=1, lon=37.6, lat=55.8, population=8_000_000)])

    def events(self, since: int = 0, limit: int = 100) -> tuple[list[Event], int]:
        return [], 0

    def close(self) -> None:
        pass


class Watched(Board):
    """A board that counts the looks of the loop, and lets the world go on between two of them."""

    def refresh(self) -> Status:        # type: ignore[override]
        game: Game = self.client        # type: ignore[assignment]
        if game.look in game.before_look:
            game.before_look.pop(game.look)()
        game.look += 1
        game.time += 10.0
        return super().refresh()


class Pilot:
    """An autopilot of which only the orders count: what it plays by, when its dead hand strikes, and what it gives back when the commander is heard."""

    def __init__(self, orders: Doctrine | None = None) -> None:
        self.doctrine = orders or Doctrine()
        self.heard: float | None = None
        self.dead_hand_fired: float | None = None
        self.steps = 0
        self.in_step: dict[int, Callable[[], None]] = {}             # What happens while a step is being carried out, which takes seconds in a real match
        self._mine: Doctrine | None = None

    def strike(self) -> None:
        self._mine, self.dead_hand_fired = self.doctrine, 451.0
        self.doctrine = dataclasses.replace(self.doctrine, release="at_once", silos="all_out", first=["t1"])

    def step(self) -> list[str]:
        self.steps += 1
        if self.steps in self.in_step:
            self.in_step.pop(self.steps)()
            return ["DEAD HAND: nothing heard from the commander for 6 minutes, and 2 of our cities are hit. Everything goes at t1 Red Star."]
        return []

    def back(self) -> list[str]:
        if self.dead_hand_fired is None or self._mine is None:
            return []
        self.doctrine, self.dead_hand_fired, self._mine = self._mine, None, None
        return ["At 00:07:31 the dead hand struck in your place, at t1 Red Star. 4 missiles have left since then and cannot be called back.",
                "The dead hand's strike is stopped. Your own orders are in force again."]


class Nothing:
    def __init__(self) -> None:
        self.runs = 0

    def run(self) -> list[str]:
        self.runs += 1
        return []


@pytest.fixture
def seat(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Callable[..., tuple[cli.Commands, Watched, Game]]:
    """The command `defcon autopilot` at a game that plays for so many looks, with its files in a folder of the test."""
    monkeypatch.setenv("DEFCON_AI_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(launcher, "running", lambda: [])
    monkeypatch.setattr(cli.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(cli, "_match_mark", lambda board: {"match": 7, "oldest": 1, "last": 9, "time": board.time, "written": cli._now()})

    def at(looks: int = 3, speed: float = 1.0, order: list[str] | None = None) -> tuple[cli.Commands, Watched, Game]:
        game = Game(looks, speed)
        made = cli.Commands(argparse.Namespace(timeout=5.0, api=None, order=order or [], doctrine=None, fierceness=0.5, no_logbook=False, file=None,
                                               changes=[], clear=False, words=False), cli.Printer(False, "never"))
        made._client = game                                 # type: ignore[assignment]
        made.status = lambda: 0                             # type: ignore[method-assign]
        board = Watched(game)                               # type: ignore[arg-type]
        board.refresh()
        game.look = 1
        return made, board, game

    return at


def typed(file: Path, **changes: Any) -> Callable[[], None]:
    """Somebody types `defcon orders NAME=VALUE` in another window: the file as it is, with these changes, as that command writes it."""
    def write() -> None:
        orders = Doctrine.load(file).changed(changes)
        orders.save(file)
        stamp = file.stat().st_mtime_ns + 5_000_000         # File systems count coarsely, and the loop knows a change by the stamp
        os.utime(file, ns=(stamp, stamp))
    return write


def by(path: Path) -> list[str]:
    return [entry["by"] for entry in logbook.read(path) if entry["kind"] == "order"]


HOLD = ["release=hold", "dead_hand=armed"]


def test_a_person_who_types_after_the_strike_has_his_own_orders_again_with_what_he_typed(seat: Any, capsys: pytest.CaptureFixture[str]) -> None:
    made, board, game = seat(looks=3, order=HOLD)
    pilot, file, book = Pilot(), made._orders_file(), made._seat_file("logbook", "jsonl")
    pilot.in_step[1] = pilot.strike                                     # The first step of the rules: the dead hand strikes
    game.before_look[2] = typed(file, aim="cities")                     # Then he comes back and types an order that has nothing to do with it
    made._play(None, board, pilot, Nothing())                           # type: ignore[arg-type]
    orders = Doctrine.load(file)
    assert (pilot.doctrine.release, pilot.doctrine.aim, pilot.doctrine.dead_hand) == ("hold", "cities", "armed") and pilot.dead_hand_fired is None
    assert orders == pilot.doctrine and orders.first == [], "and the file says what holds, without the dead hand's own orders"
    assert by(book) == ["person", "dead hand", "person, back", "person"]
    printed = capsys.readouterr().out
    assert "the dead hand struck in your place" in printed and "Your own orders are in force again" in printed and "New orders. Targets:" in printed


def test_a_bare_look_at_the_orders_is_enough_to_come_back(seat: Any) -> None:
    made, board, game = seat(looks=3, order=HOLD)
    pilot, file, book = Pilot(), made._orders_file(), made._seat_file("logbook", "jsonl")
    pilot.in_step[1] = pilot.strike
    game.before_look[2] = typed(file)                                   # `defcon orders` without a word: the file is touched
    made._play(None, board, pilot, Nothing())                           # type: ignore[arg-type]
    assert pilot.doctrine.release == "hold" and Doctrine.load(file).release == "hold" and by(book) == ["person", "dead hand", "person, back"]


def test_what_is_typed_while_the_strike_is_being_ordered_is_not_written_over(seat: Any) -> None:
    """Ordering a strike takes seconds. Somebody who types in them read that his order was in force, and the file was written over with the dead
    hand's orders a moment later: his order was never read."""
    made, board, _ = seat(looks=3, order=HOLD)
    pilot, file, book = Pilot(), made._orders_file(), made._seat_file("logbook", "jsonl")

    def strike_while_he_types() -> None:
        pilot.strike()
        typed(file, fighters="guard")()

    pilot.in_step[1] = strike_while_he_types
    made._play(None, board, pilot, Nothing())                           # type: ignore[arg-type]
    assert (pilot.doctrine.release, pilot.doctrine.fighters) == ("hold", "guard") and Doctrine.load(file) == pilot.doctrine
    assert by(book) == ["person", "dead hand", "person, back", "person"]


def test_the_strike_goes_on_when_he_comes_back_and_says_so(seat: Any) -> None:
    made, board, game = seat(looks=3, order=HOLD)
    pilot, file = Pilot(), made._orders_file()
    pilot.in_step[1] = pilot.strike
    game.before_look[2] = typed(file, silos="half")                     # The file shows release=at_once since the strike, and he leaves it so
    made._play(None, board, pilot, Nothing())                           # type: ignore[arg-type]
    # He changed one order and left the others as the file showed them, which is his own hold again: what he did not type he did not order
    assert (pilot.doctrine.release, pilot.doctrine.silos) == ("hold", "half")
    game2 = seat(looks=3, order=HOLD)
    made, board, game = game2
    pilot, file = Pilot(), made._orders_file()
    pilot.in_step[1] = pilot.strike
    game.before_look[2] = typed(file, release="when_attacked")
    made._play(None, board, pilot, Nothing())                           # type: ignore[arg-type]
    assert pilot.doctrine.release == "when_attacked", "a word about release is his word"


def test_nothing_is_ordered_in_a_match_that_stands_still(seat: Any) -> None:
    """The game refuses every order then, and the reflexes count refusals and never place anything again."""
    made, board, _ = seat(looks=3, speed=0.0)
    pilot, reflexes = Pilot(), Nothing()
    made._play(None, board, pilot, reflexes)                            # type: ignore[arg-type]
    assert (pilot.steps, reflexes.runs) == (0, 0)


def test_the_mark_that_an_autopilot_plays_goes_when_it_is_stopped(seat: Any) -> None:
    made, board, _ = seat(looks=5)
    pilot = Pilot()

    def stop() -> None:
        assert made._seat_file("autopilot", "alive").exists()
        raise KeyboardInterrupt

    pilot.in_step[2] = stop
    with pytest.raises(KeyboardInterrupt):
        made._play(None, board, pilot, Nothing())                       # type: ignore[arg-type]
    assert not made._seat_file("autopilot", "alive").exists(), "`defcon orders` must not say for half a minute that somebody follows"


def test_an_autopilot_that_is_started_again_in_the_same_match_goes_on_in_its_logbook(seat: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    made, board, _ = seat(looks=2, order=HOLD)
    book = made._seat_file("logbook", "jsonl")
    made._play(None, board, Pilot(), Nothing())                         # type: ignore[arg-type]
    made, board, _ = seat(looks=2, order=["silos=half"])
    made._play(None, board, Pilot(), Nothing())                         # type: ignore[arg-type]
    kinds = [entry["kind"] for entry in logbook.read(book)]
    assert kinds == ["match", "order", "order"] and [entry["number"] for entry in logbook.read(book, last_match=True)[1:]] == [1, 2]
    monkeypatch.setattr(cli, "_match_mark", lambda board: {"match": 8, "oldest": 1, "last": 20, "time": board.time, "written": cli._now()})
    made, board, _ = seat(looks=2, order=HOLD)
    made._play(None, board, Pilot(), Nothing())                         # type: ignore[arg-type]
    assert [entry["kind"] for entry in logbook.read(book)] == ["match", "order", "order", "match", "order"], "another match begins anew"


def test_orders_that_cannot_be_written_do_not_end_the_autopilot(seat: Any, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    made, board, _ = seat(looks=3, order=HOLD)
    pilot = Pilot()
    pilot.in_step[1] = pilot.strike

    def full(*_: Any, **__: Any) -> int:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(cli, "_save_orders", full)
    made._play(None, board, pilot, Nothing())                           # type: ignore[arg-type]
    assert pilot.steps >= 2 and capsys.readouterr().err.count("cannot be written") == 1, "it plays on after the strike, and says once why the file stays as it is"


def test_a_name_that_the_orders_of_the_start_bring_must_be_in_the_match(seat: Any) -> None:
    made, board, _ = seat(looks=2, order=["spare=t9"])
    with pytest.raises(ToolFailure, match="I know nothing called t9"):
        made._play(None, board, Pilot(), Nothing())                     # type: ignore[arg-type]


def test_a_target_that_is_gone_does_not_stand_in_the_way_of_defcon_orders(seat: Any, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The silo that was named first is destroyed, which is what it was named for. `defcon orders release=hold` was refused then, and the
    autopilot went on firing."""
    made, _, _ = seat()
    file = tmp_path / "orders.json"
    file.write_text(json.dumps({"first": ["e32", "t1"], "release": "at_once"}), encoding="utf-8")
    made.arguments.file, made.arguments.changes = str(file), ["release=hold"]
    assert made.orders() == 0
    assert Doctrine.load(file).release == "hold" and Doctrine.load(file).first == ["e32", "t1"]
    assert "e32: not on the board any more" in capsys.readouterr().out
    made.arguments.changes = ["first=e99"]
    with pytest.raises(ToolFailure, match="I know nothing called e99"):
        made.orders()
