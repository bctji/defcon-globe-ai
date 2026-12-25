"""Strikes on recorded boards: whether the tool promises what the game says to its orders, and what becomes of missiles that somebody has sent on their way before."""

from __future__ import annotations

import re
from types import SimpleNamespace
from typing import Any, Callable

import pytest

from defcon_ai import geo
from defcon_ai.board import Board, ref
from defcon_ai.cockpit import GAME_TOOLS
from defcon_ai.errors import DefconError
from defcon_ai.toolbox import Toolbox
from defcon_ai.tooling import ToolFailure, tools_of
from defcon_testkit import defect, knows
from defcon_testkit.tape import tape
from defcon_testkit.world import Clock, RecordedClient, World

Seat = Callable[..., SimpleNamespace]
Given = list[tuple[dict[str, Any], dict[str, Any]]]                 # Orders to attack, each with what the game has said to it
SINGLE = re.compile(r"(\d+) (?:doomsday missile|missile)s? ordered from ([u\d, ]+): (.+?\(first in \d+ s\))\.(?= |$)")
AIMED = re.compile(r"([ce]\d+) (?:(?!\(first).)*?(\d+) \(first in (\d+) s\)")


@pytest.fixture(autouse=True)
def speeds_as_before(monkeypatch: pytest.MonkeyPatch) -> None:
    """A board sets the speeds of its game."""
    for name in ("NUKE_SPEED", "BOMBER_SPEED", "FIGHTER_SPEED", "SHIP_SPEED", "SUB_SPEED"):
        monkeypatch.setattr(geo, name, getattr(geo, name))


def attacks(world: World) -> list[dict[str, Any]]:
    return [order["params"] for method, params in world.orders() if method == "batch" for order in params["orders"] if order["method"] == "attack"]


@pytest.fixture
def strikes(clock: Clock) -> list[tuple[dict[str, Any], str, Given]]:
    """The recorded session with all of its tools, played once more. Of every strike that was not refused: what was asked for, what the model reads, and the orders with the
    answers of the game."""
    calls = tape("tools").calls
    client = RecordedClient(World.during("tools", calls[0]))
    tools = {tool.name: tool for tool in tools_of(Toolbox(Board(client)), GAME_TOOLS)}
    found = []
    for call in calls:
        world = World.during("tools", call)
        client.go_to(world)
        try:
            text = tools[call.what["tool"]].call(call.what["arguments"]).text
        except DefconError:
            continue
        if call.what["tool"] == "strike":
            pairs = [pair for exchange in world.exchanges if exchange.method == "batch" for pair in zip(exchange.params["orders"], exchange.result["results"])]
            found.append((call.what["arguments"], text, [(order["params"], answer["result"]) for order, answer in pairs if order["method"] == "attack"]))
    return found


def test_a_strike_promises_what_the_game_says_to_its_orders(strikes: list[tuple[dict[str, Any], str, Given]]) -> None:
    """How many missiles are for whom, and when the first of them comes down: after the time that its unit still needs, also for all those that wait before it, and after its
    flight. The game says nothing of the time in which a bomber arms its missile, so those are left out here."""
    compared = 0
    for arguments, text, given in strikes:
        for number, shooters, targets in SINGLE.findall(text) if arguments.get("weapons") != "bombers" else ():
            orders = [(ref("e", order["target"]), answer["launch_in"] + answer["flight_time"]) for order, answer in given if ref("u", order["id"]) in shooters.split(", ")]
            told = {name: (int(times), int(seconds)) for name, times, seconds in AIMED.findall(targets)}
            assert int(number) == len(orders) and set(told) == {name for name, _ in orders}, arguments
            for name, (times, seconds) in told.items():
                falls = [after for target, after in orders if target == name]
                assert times == len(falls) and seconds == pytest.approx(min(falls), abs=2.5), f"{name} in {arguments}"
            compared += len(told)
    assert compared > 20


@knows("russia")
@defect("toolbox.py:997-998, 1008", "a bomber in the air has no order waiting, so its missile counts as free also while it carries it to a target. A new strike with "
                                   "bombers takes those first, because they are the nearest. Here nine that were flying to New York, Chicago, Los Angeles and six other "
                                   "cities are sent to others, and the answer does not tell")
def test_bombers_that_fly_to_a_target_are_left_to_it(seat: Seat) -> None:
    here = seat("russia", "defcon1_incoming", obliging=True)
    flying = {unit.id for unit in here.board.units("bomber") if unit.nukes and unit.state == "launch" and unit.destination}
    assert len(flying) == 20
    here.tools.strike(["t1"], missiles=10, weapons="bombers")
    fired = [order["id"] for order in attacks(here.world)]
    assert fired
    assert [id for id in fired if id in flying] == []


@knows("match")
@defect("toolbox.py:893, 1045-1048", "whoever has orders waiting in another state is left out, and that reason is not known here: all six silos fire on this board, none "
                                   "defends, and with all_out=true the answer is that there are no doomsday missiles left, of which there are sixty")
def test_silos_that_fire_are_not_said_to_defend(seat: Seat) -> None:
    here = seat("match", "defcon1_strike", obliging=True)
    assert {silo.state for silo in here.board.units("silo")} == {"launch"} and here.board.stocks("silo").extra == 60
    with pytest.raises(ToolFailure) as refused:
        here.tools.strike(["t1"], weapons="doomsday")
    assert "keeps defending" not in refused.value.message
