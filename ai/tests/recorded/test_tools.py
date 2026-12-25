"""The tools that language models play with, against the real game: a whole session of tool calls, and looks at chosen moments.

The session was recorded with the toolbox itself in the seat. Here every call is made again, and the game gives the answers that it gave
then. The orders that a tool sends have to be the same, or the test fails (then the tape has to be made anew, see record.py); what the
tool says to the model is compared with a golden file, which reads like the diary of a match.
"""

from __future__ import annotations

import re
from types import SimpleNamespace
from typing import Any, Callable, Iterator

import pytest

from defcon_ai import geo, toolbox
from defcon_ai.board import Board, city_ref, ref
from defcon_ai.cockpit import GAME_TOOLS
from defcon_ai.errors import DefconError
from defcon_ai.models import BUILDINGS, SHIPS
from defcon_ai.places import LANDS, SEAS, parse_position
from defcon_ai.toolbox import Toolbox
from defcon_ai.tooling import ToolFailure, tools_of
from defcon_testkit import knows
from defcon_testkit.golden import check_golden
from defcon_testkit.tape import Call, tape
from defcon_testkit.world import Clock, RecordedClient, World, is_order

Seat = Callable[..., SimpleNamespace]


def words(call: Call) -> str:
    return f"{call.what['tool']}({', '.join(f'{name}={value!r}' for name, value in call.what['arguments'].items())})"


class Session:
    """The recorded session, played once more."""

    def __init__(self) -> None:
        self.calls = tape("tools").calls
        client = RecordedClient(World.during("tools", self.calls[0]))
        tools = {tool.name: tool for tool in tools_of(Toolbox(Board(client)), GAME_TOOLS)}
        self.answers: list[tuple[Call, str, bool]] = []            # The call, what the tool said, and whether it refused
        self.orders: list[list[tuple[str, dict[str, Any]]]] = []
        for call in self.calls:
            world = World.during("tools", call)
            client.go_to(world)
            try:
                self.answers.append((call, tools[call.what["tool"]].call(call.what["arguments"]).text, False))
            except DefconError as error:
                self.answers.append((call, error.message, True))
            self.orders.append(world.orders())


