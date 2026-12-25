"""The rules under orders that change, with units that burn, orders that are refused and a commander who comes back: a small match made by hand that behaves as the game was seen to
(docs/AGENT_API_OBSERVED.md), so that everybody knows who fires at whom, what is taken back and what is said about it."""

from __future__ import annotations

import copy
from typing import Any, Callable

import pytest

from defcon_ai import geo, habits
from defcon_ai.autopilot import Autopilot, Reflexes
from defcon_ai.board import Board
from defcon_ai.cockpit import Cockpit
from defcon_ai.doctrine import Doctrine
from defcon_ai.errors import ApiError, ConnectionLost
from defcon_ai.models import Spot, State, UnitDetails, UnitState
from defcon_ai.toolbox import Toolbox
from defcon_ai.worldmap import is_land
from defcon_testkit import defect

from .small_game import SmallGame, seat

MOSCOW, PETERSBURG, OMSK, CAIRO, LAGOS, DURBAN = 100025, 100026, 100027, 100066, 100067, 100068
SILO_OF_BLUE, SILO_OF_RED = 201, 202
RED, BLUE = {CAIRO, LAGOS, DURBAN, SILO_OF_RED}, {MOSCOW, PETERSBURG, OMSK, SILO_OF_BLUE}      # What t1 and t2 have
SUBS, SILOS, BASE = {11, 12}, {1, 2, 3, 4}, 21


class Front(SmallGame):
    """The small match with more of what the game does. Whoever changes his state forgets the orders that waited, a match that stands still takes none, and the second magazines of silos and submarines
    are counted by themselves. Fleets are at once where they are sent, but nowhere can they go unless a test opens the sea."""

    def __init__(self, **options: Any) -> None:
        super().__init__(**options)
        self.extra: dict[str, str] = {}                         # Units of a type that have a second magazine, and what it is called. Ten missiles are in it
        self.fleets: dict[int, dict[str, Any]] = {}             # Fleets besides the one that the match has, or what is different about that one
        self.refused: set[tuple[str, int]] = set()              # Orders that the game refuses: what, and to whom
        self.lasts = 0.0                                        # Seconds of the match that every order takes
        self.open: Callable[[float, float], bool] = lambda lon, lat: False      # Where fleets can go

    # Looking

    def state(self, *sections: str) -> State:
        state = super().state(*sections)
        for number, more in self.fleets.items():
            fleet = next((fleet for fleet in state.fleets if fleet.id == number), None)
            if fleet is None:
                state.fleets.append(fleet := type(state.fleets[0])(id=number))
            for name, value in more.items():
                setattr(fleet, name, value)
        return state

    def unit(self, id: int) -> UnitDetails:
        details = super().unit(id)
        name = self.extra.get(details.type)
        if name:
            details.states.append(UnitState(name=name, left=10 - (details.queue if details.state == name else 0), range=180.0, prepare=10.0, reload=10.0))
        return details

    def can_move_fleet(self, fleet: int, lon: float, lat: float) -> dict[str, Any]:
        return {"ok": True, "eta": 100.0} if self.open(lon, lat) else {"ok": False, "reason": "It is land."}

    # Acting

    def _told(self, what: str, id: int) -> dict[str, Any]:
        """The unit that gets an order, if the game takes it."""
        if self.speed == 0:
            raise ApiError("The match is paused.", "not_permitted")
        if (what, id) in self.refused:
            raise ApiError("There is no such unit.", "no_such_unit")
        self.time += self.lasts
        return self._unit(id)

    def set_state(self, id: int, state: str) -> None:
        unit = self._told("set_state", id)
        unit["queue"] = unit["queue"] if unit["state"] == state else 0
        super().set_state(id, state)

    def attack(self, id: int, **target: Any) -> None:
        self._told("attack", id)
        super().attack(id, **target)

    def clear_orders(self, id: int) -> None:
        self._told("clear_orders", id)["queue"] = 0
        self.orders.append(("clear_orders", {"id": id}))

    def move_fleet(self, fleet: int, lon: float, lat: float) -> None:
        self.fleets[fleet] = self.fleets.get(fleet, {}) | {"lon": lon, "lat": lat, "moving": False}
        self.orders.append(("move_fleet", {"fleet": fleet, "lon": lon, "lat": lat}))

    def ceasefire(self, team: int, on: bool) -> None:
        next(entry for entry in self.teams if entry["id"] == team)["we_ceasefire"] = on

    # What a test makes happen

    def fleet(self, number: int, lon: float, lat: float, *types: str) -> None:
        """Another fleet of ours. The numbers of its ships begin with its own."""
        ids = [10 * number + index for index in range(len(types))]
        state = {"sub": "passive", "carrier": "fighters", "battleship": "attack"}
        for id, type in zip(ids, types):
            self.units.append({"id": id, "type": type, "lon": lon, "lat": lat, "state": state[type], "queue": 0, "fleet": number, "life": 3, **({"fighters": 5, "bombers": 2, "nukes": 6} if type == "carrier" else {})})
        self.fleets[number] = {"lon": lon, "lat": lat, "units": ids, "moving": False}

    def burn(self, *ids: int) -> None:
        """These are no more, and what waited in them burns, too."""
        self.units = [unit for unit in self.units if unit["id"] not in ids]

    def fire(self, *ids: int) -> None:
        """All that waits in these units is in the air."""
        for unit in self.units:
            if unit["id"] in ids:
                for _ in range(unit["queue"]):
                    self.nukes.append({"id": 700 + len(self.nukes), "team": 0, "mine": True, "lon": unit["lon"], "lat": unit["lat"], "target": {"lon": 38.0, "lat": 56.0, "id": MOSCOW}})
                unit["nukes"] -= unit["queue"]
                unit["queue"] = 0

    def storm(self, missiles: int = 7) -> None:
        """So many foreign missiles are in the air that may be for us. More than six are many."""
        self.nukes = [{"id": 900 + number, "team": 2, "lon": 30.0, "lat": 60.0, "visible": True, "estimate": {"quality": "none"}} for number in range(missiles)]
        self.threats = {"inbound": missiles, "unresolved": missiles, "places": []}


