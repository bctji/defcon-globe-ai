"""What a strike does besides what it is told: whom it spares, what it leaves alone, and what it says when it fires nothing. The game here takes every order."""

from __future__ import annotations

import copy
import dataclasses
from typing import Any

import pytest

from defcon_ai.board import Board
from defcon_ai.errors import ApiError
from defcon_ai.models import City, Enemy, Fleet, Me, State, Status, Team, Unit, UnitDetails, UnitState
from defcon_ai.toolbox import Toolbox
from defcon_ai.tooling import ToolFailure

STATES = {"silo": [UnitState(name="defend", left=-1), UnitState(name="launch", left=20, prepare=35, reload=30), UnitState(name="doomsday", left=10, prepare=1, reload=1)],
          "sub": [UnitState(name="passive", left=-1), UnitState(name="launch", left=10, prepare=20, reload=10), UnitState(name="mirv", left=10, prepare=10, reload=10)]}


class Game:
    """Our silo and two submarines, one enemy with a city and a silo, and a city of ours beside that silo."""

    def __init__(self) -> None:
        self.units = [Unit(id=5, type="silo", lon=0.0, lat=50.0, state="defend", nukes=20), Unit(id=13, type="sub", lon=20.0, lat=60.0, state="passive", nukes=10, fleet=3),
                      Unit(id=15, type="sub", lon=21.0, lat=60.0, state="passive", nukes=10, fleet=3)]
        self.enemies = [Enemy(id=84, type="silo", team=1, lon=30.0, lat=60.0, state="defend", visible=True)]
        self.cities = [City(id=100001, name="Home", team=0, lon=30.0, lat=58.3, population=13_700_000), City(id=100002, name="Away", team=1, lon=60.0, lat=55.0, population=10_000_000)]
        self.defcon, self.soon = 1, None
        self.orders: list[dict[str, Any]] = []
        self.truce = set[int]()                                     # Teams with whom we have a ceasefire

    def status(self) -> Status:
        return Status(phase="playing", team=0, defcon=self.defcon, speed=1, next_defcon_in=self.soon)

    def state(self, *_: str) -> State:
        return State(time=2000.0, defcon=self.defcon, me=Me(team=0, territories=["russia"]), teams=[Team(id=id, name=name, we_ceasefire=id in self.truce) for id, name in ((1, "Red"), (2, "Blue"))], units=copy.deepcopy(self.units), fleets=[Fleet(id=3, units=[13, 15])],
                     enemies=list(self.enemies), cities=list(self.cities))

    def events(self, since: int = 0, limit: int = 100) -> tuple[list[Any], int]:
        return [], 0

    def unit(self, id: int) -> UnitDetails:
        unit = next(unit for unit in self.units if unit.id == id)
        return UnitDetails(id=id, type=unit.type, state=unit.state, states=STATES[unit.type], queue=unit.queue, lon=unit.lon, lat=unit.lat)

    def set_state(self, id: int, state: str) -> None:
        unit = next(unit for unit in self.units if unit.id == id)
        unit.state, unit.queue = state, 0

    def request(self, method: str, params: dict[str, Any]) -> Any:
        assert method == "batch"
        for order in params["orders"]:
            self.orders.append(order["params"])
            next(unit for unit in self.units if unit.id == order["params"]["id"]).queue += 1
        return {"results": [{"result": {}} for _ in params["orders"]]}


@pytest.fixture
def seat() -> tuple[Toolbox, Game]:
    game = Game()
    return Toolbox(Board(game), confirm_for=0.0), game              # type: ignore[arg-type]


def test_our_own_people_in_the_blast_are_a_question(seat: tuple[Toolbox, Game]) -> None:
    """Four missiles at a silo, and one of them killed a million people in Saint Petersburg: the tool had named every building of the enemy beside it, and not the city."""
    tools, game = seat
    text = tools.strike(["e84*4"], weapons="silos", all_out=True).text
    assert text.startswith("Nothing was fired. Left out: e84 silo is within two degrees of your own c1 Home (1.7 degrees, about 3.7M dead). Name it once more to fire at it all the same.")
    assert not game.orders
    assert "4 missiles ordered from u5" in tools.strike(["e84*4"], weapons="silos", all_out=True).text and len(game.orders) == 4


def test_the_other_targets_are_hit_at_once(seat: tuple[Toolbox, Game]) -> None:
    tools, game = seat
    text = tools.strike(["e84", "Away"], weapons="silos", all_out=True).text
    assert "2 missiles ordered from u5: c2 Away 2" in text and "Left out: e84 silo" in text and len(game.orders) == 2