@pytest.fixture(scope="module")
def session() -> Iterator[Session]:
    """Played once for all the tests below."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(toolbox, "time", Clock())
        yield Session()


def test_a_session_of_tool_calls(session: Session) -> None:
    """Placing, sailing, scouting, striking, talking, and everything that goes wrong on the way."""
    check_golden("tools.txt", "\n\n".join(f"> {words(call)}\n{'! ' if refused else ''}{text}" for call, text, refused in session.answers))


def test_no_order_of_the_session_was_left_out(session: Session) -> None:
    """The tools gave exactly the orders that were given when the tape was made, call by call."""
    for call, orders in zip(session.calls, session.orders):
        recorded = [exchange.method for exchange in World.during("tools", call).exchanges if is_order(exchange.method)]
        assert [method for method, _ in orders] == recorded, words(call)


def test_refusals_say_what_to_do(session: Session) -> None:
    """Every refusal is a sentence for the model, never a number or the name of an exception."""
    refusals = [(words(call), text) for call, text, refused in session.answers if refused]
    assert len(refusals) > 30
    for call, text in refusals:
        assert len(text) > 12 and text.rstrip()[-1] in ".?", f"{call}: {text}"
        assert not re.search(r"Error|Exception|Traceback|None|\{", text), f"{call}: {text}"


def test_one_reason_is_told_once(session: Session) -> None:
    """The game names the unit in every refusal. Twelve refusals for one reason are still one sentence, for all of them."""
    for call, text, _ in session.answers:
        sentences = [re.sub(r"\b\d+\b", "#", sentence) for sentence in re.split(r"(?=Refused)", text) if sentence.strip()]
        assert len(sentences) == len(set(sentences)), f"{words(call)} says {len(sentences)} times: {sentences[0]}"


# ---------------------------------------------------------------------------------------------------------------------
# What became of the orders


@pytest.mark.parametrize("name", ["match", "russia", "tools", "commands", "seats", "pictures"])
def test_every_building_that_the_game_accepted_stands(name: str) -> None:
    """The game says yes to two silos exactly five degrees apart if they are ordered at once, and then forgets the second. No event tells of it: the silo is not there, and the answer of the tool was
    that it is. So buildings have to be ordered further apart, and on a tape that our code has made every one of them stands."""
    source = tape(name)
    ordered = [(place, order) for place, order in source.accepted("place") if order["type"] in BUILDINGS]
    states = [(exchange.place, exchange.result.get("units") or []) for exchange in source.exchanges if exchange.method == "state" and not exchange.refused]
    forgotten = [f"{order['type']} at {order['lon']:.2f},{order['lat']:.2f}" for place, order in ordered
                 if not any(unit["type"] == order["type"] and geo.distance(unit["lon"], unit["lat"], order["lon"], order["lat"]) < 0.01 for when, units in states if when > place for unit in units)]
    assert ordered and forgotten == [], f"{len(forgotten)} of {len(ordered)} that the game said yes to never stood"


@pytest.mark.parametrize("name", ["tools", "commands"])
def test_no_order_sends_two_fleets_to_one_point(name: str) -> None:
    """Twelve ships on one spot are lost to one missile. Whoever sends all fleets to a sea by its name gets them side by side in it. Only a position in numbers is taken at its word."""
    source, together, several = tape(name), [], 0
    for call in source.calls:
        goal = str(call.what.get("arguments", {}).get("to") or call.what.get("words", [""])[-1])
        goals = [(order["lon"], order["lat"]) for _, order in source.accepted("move_fleet", call.start, call.end)]
        several += len(goals) > 1
        if not parse_position(goal):
            together += [f"{goal}: {geo.distance(*one, *other):.1f} degrees" for index, one in enumerate(goals) for other in goals[index + 1:] if geo.distance(*one, *other) < 3.9]
    assert several, "the session has such an order"
    assert together == [], f"{len(together)} pairs of fleets were sent to the same place"


def test_a_fleet_is_sent_after_one_enemy(seat: Seat) -> None:
    here = seat("match", "defcon3_fighting", obliging=True)
    guns = here.board.units("battleship")
    out_of_reach = [ref("e", enemy.id) for enemy in here.board.state.enemies
                    if enemy.visible and enemy.type in SHIPS and min(geo.distance(gun.lon, gun.lat, enemy.lon, enemy.lat) for gun in guns) > 12]
    here.tools.order(["all battleships"], "attack", target=", ".join(out_of_reach[:3]))
    after: dict[Any, set[int]] = {}
    for method, params in here.world.orders():
        for order in params["orders"] if method == "batch" else []:
            after.setdefault(here.board.unit(order["params"]["id"]).fleet, set()).add(order["params"]["target"])
    assert len(after) > 1, "several fleets were sent out"
    assert {fleet: goals for fleet, goals in after.items() if len(goals) > 1} == {}


def test_an_aircraft_lands_at_the_nearest_of_the_bases_that_are_named(seat: Seat) -> None:
    """ "airbase" means all of them, and not the first one in the list."""
    for here in (seat(name, moment, obliging=True) for name in ("match", "russia", "wreck") for moment in tape(name).moments if moment.startswith("defcon") or name == "wreck"):
        bases = here.board.units("airbase")
        nearest = {plane.id: next((pad.id for pad in here.tools.landing_pads(plane) if pad.type == "airbase"), None) for plane in here.board.units("fighter")}
        plane = next((id for id, base in nearest.items() if base not in (None, bases[0].id)), None)
        if plane is not None:
            break
    assert plane is not None, "no moment of any tape has a fighter that is nearer to another airbase than to the first"
    here.tools.order([ref("u", plane)], "land", to="airbase")
    assert [params for method, params in here.world.orders() if method == "land"] == [{"id": plane, "target": nearest[plane]}]


# ---------------------------------------------------------------------------------------------------------------------
# Answers that hide something. A reading of golden/tools.txt found these


def test_a_refusal_names_everything_that_was_refused(session: Session) -> None:
    refused = next(text for call, text, _ in session.answers if call.what["arguments"].get("near") == "c1; c2; c3")
    assert [name for name in ("c1", "c2", "c3") if not re.search(rf"\b{name}\b", refused)] == []


def test_the_report_tells_what_was_lost_because_it_was_never_placed(session: Session) -> None:
    reports = [text for call, text, _ in session.answers if call.what["tool"] == "situation"]
    number, kind = re.findall(r"NOT PLACED YET (\d+) (\w+) \(lost at DEFCON 3\)", "\n".join(reports))[-1]
    first = next(text for text in reports if "DEFCON 3 since" in text)
    assert re.search(rf"\b{number} {kind}", first), "how many of what are gone"


def test_what_was_lost_was_not_placed(session: Session) -> None:
    begun = next(index for index, (_, text, _) in enumerate(session.answers) if "DEFCON 3 since" in text)
    asked = [text for call, text, _ in session.answers[begun - 1:] if call.what["tool"] == "place"]
    assert asked and "Everything is placed" not in asked[0]


def test_buildings_stand_on_land(session: Session) -> None:
    placed = [place for call, text, _ in session.answers if text.startswith("Placed") and call.what["arguments"]["what"] in BUILDINGS for place in re.findall(r"u\d+ (.+?) \d+[NS] \d+[EW]", text)]
    assert len(placed) > 10
    assert [place for place in placed if place not in {land.name for land in LANDS}] == []


# ---------------------------------------------------------------------------------------------------------------------
# Looking, at moments of a match


@pytest.mark.parametrize("moment", ["defcon5_placed", "defcon3_fighting", "defcon1_incoming", "victory_timer"])
def test_options_of_every_kind_of_unit(seat: Seat, moment: str) -> None:
    here = seat("match", moment)
    kinds = list(dict.fromkeys(unit.type for unit in here.board.state.units))
    check_golden(f"options/{moment}.txt", "\n\n".join(f"> options(unit={kind!r})\n{here.tools.options(kind).text}" for kind in kinds))


def test_options_for_another_state(seat: Seat) -> None:
    here = seat("match", "defcon1_begins")
    text = here.tools.options("airbase", "bombers", 3).text
    assert "Best targets in state bombers:" in text
    assert len(re.findall(r"^  [ce]\d+ ", text.split("Best targets in state bombers:")[1], re.MULTILINE)) == 3


def test_options_of_what_is_not_there(seat: Seat) -> None:
    here = seat("match", "defcon3_scouting")
    with pytest.raises(ToolFailure, match="You have no unit u4711. It may have been destroyed."):
        here.tools.options("u4711")
    enemy = f"e{here.board.state.enemies[0].id}"
    with pytest.raises(ToolFailure, match=f"{enemy} is not one of your units."):
        here.tools.options(enemy)


@pytest.mark.parametrize("source, moment, refusal", [
    ("lobby", "idle", "You are not in a match."), ("lobby", "lobby", "The match has not started yet."), ("match", "finished", "The match is over.")])
def test_outside_of_a_match_nothing_can_be_ordered(clock: object, source: str, moment: str, refusal: str) -> None:
    client = RecordedClient(World.at(source, moment))
    tools = Toolbox(Board(client))
    for order in (lambda: tools.place("silo"), lambda: tools.strike(["Moscow"]), lambda: tools.order(["all silos"], "cancel"), lambda: tools.options("silo"), lambda: tools.diplomacy("ceasefire", "t1")):
        with pytest.raises(ToolFailure, match=refusal):
            order()
    assert client.world.orders() == []


@pytest.mark.parametrize("moment", ["idle", "lobby"])
def test_there_is_nothing_to_report_without_a_match(clock: object, moment: str) -> None:
    tools = Toolbox(Board(RecordedClient(World.at("lobby", moment))))
    for look in (tools.situation, tools.look):
        with pytest.raises(ToolFailure, match=f"There is no match running, the phase is {moment}."):
            look()


def test_the_first_situation_has_everything_and_the_next_only_news(seat: Seat) -> None:
    here = seat("match", "defcon3_scouting")
    first = here.tools.situation(full=True).text
    second = here.tools.situation().text
    assert first.startswith("BRIEFING\nYou are t0") and "\n\nSITUATION at " in first
    assert second.startswith("Only what changed.") and len(second) < len(first) / 4
    assert "YOUR FORCES" in first and "YOUR FORCES" not in second


# ---------------------------------------------------------------------------------------------------------------------
# What is refused before the game hears of it


def ordered_nothing(here: SimpleNamespace, call: Callable[[], Any], refusal: str) -> None:
    with pytest.raises(ToolFailure, match=refusal):
        call()
    assert here.world.orders() == []


def test_no_nuclear_launch_before_defcon_1(seat: Seat) -> None:
    """The house rule, also for the states that the game itself would allow."""
    here = seat("match", "defcon3_scouting")
    ordered_nothing(here, lambda: here.tools.strike(["c30"]), "Nuclear weapons need DEFCON 1, it is DEFCON 3. Next change in ")
    for unit, state in (("all silos", "launch"), ("all silos", "doomsday"), ("all subs", "launch"), ("all subs", "mirv")):
        ordered_nothing(here, lambda: here.tools.order([unit], "set_state", state=state), "No nuclear weapons before DEFCON 1, and it is DEFCON 3.")       # noqa: B023


def test_nobody_shoots_at_himself_or_at_friends(seat: Seat) -> None:
    here = seat("match", "defcon1_begins")
    mine = here.board.my_cities()[0]
    ordered_nothing(here, lambda: here.tools.strike([city_ref(mine.id)]), f"{re.escape(mine.name)} belongs to you.")
    ordered_nothing(here, lambda: here.tools.order(["all airbases"], "attack", target=city_ref(mine.id)), "belongs to you.")
    ordered_nothing(here, lambda: here.tools.strike([f"u{here.board.units('silo')[0].id}"]), "is your own unit.")

    allied = seat("seats", "three_allies")
    theirs = next(city for city in allied.board.state.cities if city.team == 1)
    ordered_nothing(allied, lambda: allied.tools.order(["all airbases"], "attack", target=city_ref(theirs.id)), f"{re.escape(theirs.name)} belongs to your ally.")


def test_missiles_miss_what_moves(seat: Seat) -> None:
    here = seat("match", "defcon1_begins")
    ship = next(enemy for enemy in here.board.state.enemies if enemy.type in ("battleship", "carrier", "fighter", "bomber"))
    ordered_nothing(here, lambda: here.tools.strike([f"e{ship.id}"]), f"e{ship.id} {ship.type} moves, a missile would miss it. Attack it with ships")


def test_a_dead_city_is_no_target(seat: Seat) -> None:
    here = seat("match", "defcon1_begins", obliging=True)
    dead = here.board.enemy_cities()[:3]
    for city in dead:
        here.world.suppose(city.id, population=0)
    text = here.tools.strike([city_ref(city.id) for city in dead]).text
    assert text.startswith("Nothing was fired. Skipped, because nobody is left there: ") and all(city.name in text for city in dead) and here.world.orders() == []


@pytest.mark.parametrize("action, refusal", [("set_state", "Say which state."), ("attack", "Say what to attack with `target`, or where to send aircraft with `to`."), ("move", "Say where to go with `to`."),
                                             ("land", "Only aircraft in the air can land.")])
def test_orders_that_lack_something(seat: Seat, action: Any, refusal: str) -> None:
    here = seat("match", "defcon3_scouting")
    ordered_nothing(here, lambda: here.tools.order(["all silos"], action), refusal)


def test_a_state_that_a_unit_does_not_have(seat: Seat) -> None:
    here = seat("match", "defcon3_scouting")
    ordered_nothing(here, lambda: here.tools.order(["all subs"], "set_state", state="defend"), "A sub has the states passive, active, launch, mirv.")


def test_diplomacy_needs_somebody_else(seat: Seat) -> None:
    here = seat("seats", "open_vote")
    ordered_nothing(here, lambda: here.tools.diplomacy("ceasefire"), "Say which team.")
    ordered_nothing(here, lambda: here.tools.diplomacy("ceasefire", "t9"), r"There is no other team t9. Teams: t1 Ally, t2 Third, t3 Player 3.")
    nobody = seat("seats", "three_allies")
    ordered_nothing(nobody, lambda: nobody.tools.diplomacy("vote_yes"), "Say which vote. Open votes: none.")


@knows("match")
def test_a_strike_says_what_else_it_hits(seat: Seat) -> None:
    """An airbase stands one degree beside Port Harcourt. Whatever comes down on the city hits it as well."""
    here = seat("match", "defcon1_begins", obliging=True)
    text = here.tools.strike(["Port Harcourt"], 3).text
    assert "Port Harcourt 3 (first in " in text and "Buildings within two degrees of a hit are hit as well: e78 airbase 3." in text


def test_a_position_beside_our_own_things_is_no_target(seat: Seat) -> None:
    here = seat("match", "defcon1_begins", obliging=True)
    ordered_nothing(here, lambda: here.tools.strike(["2.35,48.9"]), "49N 2E is beside Paris, a city of yours or of your ally, and a missile hits everything within two degrees.")
    silo = here.board.units("silo")[0]
    if min(geo.distance(silo.lon, silo.lat, city.lon, city.lat) for city in here.board.my_cities()) > 2.5:
        ordered_nothing(here, lambda: here.tools.strike([f"{silo.lon},{silo.lat}"]), f"is beside your own silo u{silo.id}")
    assert here.tools.strike(["10.5,30.25"]).text.startswith("1 missile ordered from ")
    attacks = [order["params"] for method, params in here.world.orders() if method == "batch" for order in params["orders"] if order["method"] == "attack"]
    assert [(attack["lon"], attack["lat"]) for attack in attacks] == [(10.5, 30.25)]


def test_without_a_free_silo_there_is_nothing_to_strike_with(seat: Seat) -> None:
    """The text tells the model which door is still open."""
    here = seat("match", "defcon1_begins")
    here.world.suppose("sub", nukes=0)
    target = city_ref(max(here.board.enemy_cities(), key=lambda city: city.population).id)
    ordered_nothing(here, lambda: here.tools.strike([target], weapons="subs"), "No unit can launch: there are no missiles left of that kind. Left to fire: 0 missiles and .* MIRVs on submarines")


def test_naming_units_that_cannot_launch(seat: Seat) -> None:
    here = seat("match", "defcon1_begins")
    target = city_ref(here.board.enemy_cities()[0].id)
    with pytest.raises(ToolFailure) as refused:
        here.tools.strike([target], units=["all battleships"])
    assert refused.value.message.startswith("There are no nuclear missiles on a battleship.") and "all_out" not in refused.value.message


# ---------------------------------------------------------------------------------------------------------------------
# Places


def test_seas_that_are_recommended_can_be_reached(session: Session) -> None:
    """Whoever sent a fleet onto land hears of seas near there. Those are real alternatives, and not the Baltic, which no ship of the game can enter."""
    refusal = next(text for call, text, _ in session.answers if call.what["arguments"].get("to") == "Moscow")
    named = re.findall(r"(\w[\w ]+) \((?:about |up to )?\d+ s[^)]*\)", refusal.split("Seas near there: ")[1])
    assert len(named) == 3 and set(named) <= {sea.name for sea in SEAS}, refusal
