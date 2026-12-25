"""The order to turn on somebody at a certain second: "t1 at 30:00". Four language models at one table wrote shell scripts for it, because no order had a word for that, and one script came too late.

The tapes have no alliances. `Treaties` adds what the game does with them: it takes a second of real time until one is over, and a ceasefire with an ally ends with the alliance."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Callable

import pytest

from defcon_ai.autopilot import Autopilot
from defcon_ai.client import ApiError
from defcon_ai.doctrine import Doctrine
from defcon_testkit.world import World

from .test_orders_in_force import aim_of, shots

Seat = Callable[..., SimpleNamespace]


class Treaties:
    """A seat in the recorded match in which some of the others are our allies, or have a ceasefire with us."""

    def __init__(self, seat: Seat, allies: tuple[int, ...] = (), truces: tuple[int, ...] = (), **orders: Any) -> None:
        self.here = seat("match", "defcon2_waiting", obliging=True)
        self.allies, self.truces, self.asked = set(allies), set(truces), list[tuple[Any, ...]]()
        self.here.client.propose = lambda what, team=None: self._propose(what)
        self.here.client.ceasefire = self._ceasefire
        self.pilot = Autopilot(self.here.tools, seed=1)
        self.pilot._sail = lambda: None                     # type: ignore[method-assign]
        self.moment, self.time = "defcon2_waiting", 1501.5
        refresh = self.here.board.refresh

        def look(*args: Any, **more: Any) -> Any:
            result = refresh(*args, **more)
            self.here.board.state.time, self.here.board.status.speed = self.time, 1
            for team in self.here.board.state.teams:
                team.ally, team.we_ceasefire = team.id in self.allies, team.id in self.allies | self.truces
            return result

        self.here.board.refresh = look
        self.at(self.time)
        self.pilot.doctrine = Doctrine().changed(orders)

    def _propose(self, what: str) -> None:
        self.asked.append((what,))
        self.allies.clear()

    def _ceasefire(self, team: int, on: bool = True) -> None:
        self.asked.append(("ceasefire", team, on))
        (self.truces.add if on else self.truces.discard)(team)

    def at(self, time: float) -> list[str]:
        """What the rules do at this time of the game."""
        if time >= 1800 and self.moment != "defcon1_begins":
            self.moment = "defcon1_begins"
            self.here.world = World.at("match", self.moment, obliging=True)
            self.here.client.go_to(self.here.world)
        self.time = time
        self.here.board.refresh()
        return self.pilot.step()

    def hit(self) -> set[int]:
        """The teams that have been fired at."""
        return {aim_of(self.here, params).team for params in self.missiles()}

    def missiles(self) -> list[dict[str, Any]]:
        """Shots of silos and submarines. Scouts fly all the while."""
        return [params for params in shots(self.here) if self.here.board.unit(params["id"]).type in ("silo", "sub")]


def test_nobody_sees_anything_until_the_second_has_come(seat: Seat) -> None:
    table = Treaties(seat, allies=(1,), truces=(2,), turn="t1 at 30:00", release="hold")
    for time in (1600, 1790, 1797):
        table.at(time)
    assert not table.asked and not table.missiles() and table.allies == {1}


def test_in_that_second_the_alliance_is_over_and_our_missiles_go_at_him(seat: Seat) -> None:
    """Although the orders said hold, so that no missile left too early."""
    table = Treaties(seat, allies=(1,), truces=(2,), turn="t1 at 30:00", release="hold")
    table.at(1798.5)
    assert table.asked == [("leave",)] and not table.missiles(), "the game takes a second to end it"
    said = " ".join(table.at(1801.5))
    assert "THE TURN: we have turned on t1 Player 1" in said
    assert len(table.missiles()) > 50 and table.hit() == {1}, "and nothing goes at him with whom we have a ceasefire"
    orders = table.pilot.doctrine
    assert (orders.turn, orders.first, orders.release) == ("", ["t1"], "at_once"), "so that it does not happen twice, and the war goes on"


def test_who_is_named_first_is_hit_first_and_all_that_we_had_agreed_with_them_ends(seat: Seat) -> None:
    table = Treaties(seat, truces=(1, 2), turn="t2 t1 at 30:00")
    table.at(1798.5)
    assert table.asked == [("ceasefire", 2, False), ("ceasefire", 1, False)]
    table.at(1801.5)
    assert table.hit() == {1, 2} and aim_of(table.here, table.missiles()[0]).team == 2


def test_other_friends_in_the_alliance_stay_friends(seat: Seat) -> None:
    """Whoever leaves an alliance leaves all who are in it, also those against whom nobody has said a word."""
    table = Treaties(seat, allies=(1, 2), turn="t1 at 30:00")
    table.at(1798.5)
    said = " ".join(table.at(1801.5))
    assert table.asked == [("leave",), ("ceasefire", 2, True)] and "Still spared: t2" in said
    assert table.hit() == {1} and table.pilot.doctrine.spare == ["t2"]


def test_it_can_be_taken_back_until_the_last_second(seat: Seat) -> None:
    table = Treaties(seat, allies=(1,), turn="t1 at 30:00", release="hold")
    table.at(1790)
    table.pilot.doctrine = table.pilot.doctrine.changed({"turn": "nobody"})
    table.at(1798.5)
    table.at(1801.5)
    assert not table.asked and not table.missiles()


def test_now_means_now(seat: Seat) -> None:
    table = Treaties(seat, truces=(1,), turn="t1 now", release="hold")
    table.at(1802)
    assert table.asked == [("ceasefire", 1, False)] and not table.missiles(), "it takes the game a moment"
    said = " ".join(table.at(1802.5))
    assert "THE TURN" in said and "has not let us" not in said and table.hit() == {1, 2}


def test_a_truce_that_the_toolbox_remembers_is_forgotten_there_as_well(seat: Seat) -> None:
    """It sets a truce again that the game has lost with a change of alliances. That must not happen to the one that we end."""
    table = Treaties(seat, truces=(1,), turn="t1 at 30:00")
    told: list[tuple[str, str | None]] = []
    real = table.here.tools.diplomacy
    table.here.tools.diplomacy = lambda action, team=None, vote=None: told.append((action, team)) or real(action, team)
    table.at(1798.5)
    assert told == [("end_ceasefire", "t1")]


def test_before_nuclear_weapons_are_allowed_only_the_treaties_end(seat: Seat) -> None:
    table = Treaties(seat, truces=(1,), turn="t1 at 26:00")
    table.at(1559)
    said = " ".join(table.at(1561))
    assert table.asked == [("ceasefire", 1, False)] and "Missiles may leave at DEFCON 1, at 00:30:00" in said and not table.missiles()
    table.at(1801.5)
    assert aim_of(table.here, table.missiles()[0]).team == 1


def test_if_the_game_does_not_let_us_out_nothing_is_fired_at_an_ally(seat: Seat) -> None:
    table = Treaties(seat, allies=(1,), truces=(2,), turn="t1 t2 at 30:00", release="hold")

    def refuse(what: str, team: int | None = None) -> None:
        raise ApiError("not_permitted", "Alliances are fixed in this match.")

    table.here.client.propose = refuse
    table.at(1798.5)
    table.at(1801.5)
    assert not table.missiles(), "it waits a little for him"
    said = " ".join(table.at(1815))
    assert "has not let us end what we have agreed with t1" in said and table.hit() == {2}


def test_submarines_wait_for_him_as_if_he_were_an_enemy_already(seat: Seat) -> None:
    here = seat("match", "defcon4_sailing", obliging=True)
    for team in here.board.state.teams:
        team.we_ceasefire = True
    here.client.can_move_fleet = lambda id, lon, lat: {"ok": True, "eta": 60.0}
    subs = [fleet for fleet in here.board.state.fleets if here.board.unit(fleet.units[0]).type == "sub"]
    quiet, false = Autopilot(here.tools, seed=1), Autopilot(here.tools, seed=1, doctrine=Doctrine(turn="t1 at 30:00"))
    assert quiet._sail() is None, "without an enemy nobody has to go anywhere"
    goals = false._places_at_sea(subs, True)
    assert any(goals[fleet.id] != (fleet.lon, fleet.lat) for fleet in subs)
