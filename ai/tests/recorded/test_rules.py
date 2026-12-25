"""What the texts for language models claim, and what the constants of the tools assume, against what happened in recorded matches.

A model believes the rules text. When the game is changed, these tests say which sentence has to follow.
"""

from __future__ import annotations

import re
import statistics
from collections import defaultdict
from typing import Any, Iterator

import pytest

from defcon_ai import geo, guide
from defcon_ai.arsenal import EXTRA
from defcon_ai.autopilot import FIGHTER_WAY
from defcon_ai.models import AIRCRAFT, SHIPS
from defcon_ai.toolbox import BOMBER_REACH, CHAT_LIMIT, NUCLEAR_STATES, Toolbox
from defcon_ai.tooling import parameters
from defcon_testkit import DATA
from defcon_testkit.tape import ENDING, Exchange, tape
from defcon_testkit.world import World

TAPES = sorted(path.name.removesuffix(ENDING) for path in DATA.glob(f"*{ENDING}"))
RULES = guide.rules()


def exchanges(method: str) -> Iterator[Exchange]:
    for name in TAPES:
        yield from (exchange for exchange in tape(name).exchanges if exchange.method == method and not exchange.refused)


@pytest.fixture(scope="module")
def modes() -> dict[str, dict[str, dict[str, Any]]]:
    """For every kind of unit its states, as the game describes them."""
    found: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for exchange in exchanges("unit"):
        unit = exchange.result
        for state in unit["states"]:
            found[unit["type"]][state["name"]] = state
    return found


# ---------------------------------------------------------------------------------------------------------------------
# The rules


def test_the_clock_of_defcon() -> None:
    """ "| 4 | 00:06 | Placing goes on. ..." """
    told = {int(level): 60 * int(minutes) for level, minutes in re.findall(r"^\| (\d) \| 00:(\d\d) \|", RULES, re.MULTILINE)}
    assert set(told) == {5, 4, 3, 2, 1}
    for name in ("match", "russia"):
        levels = [event for event in tape(name).events if event["event"] == "defcon"]
        assert [event["data"]["level"] for event in levels[:4]] == [4, 3, 2, 1]
        for event in levels:
            assert event["time"] == pytest.approx(told[event["data"]["level"]], abs=5)


def test_what_a_territory_gets() -> None:
    """ "The usual match gives each territory 6 silos, 7 radar stations, ..." """
    sentence = re.search(r"gives each territory (\d+) silos, (\d+) radar stations, (\d+) airbases, (\d+) battleships, (\d+) carriers and (\d+) submarines", RULES)
    assert sentence is not None
    told = dict(zip(("silo", "radar", "airbase", "battleship", "carrier", "sub"), map(int, sentence.groups())))
    assert World.at("match", "defcon5_empty").result("state")["me"]["units_left"] == told
    assert World.at("worlds", "three_lands").result("state")["me"]["units_left"] == {kind: 3 * count for kind, count in told.items()}


def test_the_table_of_the_units(modes: dict[str, dict[str, Any]]) -> None:
    """ "| silo | launch | all | 35 | 30 | fires its 20 missiles |" and so on: every number as the game gives it, and no state is missing."""
    rows = re.findall(r"^\| (\w+) \| (\w+) \| (all|\d+) \| (\d+) \| (\d+) \|(.*)\|$", RULES, re.MULTILINE)
    told = {(kind, state): (180.0 if reach == "all" else float(reach), float(ready), float(every)) for kind, state, reach, ready, every, _ in rows}
    real = {(kind, name): (float(state["range"]), float(state["prepare"]), float(state["reload"])) for kind, states in modes.items() for name, state in states.items()
            if (kind, name) not in (("radar", "scan"), ("fighter", "attack"))}
    real[("airbase", "fighters")] = (45.0, *real[("airbase", "fighters")][1:])          # The game says 65, but they have fuel for 45
    assert told == real
    stock = {(kind, state): int(number) for kind, state, _, _, _, what in rows for number in re.findall(r"fires (?:its )?(\d+) (?:missiles|more)", what)}
    assert stock == {("silo", "launch"): 20, ("silo", "doomsday"): 10, ("sub", "launch"): 10, ("sub", "mirv"): 10}
    aboard = {kind: (int(number), int(more)) for kind, _, _, _, _, what in rows for number, more in re.findall(r"its (\d+) bombers. Has (\d+) missiles", what)}
    assert aboard == {"airbase": (5, 10), "carrier": (2, 6)}