def rules(game: Front, habits: bool = False, **orders: Any) -> Autopilot:
    """The rules under these orders. Aircraft stay on the ground unless something is said about them. `habits`: they know where computer players build."""
    board = Board(game)                                         # type: ignore[arg-type]
    board.refresh()
    return Autopilot(Toolbox(board, confirm_for=0.0), seed=1, doctrine=Doctrine(**{"fighters": "stay", "bombers": "stay", **orders}), use_habits=habits)


def step(game: Front, pilot: Autopilot, seconds: float = 0.0) -> list[str]:
    """What the rules do so many seconds later."""
    game.time += seconds
    pilot.board.refresh()
    return pilot.step()


def aims(game: Front) -> list[int]:
    """At what missiles and aircraft were ordered, one after the other, since the last time that somebody asked."""
    found = [order["target"] for order in game.given("attack") if "target" in order]
    game.orders.clear()
    return found


def guns(game: Front) -> set[int]:
    """Who was told to fire since the last time that somebody asked."""
    found = {order["id"] for order in game.given("attack")}
    game.orders.clear()
    return found


def sent(game: Front) -> dict[int, tuple[float, float]]:
    """Where each fleet was sent last."""
    return {order["fleet"]: (order["lon"], order["lat"]) for order in game.given("move_fleet")}


def waiting(game: Front) -> dict[int, int]:
    """How many orders wait in each unit."""
    return {unit["id"]: unit["queue"] for unit in game.units if unit.get("queue")}


def struck(game: Front, by: int = 2, **orders: Any) -> tuple[Autopilot, list[str]]:
    """Somebody has hit our land, nobody was heard for five minutes, and the dead hand strikes. Before that everything was held back."""
    pilot = rules(game, **{"release": "hold", "dead_hand": "armed", **orders})
    step(game, pilot)
    game.hit(0, 5.0, by=by)
    step(game, pilot, 1.0)
    assert aims(game) == []
    done = step(game, pilot, 301.0)
    assert done[0].startswith("DEAD HAND")
    return pilot, done


# ---------------------------------------------------------------------------------------------------------------------
# The commander is back


def commanded(game: Front, **orders: Any) -> Cockpit:
    """A seat in which the rules play under these orders of a commander, who says nothing after that."""
    cockpit = seat(game)
    cockpit._renew()
    cockpit.mode = "full"
    cockpit.board.refresh()
    cockpit.command({"fighters": "stay", "bombers": "stay", **orders})
    cockpit.tick()
    return cockpit


@defect("autopilot.py:395-421, cockpit.py:376-401", "`back` looks at the board as it was before the last salvo was ordered, for nobody has read it since. Whoever calls a tool while the strike is being ordered, "
                                                    "which takes seconds, comes in just then. While many missiles come in only the submarines fire, and he reads that their missiles `have left since then and cannot be "
                                                    "called back`, and that `nothing waited to be fired`. They all wait, are not taken back then or later, and fly although his order is release=hold")
def test_a_commander_who_is_back_at_once_has_the_strike_stopped() -> None:
    game = Front(humans=True)
    game.storm()
    game.units[-1]["nukes"] = 0                                 # What bombers are ordered the toolbox reads back, and with it all that was ordered before
    cockpit = commanded(game, release="hold", dead_hand="armed")
    game.hit(0, 5.0, by=2)
    for _ in range(3):
        assert waiting(game) == {}
        game.time += 101.0
        cockpit.tick()
    assert waiting(game) == {11: 5, 12: 5} and cockpit.autopilot.dead_hand_fired == game.time
    cockpit.command({"release": "hold"})
    for _ in range(6):
        game.time += 10.0
        cockpit.tick()
    assert cockpit.autopilot.doctrine.release == "hold"
    assert waiting(game) == {}


@defect("autopilot.py:413-414", "a match that stands still takes no orders, so nothing can be taken back, and that passes for nothing to take back. It is the usual case for a commander at home against computer "
                                "players: the match waits while he thinks, and he is heard before it goes on. He reads `The dead hand's strike is stopped, and nothing waited to be fired` while 90 missiles wait")
def test_what_waits_while_the_match_stands_still_is_not_said_to_be_nothing() -> None:
    game = Front()
    game.units[-1]["nukes"] = 0                                 # No bombers
    pilot, _ = struck(game)
    game.speed = 0.0
    pilot.board.refresh()
    _, stopped = pilot.back()
    assert sum(waiting(game).values()) == 90 and "The dead hand's strike is stopped" in stopped
    assert "nothing waited to be fired" not in stopped


@defect("autopilot.py:295-316, 237-255", "`back` sends the silos home between two steps, and the next step finds that they had an order which was none of its own. So they belong to the commander, who has never touched "
                                         "them, for ten minutes. `release=at_once lets the strike go on` says the answer, and the silos do not take part")
def test_silos_that_the_rules_have_sent_home_are_still_theirs() -> None:
    game = Front()
    pilot, _ = struck(game)
    assert guns(game) >= SUBS | SILOS
    step(game, pilot, 10.0)
    game.time += 10.0
    pilot.board.refresh()
    assert "release=at_once lets the strike go on." in pilot.back()[1] and waiting(game) == {}
    pilot.doctrine = pilot.doctrine.changed({"release": "at_once", "silos": "all_out"})
    game.orders.clear()
    for _ in range(6):
        step(game, pilot, 10.0)
    assert guns(game) >= SUBS | SILOS


@pytest.mark.parametrize("case", ["two silos burn", "he had ordered some himself", "bombers have fired"])
@defect("autopilot.py:400-406", "what has left is reckoned as what the rules have ordered less what waits. Missiles that burn in their silos count as gone (40 missiles that `cannot be called back` when none has left), "
                                "those that the commander had ordered before and that still wait are taken off, and the missiles of bombers are not known at all: then `No missile has left`")
