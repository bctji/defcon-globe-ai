"""Strikes once more, in a war made by hand where every distance and every number of people is known: how many missiles come down where, who fires them and who goes on
defending, and whether what the answer says is what was ordered."""

from __future__ import annotations

import copy
from collections import Counter
from typing import Any, Sequence

import pytest

from defcon_ai import geo
from defcon_ai.board import Board, ref
from defcon_ai.errors import ApiError
from defcon_ai.models import City, Enemy, Fleet, Me, Missile, State, Status, Team, Unit, UnitDetails, UnitState
from defcon_ai.toolbox import Toolbox
from defcon_ai.tooling import ToolFailure, tools_of
from defcon_testkit import defect

RED, BLUE = 1, 2
STATES = {      # Seconds to switch, seconds from one shot to the next, and the reach in degrees: docs/AGENT_API_OBSERVED.md, section 9
    "silo": {"defend": (340, 60, 30), "launch": (35, 30, 180), "doomsday": (1, 1, 180)},
    "sub": {"passive": (240, 20, 5), "launch": (20, 10, 180), "mirv": (10, 10, 180)},
    "airbase": {"fighters": (18, 20, 65), "bombers": (120, 120, 140)},
    "bomber": {"naval": (60, 30, 20), "launch": (240, 120, 25)},
}
SECOND = {"silo": "doomsday", "sub": "mirv"}        # The states that fire what `nukes` does not count


class War:
    """A moment of a war in which nothing moves. Orders are taken as the game takes them: each claims a missile, nobody gets more of them than he has missiles, and whoever
    changes his state forgets those that wait. The enemy, Red unless a test says otherwise, has cities on the equator, six degrees apart from 46 degrees east on."""

    def __init__(self, *units: Unit, people: Sequence[float] = (8, 8, 8), defcon: int = 1, me: int = 0, enemy: int = RED) -> None:
        self.units, self.defcon, self.me = list(units), defcon, me
        self.second = {unit.id: 10 for unit in units if unit.type in SECOND}
        self.teams = [Team(id=enemy, name="Enemy"), Team(id=BLUE, name="Blue")]
        self.cities = [City(id=100000, name="Home", team=me, lon=0.0, lat=40.0, population=10_000_000), *towns(enemy, 1, 46.0, *people)]
        self.enemies: list[Enemy] = []
        self.flying: list[Missile] = []
        self.sinking: set[int] = set()              # Units that go down after the strike was planned, and before they hear of it
        self.dying: set[int] = set()                # Cities in which the last people die just then
        self.shots: list[tuple[int, str, str]] = []             # Who has got an order to fire, in which state, and at what
        self.tools = Toolbox(Board(self), confirm_for=0.0)      # type: ignore[arg-type]
        self.tools.board.refresh()

    # What a language model does

    def use(self, tool: str, **arguments: Any) -> str:
        return tools_of(self.tools, [tool])[0].call(arguments).text

    def reads(self, tool: str, **arguments: Any) -> str:
        """What it is told, also when it is refused."""
        try:
            return self.use(tool, **arguments)
        except ToolFailure as refusal:
            return refusal.message

    def strike(self, *targets: str, **more: Any) -> str:
        return self.use("strike", targets=list(targets), **more)

    def heard(self, *targets: str, **more: Any) -> str:
        """The same as `strike`, also when it is refused."""
        return self.reads("strike", targets=list(targets), **more)

    def after(self, *targets: str, **more: Any) -> dict[str, int]:
        """How many missiles are ordered at what once this strike is ordered, too."""
        self.strike(*targets, **more)
        return self.fired()

    # What a test wants to know

    def fired(self, *states: str) -> dict[str, int]:
        """How many missiles were ordered at what, all of them or those that are fired in these states."""
        return dict(Counter(target for _, state, target in self.shots if not states or state in states))

    def shooters(self) -> set[int]:
        return {id for id, _, _ in self.shots}

    def count(self, type: str, state: str) -> int:
        return sum(unit.type == type and unit.state == state for unit in self.units)

    # What the game does

    def status(self) -> Status:
        soon = None if self.defcon == 1 else 300.0
        return Status(phase="playing", team=self.me, defcon=self.defcon, next_defcon_in=soon, speed=20.0, time=1900.0)

    def state(self, *_: str) -> State:
        ships = [unit.id for unit in self.units if unit.fleet == 1]
        fleets = [Fleet(id=1, lon=20.0, lat=0.0, units=ships)] if ships else []
        return copy.deepcopy(State(time=1900.0, defcon=self.defcon, me=Me(team=self.me), teams=self.teams, units=self.units, fleets=fleets, cities=self.cities,
                                   enemies=self.enemies, nukes=self.flying))

    def events(self, since: int = 0, limit: int = 100) -> tuple[list[Any], int]:
        return [], 0

    def find(self, id: int) -> Unit:
        unit = next((unit for unit in self.units if unit.id == id), None)
        if unit is None:
            raise ApiError(f"There is no unit {id} that you know of.", "no_such_unit")
        return unit

    def left(self, unit: Unit, state: str) -> int:
        """Missiles or aircraft of this state that no order has claimed. -1: it does not count any."""
        stock = self.second.get(unit.id) if state == SECOND.get(unit.type) else unit.nukes if state == "launch" else getattr(unit, state, None)
        return -1 if stock is None else stock - (unit.queue if unit.state == state else 0)

    def unit(self, id: int) -> UnitDetails:
        unit = self.find(id)
        states = [UnitState(name=name, left=self.left(unit, name), range=reach, prepare=prepare, reload=reload)
                  for name, (prepare, reload, reach) in STATES[unit.type].items()]
        return UnitDetails(**{name: value for name, value in vars(unit).items() if name != "raw"}, states=states)

    def set_state(self, id: int, state: str) -> None:
        self.units = [unit for unit in self.units if unit.id != id or id not in self.sinking]
        unit = self.find(id)
        unit.state, unit.queue = state, 0
        unit.ready_in = unit.switching_in = STATES[unit.type][state][0]

    def attack(self, id: int, target: int = 0, lon: float = 0.0, lat: float = 0.0) -> dict[str, Any]:
        unit = self.find(id)
        if target in self.dying:
            raise ApiError(f"There is nobody left in {next(city.name for city in self.cities if city.id == target)}.", "invalid_target")
        if self.left(unit, unit.state) <= 0:
            raise ApiError(f"{unit.type.capitalize()} {id} has no missile left that no order has claimed.", "none_left")
        unit.queue += 1
        self.shots.append((id, unit.state, ref("e", target) if target else f"{lon:g},{lat:g}"))
        return {"launch_in": 0, "flight_time": 0}

    def clear_orders(self, id: int, last: bool = False) -> dict[str, Any]:
        unit = self.find(id)
        unit.queue = max(0, unit.queue - 1) if last else 0
        return {}

    def move(self, id: int, lon: float, lat: float) -> None:
        self.find(id).destination = {"lon": lon, "lat": lat}

    def request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        assert method == "batch"
        results: list[dict[str, Any]] = []
        for order in params["orders"]:
            try:
                results.append({"result": getattr(self, order["method"])(**order["params"])})
            except ApiError as error:
                results.append({"error": {"code": error.code, "message": error.message}})
        return {"results": results}