def test_how_long_a_degree_takes() -> None:
    """ "For one degree a missile needs 8 seconds, a fighter 10, a bomber 20, a warship 33, a submarine 50." """
    told = [int(number) for number in re.findall(r"\d+", next(line for line in RULES.splitlines() if "For one degree a missile needs" in line))]
    assert told == [round(geo.nuke_time(60) / 60), *(round(1 / speed) for speed in (geo.FIGHTER_SPEED, geo.BOMBER_SPEED, geo.SHIP_SPEED, geo.SUB_SPEED))]


def test_what_everybody_sees(modes: dict[str, dict[str, Any]]) -> None:
    """ "They see: radar station 40 degrees, airbase and carrier 15, silo, battleship and bomber 10, fighter 6." """
    sight: dict[str, float] = {}
    for exchange in exchanges("state"):
        for unit in exchange.result.get("units") or []:
            sight[unit["type"]] = max(sight.get(unit["type"], 0.0), unit.get("radar") or 0.0)
    line = next(line for line in RULES.splitlines() if "They see:" in line)
    for words, kinds in (("radar station 40", ["radar"]), ("airbase and carrier 15", ["airbase", "carrier"]), ("silo, battleship and bomber 10", ["silo", "battleship", "bomber"]), ("fighter 6", ["fighter"])):
        assert words in line and {sight[kind] for kind in kinds} == {float(words.split()[-1])}, words


def test_the_odds_of_defence() -> None:
    """ "with a chance of one in four per shot" """
    assert "chance of one in four per shot" in RULES.replace("\n", " ")
    odds = {target["odds"] for exchange in exchanges("targets") if exchange.result["state"] == "defend" for target in exchange.result["targets"] if target["type"] == "nuke"}
    assert odds == {25}


def test_what_a_hit_does() -> None:
    """ "Every hit on a city kills about half of the people who are still alive there" """
    assert "kills about half" in RULES
    shares = [event["data"]["deaths"] / (event["data"]["deaths"] + event["data"]["left"]) for name in ("match", "russia") for event in tape(name).events
              if event["event"] == "city_hit" and event["data"]["deaths"] + event["data"]["left"] > 2e6]
    assert len(shares) > 50 and statistics.median(shares) == pytest.approx(0.5, abs=0.05)


def test_how_points_are_counted() -> None:
    """ "2 points for every million people you kill and lose 1 point for every million of yours who die" """
    assert "2 points for every million people you kill and lose 1 point" in RULES
    seen = 0
    for name in ("match", "russia"):
        for team in World.at(name, "finished").result("state")["teams"]:
            assert team["score"] == pytest.approx(2 * team["kills"] / 1e6 - team["deaths"] / 1e6, abs=3), team
            seen += 1
    assert seen == 6


def test_the_victory_timer() -> None:
    """ "usually 45 minutes of game time" """
    assert "usually 45 minutes" in RULES
    for name in ("match", "russia"):
        begun, over = (next(event for event in tape(name).events if event["event"] == kind) for kind in ("victory_timer", "finished"))
        assert begun["data"]["seconds"] == 45 * 60
        assert over["time"] - begun["time"] == pytest.approx(45 * 60, abs=120), "a missile that is still in the air may hold up the end"


def test_the_highest_score_wins() -> None:
    for name in ("match", "russia"):
        over = next(event["data"] for event in tape(name).events if event["event"] == "finished")
        assert over["scores"][str(over["winner"])] == max(over["scores"].values())


def test_a_launch_is_seen_by_everybody() -> None:
    """ "A launch from a silo or a submarine is detected by everybody, with its position." """
    launches = [event["data"] for name in ("match", "russia") for event in tape(name).events if event["event"] == "launch"]
    assert launches and all({"team", "lon", "lat"} <= set(launch) for launch in launches)


# ---------------------------------------------------------------------------------------------------------------------
# What the descriptions of the tools say


def test_the_states_that_the_tools_name(modes: dict[str, dict[str, Any]]) -> None:
    """ "silo: launch, defend. airbase: fighters, bombers. ..." in the tool `order`: every one of them exists in the game."""
    text = parameters(Toolbox.order)["properties"]["state"]["description"]
    named = {kind: re.split(r",\s+", states) for kind, states in re.findall(r"(\w+): ([a-z]+(?:,\s+[a-z]+)*)\.", text)}
    assert set(named) == {"silo", "airbase", "carrier", "sub", "bomber"}
    for kind, states in named.items():
        assert set(states) == set(modes[kind]), kind


