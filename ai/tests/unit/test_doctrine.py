"""Standing orders: a few words from short lists, which a small language model must be able to set, and to put right when it got one wrong."""

from __future__ import annotations

import dataclasses
import json
import math
from pathlib import Path
from typing import Any, get_args, get_type_hints

import pytest

from defcon_ai.board import Board, Launch
from defcon_ai.client import GameClient
from defcon_ai.doctrine import LISTS, WORDS, Doctrine, meaning, moment, schema
from defcon_ai.models import Enemy, Event, Missile, State, Status, Team
from defcon_ai.tooling import ToolFailure


def test_an_update_changes_only_what_it_names() -> None:
    first = Doctrine().changed({"release": "when_attacked", "first": ["t3", "c31"]})
    second = first.changed({"silos": "half", "mirv": None})
    assert second == dataclasses.replace(Doctrine(), release="when_attacked", first=["t3", "c31"], silos="half")
    assert first.silos == Doctrine().silos                      # The old orders are still there for whoever holds them


def test_an_empty_list_takes_an_order_back() -> None:
    assert Doctrine(first=["t1"], spare=["t2"]).changed({"spare": []}) == Doctrine(first=["t1"])


@pytest.mark.parametrize("given, meant", [
    ({"release": "At once"}, {"release": "at_once"}), ({"silos": " ALL-OUT "}, {"silos": "all_out"}), ({"first": "T1"}, {"first": ["t1"]}),
    ({"first": "t1, c31; e210"}, {"first": ["t1", "c31", "e210"]}), ({"spare": ["t2", "t2"]}, {"spare": ["t2"]}), ({"aim": ["silos"]}, {"aim": "silos"}),
])
def test_small_mistakes_are_forgiven(given: dict[str, Any], meant: dict[str, Any]) -> None:
    assert Doctrine().changed(given) == Doctrine(**meant)


@pytest.mark.parametrize("given, hint", [
    ({"release": "now"}, 'release cannot be "now". It is one of: at_once, when_attacked, after_their_silos, hold.'),
    ({"mood": "bad"}, "There is no parameter mood. Parameters: release, first, spare"),
    ({"first": ["Moscow"]}, "first takes short names from the report: teams such as t1, cities such as c31"),
    ({"first": ["t1", "c4"], "spare": ["c4"]}, "c4 cannot be hit first and spared"),
    ("release", "must be a JSON object"),
])
def test_wrong_orders_are_explained_and_change_nothing(given: Any, hint: str) -> None:
    before = Doctrine(silos="half")
    with pytest.raises(ToolFailure) as failure:
        before.changed(given)
    assert hint in failure.value.message
    assert before == Doctrine(silos="half")


def test_names_can_be_held_against_those_that_there_are() -> None:
    assert Doctrine().changed({"first": ["t1"]}, ["t1", "t2"]).first == ["t1"]
    with pytest.raises(ToolFailure, match='first cannot be "t7". It is one of: t1, t2.'):
        Doctrine().changed({"first": ["t7"]}, ["t1", "t2"])


def test_the_schema_is_closed_and_asks_for_nothing() -> None:
    form = schema()
    assert form["additionalProperties"] is False and form["required"] == []
    assert list(form["properties"]) == [entry.name for entry in dataclasses.fields(Doctrine)]
    for name, entry in form["properties"].items():
        assert len(entry["description"]) < 320 and "\n" not in entry["description"]
        if name in WORDS:
            assert entry["type"] == "string" and entry["enum"] == list(WORDS[name][2])
            assert all(f"{word}: {meaning(name, word)}" in entry["description"] for word in WORDS[name][2])
    assert schema(["t1", "c31"])["properties"]["first"]["items"] == {"type": "string", "enum": ["t1", "c31"]}
    json.dumps(form)


def test_every_word_has_a_meaning_and_every_meaning_a_word() -> None:
    hints = get_type_hints(Doctrine)
    for name in hints:
        if name in WORDS:
            assert get_args(hints[name]) == tuple(WORDS[name][2]), name
            assert getattr(Doctrine(), name) in WORDS[name][2]
    assert set(hints) == {*WORDS, *LISTS, "turn"}


def test_the_orders_in_plain_words() -> None:
    """Models read this again and again, so there is a line only for what somebody ordered."""
    names = {"t3": "t3 Player 3", "c31": "c31 Moscow"}
    orders = Doctrine(release="hold", first=["t3", "c31"], spare=["t2"], silos="all_out")
    assert orders.describe(lambda name: names.get(name, name)).splitlines() == [
        "ORDERS IN FORCE", "Nuclear weapons: not until this order is changed.", "First: t3 Player 3, then c31 Moscow.", "Do not fire at: t2.",
        "Silos: all fire, and defend when they are empty.", "Everything else: as the rules think best."]
    assert Doctrine().describe() == "ORDERS IN FORCE\nEverything: as the rules think best."
    assert list(orders.sentences()) == ["release", "first", "spare", "silos"]


