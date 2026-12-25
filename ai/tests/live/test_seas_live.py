"""Every sea that the package offers as somewhere to send a fleet takes a fleet of six in the game, from any side of the world.

The game has a coarse map of its own for where ships can go. When it changes, this tells which names have to move in places.py:
a sea in SEAS that refuses a fleet sends language models and the autopilot into a dead end, one in CLOSED_SEAS that takes one is
a sea that nobody is told about.
"""

from __future__ import annotations

import time
from typing import Iterator

import pytest

from defcon_ai import launcher
from defcon_ai.client import GameClient
from defcon_ai.errors import DefconError
from defcon_ai.places import CLOSED_SEAS, SEAS

from .conftest import _to_idle, start_match

SHIPS = ["battleship"] * 3 + ["carrier"] * 3


@pytest.fixture(scope="module", params=["europe", "south_asia", "north_america"])
def fleet(request: pytest.FixtureRequest, client_info: launcher.ClientInfo) -> Iterator[tuple[GameClient, int]]:
    """A match in which we have one fleet of six ships, and the number of that fleet."""
    with GameClient(port=client_info.port, name="tests") as client:
        _to_idle(client)
        start_match(client, territory=request.param, speed=1)
        try:
            spot = next(spot for spot in client.suggest_placement("battleship", 12) if spot.max_ships is None or spot.max_ships >= len(SHIPS))
            number = client.place_fleet(SHIPS, spot.lon, spot.lat)
            give_up = time.monotonic() + 10.0
            while not any(fleet.id == number for fleet in client.state("fleets").fleets):
                assert time.monotonic() < give_up, "the fleet that was placed never showed up"
                time.sleep(0.1)
            yield client, number
        finally:
            try:
                _to_idle(client)
            except DefconError:
                pass


def test_every_sea_takes_a_fleet_of_six(fleet: tuple[GameClient, int]) -> None:
    client, number = fleet
    refused = {}
    for sea in SEAS:
        answer = client.can_move_fleet(number, sea.lon, sea.lat)
        if not answer.get("ok"):
            refused[f"{sea.name} {sea.lon:g} {sea.lat:g}"] = answer.get("reason")
    assert not refused, f"The game sends no fleet of six to these seas of places.SEAS: {refused}"


def test_the_closed_seas_are_still_closed(fleet: tuple[GameClient, int]) -> None:
    client, number = fleet
    opened = [sea.name for sea in CLOSED_SEAS if client.can_move_fleet(number, sea.lon, sea.lat).get("ok")]
    assert not opened, f"Ships can go to these seas now, so they belong into places.SEAS: {opened}"
