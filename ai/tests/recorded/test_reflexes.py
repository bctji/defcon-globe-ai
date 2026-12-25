"""What the reflexes and the autopilot decide on the boards of real matches. Every order is accepted here and nothing comes of it, so that one can see
what they would do."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Callable

import pytest

from defcon_ai import geo
from defcon_ai.autopilot import SILO_POLICIES, Autopilot, Reflexes
from defcon_ai.models import AIRCRAFT
from defcon_testkit.tape import tape
from defcon_ai.worldmap import is_land
from defcon_testkit.world import NotRecorded

Seat = Callable[..., SimpleNamespace]


def ordered(here: SimpleNamespace, method: str) -> list[dict[str, Any]]:
    return [params for name, params in here.world.orders() if name == method]


# ---------------------------------------------------------------------------------------------------------------------
# Reflexes


@pytest.mark.parametrize("moment, attacked", [("defcon5_placed", False), ("defcon3_fighting", False), ("defcon1_begins", False), ("defcon1_incoming", True), ("defcon1_cities_hit", True), ("defcon1_late", True)])
def test_an_attack_is_noticed(seat: Seat, moment: str, attacked: bool) -> None:
    assert Reflexes(seat("match", moment).tools).under_attack() is attacked


def test_missiles_of_allies_are_no_attack(seat: Seat) -> None:
    here = seat("match", "defcon1_incoming")
    for team in here.board.state.teams:
        team.ally = True
    here.board.tracks.clear()
    here.board.launches.clear()
    here.board._track(here.board.state)
    assert not here.board.tracks and not Reflexes(here.tools).under_attack()


def idle_silos(here: SimpleNamespace) -> list[Any]:
    """Silos in launch mode that have done all that was asked of them."""
    silos = here.board.units("silo")
    for silo in silos:
        silo.state, silo.queue, silo.switching_in, silo.ready_in = "launch", 0, 0.0, 0.0
    return list(silos)


def test_silos_without_orders_go_back_to_defence(seat: Seat) -> None:
    here = seat("match", "defcon1_incoming", obliging=True)
    silos = idle_silos(here)
    silos[0].queue = 3
    here.tools.touched[silos[1].id] = here.board.time - 10
    here.tools.touched[silos[2].id] = here.board.time - 100
    done = Reflexes(here.tools).run()
    assert ordered(here, "set_state") == [{"id": silo.id, "state": "defend"} for silo in silos[2:]], "one still has orders, another has just had some"
    assert len(done) == 1 and "back to defence" in done[0] and f"u{silos[2].id}" in done[0] and f"u{silos[0].id}" not in done[0]


@pytest.mark.parametrize("policy, wanted", [("auto", 0), ("hold", 0)])
def test_busy_silos_are_left_alone(seat: Seat, policy: Any, wanted: int) -> None:
    here = seat("match", "defcon1_incoming", obliging=True)
    assert all(silo.queue for silo in here.board.units("silo")), "all of them are firing"
    Reflexes(here.tools, policy).run()
    assert len(ordered(here, "set_state")) == wanted


def test_silos_that_fire_go_back_to_defence_at_any_price(seat: Seat) -> None:
    """The policy `defend`: "silos go back to defence as soon as missiles come in, even if that cancels orders". A silo that reloads looks like one that is
    changing its state, because the game sends `switching_in` for both, and must not be spared for it."""
    assert "even if that cancels orders" in SILO_POLICIES["defend"]
    here = seat("match", "defcon1_incoming", obliging=True)
    Reflexes(here.tools, "defend").run()
    assert {params["id"] for params in ordered(here, "set_state")} == {silo.id for silo in here.board.units("silo")}


def test_silos_stay_as_they_are_in_peace(seat: Seat) -> None:
    here = seat("match", "defcon1_begins", obliging=True)
    idle_silos(here)
    Reflexes(here.tools).run()
    assert ordered(here, "set_state") == []


def test_aircraft_go_home_while_they_still_can(seat: Seat) -> None:
    """At every moment of two matches: whoever is sent home reaches a base with room, and whoever is not has fuel left, or none to get anywhere."""
    sent = 0
    for name, moment in (("match", "defcon3_scouting"), ("match", "defcon3_fighting"), ("match", "defcon1_begins"), ("match", "defcon1_strike"), ("match", "defcon1_incoming"), ("match", "defcon1_late"), ("russia", "defcon1_incoming")):
        here = seat(name, moment, obliging=True)
        here.board.status.speed = 20
        Reflexes(here.tools).run()
        landing = {params["id"]: params["target"] for params in ordered(here, "land")}
        for plane in here.board.units(*AIRCRAFT):
            pads = here.tools.landing_pads(plane)
            if plane.id in landing:
                pad = here.board.unit(landing[plane.id])
                assert pad is pads[0], "the nearest one that has room"
                assert plane.landing is None and plane.fuel >= 0.8 * geo.distance(plane.lon, plane.lat, pad.lon, pad.lat)
                sent += 1
            elif pads and plane.landing is None and not (plane.type == "bomber" and plane.nukes and plane.state == "launch"):
                home = geo.distance(plane.lon, plane.lat, pads[0].lon, pads[0].lat)
                assert plane.fuel > home or plane.fuel < 0.8 * home, f"{name}, {moment}: u{plane.id} has fuel for {plane.fuel} degrees, and {home:.0f} to fly"
    assert sent > 0


def test_nobody_is_sent_home_twice(seat: Seat) -> None:
    flying = (here for name in ("match", "russia") for moment in tape(name).moments if moment.startswith("defcon3") if (here := seat(name, moment, obliging=True)).board.units("fighter"))
    here = next(flying)
    for plane in here.board.units("fighter"):
        plane.fuel = geo.distance(plane.lon, plane.lat, (pad := here.tools.landing_pads(plane)[0]).lon, pad.lat) + 0.1
    reflexes = Reflexes(here.tools)
    reflexes.run()
    first = len(ordered(here, "land"))
    reflexes.run()
    assert len(ordered(here, "land")) == first > 0


@pytest.mark.parametrize("moment", ["finished"])
def test_nothing_is_done_after_the_end(seat: Seat, moment: str) -> None:
    here = seat("match", moment, obliging=True)
    assert Reflexes(here.tools).run() == [] and Autopilot(here.tools).step() == [] and here.world.orders() == []


# ---------------------------------------------------------------------------------------------------------------------
# The autopilot


def test_fleets_sail_to_seas_that_they_can_reach(seat: Seat) -> None:
    here = seat("seas", "waiting", obliging=True)
    waiting = {fleet.id for fleet in here.board.state.fleets if not fleet.moving}
    assert len(waiting) == 7
    on_the_tape = here.client.can_move_fleet

    def can_move_fleet(id: int, lon: float, lat: float) -> dict[str, Any]:
        """Submarines may go anywhere at sea, and the tape was only asked about places with a name."""
        try:
            return dict(on_the_tape(id, lon, lat))
        except NotRecorded:
            return {"ok": not is_land(lon, lat), "eta": 600.0}

    here.client.can_move_fleet = can_move_fleet
    pilot = Autopilot(here.tools, seed=1)
    for _ in range(len(waiting)):
        here.board.status.speed = 20                    # The tape stands still, and then nobody can give orders
        pilot.step()
        here.board.state.time += 60
    orders = ordered(here, "move_fleet")
    assert orders, "at least one of them goes somewhere"
    assert {params["fleet"] for params in orders} <= waiting and len({params["fleet"] for params in orders}) == len(orders), "each fleet once, and none that sails already"
    assert len({(params["lon"], params["lat"]) for params in orders}) == len(orders), "every fleet gets a sea of its own"
    for params in orders:
        assert can_move_fleet(params["fleet"], params["lon"], params["lat"])["ok"]


# What it fires, and at whom, is a matter of its orders: test_orders_in_force.py


def test_nothing_is_ordered_while_the_match_stands_still(seat: Seat) -> None:
    """The game refuses every order then, and a refusal must not count against what was ordered."""
    here = seat("seas", "waiting", obliging=True)
    here.board.status.speed = 0
    assert Autopilot(here.tools, seed=1).step() == [] and here.world.orders() == []