def test_who_is_back_hears_how_many_missiles_have_left(case: str) -> None:
    game = Front()
    if case != "bombers have fired":
        game.units[-1]["nukes"] = 0
    if case == "two silos burn":
        pilot, _ = struck(game)
        assert waiting(game)[1] == waiting(game)[2] == 20
        game.burn(1, 2)
        left = "No missile has left since then."
    elif case == "he had ordered some himself":
        game.burn(*SILOS)
        pilot = rules(game, release="hold", dead_hand="armed")
        step(game, pilot)
        game.time += 1.0
        pilot.toolbox.strike(["c25*5"], units=["u11"])
        game.hit(0, 5.0, by=2)
        step(game, pilot, 1.0)
        assert step(game, pilot, 301.0)[0].startswith("DEAD HAND") and waiting(game) == {11: 5, 12: 5}
        game.fire(12)
        left = "5 missiles have left since then and cannot be called back."
    else:
        game.burn(*SILOS, *SUBS)
        pilot, _ = struck(game)
        assert waiting(game) == {BASE: 3}
        game.fire(BASE)
        left = "3 missiles have left since then and cannot be called back."
    game.time += 10.0
    pilot.board.refresh()
    assert pilot.back()[0].endswith(left)


# ---------------------------------------------------------------------------------------------------------------------
# A commander with units in his own hands


@pytest.mark.parametrize("unit, action, state, orders", [("u1", "set_state", "defend", {"silos": "all_out"}), ("u11", "cancel", None, {}), ("u11", "set_state", "passive", {})],
                         ids=["a silo shall defend", "a submarine shall forget its orders", "a submarine shall hide"])
@defect("autopilot.py:237, 276-289", "a unit that was once seen at work for the commander counts as done with whatever he orders next, unless that puts something into its queue. He fires with a silo, then tells it to "
                                     "defend, and twenty seconds later the rules fire with it. The same with a submarine whose orders he takes back, or that he tells to hide. `The rules leave those units alone for ten "
                                     "minutes`, says the tool `command`, and without the first order they do")
def test_the_last_order_of_a_commander_counts_and_not_only_the_first(unit: str, action: Any, state: str | None, orders: dict[str, Any]) -> None:
    game, id = Front(), int(unit[1:])
    pilot = rules(game, release="hold", **orders)
    step(game, pilot)
    pilot.doctrine = pilot.doctrine.changed({"release": "at_once"})
    game.time += 1.0
    pilot.toolbox.strike(["c25*4"], units=[unit])
    step(game, pilot, 5.0)
    assert waiting(game)[id] == 4, "it is busy with his order"
    game.time += 1.0
    pilot.toolbox.order([unit], action, state=state)
    assert id not in waiting(game)
    game.orders.clear()
    for _ in range(50):
        step(game, pilot, 10.0)
    used = guns(game)
    assert used >= SUBS - {id}, "the others fire"
    assert id not in used


@defect("autopilot.py:235-255", "what the rules have ordered they note at the end of a step. If the connection breaks in the middle of it, which the seat survives, their own orders look like those of somebody else at the "
                                "next step, and the units that they had just told to fire are left alone for ten minutes, the first ten of the war")
def test_a_connection_that_breaks_for_a_moment_takes_no_unit_away_from_the_rules() -> None:
    game = Front()
    pilot = rules(game, release="hold")
    step(game, pilot)
    pilot.doctrine = pilot.doctrine.changed({"release": "at_once"})

    def batch(orders: Any) -> list[Any]:
        raise ConnectionLost("The game closed the connection.")

    game.batch = batch                                          # type: ignore[method-assign]
    game.time += 21.0
    pilot.board.refresh()
    with pytest.raises(ConnectionLost):
        pilot.step()
    del game.batch                                              # type: ignore[attr-defined]
    assert aims(game) == []
    for _ in range(5):
        step(game, pilot, 10.0)
    assert guns(game) == SUBS


@defect("autopilot.py:235-255", "when the last step was is noted with the time at which it began. At speed 20 a step that takes ten seconds, for a hundred questions or for orders that a busy computer is slow to confirm, "
                                "is longer than the 200 seconds of the match after which somebody else must have played, so at the next step all units that the commander holds are taken from him")
def test_a_step_that_takes_long_does_not_take_his_units_from_the_commander() -> None:
    game = Front()
    pilot = rules(game, release="hold")
    step(game, pilot)
    pilot.doctrine = pilot.doctrine.changed({"release": "at_once"})
    pilot.toolbox.touched[11] = game.time + 1.0                 # What the toolbox notes when he gives an order with it: this one shall stay hidden
    game.lasts = 45.0                                           # So long the game takes for each order
    step(game, pilot, 20.0)
    assert guns(game) == {12} and game.time > 1920.0 + 200.0
    game.lasts = 0.0
    for unit in game.units:
        unit["queue"] = 0
    pilot._aimed.clear()                                        # So that there is somebody to hit
    step(game, pilot, 20.0)
    assert guns(game) == {12}


# ---------------------------------------------------------------------------------------------------------------------
# Orders that change while missiles wait or fly


def test_hold_calls_everybody_back_also_the_bombers_that_wait_and_those_in_the_air() -> None:
    game = Front()
    pilot = rules(game, bombers="strike")
    step(game, pilot)
    game.units.append({"id": 31, "type": "bomber", "lon": 20.0, "lat": 52.0, "fuel": 120.0, "state": "launch", "nukes": 1, "target": MOSCOW, "destination": {"lon": 38.0, "lat": 56.0}})
    assert waiting(game) == {11: 5, 12: 5, BASE: 4}
    pilot.doctrine = pilot.doctrine.changed({"release": "hold"})
    game.orders.clear()
    assert step(game, pilot, 1.0) == ["New orders: 14 missiles that waited in 3 units taken back, 1 bomber turned round."]
    assert waiting(game) == {} and game.given("land") == [{0: 31, 1: BASE}]
    for _ in range(5):
        step(game, pilot, 20.0)
    assert guns(game) == set()


def test_what_the_game_does_not_take_back_at_once_is_taken_back_at_the_next_look() -> None:
    """The order to hold comes while the game refuses one of the units, for whatever reason. It must not be forgotten: a silo has ten minutes of work before it."""
    game = Front()
    pilot = rules(game)
    step(game, pilot)
    assert waiting(game) == dict.fromkeys(SUBS, 5)
    pilot.doctrine = pilot.doctrine.changed({"release": "hold"})
    game.refused = {("clear_orders", 12)}
    step(game, pilot, 1.0)
    assert waiting(game) == {12: 5}
    game.refused.clear()
    step(game, pilot, 1.0)
    assert waiting(game) == {}