def towns(team: int, first: int, lon: float, *millions: float, apart: float = 6.0) -> list[City]:
    """Cities of a team side by side on the equator, with so many million people each: c1, c2 and so on, or from another number on."""
    return [City(id=100000 + number, name=f"Town {number}", team=team, lon=lon + apart * (number - first), lat=0.0, population=int(people * 1e6))
            for number, people in enumerate(millions, first)]


def silo(id: int, state: str = "defend", nukes: int = 20, **more: Any) -> Unit:
    return Unit(id=id, type="silo", lon=0.0, lat=0.0, state=state, nukes=nukes, **more)


def sub(id: int, state: str = "passive", nukes: int = 10, **more: Any) -> Unit:
    return Unit(id=id, type="sub", lon=20.0, lat=0.0, state=state, nukes=nukes, fleet=1, **more)


def base(id: int, state: str = "fighters", bombers: int = 5, nukes: int = 10, **more: Any) -> Unit:
    return Unit(id=id, type="airbase", lon=0.0, lat=10.0, state=state, fighters=5, bombers=bombers, nukes=nukes, **more)


def building(id: int, type: str, lon: float, lat: float = 20.0) -> Enemy:
    return Enemy(id=id, type=type, team=RED, lon=lon, lat=lat, visible=True, state="defend")