def test_our_own_ships_in_the_blast_are_a_question(seat: tuple[Toolbox, Game]) -> None:
    """Missiles at places where submarines might lie sank three ships of the one who had fired them."""
    tools, game = seat
    text = tools.strike(["61.5N 20E"], weapons="silos", all_out=True).text
    assert "is within two degrees of your own u13 sub of f3 (1.5 degrees), u15 sub of f3 (1.6 degrees)" in text and not game.orders
    tools.strike(["61.5N 20E"], weapons="silos", all_out=True)
    assert [(order["lon"], order["lat"]) for order in game.orders] == [(20.0, 61.5)]


def test_what_is_ordered_already_is_not_thrown_away(seat: tuple[Toolbox, Game]) -> None:
    """Two submarines lost two MIRVs each for two ordinary missiles at a silo, because a change of state forgets what waits. A third one had been idle."""
    tools, game = seat
    game.units[1].state, game.units[1].queue = "mirv", 2
    text = tools.strike(["Away*3"], weapons="subs", units=["u13", "u15"]).text
    assert "3 missiles ordered from u15" in text and "Left out, because they still have to fire what you ordered before" in text and "u13 (2 in state mirv)" in text
    game.units[2].state, game.units[2].queue = "mirv", 1
    with pytest.raises(ToolFailure, match=r"u13 \(2 in state mirv\), u15 \(1 in state mirv\)\. Ask again when they are done, or cancel it first\."):
        tools.strike(["Away*3"], weapons="subs", units=["u13", "u15"])


def test_what_the_rules_have_ordered_is_told_as_it_is(seat: tuple[Toolbox, Game]) -> None:
    """The rules order past the tools, so `options` listed the targets of an old strike as what the silo would fire at next. The player saw missiles for a dead city, and cancelled what the rules had
    aimed well."""
    tools, game = seat
    tools.client.targets = lambda *_: []                                # type: ignore[method-assign, assignment]
    tools.strike(["Away*2"], weapons="doomsday", all_out=True)
    game.units[0].state, game.units[0].queue = "launch", 3
    for target in (84, 100002, -7):
        tools.gave(5, target, 33.0, 44.0)
    assert "3 orders waiting: e84 silo 1, c2 Away 1, 44N 33E 1" in tools.options("u5").text


def test_whoever_asks_for_a_weapon_outranks_the_rules(seat: tuple[Toolbox, Game]) -> None:
    """Sixty doomsday missiles started two and a half minutes late, because the silos had to fire what the rules had ordered. The answer was "there are no missiles left of that kind. Left to fire: 60
    doomsday missiles in silos"."""
    tools, game = seat
    game.units[0].state, game.units[0].queue = "launch", 18
    with pytest.raises(ToolFailure, match=r"^Those that have missiles left of that kind still have to fire what you ordered before, and another state would throw that away: u5 \(18 in state launch\)\."):
        tools.strike(["Away"], weapons="doomsday", all_out=True)
    tools.gave(5, 84, 30.0, 60.0)
    text = tools.strike(["Away"], weapons="doomsday", all_out=True).text
    assert "2 doomsday missiles ordered from u5: c2 Away 2" in text and "What the rules had ordered there is dropped with it: u5 18." in text and game.units[0].state == "doomsday"
    game.units[0].state, game.units[0].queue = "launch", 18
    with pytest.raises(ToolFailure, match="still have to fire what you ordered before"):
        tools.strike(["Away"], weapons="doomsday", all_out=True)


def test_submarines_that_have_come_up_can_be_struck(seat: tuple[Toolbox, Game]) -> None:
    """Six of them lay still for a hundred seconds, and eight missiles at two places sank them all. Six others killed 56 million people, and the tool had said that they move."""
    tools, game = seat
    game.enemies += [Enemy(id=120 + number, type="sub", team=1, lon=lon, lat=lat, state="launch", visible=True) for number, (lon, lat) in enumerate([(40.0, 75.0), (44.0, 75.0), (42.0, 76.5), (90.0, 80.0)])]
    game.enemies.append(Enemy(id=130, type="sub", team=1, lon=50.0, lat=75.0, visible=True))
    text = tools.strike(["e120, e121, e122, e123"], weapons="doomsday", all_out=True).text
    assert "3 subs at " in text and "(e120, e121, e122)" in text and "1 sub at 80N 90E (e123)" in text and len(game.orders) == 4
    with pytest.raises(ToolFailure, match="Only while it fires it lies still, and then you can strike it"):
        tools.strike(["e130"], weapons="doomsday", all_out=True)


def test_nothing_left_to_do_is_an_answer_and_no_failure(seat: tuple[Toolbox, Game]) -> None:
    tools, game = seat
    game.cities[1].population = 0
    assert tools.strike(["Away", "Away"], weapons="silos", all_out=True).text == "Nothing was fired. Skipped, because nobody is left there: c2 Away."