def test_a_second_order_does_not_undo_what_the_first_one_calls_back() -> None:
    """He spares t2, and a moment later he says something about release that lets us go on firing. What waits was meant for t2 all the same."""
    game = Front()
    pilot = rules(game)
    step(game, pilot)
    assert set(aims(game)) & BLUE
    game.happen("launch", team=1, lon=20.0, lat=5.0, more=False)
    pilot.board.refresh()
    pilot.doctrine = pilot.doctrine.changed({"spare": ["t2"]})
    pilot.doctrine = pilot.doctrine.changed({"release": "when_attacked"})
    assert step(game, pilot, 1.0) == ["New orders: 10 missiles that waited in 2 units taken back."]
    step(game, pilot, 20.0)
    assert set(aims(game)) <= RED


@pytest.mark.parametrize("before, after, who", [({"mirv": "at_once"}, {"mirv": "never"}, SUBS), ({"bombers": "strike"}, {"bombers": "stay"}, {BASE}), ({"ending": "fire_everything"}, {"ending": "keep_defending"}, SILOS)],
                         ids=["no MIRVs", "bombers shall stay", "silos shall go on defending"])
@defect("autopilot.py:213-226", "only an order about release, silos or somebody who is spared takes back what waits. `never fire them`, `stay on the ground` and `the silos go on defending` do not: the MIRVs go on for a hundred "
                                "seconds, four bombers start in the next eight minutes, and the silos fire for ten. `New orders count from the next step on, also for missiles that wait to be fired`")
def test_an_order_that_forbids_it_takes_back_what_waits(before: dict[str, str], after: dict[str, str], who: set[int]) -> None:
    game = Front()
    game.extra["sub"] = "mirv" if "mirv" in before else ""
    game.timer = 600.0 if "ending" in before else None          # The match is about to end
    pilot = rules(game, **before)
    step(game, pilot)
    assert set(waiting(game)) >= who
    pilot.doctrine = pilot.doctrine.changed(after)
    for _ in range(3):
        step(game, pilot, 10.0)
    assert not set(waiting(game)) & who


@pytest.mark.parametrize("where", ["in the base", "in the air"])
@defect("autopilot.py:295-299", "bombers are only called back when nothing at all may be fired. Whoever is spared from now on is still hit by those that wait in the bases for their turn, one every two minutes, and by those "
                                "that are on their way: the next five minutes bring four missiles down on somebody with whom there is a truce")
def test_bombers_do_not_go_on_to_whoever_is_spared_from_now_on(where: str) -> None:
    game = Front()
    pilot = rules(game, bombers="strike")
    step(game, pilot)
    assert waiting(game)[BASE] == 4 and {order["target"] for order in game.given("attack") if order["id"] == BASE} & BLUE
    if where == "in the air":
        game.units[-1]["queue"] = 0
        game.units.append({"id": 31, "type": "bomber", "lon": 20.0, "lat": 52.0, "fuel": 120.0, "state": "launch", "nukes": 1, "target": MOSCOW, "destination": {"lon": 38.0, "lat": 56.0}})
    pilot.doctrine = pilot.doctrine.changed({"spare": ["t2"]})
    game.orders.clear()
    assert step(game, pilot, 1.0)[0].startswith("New orders: ")
    called = {order["id"] for order in game.given("clear_orders")} | {order[0] for order in game.given("land")}
    assert (BASE if where == "in the base" else 31) in called


@defect("autopilot.py:300-316", "if one of the units has burnt since the last look, the order to forget is refused for it and taken by all others. The next step finds nothing that waits: nobody is told that anything was "
                                "taken back, and the missiles count as on their way for as long as they would have been, which for twenty in each silo is a quarter of an hour. Until then their targets get no others")
def test_missiles_that_were_taken_back_do_not_count_although_a_submarine_has_just_burnt() -> None:
    game = Front()
    pilot = rules(game, spare=["t1", "c26", "c27", "e201"])
    step(game, pilot)
    assert aims(game) == [MOSCOW] * 7
    pilot.doctrine = pilot.doctrine.changed({"release": "hold"})
    game.time += 10.0
    pilot.board.refresh()
    game.burn(12)
    pilot.step()
    step(game, pilot, 1.0)
    assert waiting(game) == {}
    pilot.doctrine = pilot.doctrine.changed({"release": "at_once"})
    for _ in range(4):
        step(game, pilot, 10.0)
    assert aims(game) == [MOSCOW] * 5


@defect("autopilot.py:313-315, 767", "what was aimed at the places where silos probably stand counts for good, also when it was taken back and has never left. After hold and at_once the likeliest places of all are left out "
                                     "for the rest of the match, although `what may still be fired is planned anew`")
def test_a_place_was_not_fired_at_as_long_as_the_missile_has_not_left() -> None:
    def places() -> list[tuple[float, float]]:
        found = [(order["lon"], order["lat"]) for order in game.given("attack") if "lon" in order]
        game.orders.clear()
        return found

    game = Front()
    game.enemies.clear()
    game.people = dict.fromkeys(game.people, 100_000)           # So few that every missile goes where a silo may stand
    pilot = rules(game, habits=True, spare=["t1"])
    step(game, pilot)
    first = places()
    pilot.doctrine = pilot.doctrine.changed({"release": "hold"})
    assert step(game, pilot, 1.0) == ["New orders: 10 missiles that waited in 2 units taken back."]
    pilot.doctrine = pilot.doctrine.changed({"release": "at_once"})
    step(game, pilot, 20.0)
    assert len(first) == 10 and first[0] == (62.5, 61.4), "where one stands in six matches of ten"
    assert places() == first


# ---------------------------------------------------------------------------------------------------------------------
# The dead hand and those who have done us nothing