def test_there_and_back_through_a_file(tmp_path: Path) -> None:
    orders = Doctrine(release="when_attacked", spare=["t1"], fleets="home")
    file = tmp_path / "calm.json"
    orders.save(file)
    assert Doctrine.load(file) == orders == Doctrine.of(orders.to_dict())
    file.write_text('{"silos": "half"}')
    assert Doctrine.load(file) == Doctrine(silos="half")
    file.write_text("silos: half")
    with pytest.raises(ToolFailure, match="is not JSON"):
        Doctrine.load(file)
    with pytest.raises(ToolFailure, match="none.json"):
        Doctrine.load(tmp_path / "none.json")


def test_the_old_number_still_says_how_fierce_we_are() -> None:
    assert Doctrine.of_fierceness(0).release == Doctrine.of_fierceness(0.4).release == "when_attacked"
    assert Doctrine.of_fierceness(0.5) == Doctrine()
    assert Doctrine.of_fierceness(1).release == "at_once" and Doctrine.of_fierceness(1).silos == "all_out"


# -- When to ask somebody who thinks slowly


def _board(defcon: int, time: float = 0.0, next_in: float | None = None, timer: float | None = None, silos: dict[int, list[str]] | None = None, phase: str = "playing",
           launched: float | None = None) -> Board:
    board = Board(GameClient())                                 # Never connects: nothing here asks the game
    board.status = Status(phase=phase, defcon=defcon, next_defcon_in=next_in, victory_timer=timer)
    enemies = [Enemy(id=100 * team + number, type="silo", team=team, state=state) for team, states in (silos or {}).items() for number, state in enumerate(states)]
    board.state = State(time=time, defcon=defcon, teams=[Team(id=1, name="Player 1", population=80_000_000), Team(id=2, name="Player 2", population=9_600_000)], enemies=enemies)
    if launched is not None:
        board.launches.append(Launch(1, launched, 1, 0.0, 0.0))
    return board


def _name(board: Board, *asked: str) -> str | None:
    found = moment(board, asked)
    return found.name if found else None


def test_the_moments_of_a_match_in_their_order() -> None:
    assert _name(_board(5, 20)) == _name(_board(4, 400)) == "start"
    assert _name(_board(3, 800)) == "defcon_3"
    assert _name(_board(2, 1300, next_in=500)) is None
    assert _name(_board(2, 1700, next_in=100)) == "before_defcon_1"
    assert _name(_board(1, 1900, launched=1820)) is None
    assert _name(_board(1, 2200, launched=1820)) == "first_exchange_over"
    assert _name(_board(1, 5000, timer=2600.0)) == "victory_timer"
    assert _name(_board(1, 9000, launched=1820)) is None
    assert _name(_board(1, 9000, timer=0.0, phase="finished")) is None


def test_the_last_minutes_are_not_announced_when_defcon_2_begins() -> None:
    """The board reads the status, with the last second of DEFCON 3 in it, and then the state, which says DEFCON 2 already. In a match on the engine that was told as "nuclear weapons are
    allowed in 0 s", ten minutes too early, and the real moment never came."""
    board = _board(2, 1200, next_in=0.4)
    board.status.defcon = 3
    assert _name(board) is None


def test_every_moment_comes_once() -> None:
    assert _name(_board(5, 20), "start") is None
    late = _board(1, 2300, timer=2700.0, launched=1820)
    assert _name(late) == "victory_timer" and _name(late, "victory_timer") == "first_exchange_over" and _name(late, "victory_timer", "first_exchange_over") is None


def test_silos_that_begin_to_fire_are_a_moment_for_each_enemy() -> None:
    assert _name(_board(1, 1900, silos={1: ["defend", "defend"]})) is None
    board = _board(1, 1900, silos={1: ["defend", "launch", "launch"], 2: ["launch"]})
    found = moment(board)
    assert found is not None and found.name == "silos_fire_t1" and "t1 Player 1 has 2 of the 3 silos that we know ready to launch" in found.why
    assert _name(board, "silos_fire_t1") == "silos_fire_t2" and _name(board, "silos_fire_t1", "silos_fire_t2") is None


def test_a_moment_asks_only_for_orders_that_there_are() -> None:
    boards = [_board(5), _board(3, 800), _board(2, 1790, next_in=10), _board(1, 2400), _board(1, 1900, silos={2: ["launch"]}), _board(1, 5000, timer=100.0)]
    for board in boards:
        found = moment(board)
        assert found is not None and found.orders and set(found.orders) <= {*WORDS, *LISTS}
        assert found.why.endswith(".") and len(found.why) < 200


def test_nothing_is_said_of_missiles_that_nobody_has_seen() -> None:
    """A model takes every word for a fact. One of 4 billion parameters read "the first missiles of all sides have come down" when nobody had fired, and planned from that."""
    found = moment(_board(1, 2160))
    assert found is not None and found.name == "nobody_fires"
    assert found.why == "DEFCON 1 has lasted 6 minutes, and we have seen no nuclear weapon of anybody."
    assert _name(_board(1, 2159)) is None and _name(_board(1, 9000)) == "nobody_fires" and _name(_board(1, 9000), "nobody_fires") is None
    assert _name(_board(1, 2700, launched=2400)) is None, "the clock runs from the first missile, not from DEFCON 1"
    assert _name(_board(1, 2760, launched=2400)) == "first_exchange_over"