def test_submarines_can_get_ready_in_the_last_minute(seat: tuple[Toolbox, Game]) -> None:
    """Somebody learned of the house rule nineteen seconds before DEFCON 1. Nothing flies before, but the ten seconds that a submarine needs can lie before it."""
    tools, game = seat
    game.defcon, game.soon = 2, 300.0
    with pytest.raises(ToolFailure, match="No nuclear weapons before DEFCON 1"):
        tools.order(["u13"], "set_state", state="mirv")
    game.soon = 19.0
    assert "In state mirv: u13" in tools.order(["u13"], "set_state", state="mirv").text
    with pytest.raises(ToolFailure, match="Nuclear weapons need DEFCON 1"):
        tools.strike(["Away"], weapons="mirv", units=["u13"])


@pytest.mark.parametrize("missiles", [None, 3])
def test_a_ceasefire_with_the_one_who_is_named_does_not_stand_in_the_way(seat: tuple[Toolbox, Game], missiles: int | None) -> None:
    """The answer was "max() iterable argument is empty": MIRVs spare whom we have a ceasefire with, and that was the only target. The game says itself that the order breaks it."""
    tools, game = seat
    game.truce = {1}
    assert "ordered from" in tools.strike(["t1"], weapons="mirv", missiles=missiles).text and game.orders


def test_a_mirv_that_would_break_another_ceasefire_is_not_fired(seat: tuple[Toolbox, Game]) -> None:
    tools, game = seat
    game.truce = {2}
    game.cities.append(City(id=100003, name="Neutral", team=2, lon=61.0, lat=55.0, population=5_000_000))
    with pytest.raises(ToolFailure, match="also hits somebody with whom you have a ceasefire"):
        tools.strike(["t1"], weapons="mirv", missiles=3)
    assert "ordered from" in tools.strike(["t1"], missiles=3, all_out=True).text and all("state" not in order for order in game.orders)
    assert {unit.state for unit in game.units if unit.queue} <= {"launch", "doomsday"}


def test_an_order_that_is_refused_takes_nobody_away_from_the_rules(seat: tuple[Toolbox, Game]) -> None:
    """The rules leave alone for ten minutes what somebody has ordered by hand. They did so too when the game had refused the order, and the silo stood idle."""
    tools, game = seat

    def refuse(*_: Any, **__: Any) -> None:
        raise ApiError("Not now.", "not_permitted")

    set_state, game.set_state = game.set_state, refuse                  # type: ignore[method-assign, assignment]
    with pytest.raises(ToolFailure, match="Not now"):
        tools.order(["u5"], "set_state", state="launch")
    assert not tools.touched
    game.set_state = set_state                                          # type: ignore[method-assign]
    game.request = lambda method, params: {"results": [{"error": {"code": -1, "message": "Not now.", "data": {"code": "not_permitted"}}} for _ in params["orders"]]}       # type: ignore[method-assign]
    with pytest.raises(ToolFailure, match="Not now"):
        tools.strike(["Away"], weapons="silos", all_out=True)
    assert set(tools.touched) == {5}, "its state was changed, and that is an order"
    tools.touched.clear()
    with pytest.raises(ToolFailure):
        tools.strike(["Away"], weapons="silos", all_out=True)
    assert set(tools.touched) == {5}


def test_nothing_is_fired_that_comes_down_after_the_end(seat: tuple[Toolbox, Game]) -> None:
    """The rules sent bombers on ways of 2,113 seconds when the match had 1,260 left, six times, and the brief said "what is not fired by then was built for nothing"."""
    tools, game = seat
    status = game.status
    game.status = lambda: dataclasses.replace(status(), victory_timer=game.left)                                       # type: ignore[method-assign, attr-defined]
    game.left = 60.0                                                                                                   # type: ignore[attr-defined]
    with pytest.raises(ToolFailure, match="The match ends in 60 s, and nothing that these units have comes down there before that"):
        tools.strike(["Away"], weapons="silos", all_out=True)
    game.left = 400.0                                                                                                  # type: ignore[attr-defined]
    text = tools.strike(["Away*9"], weapons="silos", all_out=True).text
    assert "3 missiles ordered from u5: c2 Away 3 (first in 316 s)" in text and "For 6 of them no more missiles were free that arrive before the match ends." in text


def test_enough_on_the_way_is_an_answer(seat: tuple[Toolbox, Game]) -> None:
    """Twice the answer was "None of these units reaches a target. ... silos and submarines reach everything", and sixty missiles lay idle without a reason."""
    tools, game = seat
    game.cities[1].population = 60_000
    text = tools.strike(["t1"], weapons="silos", missiles=5, all_out=True).text
    assert text.startswith("Nothing was fired. One more missile would hit hardly anybody there: what is on the way already is enough for the 0.1M who are left.") and not game.orders
