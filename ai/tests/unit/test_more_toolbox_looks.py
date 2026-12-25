"""What all tools share, in a small match made by hand: how orders go out and what comes back, whom a refusal is about, who is spared, which orders wait,
and what a unit can do."""

from __future__ import annotations

import re
from typing import Any, Callable

import pytest

from defcon_ai import geo, toolbox
from defcon_ai.autopilot import Autopilot
from defcon_ai.board import Board
from defcon_ai.doctrine import Doctrine
from defcon_ai.errors import ApiError, DefconError
from defcon_ai.models import State, Status, Target, UnitDetails
from defcon_ai.toolbox import Toolbox
from defcon_ai.tooling import tools_of
from defcon_testkit import defect
from defcon_testkit.world import Clock

from .small_game import SmallGame

# What units can do, as the game tells it (docs/AGENT_API_OBSERVED.md, section 9)
STATES: dict[str, list[dict[str, Any]]] = {
    "silo": [{"name": "launch", "left": 20, "range": 180, "prepare": 35, "reload": 30, "defcon": 1}, {"name": "defend", "range": 30, "prepare": 340, "reload": 60},
             {"name": "doomsday", "left": 10, "range": 180, "prepare": 1, "reload": 1}],
    "sub": [{"name": "passive", "range": 5, "prepare": 240, "reload": 20, "defcon": 3}, {"name": "active", "range": 8, "prepare": 20, "reload": 15, "defcon": 3},
            {"name": "launch", "left": 5, "range": 180, "prepare": 20, "reload": 10, "defcon": 1}, {"name": "mirv", "left": 10, "range": 180, "prepare": 10, "reload": 10}],
    "airbase": [{"name": "fighters", "left": 5, "range": 65, "prepare": 18, "reload": 20, "defcon": 3},
                {"name": "bombers", "left": 4, "range": 140, "prepare": 120, "reload": 120, "defcon": 3}],
    "battleship": [{"name": "attack", "range": 10, "prepare": 60, "reload": 20, "defcon": 3}],
}
GONE = "There is no unit {}. Your units are in 'units' in state. It may have been destroyed or have landed."


class Front(SmallGame):
    """The small match with a game that takes its time: orders show one after the other, each `late` seconds after the one before, as they do over a network.
    A change of state costs a unit the orders that wait, as on the engine."""

    def __init__(self, late: float = 0.0, **moment: Any) -> None:
        super().__init__(**moment)
        self.clock, self.late = Clock(), late
        self.due: list[tuple[float, Callable[[], None]]] = []           # What the game has taken and does not show yet
        self.lost: set[int] = set()                                     # Units that are destroyed while the next order is on its way
        self.deaf: set[int] = set()                                     # Units that take an order and do not change
        self.silent = 0                                                 # So many orders at the end of a batch get no answer
        self.refusals: dict[int, str] = {}                              # Target: what the game says to a shot at it
        self.warning = ""                                               # What it says to a shot that it takes
        self.listed: list[dict[str, Any]] = []                          # What units can attack, the best first
        self.wishes = {"0": 20.0}                                       # The speed that every human asks for

    def _soon(self, change: Callable[[], None]) -> None:
        self.due.append((max(self.clock.now, self.due[-1][0] if self.due else 0.0) + self.late, change))

    def _catch_up(self) -> None:
        while self.due and self.due[0][0] <= self.clock.now:
            self.due.pop(0)[1]()

    def _unit(self, id: int) -> dict[str, Any]:
        self.units = [unit for unit in self.units if unit["id"] not in self.lost]
        unit = next((unit for unit in self.units if unit["id"] == id), None)
        if unit is None:
            raise ApiError(GONE.format(id), "no_such_unit")
        return unit

    def status(self) -> Status:
        self._catch_up()
        self.speed = min(self.wishes.values())
        status = super().status()
        status.speed_requests = dict(self.wishes)
        return status

    def state(self, *sections: str) -> State:
        self._catch_up()
        return super().state(*sections)

    def unit(self, id: int) -> UnitDetails:
        unit = self._unit(id)
        states = [{**state, "left": state.get("left", -1) - (unit["queue"] if unit["state"] == state["name"] in ("doomsday", "mirv") else 0)} for state in STATES[unit["type"]]]
        return UnitDetails.read({**unit, "states": states})

    def targets(self, id: int, state: str | None = None, limit: int | None = None) -> list[Target]:
        return [Target.read(target) for target in self.listed[:limit]]

    def measure(self, *_: Any) -> dict[str, Any]:
        return {}

    def set_state(self, id: int, state: str) -> None:
        unit = self._unit(id)
        self.orders.append(("set_state", {"id": id, "state": state}))
        if id not in self.deaf:
            self._soon(lambda: unit.update(state=state, queue=0))

    def attack(self, id: int, **target: Any) -> dict[str, Any]:         # type: ignore[override]
        unit = self._unit(id)
        if target.get("target") in self.refusals:
            raise ApiError(self.refusals[target["target"]], "invalid_target")
        self.orders.append(("attack", {"id": id, **target}))
        self._soon(lambda: unit.update(queue=unit["queue"] + 1))
        return {"warning": self.warning} if self.warning else {}

    def clear_orders(self, id: int) -> None:
        unit = self._unit(id)
        self.orders.append(("clear_orders", {"id": id}))
        self._soon(lambda: unit.update(queue=0))

    def set_speed(self, speed: int) -> None:
        self._soon(lambda: self.wishes.update({"0": float(speed)}))

    def request(self, method: str, parameters: dict[str, Any] | None = None) -> Any:
        orders = (parameters or {}).get("orders", [])
        assert len(orders) <= 200, "the game takes no more at once, and then it carries out none of them"
        heard = len(orders) - self.silent if method == "batch" else 0
        return super().request(method, {"orders": orders[:heard]} if method == "batch" else parameters)


