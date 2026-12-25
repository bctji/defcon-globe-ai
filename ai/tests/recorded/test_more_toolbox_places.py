"""Placing and sailing once more, with what the real game has said: places in the order in which it suggests them, a fleet in the last degree of its way, submarines that came
up to fire before they were where they had been sent, and a sea that is closed to every ship."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Callable

import pytest

from defcon_ai import geo
from defcon_ai.models import Spot
from defcon_ai.tooling import ToolFailure
from defcon_testkit import defect, knows
from defcon_testkit.record import command
from defcon_testkit.server import TapeServer
from defcon_testkit.tape import tape
from defcon_testkit.world import World

Seat = Callable[..., SimpleNamespace]


def suggested(type: str, count: int, near: dict[str, float] | None = None) -> list[dict[str, Any]]:
    """What the game answered on the tape `tools`, the first time that it was asked for these places."""
    asked = {"type": type, "count": count, **({"near": near} if near else {})}
    return list(next(exchange.result["places"] for exchange in tape("tools").exchanges if exchange.method == "suggest_placement" and exchange.params == asked))


@knows("tools")
@defect("toolbox.py:716-720, 758-764", "for a building \"towards\" somebody the first suggestion of the game is taken, and those are not in the order of the "
                                       "distance. For fleets the nearest one is chosen (toolbox.py:781)")
def test_a_building_towards_a_place_is_as_near_to_it_as_it_may_be(seat: Seat) -> None:
    """Of the places for an airbase near Poland the first was 7.9 degrees from there, and the fourth 4.8."""
    here, poland = seat("match", "defcon5_empty", obliging=True), {"lon": 19.5, "lat": 52.0}
    places = suggested("airbase", 20, poland)
    ways = [geo.distance(place["lon"], place["lat"], *poland.values()) for place in places]
    here.client.suggest_placement = lambda type, count=1, near=None: [Spot.read(place) for place in places[:count]]
    assert here.tools.place("airbase", 1, "towards Poland").text.startswith("Placed 1 airbase")
    base = here.board.units("airbase")[0]
    assert ways[0] > min(ways) + 3
    assert geo.distance(base.lon, base.lat, *poland.values()) == pytest.approx(min(ways), abs=0.01)


@defect("toolbox.py:661-670, 702-703, 811-812", "somebody without a team has nothing left to place, and that is told as if he had placed it. Whoever joins a match "
                                                "that is running only watches it, and is told so in the briefing alone")
@pytest.mark.parametrize("what, ships", [("silo", None), ("fleet", ["sub"])])
def test_somebody_who_only_watches_does_not_hear_that_everything_is_placed(seat: Seat, what: Any, ships: Any) -> None:
    here = seat("spectator", "watching")
    assert here.board.state.me is None and here.board.state.defcon == 5
    with pytest.raises(ToolFailure) as refused:
        here.tools.place(what, 1, None, ships)
    assert "Everything is placed" not in refused.value.message


@knows("tools")
@defect("toolbox.py:856-858", "the game puts the places with the most room first, and what is told is the room at the last of them")
def test_a_fleet_that_is_too_large_hears_how_large_it_may_be(seat: Seat) -> None:
    """The waters of Europe were full of our fleets, and carriers could still start in fours. "There is only room for 2 ships together", says the tool."""
    here, places = seat("match", "defcon5_empty", obliging=True), suggested("carrier", 12)
    assert [place["max_ships"] for place in places] == [4, 4, 4, 3, 3, 3, 3, 3, 3, 3, 3, 2]
    here.client.suggest_placement = lambda type, count=1, near=None: [Spot.read(place) for place in places[:count]]
    with pytest.raises(ToolFailure, match=r"There is only room for \d ships together") as refused:
        here.tools.place("fleet", 1, None, ["carrier"] * 6)
    assert "4 ships together" in refused.value.message


@knows("match")
@defect("toolbox.py:1399-1401", "less than a degree from its old goal a fleet is moving and has no goal any more, and that counts as sailing to the new one, wherever "
                                "it is. So an order that comes just before a fleet arrives, for which the tool looks whether it was heard, is not given again when it "
                                "was not, and the answer is that the fleet sails")
def test_an_order_that_is_forgotten_when_a_fleet_arrives_is_given_again(seat: Seat) -> None:
    """f6 of the recorded match, half a degree before the end of its way."""
    here = seat("match", "defcon3_fighting", obliging=True)
    fleet, orders = here.board.fleet(6), list[tuple[Any, ...]]()
    here.client.move_fleet = lambda *order: orders.append(order)
    assert fleet.moving and fleet.target is None and geo.distance(fleet.lon, fleet.lat, -40.0, 40.0) > 15
    text = here.tools.order(["f6"], "move", to="-40,40").text
    assert orders[0] == (6, -40.0, 40.0)
    assert len(orders) == 2 and "The game took the order for f6, but it does not sail there." in text


@knows("match")
@defect("toolbox.py:1335-1342", "a fleet that lies less than nine degrees from the next place of its way counts as arrived, also when it was stopped there because "
                                "its submarines have come up to fire. It is sent on at the next look, the submarines dive, and the strike that somebody has just "
                                "ordered from them is off")
def test_submarines_that_have_come_up_to_fire_are_not_sent_on(seat: Seat, world_at: Callable[..., World]) -> None:
    """f0 of the recorded match was on its way to the Tropical Atlantic when DEFCON 1 began. Fifty seconds later it lay still, four and a half degrees before its goal: three of
    its four submarines were at the surface, and one of them had an order that waited."""
    here = seat("match", "defcon4_sailing", obliging=True)
    assert "and from there on by itself to South Atlantic" in here.tools.order(["f0"], "move", to="Tropical Atlantic; South Atlantic").text
    here.client.go_to(world_at("match", "defcon1_strike", obliging=True))
    here.client.can_move_fleet = lambda fleet, lon, lat: {"ok": True, "distance": 40.0, "eta": 2000, "reason": None}
    here.board.refresh()
    fleet = here.board.fleet(0)
    assert not fleet.moving and [unit.state for unit in here.tools.resolver.fleet_units(fleet)].count("launch") == 3
    here.tools.sail_on()
    assert here.client.world.orders() == []


@knows("match")
@defect("toolbox.py:1308-1310", "only the first of several places is looked at when the order is given. Whoever names one behind it that no ship can enter is "
                                "promised that the fleet goes there by itself, and hears that it does not when it has reached the first one")
def test_a_way_to_a_closed_sea_is_not_promised(seat: Seat) -> None:
    here = seat("match", "defcon4_sailing", obliging=True)
    assert not here.world.result("can_move_fleet", fleet=0, lon=19.0, lat=56.5)["ok"], "the Baltic Sea"
    text = here.tools.order(["f0"], "move", to="Tropical Atlantic; Baltic Sea").text
    assert "f0 sails to Tropical Atlantic" in text
    assert "by itself to Baltic Sea" not in text


@knows("match")
@defect("toolbox.py:1308-1310, cli.py:368-373", "nobody looks whether there is anybody to send the fleet on. A command at a shell is over when it has printed its "
                                                "answer, and its toolbox with the way is gone: the fleet stays at the first place. The same holds for a seat in mode "
                                                "`off` (cockpit.py:452)")
def test_a_command_at_a_shell_does_not_promise_that_a_fleet_sails_on(server: Callable[..., TapeServer], clock: object, capsys: pytest.CaptureFixture[str]) -> None:
    game = server("match", "defcon4_sailing", obliging=True)
    assert command(["order", "f0", "move", "--to", "Tropical Atlantic; South Atlantic", "--api", game.address]) == 0
    assert [(order["fleet"], order["lon"], order["lat"]) for order in game.asked("move_fleet")] == [(0, -30.0, 6.0)]
    assert "by itself" not in capsys.readouterr().out