@pytest.mark.parametrize("by, counts", [(None, False), (2, True)], ids=["nobody knows by whom", "by t2"])
def test_a_hit_that_may_have_been_a_wreck_does_not_start_the_clock(by: int | None, counts: bool) -> None:
    """A hundred thousand dead in London in the middle of a nuclear war, and the game does not say whose weapon it was: a small part of the city, as when something is shot down above it. What was shot down
    nobody has seen, so it stays unknown. In a nuclear war others follow, and a false start costs everything."""
    game = Front()
    pilot = rules(game, release="hold", dead_hand="armed")
    step(game, pilot)
    game.happen("city_hit", id=100000, city="London", team=0, deaths=100_000, left=9_800_000, by=by)
    for _ in range(4):
        step(game, pilot, 2.0)
    assert pilot.dead_hand_at == (1900.0 + 300.0 if counts else None)


@defect("autopilot.py:371-376", "that all who have hit us are our allies by now is taken for not knowing who it was, and then it goes at everybody. t2 has hit us and joined us, t1 has never fired at us, and all 90 missiles "
                                "go at t1. The same when a missile of an ally went astray and nothing else has come down")
def test_whoever_has_done_us_nothing_is_left_alone_when_the_guilty_one_is_our_ally_by_now() -> None:
    game = Front()
    pilot = rules(game, release="hold", dead_hand="armed")
    step(game, pilot)
    game.hit(0, 5.0, by=2)
    step(game, pilot, 1.0)
    game.teams[1]["ally"] = True
    for _ in range(4):
        step(game, pilot, 101.0)
    assert not set(aims(game)) & RED


@defect("autopilot.py:381-386", "the ceasefire is ended in the game, but the board is not read again. The first salvo, which is that of the submarines, still knows of no enemy but the one who has done us least harm. `Everything "
                                "goes at t2 Blue, then t1 Red`, says the line above it")
def test_the_first_salvo_goes_at_who_killed_most_also_when_we_had_a_ceasefire_with_him() -> None:
    game = Front()
    game.units[-1]["nukes"] = 0
    game.teams[1]["we_ceasefire"] = True
    game.hit(1, 0.1, by=1)
    pilot, done = struck(game, by=2)
    assert "Everything goes at t2 Blue, then t1 Red." in done[0] and not game.teams[1]["we_ceasefire"]
    assert aims(game)[0] in BLUE


@defect("autopilot.py:606-613, 780-791", "carriers that listen for submarines keep their aircraft, also when everything is to be fired: with fleets=home two nuclear bombers on each of twelve carriers never start, neither for the "
                                         "dead hand, which says `Everything goes at t1 Red`, nor at the end")
def test_the_bombers_of_carriers_that_listen_take_part_when_everything_goes() -> None:
    game = Front()
    game.burn(*SILOS, *SUBS, BASE)
    game.fleet(4, -25.0, 35.0, "carrier")
    game.open = lambda lon, lat: True
    pilot = rules(game, habits=True, release="hold", dead_hand="armed", fleets="home")
    for _ in range(3):
        step(game, pilot, 21.0)
    assert game.units[-1]["state"] == "antisub", "it lies where the submarines of Africa come up to fire at Europe"
    game.hit(0, 5.0, by=1)
    for _ in range(5):
        step(game, pilot, 101.0)
    assert pilot.dead_hand_fired is not None and pilot.doctrine.first == ["t1"]
    assert set(aims(game)) & RED


# ---------------------------------------------------------------------------------------------------------------------
# Building


@pytest.mark.parametrize("who", ["the reflexes, just before DEFCON 3", "the rules"])
def test_no_room_for_one_more_silo_keeps_nobody_from_placing_the_rest(who: str) -> None:
    asked = []

    def suggest(kind: str, count: int = 1, near: Any = None) -> list[Spot]:
        asked.append(kind)
        assert len(asked) < 60, "it asks for ever"
        return [] if kind == "silo" else [Spot(lon=20.0 + 6 * index, lat=60.0) for index in range(count)]

    game = Front(defcon=4, time=700.0)
    game.units_left, game.soon = {"silo": 1, "radar": 2}, 20.0
    game.suggest_placement = suggest                            # type: ignore[attr-defined]
    game.place = lambda type, lon, lat: game.units.append({"id": 500 + len(game.units), "type": type, "lon": lon, "lat": lat, "state": "scan"}) or game.units_left.update({type: game.units_left[type] - 1})    # type: ignore[attr-defined]
    pilot = rules(game)
    if who == "the rules":
        for _ in range(8):
            step(game, pilot, 6.0)
    else:
        Reflexes(pilot.toolbox).run()
    assert game.units_left == {"silo": 1, "radar": 0}


# ---------------------------------------------------------------------------------------------------------------------
# Ships


@pytest.mark.parametrize("type, orders", [("battleship", {"fleets": "between"}), ("sub", {"submarines": "coasts"})], ids=["warships", "submarines"])
def test_a_fleet_that_sets_out_later_does_not_join_the_one_before_it(type: str, orders: dict[str, str]) -> None:
    """The first is where it should be when the second is placed. Warships stay together, but not so near that one missile sinks two fleets, and submarines share the enemies among themselves."""
    game = Front(defcon=5, time=200.0)
    game.burn(*SUBS)
    game.open = lambda lon, lat: True
    pilot = rules(game, **orders)
    for number in (4, 5):
        game.fleet(number, -30.0, 45.0, type)
        for _ in range(3):
            step(game, pilot, 6.0)
    goals = sent(game)
    apart = geo.distance(*goals[4], *goals[5])
    assert apart >= 4.0 and (type == "sub" or apart < 10.0)


@pytest.mark.parametrize("closed", [False, True], ids=["all can go there", "nobody can go to the likeliest place"])
def test_warships_near_home_wait_where_the_submarines_of_the_enemy_come_up(closed: bool) -> None:
    """Those of a computer player in Africa that fire at Europe. Every fleet gets waters of its own, the likeliest first."""
    first, second, *others = [(lon, lat) for lon, lat, _ in habits.WATERS["europe"]["africa"]]
    game = Front(defcon=4, time=600.0)
    game.burn(*SUBS)
    game.fleet(4, -30.0, 40.0, "carrier", "battleship")
    game.fleet(5, -35.0, 40.0, "carrier", "battleship")
    game.open = lambda lon, lat: not closed or geo.distance(lon, lat, *first) > 1.0
    pilot = rules(game, habits=True, fleets="home")
    for _ in range(4):
        step(game, pilot, 6.0)
    goals = set(sent(game).values())
    assert goals == {first, second} if not closed else second in goals and goals < {second, *others}