def test_states_that_fire_nuclear_missiles_are_known(modes: dict[str, dict[str, Any]]) -> None:
    """Every state that reaches everything is one that the house rule holds back before DEFCON 1."""
    for kind, states in modes.items():
        everywhere = {name for name, state in states.items() if (state["range"] or 0) >= 179}
        assert everywhere == set(NUCLEAR_STATES.get(kind, ())), kind
    early = {(kind, name) for kind, states in modes.items() for name, state in states.items() if name in NUCLEAR_STATES.get(kind, ()) and state["defcon"] > 1}
    assert early == {("silo", "doomsday"), ("sub", "mirv")}, "which is why there is a house rule"


def test_how_far_apart_buildings_have_to_be() -> None:
    """ "buildings need 5 degrees between them" """
    assert "5 degrees between them" in str(Toolbox.place.__doc__)
    refusals = [exchange.answer["error"]["message"] for exchange in tape("lobby").exchanges if exchange.method == "place" and exchange.refused]
    assert any(re.search(r"Too close to silo \d+: [\d.]+ degrees, and it has to be more than 5\.", text) for text in refusals)


def test_how_many_ships_sail_together() -> None:
    refusals = [exchange.answer["error"]["message"] for exchange in tape("lobby").exchanges if exchange.method == "place_fleet" and exchange.refused]
    assert any("a list of 1 to 6 ships" in text for text in refusals)
    assert max(len(fleet["units"]) for exchange in exchanges("state") for fleet in exchange.result.get("fleets") or []) == 6


# ---------------------------------------------------------------------------------------------------------------------
# What the code assumes


def test_from_where_a_bomber_fires(modes: dict[str, dict[str, Any]]) -> None:
    assert modes["bomber"]["launch"]["range"] == BOMBER_REACH


def test_room_for_aircraft() -> None:
    """`landing_pads` has the room of airbases and carriers as numbers. No base was ever seen with more on it."""
    room = {"airbase": (10, 10), "carrier": (5, 2)}
    most: dict[str, tuple[int, int]] = {"airbase": (0, 0), "carrier": (0, 0)}
    for exchange in exchanges("state"):
        for unit in exchange.result.get("units") or []:
            if unit["type"] in room:
                most[unit["type"]] = max(most[unit["type"]][0], unit["fighters"]), max(most[unit["type"]][1], unit["bombers"])
    assert most["carrier"] == room["carrier"]
    assert most["airbase"][0] <= room["airbase"][0] and most["airbase"][1] <= room["airbase"][1]


def test_scouts_have_fuel_for_their_way(modes: dict[str, dict[str, Any]]) -> None:
    """The autopilot sends fighters that far, from airbases and from carriers. They need not come back."""
    assert FIGHTER_WAY <= min(modes[kind]["fighters"]["range"] for kind in ("airbase", "carrier"))


def test_what_is_in_the_magazines(modes: dict[str, dict[str, Any]]) -> None:
    """ "A silo has 20 missiles for its state `launch` and 10 more for `doomsday`, a submarine 10 for `launch` and 10 more for `mirv`." """
    full: dict[tuple[str, str], int] = {}
    for exchange in exchanges("unit"):
        for state in exchange.result["states"]:
            if state["name"] in NUCLEAR_STATES.get(exchange.result["type"], ()):
                key = exchange.result["type"], state["name"]
                full[key] = max(full.get(key, 0), state["left"])
    assert full == {("silo", "launch"): 20, ("silo", "doomsday"): 10, ("sub", "launch"): 10, ("sub", "mirv"): 10}
    assert {kind: state for kind, state in full if state != "launch"} == EXTRA


def test_kinds_of_units(modes: dict[str, dict[str, Any]]) -> None:
    assert set(modes) == {"silo", "radar", "airbase", *SHIPS, *AIRCRAFT}


def split_into(length: int) -> int:
    answers = [exchange.result for exchange in tape("lobby").exchanges if exchange.method == "chat" and not exchange.refused and len(exchange.params["text"]) == length]
    assert answers, f"nobody has said {length} characters in the recorded lobby"
    return int((answers[0] or {}).get("messages") or 1)


def test_how_long_a_line_of_the_chat_can_be() -> None:
    """The game answers to `chat` with the number of messages, when it was more than one."""
    assert [split_into(length) for length in (119, 120, 121, 128, 240)] == [1, 1, 2, 2, 2]


def test_the_tools_know_how_long_a_line_can_be() -> None:
    assert split_into(CHAT_LIMIT) == 1