Sit = Callable[..., Toolbox]


@pytest.fixture(autouse=True)
def _usual_speeds(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every match sets them anew. These are the ones of the usual match."""
    for name, speed in (("NUKE_SPEED", 0.20), ("SHIP_SPEED", 0.03), ("SUB_SPEED", 0.02), ("BOMBER_SPEED", 0.05), ("FIGHTER_SPEED", 0.10)):
        monkeypatch.setattr(geo, name, speed)


@pytest.fixture
def sit(monkeypatch: pytest.MonkeyPatch) -> Sit:
    """The tools in such a match, with the patience that they have by themselves. Nobody waits for real."""

    def at(game: Front) -> Toolbox:
        monkeypatch.setattr(toolbox, "time", game.clock)
        board = Board(game)                                             # type: ignore[arg-type]
        board.refresh()
        return Toolbox(board)

    return at


def said(tools: Toolbox, tool: str, **arguments: Any) -> str:
    """What a language model reads when it calls a tool, whether that worked or not."""
    try:
        return tools_of(tools, [tool])[0].call(arguments).text
    except DefconError as error:
        return error.message


# ---------------------------------------------------------------------------------------------------------------------
# Orders and their answers


def test_every_answer_stays_with_its_order_however_many_there_are(sit: Sit) -> None:
    """They go out in batches of a hundred. Three units in three of them are destroyed before their order arrives."""
    game = Front()
    game.units = [{"id": id, "type": "silo", "lon": 5.0, "lat": 50.0, "state": "launch", "nukes": 20, "queue": 3} for id in range(1, 231)]
    tools = sit(game)
    game.lost = {7, 120, 230}
    text = said(tools, "order", units=["all silos"], action="cancel")
    assert text == "227 units forgot their waiting orders. Refused for u7, u120, u230: There is no unit 7. It may have been destroyed or have landed."
    assert [order["id"] for order in game.given("clear_orders")] == [id for id in range(1, 231) if id not in game.lost]


def test_an_order_to_which_the_game_says_nothing_is_not_told_as_carried_out(sit: Sit) -> None:
    game = Front()
    game.silent = 1
    tools = sit(game)
    text = said(tools, "order", units=["u1", "u2", "u3"], action="cancel")
    assert text.startswith("2 units forgot their waiting orders. ") and "The game gave no answer to this order." in text
    text = said(tools, "strike", targets=["Moscow"], missiles_each=4, units=["u1"], weapons="silos")
    assert text.startswith("3 missiles ordered from u1: c25 Moscow 3 ") and "The game gave no answer to this order." in text


def test_who_is_in_the_state_already_keeps_the_orders_that_wait(sit: Sit) -> None:
    """With a change of its state a unit forgets what it was told to fire at, and the game does not say so."""
    game = Front()
    game.units[0].update(state="launch", queue=3)
    tools = sit(game)
    text = said(tools, "order", units=["u1", "u2"], action="set_state", state="launch")
    assert text == "In state launch: u1, u2 ready." and game.given("set_state") == [{"id": 2, "state": "launch"}]
    text = said(tools, "order", units=["u1", "u2"], action="set_state", state="defend")
    assert text == "In state defend: u1, u2 ready. With its state a unit loses the orders that wait: u1 3."


def test_a_slow_game_is_waited_for_until_all_have_switched(sit: Sit) -> None:
    """In a match on another computer the last of four silos shows its new state after more than two seconds. Who goes on without it gives it nothing to fire."""
    game = Front(late=0.6)
    assert said(sit(game), "order", units=["all silos"], action="set_state", state="launch") == "In state launch: u1, u2, u3, u4 ready."

    game = Front()
    game.deaf = {3}
    text = said(sit(game), "order", units=["all silos"], action="set_state", state="launch")
    assert text.startswith("In state launch: u1, u2, u4 ready. ") and "the game has not confirmed the new state yet" in text


@pytest.mark.parametrize("state, other", [("launch", "mirv"), ("mirv", "launch")])
def test_what_it_costs_that_submarines_come_up_is_told_once(sit: Sit, state: str, other: str) -> None:
    game = Front()
    tools = sit(game)
    assert "u11, u12 came up: radar can see them now, and f1 has stopped." in said(tools, "order", units=["all subs"], action="set_state", state=state)
    assert "came up" not in said(tools, "order", units=["all subs"], action="set_state", state=other), "they are up already"


def test_what_the_game_warns_of_is_passed_on(sit: Sit) -> None:
    """It takes the order, so nobody would hear of it otherwise. Three missiles are no reason to say it three times."""
    game = Front()
    game.warning = "You have a cease fire with this team. Your order breaks it."
    assert said(sit(game), "strike", targets=["Cairo"], missiles_each=3, weapons="subs").count(game.warning) == 1


def test_two_strikes_in_a_row_never_give_a_missile_away_twice(sit: Sit) -> None:
    """The game shows an order a moment after it has taken it. Until then a silo seems to have all that it was told to fire."""
    game = Front(late=0.05)
    tools = sit(game)
    assert said(tools, "strike", targets=["Moscow", "Cairo"], missiles_each=7, units=["u1"], weapons="silos").startswith("14 missiles ordered from u1: ")
    text = said(tools, "strike", targets=["Lagos"], missiles_each=10, units=["u1"], weapons="silos")
    assert text.startswith("6 missiles ordered from u1: ") and "For 4 of them no more missiles were free" in text
    assert len(game.missiles()) == 20, "a silo has no more"


def test_what_waits_is_what_was_ordered_last_and_what_the_game_has_taken(sit: Sit) -> None:
    game = Front()
    game.refusals = {100027: "Nobody is left there."}
    tools = sit(game)
    said(tools, "strike", targets=["Moscow*3"], units=["u1"], weapons="silos")
    said(tools, "strike", targets=["Saint Petersburg*2"], units=["u1"], weapons="silos")
    assert "Nobody is left there." in said(tools, "strike", targets=["Omsk*1"], units=["u1"], weapons="silos")
    assert "\n  5 orders waiting: c25 Moscow 3, c26 Saint Petersburg 2\n" in said(tools, "options", unit="u1")
    game.units[0]["queue"] = 3                                          # Two are on their way
    assert "\n  3 orders waiting: c25 Moscow 1, c26 Saint Petersburg 2\n" in said(tools, "options", unit="u1")


def test_where_a_ship_was_seen_last_is_told_as_the_tools_take_it(sit: Sit) -> None:
    """The game speaks of a method `move` and of lon and lat. A model has a tool that takes "longitude,latitude"."""
    game = Front()
    game.units.append({"id": 31, "type": "battleship", "lon": 20.0, "lat": 58.0, "state": "attack", "queue": 0, "fleet": 1})
    game.enemies.append({"id": 210, "type": "carrier", "team": 1, "lon": 36.1, "lat": -12.5, "visible": False})
    game.refusals = {210: "It is out of sight. Use move to look for it at lon 36.1, lat -12.5."}
    assert 'Send ships or aircraft to "36.1,-12.5" to look for it.' in said(sit(game), "order", units=["u31"], action="attack", target="e210")


# ---------------------------------------------------------------------------------------------------------------------
# Who is spared


@pytest.mark.parametrize("place, farther, ours", [("0,53.9", "0,54.1", "London, a city of yours"), ("14,51.9", "14,52.1", "your own silo u4"),
                                                  ("31,31.9", "31,32.1", "Cairo, a city of yours or of your ally")])
def test_no_missile_comes_down_beside_what_is_ours_or_our_allys(sit: Sit, place: str, farther: str, ours: str) -> None:
    """Measured on the engine (ENGINE_NOTES.md): 1.92 degrees beside a silo a missile hurts it as much as a direct hit, at 2.01 it does nothing."""
    game = Front()
    game.teams[0]["ally"] = True                                        # Red, who holds Africa
    tools = sit(game)
    assert f" is beside {ours}" in said(tools, "strike", targets=[place]) and not game.orders
    assert said(tools, "strike", targets=[farther]).startswith("1 missile ordered from ") and len(game.given("attack")) == 1


# ---------------------------------------------------------------------------------------------------------------------
# What one unit can do


@pytest.mark.parametrize("arc, told, seconds", [(8.0, 65, 260), (20.0, 158, 304), (30.0, 296, 382)])
def test_a_bomber_does_not_hit_anything_in_its_first_four_minutes(sit: Sit, arc: float, told: float, seconds: float) -> None:
    """Measured on the engine, from the start to the hit. The game itself tells less, because it forgets that the missile has to be armed."""
    game = Front()
    north = {"lon": 12.0, "lat": 48.0 + arc, "team": 2, "distance": arc, "odds": 99, "flight_time": told}           # Of our airbase
    game.listed = [{"id": 201, "type": "silo", **north}, {"id": 100025, "type": "city", "name": "Moscow", "population": 31_600_000, **north}]
    text = said(sit(game), "options", unit="airbase", state="bombers")
    times = [float(time) for time in re.findall(rf"of t2: {arc:.0f} degrees, (\d+) s", text)]
    assert len(times) == 2 and times == pytest.approx([seconds] * 2, abs=15.0)


def test_who_holds_the_match_up_is_named(sit: Sit) -> None:
    """The match runs at the slowest speed that anybody asks for. Computer players ask for none."""
    game = Front(humans=True)
    game.wishes = {"0": 5.0, "1": 10.0, "2": 20.0}
    tools = sit(game)
    assert said(tools, "set_speed", speed=20) == "You asked for 20x. The match runs at 10x. Red wants 10x."
    assert said(tools, "set_speed", speed=5) == "You asked for 5x. The match runs at 5x."


# ---------------------------------------------------------------------------------------------------------------------
# Defects


@defect("toolbox.py:235-237, 311, 351", "units count as ordered by hand although their order was refused, and the rules leave them alone for ten minutes. A commander who asks"
                                        " for state launch a minute too early keeps all his silos and submarines out of the first nine minutes of the nuclear war")
def test_an_order_that_was_refused_takes_nobody_away_from_the_rules(sit: Sit) -> None:
    def opening(too_early: bool) -> set[int]:
        """Who fires when DEFCON 1 begins."""
        game = Front(defcon=2, time=1740.0)
        tools = sit(game)
        pilot = Autopilot(tools, seed=1, doctrine=Doctrine(fighters="stay", bombers="stay"))
        pilot.step()
        if too_early:
            text = said(tools, "order", units=["all silos", "all subs"], action="set_state", state="launch")
            assert text == "Refused for u1, u2, u3, u4, u11, u12: No nuclear weapons before DEFCON 1, and it is DEFCON 2." and not game.orders
        game.time, game.defcon, game.soon = 1800.0, 1, None
        tools.board.refresh()
        pilot.step()
        return {order["id"] for order in game.missiles()}

    assert opening(too_early=False) >= {11, 12}, "both submarines"
    assert opening(too_early=True) == opening(too_early=False)


@defect("toolbox.py:107-110", "whom a refusal is about is only told when it is about several. Where the reason does not name the unit either, nobody knows which one it is: "
                              "here a fighter that will fall into the sea, in the same way a fleet that stays where it is, or a silo that does not switch")
def test_a_single_unit_that_is_refused_is_named_as_well(sit: Sit) -> None:
    game = Front()
    game.units[-1]["fighters"] = 8                                      # An airbase has room for ten
    game.units += [{"id": id, "type": "fighter", "lon": 12.0, "lat": 48.0 + id - 40, "state": "attack", "fuel": 20.0, "queue": 0} for id in (41, 42, 43)]
    text = said(sit(game), "order", units=["all fighters"], action="land")
    assert text.startswith("u41 lands at u21; u42 lands at u21. Refused") and "there is no airbase or carrier with room" in text
    assert "u43" in text


@defect("toolbox.py:354-356", "what waits is looked up among the orders that were given with these tools. The rules give theirs to the game directly (autopilot.py:712), so "
                              "that afterwards old targets are told for the new orders, and a strike takes warheads for granted that nobody has ordered")
def test_what_the_rules_have_ordered_is_not_told_with_the_targets_of_an_earlier_strike(sit: Sit) -> None:
    game = Front()
    tools = sit(game)
    said(tools, "strike", targets=["Cairo*4"], units=["u1"], weapons="silos")
    assert "\n  4 orders waiting: c66 Cairo 4\n" in said(tools, "options", unit="u1")
    game.units[0].update(queue=0, nukes=16)                             # They have flown, and the rules may have the silo again
    game.time += 700.0
    game.orders.clear()
    tools.board.refresh()
    Autopilot(tools, seed=1, doctrine=Doctrine(fighters="stay", bombers="stay", silos="all_out", spare=["t1"])).step()
    aims = {order["target"] for order in game.missiles() if order["id"] == 1}
    assert aims and 100066 not in aims, "the rules spare all of Africa"
    waiting = re.search(r"\n  \d+ orders waiting(.*)\n", said(tools, "options", unit="u1"))
    assert waiting is not None
    assert "Cairo" not in waiting[1]


@defect("toolbox.py:1033-1037", "`cancel` does not wait until the game shows it, as the other orders do. Whoever cancels and strikes in one message hears that there are no "
                                "missiles left, because the orders that were just taken back still claim them all")
def test_orders_that_were_taken_back_are_gone_when_the_tool_says_so(sit: Sit) -> None:
    """What an order changes shows 0.1 to 0.2 seconds later (docs/AGENT_API_OBSERVED.md, section 7)."""
    game = Front(late=0.15)
    game.units[0].update(state="launch", queue=20)
    tools = sit(game)
    assert said(tools, "order", units=["u1"], action="cancel") == "1 unit forgot its waiting orders."
    assert said(tools, "strike", targets=["Moscow"], missiles_each=5, units=["u1"], weapons="silos").startswith("5 missiles ordered from u1: ")


@defect("toolbox.py:456-458", "that teams are left out because of a ceasefire is only told while there are other targets. Who has one with everybody reads `No targets in "
                              "state launch.` and not why, although every city of the world is within his reach")
def test_no_targets_because_of_a_ceasefire_are_explained(sit: Sit) -> None:
    game = Front()
    for team in game.teams:
        team["we_ceasefire"] = True                                     # The game leaves them out of its list
    text = said(sit(game), "options", unit="silo", state="launch")
    assert "No targets in state launch" in text
    assert "ceasefire" in text


@defect("toolbox.py:244-250", "only cities and buildings are asked about. A missile at a bare position where our own fleet lies is fired without a word, although `one missile"
                              " hits all ships and buildings within 2 degrees` (texts/rules.md)")
def test_a_missile_at_a_place_where_our_own_fleet_lies_is_not_fired_in_silence(sit: Sit) -> None:
    game = Front()
    text = said(sit(game), "strike", targets=["20,57"], weapons="silos")
    assert "57N 20E" in text
    assert "f1" in text or "u11" in text, "two submarines lie one degree north of there"


@defect("toolbox.py:1485-1487", "the speed is looked at once, 0.2 s after it was asked for, and not until the game shows it, as with every other order. In a match on another "
                                "computer the server answers later than that: the model reads that the match runs at 5x, and nobody is named who wants it so")
def test_a_new_speed_is_told_as_soon_as_it_is_there(sit: Sit) -> None:
    game = Front(late=0.4, humans=True)
    game.wishes = {"0": 5.0, "1": 20.0, "2": 20.0}
    text = said(sit(game), "set_speed", speed=20)
    game.clock.sleep(0.2)
    assert game.status().speed == 20
    assert text == "You asked for 20x. The match runs at 20x."


@defect("gunnery.py:151-163, toolbox.py:455, 780", "MIRVs are not aimed where a warhead would hit somebody with whom we have a ceasefire. If that leaves no target at all, as "
                                                   "for every strike with a number of `missiles` at the team of the ceasefire, `max` fails: the model hears of a ValueError "
                                                   "and of a mistake in defcon-mcp. It is the very call that `options` advises", raises=ValueError, at='weapons="mirv"')
def test_a_strike_that_breaks_a_ceasefire_is_carried_out_or_refused_in_words(sit: Sit) -> None:
    for truce in (False, True):
        game = Front()
        game.teams[0]["we_ceasefire"] = truce
        text = said(sit(game), "strike", targets=["t1"], weapons="mirv", missiles=10)
        assert re.match(r"\d+ MIRVs ordered from u11, ", text) or truce and "ceasefire" in text