def test_carriers_that_listen_for_submarines_go_on_until_they_are_wanted_elsewhere() -> None:
    """Sonar takes four minutes to switch on, and a carrier that sends its bombers off does not listen any more."""
    game = Front(defcon=3, time=1000.0)
    game.burn(*SUBS, BASE)
    game.fleet(4, -30.0, 40.0, "carrier", "battleship")
    game.open = lambda lon, lat: True
    game.enemies = [{"id": 230, "type": "battleship", "team": 1, "lon": -20.0, "lat": 20.0, "visible": True}]
    pilot = rules(game, habits=True, fleets="home", bombers="ships")
    for _ in range(12):
        step(game, pilot, 10.0)
    assert game.units[-2]["state"] == "antisub" and aims(game) == []
    pilot.doctrine = pilot.doctrine.changed({"fleets": "between"})
    for _ in range(4):
        step(game, pilot, 10.0)
    assert game.units[-2]["state"] != "antisub"


@pytest.mark.parametrize("start, seen", [((-20.0, 60.0), 1.5), ((-60.0, 45.0), 0.4)], ids=["from the north", "from far away"])
def test_ships_at_the_coast_of_the_enemy_lie_where_their_radar_sees_his_silos(start: tuple[float, float], seen: float) -> None:
    """The radar of a carrier sees fifteen degrees. Within that there are places where so many silos stand on the average, in Africa or in Russia."""
    game = Front(defcon=4, time=600.0)
    game.burn(*SUBS)
    game.fleet(4, *start, "carrier")
    game.open = lambda lon, lat: not is_land(lon, lat)
    step(game, rules(game, habits=True, fleets="coasts"))
    goal = sent(game)[4]
    assert sum(chance for land in ("africa", "russia") for _, lon, lat, chance in habits.silos(land) if geo.distance(*goal, lon, lat) < 15.0) > seen


# ---------------------------------------------------------------------------------------------------------------------
# What the game refuses


def test_a_refusal_here_and_there_is_no_reason_to_fire_less() -> None:
    """After three in a row a magazine rests for a while, because silos that cannot fire had better defend. Three in the whole match are something else."""
    game = Front()
    pilot, fired = rules(game), []
    for refused in (True, False, True, False, True, False):
        game.refused = {("attack", id) for id in SUBS} if refused else set()
        step(game, pilot, 20.0)
        fired.append(guns(game) == SUBS)
        for unit in game.units:
            unit["queue"] = 0                                   # All have left, and there are others
    assert fired == [False, True, False, True, False, True]


def test_missiles_that_were_refused_are_not_on_their_way() -> None:
    """Twenty seconds later they go where they should have gone, and not at what would be left after them."""
    undisturbed, game = Front(), Front()
    step(undisturbed, rules(undisturbed))
    pilot = rules(game)
    game.refused = {("attack", id) for id in SUBS}
    step(game, pilot)
    assert aims(game) == []
    game.refused.clear()
    step(game, pilot, 20.0)
    assert aims(game) == aims(undisturbed)


# ---------------------------------------------------------------------------------------------------------------------
# What is said about it


@defect("autopilot.py:777", "what the game has refused is taken off the magazines all the same: of ten missiles five were ordered and five are still there, and the line says that none is left")
def test_missiles_that_the_game_has_refused_are_left() -> None:
    game = Front()
    game.refused = {("attack", 12)}
    assert step(game, rules(game)) == ["5 missiles (launch) ordered from 1 sub at 3 targets, 5 left."]


@pytest.mark.parametrize("gone", ["the airbase", "a ship of the enemy"])
@defect("autopilot.py:687-720, 656-671", "the lines about what was ordered are put together at the end, and a refusal on the way there loses them. The airbase burns while ten missiles of the submarines are being ordered, or "
                                         "one of the ships has just sunk that shall get a bomber: neither the notes of the seat nor its logbook have a word about what was fired, and the other ships get no bomber")
def test_what_was_ordered_is_told_although_something_has_burnt_meanwhile(gone: str) -> None:
    game, attack = Front(), Front.attack
    game.enemies += [{"id": 230 + number, "type": "battleship", "team": 2, "lon": 12.0 + number, "lat": 20.0, "visible": True} for number in range(3)]
    pilot = rules(game, bombers="strike") if gone == "the airbase" else rules(game, bombers="ships", release="hold")

    def attack_and_burn(id: int, **target: Any) -> None:
        attack(game, id, **target)
        if gone == "the airbase":
            game.burn(BASE)
        else:
            game.enemies = [enemy for enemy in game.enemies if enemy["id"] != 231]

    game.attack = attack_and_burn                               # type: ignore[method-assign]
    done = step(game, pilot)
    ordered = aims(game)
    assert len(ordered) == 10 if gone == "the airbase" else ordered[0] == 230
    assert ("10 missiles (launch) ordered from 2 subs" if gone == "the airbase" else "Bombers to e230 battleship") in " ".join(done)


@defect("autopilot.py:148-161", "what the game has said is told as what was done. When there is no room for the last silo, nothing is placed, and the line reads `DEFCON 3 is near, placed what was left: Refused: There is no legal "
                                "spot left.`, five times over")
def test_nothing_is_said_to_be_placed_for_which_there_was_no_room() -> None:
    game = Front(defcon=4, time=700.0)
    game.units_left, game.soon = {"silo": 1}, 20.0
    asked: list[str] = []

    def suggest(kind: str, *_: Any) -> list[Spot]:
        asked.append(kind)
        assert len(asked) < 60, "it asks for ever"
        return []

    game.suggest_placement = suggest                            # type: ignore[attr-defined]
    board = Board(game)                                         # type: ignore[arg-type]
    board.refresh()
    said = " ".join(Reflexes(Toolbox(board, confirm_for=0.0)).run())
    assert game.given("place") == [] and "There is no legal spot left." in said
    assert "placed what was left" not in said


