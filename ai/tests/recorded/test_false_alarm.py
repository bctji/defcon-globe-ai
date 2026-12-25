"""A wreck is no attack. Two tapes of the same mistake: in DEFCON 3 or 2 an aircraft that was shot down falls on a city of ours, and people die.

perimeter   the match in which it went wrong. A small language model commanded Russia, held everything back and had the dead hand armed. Its own guns shot down a fighter near Nizhny Novgorod, the dead hand
            took that for a nuclear weapon, and five minutes later everything was ordered at everybody. Only the events are left of it, as the game told them.
wreck       the same, brought about on purpose, so that there are whole boards: a guest sends his fighters over our cities until a silo of ours has brought one down there.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any, Callable, Iterator

import pytest

from defcon_ai.board import KEPT_EVENTS
from defcon_ai.cockpit import Cockpit
from defcon_ai.doctrine import DEAD_HAND_AFTER, DEFCON_1
from defcon_ai.models import City
from defcon_testkit.server import TapeServer
from defcon_testkit.tape import tape
from defcon_testkit.world import World

from .test_blasts import Game, board_of
from .test_names import all_cities


def hits(name: str) -> list[dict[str, Any]]:
    return [event for event in tape(name).events if event["event"] == "city_hit"]


# ---------------------------------------------------------------------------------------------------------------------
# What the board makes of it


def perimeter(events: list[dict[str, Any]], defcon: int) -> Any:
    """The board of that match as far as its events tell it: what happened, and where the cities are."""
    game, places = Game(events, defcon=defcon), all_cities()
    game.cities = [City(id=id, name=name, team=team, lon=places[name].lon, lat=places[name].lat) for id, name, team in {(hit["data"]["id"], hit["data"]["city"], hit["data"]["team"]) for hit in hits("perimeter")}]
    return board_of(game)


def test_the_three_wrecks_of_the_perimeter_match_were_no_nuclear_weapons() -> None:
    before = [event for event in tape("perimeter").events if event["time"] < DEFCON_1 and event["seq"] < 1000]
    board = perimeter(before, defcon=2)
    assert {hit.data["city"]: board.nuclear(hit) for hit in board.events if hit.event == "city_hit"} == {"Delhi": False, "Nizhny Novgorod": False, "Voronezh": False}


def test_and_in_the_war_that_followed_no_attack_is_taken_for_a_wreck() -> None:
    """466 hits on cities by five countries, while aircraft are shot down everywhere. Of those that the game knows the sender of, all were missiles."""
    end = next(index for index, event in enumerate(tape("perimeter").events) if event["event"] == "finished")
    board = perimeter(tape("perimeter").events[:end][-KEPT_EVENTS:], defcon=1)
    told = Counter((hit.data["by"] is not None, board.nuclear(hit)) for hit in board.events if hit.event == "city_hit")
    assert told[True, True] > 300 and told[True, False] == told[True, None] == 0, told


# ---------------------------------------------------------------------------------------------------------------------
# What the seat makes of it


@pytest.fixture
def sit(clock: Any) -> Iterator[Callable[..., Cockpit]]:
    """A cockpit at a game that speaks from a tape."""
    cockpits: list[Cockpit] = []

    def start(game: TapeServer, **options: Any) -> Cockpit:
        cockpits.append(Cockpit(game.address, may_start=False, **options))
        return cockpits[-1]

    yield start
    for cockpit in cockpits:
        cockpit.close()


def test_the_tape_has_what_it_is_there_for() -> None:
    """A city of ours was hit before anybody could fire, the game does not say by whom, and one step later, at the same place, it tells of an aircraft that we have shot down."""
    hit = hits("wreck")[0]
    ends = [event for event in tape("wreck").events if event["event"] in ("destroyed", "lost") and 0 <= event["time"] - hit["time"] <= 2.1]
    assert hit["data"]["team"] == 0 and hit["data"]["by"] is None and any(event["data"]["type"] in ("fighter", "bomber") for event in ends)
    assert hit["time"] + DEAD_HAND_AFTER < World.at("wreck", "defcon1_begins").result("state")["time"], "five minutes of silence are over when DEFCON 1 begins"
    assert not any(event["event"] == "launch" for event in tape("wreck").events)


@pytest.mark.parametrize("attack", [False, True], ids=["a wreck", "a nuclear weapon"])
@pytest.mark.parametrize("mode", ["reflexes", "full"])
def test_a_seat_that_holds_its_fire_begins_no_war_over_a_wreck(server: Callable[..., TapeServer], sit: Callable[..., Cockpit], tmp_path: Path, mode: Any, attack: bool) -> None:
    """As it was in that match: the leadership holds everything back and arms the dead hand, a wreck falls, nobody says another word, and DEFCON 1 begins. Had it been a nuclear weapon, everything would
    be on its way."""
    events = [event | ({"data": event["data"] | {"by": 1, "deaths": 900_000, "left": 900_000}} if attack and event["event"] == "city_hit" else {}) for event in tape("wreck").events]
    game = server("wreck", "wreck", obliging=True)

    def go_to(moment: str) -> None:
        game.show(World.at("wreck", moment, obliging=True).put_to_sea(), events)
        game.happen(tape("wreck").newest(tape("wreck").moments[moment].end))

    go_to("wreck")
    cockpit = sit(game, mode=mode)
    cockpit.keep_logbook(tmp_path / "logbook.jsonl")
    cockpit.tick()
    cockpit.command({"release": "hold", "dead_hand": "armed", "fighters": "stay", "bombers": "stay"})
    notes = cockpit.tick()
    go_to("defcon1_begins")
    for _ in range(3):
        notes += cockpit.tick()
    fired = [order for params in game.asked("batch") for order in params["orders"] if order["method"] == "attack"]
    assert bool(fired) is attack and any(note.startswith("DEAD HAND") for note in notes) is attack, notes
    assert not game.world.missing