@pytest.fixture(autouse=True)
def _usual_speeds(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every match sets them anew. These are the ones of the usual match."""
    for name, speed in (("NUKE_SPEED", 0.20), ("SHIP_SPEED", 0.03), ("SUB_SPEED", 0.02), ("BOMBER_SPEED", 0.05), ("FIGHTER_SPEED", 0.10)):
        monkeypatch.setattr(geo, name, speed)


# ---------------------------------------------------------------------------------------------------------------------
# How many missiles for whom


def test_the_number_behind_a_target_goes_before_the_one_for_all() -> None:
    assert War(sub(11), sub(12)).after("c1*5", "c2", missiles_each=1, weapons="subs") == {"c1": 5, "c2": 1}


@pytest.mark.parametrize("targets", [("c1*5", "c1"), ("c1", "c1*5"), ("Town 1; c1*5",)], ids=" ".join)
def test_a_target_that_is_named_twice_gets_the_larger_number_and_not_both(targets: tuple[str, ...]) -> None:
    assert War(sub(11), sub(12)).after(*targets, weapons="subs") == {"c1": 5}


def test_a_building_gets_what_destroys_it_and_not_a_second_time() -> None:
    """And whoever wants more all the same gets it in the way that the answer names."""
    war = War(sub(11), sub(12))
    war.enemies = [building(201, "silo", 60.0), building(202, "airbase", 70.0), building(203, "radar", 80.0)]
    assert war.after("e201", "e202", "e203") == {"e201": 5, "e202": 2, "e203": 1}
    for name, type, enough in (("e201", "silo", 5), ("e202", "airbase", 2), ("e203", "radar", 1)):
        refusal = rf'^{name} {type} has {enough} of your warheads on the way, so it was skipped\. "{name}\*{enough}" fires all the same\.$'
        with pytest.raises(ToolFailure, match=refusal):
            war.strike(name)
    assert war.after("e201*5") == {"e201": 10, "e202": 2, "e203": 1}


def test_the_silos_of_a_team_get_only_what_is_missing() -> None:
    war = War(sub(11), sub(12))
    war.enemies = [building(201, "silo", 60.0), building(202, "silo", 70.0)]
    goal = {"id": 201, "type": "silo", "lon": 60.0, "lat": 20.0}
    war.flying = [Missile.read({"id": 900 + index, "team": 0, "mine": True, "target": goal}) for index in range(3)]
    assert war.after("silos of t1") == {"e201": 2, "e202": 5}


@pytest.mark.parametrize("weapons", ["subs", "mirv", "silos", "doomsday"])
def test_orders_that_wait_count_whoever_has_them(weapons: str) -> None:
    war = War(sub(11), silo(1), silo(2))
    war.enemies = [building(201, "silo", 60.0)]
    assert war.after("e201", weapons=weapons)["e201"] == 5
    with pytest.raises(ToolFailure, match="e201 silo has 5 of your warheads on the way"):
        war.strike("e201")


def test_a_whole_team_is_hit_where_its_people_are_and_only_once() -> None:
    """Two hits for a city of the usual size, two more for one with four times as many people, and none for one with a quarter of them."""
    war = War(sub(11), sub(12), people=(16, 4, 4, 1))
    assert war.after("t1", weapons="subs") == {"c1": 4, "c2": 2, "c3": 2}
    with pytest.raises(ToolFailure, match="^Everything there that is worth a missile has enough on the way"):
        war.strike("t1", weapons="subs")
    assert war.after("t1", missiles_each=3, weapons="subs") == {"c1": 5, "c2": 3, "c3": 3, "c4": 1}


def test_the_warheads_of_a_mirv_in_the_air_count_before_it_splits() -> None:
    """It flies to one city, and three of its other nine warheads will come down on each of the three that there are."""
    war = War(sub(11))
    war.flying = [Missile.read({"id": 900, "team": 0, "mine": True, "mirv": True, "target": {"id": 100001, "type": "city", "lon": 46.0, "lat": 0.0}})]
    with pytest.raises(ToolFailure, match="has enough on the way"):
        war.strike("t1")
    assert war.after("t1", missiles_each=4, weapons="subs") == {"c2": 1, "c3": 1}


# ---------------------------------------------------------------------------------------------------------------------
# A salvo: so many missiles, wherever they kill most


def test_a_salvo_ends_where_hardly_anybody_is_left_and_says_so() -> None:
    """Of 400,000 people the first missile kills half, the second a quarter, the third 50,000. The fourth would kill 25,000."""
    war = War(sub(11), people=(0.4,))
    text = war.strike("c1", missiles=10, weapons="subs")
    assert war.fired() == {"c1": 3} and "You wanted 10 missiles. More would hit hardly anybody." in text


def test_a_salvo_that_ends_for_want_of_missiles_says_so() -> None:
    text = War(sub(11, nukes=4)).strike("t1", missiles=10, weapons="subs")
    assert text.startswith("4 missiles ordered from u11: ") and "You wanted 10 missiles. No more were free, or would hit hardly anybody." in text


def test_a_salvo_empties_the_submarines_before_a_silo_leaves_its_defence() -> None:
    war = War(silo(1), silo(2), sub(11, nukes=5))
    war.second[11] = 0
    war.strike("t1", missiles=5)
    assert war.shooters() == {11} and war.count("silo", "defend") == 2
    war.strike("t1", missiles=2)
    assert war.shooters() == {11, 1} and war.count("silo", "defend") == 1


# ---------------------------------------------------------------------------------------------------------------------
# Next door to somebody with whom we have a ceasefire


FAR_FROM_BLUE, BESIDE_BLUE = [f"c{number}" for number in range(1, 13)], [f"c{number}" for number in range(13, 17)]


def border(ceasefire: bool = True) -> War:
    """Twelve cities of Red with a million people each lie by themselves. Its four large ones lie among eight cities of Blue, so that a MIRV at any of them hits Blue."""
    war = War(sub(11), sub(12), people=())
    war.cities += [*towns(RED, 1, 40.0, *[1] * 12, apart=2.0), *towns(RED, 13, 120.0, *[8] * 4, apart=4.0), *towns(BLUE, 21, 118.0, *[8] * 8, apart=2.5)]
    war.teams[1].we_ceasefire = ceasefire
    return war


@pytest.mark.parametrize("number", [{"missiles": 6}, {"missiles_each": 2}], ids=str)
def test_no_mirv_falls_on_a_team_with_which_we_have_a_ceasefire(number: dict[str, int]) -> None:
    war = border()
    text = war.strike("t1", **number)
    assert war.fired("mirv") and set(war.fired("mirv")) <= set(FAR_FROM_BLUE), "the others would hit Blue"
    assert "ceasefire" not in text


def test_whoever_asks_for_mirvs_there_reads_whom_they_hit() -> None:
    assert "Some hit t2, with whom you have a ceasefire: a MIRV does not know of it." in border().strike("c13", weapons="mirv")
    assert "ceasefire" not in border(ceasefire=False).strike("c13", weapons="mirv")


# ---------------------------------------------------------------------------------------------------------------------
# Who fires


@pytest.mark.parametrize("defcon, weapons, flies", [(2, "bombers", True), (2, "auto", False), (2, "subs", False), (3, "bombers", False)])
def test_only_bombers_set_off_before_defcon_1_and_not_before_defcon_2(defcon: int, weapons: str, flies: bool) -> None:
    war = War(base(21), sub(11), defcon=defcon)
    text = war.heard("c1", weapons=weapons)
    assert war.fired() == ({"c1": 2} if flies else {})
    assert text.startswith("2 missiles ordered from u21: " if flies else f"Nuclear weapons need DEFCON 1, it is DEFCON {defcon}. Next change in 300 s.")


def test_an_airbase_sends_no_more_bombers_than_it_has_missiles_for_them() -> None:
    war = War(base(21, bombers=5, nukes=1))
    text = war.strike("c1*4", weapons="bombers")
    assert war.fired() == {"c1": 1} and "You wanted 4 hits. For 3 of them no more missiles were free." in text


def test_a_submarine_that_has_orders_waiting_keeps_them() -> None:
    """It would forget them with its state. Another one comes up instead."""
    war = War(sub(11), sub(12))
    war.strike("c1*3", weapons="mirv", units=["u11"])
    waiting = war.find(11).queue
    war.strike("c2*3", weapons="subs")
    assert waiting > 0 and (war.find(11).state, war.find(11).queue) == ("mirv", waiting)
    assert war.fired("launch") == {"c2": 3} and war.find(12).queue == 3


def test_half_of_the_silos_go_on_defending_until_somebody_says_otherwise() -> None:
    """Also when one strike follows the other, and the answer says each time what would let the others fire."""
    war = War(*[silo(id, nukes=5) for id in (1, 2, 3, 4, 5)])
    war.second.clear()
    text = war.strike("c1*10", "c2*10", weapons="silos")
    assert "You wanted 20 hits. For 10 of them no more missiles were free without taking more silos out of defence (all_out=true would)." in text
    assert "3 of 5 silos defend." in text and war.count("silo", "defend") == 3
    with pytest.raises(ToolFailure, match=r"^No unit can launch: everything that is left keeps defending\. Use all_out=true to use it\.$"):
        war.strike("c3*10", weapons="silos")
    war.strike("c3*2", weapons="silos", all_out=True)
    assert war.count("silo", "defend") == 2


def test_silos_that_are_named_all_fire() -> None:
    war = War(*[silo(id) for id in (1, 2, 3, 4)])
    war.strike("c1*10", "c2*10", weapons="doomsday", units=["all silos"])
    assert war.count("silo", "defend") == 2, "two bring all of it"
    war.strike("c1*10", "c2*10", weapons="doomsday", units=["u3", "u4"])
    assert war.count("silo", "defend") == 0 and war.shooters() == {1, 2, 3, 4}


def test_whoever_was_named_and_is_not_needed_is_told_as_such() -> None:
    text = War(sub(11), sub(12)).strike("c1", weapons="subs", units=["u11", "u12"])
    assert text.startswith("2 missiles ordered from u11: ")
    assert "u12 has nothing to do: the others bring all that you asked for sooner. Ask for more hits, " in text


def test_what_the_game_refuses_is_not_told_as_fired() -> None:
    """While the strike is being ordered one of the submarines goes down, and in one of the cities the last people die."""
    war = War(sub(11), sub(12))
    war.sinking, war.dying = {12}, {100002}
    text = war.strike("c1*8", "c2*2", weapons="subs")
    number = war.fired()["c1"]
    assert 1 < number < 8 and set(war.fired()) == {"c1"}
    assert text.startswith(f"{number} missiles ordered from u11: c1 Town 1 {number} (first in 224 s). ") and "c2" not in text
    assert "There is no unit 12 that you know of." in text and "There is nobody left in Town 2." in text


@pytest.mark.parametrize("defcon, units, second, spent", [
    (5, [], 0, False), (1, [], 0, True), (1, [silo(1, nukes=0)], 0, True), (1, [silo(1, nukes=0)], 10, False), (1, [silo(1, nukes=1)], 0, False),
    (1, [sub(11, nukes=0)], 10, False), (1, [base(21, bombers=1, nukes=1)], 0, False), (1, [base(21, bombers=0, nukes=9)], 0, True),
    (1, [base(21, bombers=5, nukes=0)], 0, True)])
def test_when_there_is_nothing_left_to_fire(defcon: int, units: list[Unit], second: int, spent: bool) -> None:
    """A seat that believes it waits for a quarter of an hour at a time. In the first minutes nothing stands yet, and that is not the same."""
    war = War(*copy.deepcopy(units), defcon=defcon)
    war.second = dict.fromkeys(war.second, second)
    assert war.tools.spent() is spent


# ---------------------------------------------------------------------------------------------------------------------
# Other orders


def test_cancel_takes_back_every_order_that_waits() -> None:
    war = War(sub(11))
    war.strike("c1*5", weapons="subs")
    assert war.find(11).queue == 5
    assert war.use("order", units=["u11"], action="cancel") == "1 unit forgot its waiting orders." and war.find(11).queue == 0


def test_the_goal_of_a_move_may_be_given_as_its_target() -> None:
    war = War(Unit(id=91, type="bomber", lon=30.0, lat=0.0, state="naval", nukes=0, fuel=90.0), base(21))
    assert war.use("order", units=["u91"], action="move", target="c1").startswith("u91 flies to c1.")
    assert war.find(91).destination == {"lon": 46.0, "lat": 0.0}


def test_a_new_state_is_told_with_the_time_that_each_unit_needs() -> None:
    """One silo has just shot at something, one has to close first, and one has nothing to wait for."""
    war = War(silo(1, ready_in=16.0), silo(2, state="launch"), silo(3))
    assert war.use("order", units=["all silos"], action="set_state", state="defend") == "In state defend: u3 ready, u1 ready in 16 s, u2 ready in 340 s."


# ---------------------------------------------------------------------------------------------------------------------
# What is wrong still: somebody is hit too often, or not at all


@pytest.mark.parametrize("ask", [{"targets": ["t1"], "missiles_each": 5}, pytest.param({"targets": ["t1*5"]}, marks=defect(
    "toolbox.py:811", 'the number behind a whole team is dropped without a word. "t1*5" gives every city two hits, as "t1" does'))], ids=str)
def test_the_hits_for_a_whole_team_can_be_asked_for_in_both_ways(ask: dict[str, Any]) -> None:
    war = War(sub(11), sub(12))
    war.use("strike", weapons="subs", **ask)
    assert war.fired() == {"c1": 5, "c2": 5, "c3": 5}


@pytest.mark.parametrize("enemy", [RED, pytest.param(0, marks=defect(
    "toolbox.py:811, 823, 826, 829", "whether a whole team is meant is asked with `if group.team`, and the host of a match is team 0. For every guest `t0` is no team "
    'then: small cities get as many missiles as large ones, and "silos of t0" get all of theirs again although they are on the way'))])
def test_a_guest_strikes_at_the_team_of_the_host_as_at_any_other(enemy: int) -> None:
    war = War(sub(11), sub(12), people=(16, 4, 4, 1, 0), me=3, enemy=enemy)
    heard = war.strike(f"t{enemy}", weapons="subs")
    assert war.fired() == {"c1": 4, "c2": 2, "c3": 2} and "nobody left" not in heard, "that a town is dead is no news to whoever fires at all of them"


@defect("toolbox.py:841-843", "the dead cities count when the usual size of a city is worked out. Once more than half of a team is dead that size is one single person, "
                              "and each city that is left gets the most that there is, ten hits, where two are the average that is promised")
def test_the_last_cities_of_a_team_do_not_get_ten_missiles_each() -> None:
    war = War(sub(11), sub(12), people=(0.3, 0.2, 0, 0, 0))
    war.strike("t1", weapons="subs")
    assert set(war.fired()) == {"c1", "c2"}
    assert max(war.fired().values()) <= 3


@pytest.mark.parametrize("number", [{"missiles_each": 3}, pytest.param({"missiles": 3}, marks=defect(
    "toolbox.py:780, gunnery.py:162", "with a number of missiles, whatever lies beside a team with which we have a ceasefire is taken off the list for every weapon, and "
    "not only for the MIRVs that would hit it. When nothing is left on it, `max` fails: the model reads of a ValueError and a mistake in "
    "defcon-mcp", raises=ValueError))], ids=str)
def test_a_city_beside_a_ceasefire_is_hit_with_single_missiles(number: dict[str, int]) -> None:
    assert border().after("c13", **number) == {"c13": 3}


@defect("toolbox.py:780", "when other targets are left on that list, those beside the ceasefire get nothing at all, and the answer does not say so: here the four "
                          "largest cities of the enemy, with 32 of its 44 million people. Ten of the twenty missiles stay at home, because `More would hit hardly "
                          "anybody`")
def test_no_target_of_a_salvo_is_left_out_without_a_word() -> None:
    war = border()
    text = war.strike("t1", missiles=20)
    assert set(war.fired("mirv")) & set(FAR_FROM_BLUE)
    assert [name for name in BESIDE_BLUE if name not in war.fired() and name not in text] == []


@defect("toolbox.py:948-949", "`fill` is made for single missiles. Of a MIRV it counts the warhead for the target alone, so beside a ceasefire, where `cover` may not "
                              "fire, every hit that is wanted gets a MIRV of its own: eight where two do, and the team with which we have the ceasefire is hit four "
                              "times as hard")
def test_a_ceasefire_does_not_make_more_mirvs_necessary() -> None:
    at_war, at_peace = border(ceasefire=False), border()
    for war in (at_war, at_peace):
        war.strike(*BESIDE_BLUE, weapons="mirv")
    assert sum(at_war.fired("mirv").values()) == 2, "each brings one hit or two for every one of the four"
    assert sum(at_peace.fired("mirv").values()) == 2


@defect("toolbox.py:779, gunnery.py:162", "when a MIRV and an ordinary missile would kill as many of those that were named, the MIRV is taken. The description of "
                                          "`weapons` promises it where one covers several targets: here three are spent on one city, and their other warheads fall on "
                                          "Blue, whom nobody has named")
def test_a_number_of_missiles_for_one_city_takes_no_mirvs() -> None:
    war = War(sub(11), people=(8,))
    war.cities += towns(BLUE, 21, 120.0, *[8] * 9)
    assert war.after("c1", missiles=3) == {"c1": 3}
    assert war.fired("mirv") == {}


@pytest.mark.parametrize("where", ["on the ground", "in the air"])
@defect("toolbox.py:865", "only the orders of silos and submarines count as missiles on the way. Those of an airbase, which starts one bomber every two minutes, and the "
                          "bombers that are in the air with a missile are not looked at, so the next salvo falls on the same cities")
def test_the_targets_of_bombers_are_not_hit_a_second_time(where: str) -> None:
    war = War(sub(11), people=(10, 9, 8, 7))
    if where == "in the air":
        for id, lon in ((91, 46.0), (92, 52.0)):
            war.units.append(Unit(id=id, type="bomber", lon=30.0, lat=0.0, state="launch", nukes=1, fuel=120.0, destination={"lon": lon, "lat": 0.0}))
    else:
        war.units += [base(21), base(22)]
        assert war.after("t1", missiles=2, weapons="bombers") == {"c1": 1, "c2": 1}
    war.strike("t1", missiles=2, weapons="subs")
    assert war.fired("launch") == {"c3": 1, "c4": 1}


# ---------------------------------------------------------------------------------------------------------------------
# What is wrong still: who fires


@pytest.mark.parametrize("units", [None, pytest.param([], marks=defect(
    "toolbox.py:896", "an empty list of units counts as units that were named, and whoever names them needs no all_out. All six silos leave their defence, for six "
    "minutes at the least"))],
    ids=["null", "an empty list"])
def test_whoever_names_no_units_keeps_half_of_the_silos_in_defence(units: list[str] | None) -> None:
    """Small models fill in every parameter that there is."""
    war = War(*[silo(id) for id in range(1, 7)])
    war.strike("t1", missiles_each=10, missiles=None, weapons="silos", units=units, all_out=False)
    assert war.count("silo", "defend") == 3


@pytest.mark.parametrize("weapons", ["bombers", pytest.param("auto", marks=defect(
    "toolbox.py:779", "a number of missiles is shared out over MIRVs, submarines and silos, never over bombers, although `_launchers` lets those fly that are named. The "
    "answer is that none of these units reaches a target. The same strike with hits per target is flown", raises=ToolFailure))])
def test_airbases_that_are_named_fire_a_number_of_missiles(weapons: str) -> None:
    assert War(base(21), base(22)).after("t1", missiles=3, units=["all airbases"], weapons=weapons) == {"c1": 1, "c2": 1, "c3": 1}


@pytest.mark.parametrize("word", ["mirv", *(pytest.param(word, marks=defect(
    "toolbox.py:1011, 1041", "a state is taken letter by letter, because the schema has no list of words that `tooling` could hold it against. The order is refused with "
    "a list that has the very word in it", raises=ToolFailure)) for word in ("MIRV", "mirvs"))])
def test_a_state_is_understood_in_other_clothes(word: str) -> None:
    """As `weapons="MIRVs"` is."""
    assert War(sub(11)).use("order", units=["u11"], action="set_state", state=word).startswith("In state mirv: u11 ready in 10 s.")


@defect("toolbox.py:1027-1030", "`target`, `to` and `count` are dropped when the action is set_state. The silo opens, nobody is fired at, and the answer does not "
                                "mention the target: a model that has taken one action for the other waits for its missiles")
def test_a_target_that_comes_with_a_new_state_is_not_dropped_without_a_word() -> None:
    war = War(silo(1))
    text = war.use("order", units=["u1"], action="set_state", state="launch", target="c1", count=2)
    assert war.count("silo", "launch") == 1
    assert war.fired() == {"c1": 2} or "c1" in text or "target" in text


# ---------------------------------------------------------------------------------------------------------------------
# What is wrong still: what the answer says


@defect("toolbox.py:814-815, 977-983", "only for a bare position somebody looks whether something of ours stands beside it. For a city or a building nobody does, and "
                                       "the answer names the buildings of the enemy that are hit as well, but not our own. On the tape `seats` an airbase of ours stands "
                                       "1.4 degrees from Rostov: the usual two missiles destroy it")
def test_a_strike_that_hits_something_of_ours_says_so() -> None:
    war = War(sub(11), Unit(id=31, type="radar", lon=46.0, lat=1.4, state="scan"))
    assert "is beside your own radar u31, and a missile hits everything within two degrees." in war.heard("46.1,0")
    assert "u31" in war.heard("c1")


@defect("toolbox.py:893, 907-922", "`_launchers` leaves out whoever has orders waiting in another state, and `_nobody_fires` does not know of that reason. The model "
                                   "reads that there are no missiles left of that kind, in the same breath how many there are, and not that it can name the unit")
@pytest.mark.parametrize("unit, state, weapons", [
    (sub(11, "launch", queue=4), "mirv", "mirv"), (sub(11, "mirv", queue=4), "launch", "subs"), (silo(1, "launch", queue=4), "doomsday", "doomsday"),
    (base(21, queue=1), "bombers", "bombers")], ids=["MIRVs", "subs", "doomsday", "bombers"])
def test_missiles_behind_other_orders_are_not_said_to_be_gone(unit: Unit, state: str, weapons: str) -> None:
    war = War(copy.deepcopy(unit))
    assert war.left(war.units[0], state) >= 5
    assert "no missiles left of that kind" not in war.heard("c1", weapons=weapons, all_out=True)


@defect("toolbox.py:915", "that a silo has no MIRVs, a submarine no doomsday missiles and so on is told as if they had been fired")
@pytest.mark.parametrize("unit, weapons", [(silo(1), "mirv"), (sub(11), "doomsday"), (sub(11), "bombers"), (base(21), "silos")],
                         ids=["silo, mirv", "sub, doomsday", "sub, bombers", "airbase, silos"])
def test_missiles_that_a_unit_never_has_are_not_said_to_be_gone(unit: Unit, weapons: str) -> None:
    text = War(copy.deepcopy(unit)).heard("c1", weapons=weapons, units=[f"u{unit.id}"])
    assert text.startswith(f"u{unit.id} cannot launch with weapons={weapons}")
    assert "no missiles left of that kind" not in text


@defect("toolbox.py:796-798", "every hit that is missing is told as a lack of missiles. The second city is out of reach here, and three bombers stand there with their "
                              "missiles: whoever reads that waits for missiles, or asks again for the same")
def test_a_target_that_is_out_of_reach_is_told_as_such() -> None:
    war = War(base(21), people=(8,))
    war.cities += towns(RED, 2, 170.0, 8)
    text = war.strike("c1", "c2", weapons="bombers")
    assert war.fired() == {"c1": 2} and war.left(war.find(21), "bombers") == 3
    assert "no more missiles were free" not in text


@pytest.mark.parametrize("nukes, second, helps", [(0, {1: 10, 2: 10}, True), (20, {1: 10, 2: 0}, False)],
                         ids=["silos that have fired their ordinary missiles", "a silo without doomsday missiles"])
@defect("toolbox.py:797", "whether a silo in defence could bring what is missing is asked of its ordinary missiles alone. A silo that has fired those defends again and "
                          "still has its ten doomsday missiles: nobody says that all_out would let them go. The other way round all_out is recommended where it brings "
                          "nothing")
def test_all_out_is_recommended_where_it_helps(nukes: int, second: dict[int, int], helps: bool) -> None:
    war = War(silo(1, nukes=nukes), silo(2, nukes=nukes))
    war.second = second
    text = war.strike("c1*10", "c2*10", weapons="doomsday")
    assert "You wanted 20 hits. For 10 of them no more missiles were free" in text
    assert ("all_out=true would" in text) is helps


@defect("gunnery.py:110-115, toolbox.py:784-785", "a number of missiles goes where it kills most, and a position in numbers is worth nothing there. No missile is fired, "
                                                  "and the answer is that none of these units reaches a target, for a submarine that reaches "
                                                  "everything", raises=ToolFailure)
def test_a_number_of_missiles_can_be_fired_at_a_position() -> None:
    assert War(sub(11)).after("46,20", missiles=3) == {"46,20": 3}


@defect("toolbox.py:784-785", "a salvo that is not worth a missile is told as one that is out of reach. For the silo that is what the advice of the tool itself leads "
                              'to: `"e201*10" fires all the same`')
@pytest.mark.parametrize("target", ["c1", "e201*10"], ids=["a city with 80,000 people", "a silo with five on the way"])
def test_a_salvo_that_would_hit_nobody_is_not_said_to_be_out_of_reach(target: str) -> None:
    war = War(sub(11), people=(0.08,))
    war.enemies = [building(201, "silo", 60.0)]
    assert war.after("e201", weapons="subs") == {"e201": 5}
    assert "None of these units reaches a target" not in war.heard(target, missiles=3, weapons="subs")


@defect("toolbox.py:775, 835", "whatever the reason is that there is no target left, the answer is that everything has enough on the way, with the advice to name "
                               "cities. Those are refused then, because nobody is left in them")
@pytest.mark.parametrize("target", ["t1", ""], ids=["a team of which nobody is left", "an empty name"])
def test_a_strike_without_a_target_is_not_said_to_be_on_its_way(target: str) -> None:
    war = War(sub(11), people=(0, 0, 0))
    text = war.heard(target)
    assert text and war.fired() == {}
    assert "enough on the way" not in text


@defect("toolbox.py:790-791", "fewer missiles than were wanted always means that more would hit hardly anybody. A submarine has gone down while the strike was being "
                              "ordered, the other one has missiles left, and the 24 million people are all there")
def test_missiles_that_were_refused_are_not_said_to_be_useless() -> None:
    war = War(sub(11), sub(12))
    war.sinking = {12}
    text = war.strike("t1", missiles=6, weapons="subs")
    assert 0 < sum(war.fired().values()) < 6 and war.left(war.find(11), "launch") > 2 and "Refused" in text
    assert "would hit hardly anybody" not in text


@defect("toolbox.py:1035-1037", "whoever takes the order is counted, whether it had any orders or not. Somebody who names the wrong submarine reads that its orders are "
                                "forgotten, and the missiles of the other one fly")
def test_nobody_forgets_orders_that_he_did_not_have() -> None:
    war = War(sub(11), sub(12))
    war.strike("c1", weapons="subs", units=["u11"])
    text = war.reads("order", units=["u12"], action="cancel")
    assert war.find(11).queue == 2
    assert "forgot its waiting orders" not in text


@pytest.mark.parametrize("other", [sub(12, nukes=0), silo(5)], ids=["it has fired all of them", "it has none of that kind"])
@defect("toolbox.py:792-795, 895", "whoever was named and has nothing to do is told of, but only if he could fire. A submarine without a missile left, or a silo where "
                                   "the missiles of submarines were asked for, is left out before that, and a model that has named it takes it for one that fires")
def test_whoever_was_named_and_cannot_fire_is_told_as_such(other: Unit) -> None:
    war = War(sub(11), copy.deepcopy(other))
    text = war.strike("c1", weapons="subs", units=["u11", f"u{other.id}"])
    assert war.shooters() == {11}
    assert f"u{other.id}" in text


@defect("toolbox.py:793-795", "a unit whose missiles the game has refused is told as one that is not needed, because the others bring everything sooner. They do not: "
                              "five of the ten hits are missing")
def test_a_unit_that_was_refused_is_not_said_to_have_nothing_to_do() -> None:
    war = War(sub(11), sub(12))
    war.sinking = {12}
    text = war.strike("c1*10", weapons="subs", units=["u11", "u12"])
    assert war.fired() == {"c1": 5} and "Refused" in text
    assert "u12 has nothing to do" not in text