# ---------------------------------------------------------------------------------------------------------------------
# At whom


def test_bombers_are_sent_at_ships_that_we_see_from_the_nearest_base_that_has_one_left() -> None:
    game = Front(defcon=2, time=1300.0)
    game.units[-1]["bombers"] = 1
    game.units.append(game.units[-1] | {"id": 22, "lon": 0.0, "lat": 50.0, "bombers": 3})
    game.enemies = [{"id": 230 + number, "type": "battleship", "team": 2, "lon": 12.0 + number, "lat": 30.0, "visible": number != 3} for number in range(4)]      # The last one was there minutes ago
    step(game, rules(game, bombers="ships"))
    assert sorted((order["id"], order["target"]) for order in game.given("attack")) == [(BASE, 230), (22, 231), (22, 232)]


@pytest.mark.parametrize("orders", [{"bombers": "ships"}, {"fighters": "guard"}], ids=["ships", "bombers"])
@pytest.mark.parametrize("how", ["spare", "ceasefire"])
@defect("autopilot.py:641-671", "nobody asks whose the ships and the bombers are. A commander who spares t2 (`Do not fire at: t2 Blue`), or has a ceasefire with him, sinks his ships and shoots down his aircraft, and "
                                "the game takes that for the end of the ceasefire: `You have a cease fire with this team. Your order breaks it`")
def test_nothing_is_sent_at_ships_and_aircraft_of_whoever_is_spared(orders: dict[str, str], how: str) -> None:
    game = Front(defcon=2, time=1300.0)
    game.enemies = [{"id": 230, "type": "carrier", "team": 2, "lon": 12.0, "lat": 20.0, "visible": True}, {"id": 240, "type": "bomber", "team": 2, "lon": 12.0, "lat": 60.0, "visible": True}]
    step(game, rules(game, **orders))
    assert aims(game), "without that they are"
    game.teams[1]["we_ceasefire"] = how == "ceasefire"
    game.units[-1] |= {"queue": 0, "state": "fighters"}
    step(game, rules(game, spare=["t2"] if how == "spare" else [], **orders))
    assert aims(game) == []


@defect("autopilot.py:826-832, 699", "a hit on a radar station is worth less than what counts as enough from the beginning. So its place in `first` never counts: the submarines do not fire at it at all, and the silos only when "
                                     "everything else has had its share. `Teams (t1), cities (c31) or buildings (e210) to hit before all others`, says the order")
def test_a_radar_station_that_is_named_first_is_hit_first() -> None:
    game = Front()
    game.enemies.append({"id": 203, "type": "radar", "team": 2, "lon": 60.0, "lat": 62.0, "visible": True})
    step(game, rules(game, first=["e203"], silos="all_out"))
    assert aims(game)[0] == 203


def test_bombers_carry_their_missiles_to_the_largest_cities() -> None:
    game = Front()
    game.burn(*SUBS)
    game.enemies.clear()
    step(game, rules(game, bombers="strike"))
    assert set(aims(game)) == {MOSCOW, CAIRO, PETERSBURG, LAGOS}, "and not to Omsk and Durban, where a tenth as many live"


@pytest.mark.parametrize("lon, lat, hit", [(2.3, 49.2, False), (45.0, 50.0, True)], ids=["beside Paris", "far away"])
def test_nothing_is_fired_at_a_silo_beside_a_city_of_ours(lon: float, lat: float, hit: bool) -> None:
    """A hit there would kill five million of our own people."""
    game = Front()
    game.enemies.append({"id": 203, "type": "silo", "team": 2, "lon": lon, "lat": lat, "visible": True, "state": "defend"})
    step(game, rules(game, silos="all_out"))
    assert (203 in aims(game)) is hit


def test_silos_first_does_not_mean_silos_for_ever() -> None:
    """Five hits destroy one. After that the cities get what is left."""
    game = Front()
    step(game, rules(game, aim="silos", silos="all_out"))
    found = aims(game)
    assert found[0] in {SILO_OF_BLUE, SILO_OF_RED} and found.count(SILO_OF_BLUE) <= 7 and found.count(SILO_OF_RED) <= 7 and found.count(MOSCOW) > 5


def blind(game: Front) -> set[tuple[float, float]]:
    """The places at which missiles were ordered although nobody has seen a silo there."""
    return {(order["lon"], order["lat"]) for order in game.given("attack") if "lon" in order}


def test_where_a_silo_was_destroyed_nobody_looks_for_another() -> None:
    game = Front()
    game.people = dict.fromkeys(game.people, 100_000)           # So few that every missile goes where a silo may stand
    game.enemies = [{"id": 203, "type": "silo", "team": 2, "lon": 62.5, "lat": 61.4, "visible": True, "state": "defend"}]
    pilot = rules(game, habits=True, release="hold", spare=["t1"])
    step(game, pilot)
    game.enemies.clear()
    pilot.doctrine = pilot.doctrine.changed({"release": "at_once"})
    step(game, pilot, 20.0)
    assert blind(game) and all(geo.distance(62.5, 61.4, *place) > 6.0 for place in blind(game))


def test_an_enemy_with_three_territories_has_more_than_the_six_silos_that_we_know() -> None:
    game = Front()
    game.people = dict.fromkeys(game.people, 100_000)
    game.teams[1]["territories"] = ["russia", "south_asia", "south_america"]
    game.enemies = [{"id": 203 + number, "type": "silo", "team": 2, "lon": 40.0 + 8 * number, "lat": 55.0, "visible": True, "state": "defend"} for number in range(6)]
    step(game, rules(game, habits=True, spare=["t1"], silos="all_out"))
    assert blind(game) & {(lon, lat) for _, lon, lat, _ in habits.silos("south_asia")}


@pytest.mark.parametrize("firing, fires", [(1, False), (2, True)])
def test_after_their_silos_waits_until_half_of_them_fire(firing: int, fires: bool) -> None:
    """Of four, one is not enough: the three others would shoot down what we send."""
    game = Front()
    game.enemies = [{"id": 400 + number, "type": "silo", "team": 2, "lon": 40.0 + 6 * number, "lat": 55.0, "visible": True, "state": "launch" if number < firing else "defend"} for number in range(4)]
    step(game, rules(game, release="after_their_silos"))
    assert bool(aims(game)) is fires