def test_our_own_missiles_count_as_well() -> None:
    board = _board(1, 2200)
    board.state.nukes = [Missile(id=5, team=0, mine=True)]
    assert _name(board) is None, "somebody has fired, and nothing has come down yet"


def test_the_first_exchange_is_told_in_numbers() -> None:
    board = _board(1, 2200, launched=1820)
    board.events += [Event("city_hit", 2, 2000.0, {"id": 7, "team": 1, "by": 0, "deaths": 3_000_000, "left": 3_200_000}), Event("city_hit", 3, 2010.0, {"id": 7, "team": 1, "by": 0, "deaths": 3_000_000, "left": 3_200_000}),
                     Event("city_hit", 4, 2020.0, {"id": 8, "team": -1, "by": 1, "deaths": 3_000_000, "left": 3_200_000})]
    found = moment(board)
    assert found is not None and found.why == "6 minutes after the first missile, 2 cities are hit, 1 of them ours. People left: t1 Player 1 80M, t2 Player 2 10M."


def test_the_blast_of_a_kill_is_no_nuclear_weapon() -> None:
    """Wherever something is shot down near a city people die, but not half of them. Nobody has fired yet, and nobody is told so."""
    board = _board(1, 2200)
    board.events += [Event("city_hit", 2, 1041.0, {"id": 7, "team": 1, "by": None, "deaths": 700_000, "left": 7_400_000}), Event("city_hit", 3, 1900.0, {"id": 8, "team": -1, "by": None, "deaths": 300_000, "left": 1_700_000})]
    assert _name(board) == "nobody_fires"
    board.events.append(Event("city_hit", 4, 1830.0, {"id": 9, "team": 1, "by": None, "deaths": 1_300_000, "left": 1_700_000}))
    found = moment(board)
    assert found is not None and "6 minutes after the first missile, 1 cities are hit, 0 of them ours." in found.why


def test_how_far_ships_come_is_worked_out_for_the_time_that_is_left() -> None:
    first, later = moment(_board(5, 0)), moment(_board(4, 800))
    assert first is not None and later is not None
    assert "a submarine can sail 36 degrees and a ship 54" in first.why and "a submarine can sail 20 degrees and a ship 30" in later.why


def test_the_dead_hand_comes_before_all_other_moments() -> None:
    late = _board(1, 2300, timer=2700.0, launched=1820)
    found = moment(late, (), fires_at=2450.0)
    assert found is not None and found.name == "dead_hand_counts" and found.why == "Our land is hit. The dead hand fires in 150 s unless you speak."
    assert _name(late) == "victory_timer"


def test_the_report_tells_the_whole_rule_of_the_dead_hand() -> None:
    line = Doctrine(dead_hand="armed").sentences()["dead_hand"]
    assert line.startswith("Dead hand: armed. If nuclear weapons have hit our land") and "5 minutes" in line and "at those who hit us" in line
    assert "dead_hand" not in Doctrine().sentences()


@pytest.mark.parametrize("text, told", [("t1, t3 @ 00:30:00", "t1 t3 at 30:00"), ("T1 and t2 at 1:05:00", "t1 t2 at 65:00"), ("t2", "t2 at 30:00"), ("t1 now", "t1 now"), ("nobody", ""), ('["t1"] at 32:30', "t1 at 32:30")])
def test_the_order_to_turn_on_somebody_is_read_as_people_write_it(text: str, told: str) -> None:
    assert Doctrine().changed({"turn": text}).turn == told


@pytest.mark.parametrize("text", ["t1 at 30", "Moscow at 30:00", "at 30:00", "t1 at 30:00 or so", "t1 when I say so"])
def test_a_turn_that_nobody_understands_is_refused_with_an_example(text: str) -> None:
    with pytest.raises(ToolFailure, match='"t1 t3 at 30:00"'):
        Doctrine().changed({"turn": text})


def test_a_turn_says_whom_and_when_and_what_happens_then() -> None:
    orders = Doctrine().changed({"turn": "t3 t1 at 30:00"})
    assert orders.turning() == (["t3", "t1"], 1800.0) and Doctrine().turning() == ([], math.inf)
    assert orders.sentences(lambda name: {"t3": "t3 Envoy"}.get(name, name)) == {
        "turn": "At 30:00 we turn on t3 Envoy, then t1: our alliance and our ceasefire with them end, and we fire at them first. Nobody is told before."}
    assert Doctrine.of(orders.to_dict()) == orders and orders.for_another_match() == Doctrine()


def test_an_empty_word_does_not_take_a_turn_back() -> None:
    """Models fill in what they do not mean to change with an empty text. That must not end a plan that was made ten minutes ago."""
    orders = Doctrine().changed({"turn": "t1 at 30:00"})
    assert orders.changed({"release": "hold", "turn": ""}).turn == "t1 at 30:00" and orders.changed({"turn": "nobody"}).turn == ""