@pytest.mark.parametrize("how", ["spare", "ceasefire"])
@defect("autopilot.py:736-738", "the silos of everybody count, also of those at whom we do not fire. t1 is spared or has a ceasefire, and all his silos fire: that is half of all that we know, so our missiles go at t2, whose silos "
                                "all defend. `after_their_silos` is there to prevent just that")
def test_only_the_silos_of_those_at_whom_we_fire_count(how: str) -> None:
    game = Front()
    game.enemies = [{"id": 300 + number, "type": "silo", "team": 1, "lon": 10.0 + 6 * number, "lat": 5.0, "visible": True, "state": "launch"} for number in range(4)]
    game.enemies += [{"id": 400 + number, "type": "silo", "team": 2, "lon": 40.0 + 6 * number, "lat": 55.0, "visible": True, "state": "defend"} for number in range(4)]
    game.teams[0]["we_ceasefire"] = how == "ceasefire"
    step(game, rules(game, release="after_their_silos", spare=["t1"] if how == "spare" else []))
    assert aims(game) == []


@defect("autopilot.py:656-671", "that a ship has its bomber is known by the time at which it got it, which is compared with the time now, and every order takes the game a moment. In a real match that is another time after the first "
                                "one, so each ship gets a bomber from every base in reach, and six are the most: with three bases four ships get 1, 2, 1 and 2")
def test_every_ship_gets_one_bomber_also_when_orders_take_their_time() -> None:
    game = Front(defcon=2, time=1300.0)
    game.lasts = 1.0
    game.units += [game.units[-1] | {"id": 22 + number, "lon": 18.0 + 6 * number} for number in range(2)]
    game.enemies = [{"id": 230 + number, "type": "battleship", "team": 2, "lon": 12.0 + 3 * number, "lat": 20.0, "visible": True} for number in range(4)]
    step(game, rules(game, bombers="ships"))
    assert sorted(aims(game)) == [230, 231, 232, 233]


@defect("autopilot.py:780-791, 833-836", "at what bombers were sent is noted nowhere, and a missile of theirs is seen when it leaves the bomber, four minutes later at the earliest. Until then every minute sends the next ones at the "
                                         "same four targets. Of sixteen each gets four, the last of which kill a few hundred thousand, and the two other cities with their five million people none")
def test_bombers_do_not_follow_each_other_to_the_same_cities() -> None:
    game = Front()
    game.burn(*SUBS)
    game.enemies.clear()
    game.units += [game.units[-1] | {"id": 22 + number, "lon": 14.0 + 6 * number, "lat": 44.0} for number in range(3)]
    pilot = rules(game, bombers="strike")
    for _ in range(16):
        step(game, pilot, 20.0)
    found = aims(game)
    assert len(found) == 16 and set(found) >= {MOSCOW, CAIRO, PETERSBURG, LAGOS}
    assert {OMSK, DURBAN} <= set(found)


# ---------------------------------------------------------------------------------------------------------------------
# Aircraft in the air


@defect("autopilot.py:108-113, 130-143", "for an aircraft that turns home the game gives its base as its goal. The reflexes take that for a new errand, and as the fuel does not last for the way there and on to another base, for one "
                                         "that somebody means one way: it is never sent elsewhere when the base is full. That happens to all that they have seen before it turned round, which is every one. "
                                         "test_fighters_do_not_crash_beside_a_full_airbase leaves the goal out")
def test_a_fighter_that_comes_home_to_a_full_airbase_is_sent_to_a_carrier_nearby() -> None:
    game = Front(defcon=3, time=1000.0)
    game.units[-1]["fighters"] = 10
    game.units.append({"id": 22, "type": "carrier", "lon": 12.0, "lat": 58.0, "state": "fighters", "fighters": 1, "bombers": 0, "queue": 0})
    fighter = {"id": 31, "type": "fighter", "lon": 12.0, "lat": 66.0, "fuel": 27.0, "state": "attack", "destination": {"lon": 12.0, "lat": 70.0}, "landing": None}
    game.units.append(fighter)
    board = Board(game)                                         # type: ignore[arg-type]
    reflexes = Reflexes(Toolbox(board, confirm_for=0.0))
    for lat, fuel, home in ((66.0, 27.0, None), (70.0, 23.0, BASE), (67.0, 20.0, BASE), (64.0, 17.0, BASE)):       # 22 degrees to the airbase, and 12 to the carrier, when it turns round
        fighter |= {"lat": lat, "fuel": fuel, "landing": home} | ({"destination": {"lon": 12.0, "lat": 48.0}} if home else {})
        board.refresh()
        reflexes.run()
    assert game.given("land")[-1:] == [{0: 31, 1: 22}]


# ---------------------------------------------------------------------------------------------------------------------
# The match from its beginning once more


@defect("cockpit.py:195-215", "a match that is played again from its beginning, which the game does when it was out of sync, is a new one for the seat. The rules are made anew and find the hits on our land in it once more, but "
                              "not the words of the commander. When the match has caught up the dead hand strikes at once, thirty seconds after he has spoken: `nothing heard from the commander in this match`")
def test_the_last_word_of_the_commander_outlives_a_match_that_is_played_again() -> None:
    game = Front()
    cockpit = commanded(game, release="hold", dead_hand="armed")
    game.hit(0, 5.0, by=2)
    for _ in range(3):
        game.time += 90.0
        cockpit.tick()
    cockpit.heard()
    now, defcon, before = game.time, game.defcon, copy.deepcopy(game.happened)
    game.time, game.defcon = 0.0, 5
    cockpit.tick()
    game.time, game.defcon = now, defcon
    for event in before:                                        # All of it is told once more, under new numbers
        event.seq = len(game.happened) + 1
        game.happened.append(event)
    for _ in range(4):
        game.time += 10.0
        cockpit.tick()
    assert cockpit.autopilot.doctrine.dead_hand == "armed"
    assert cockpit.autopilot.dead_hand_at == now + 300.0
