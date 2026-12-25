"""Aircraft: how far they get, who comes back, and what the reflexes leave alone."""

from __future__ import annotations

from typing import Any

import pytest

from defcon_ai import geo
from defcon_ai.autopilot import Reflexes
from defcon_ai.board import Board
from defcon_ai.models import City, Enemy, Me, State, Status, Team, Unit, UnitDetails, UnitState
from defcon_ai.toolbox import FUEL, Toolbox, plain
from defcon_ai.tooling import ToolFailure

STATES = {"airbase": [UnitState(name="fighters", left=5, range=65.0, prepare=18, reload=20), UnitState(name="bombers", left=5, range=140.0, prepare=120, reload=120)]}


class Game:
    """An airbase at 0,0, another at 0,40, and cities along the equator. Orders are remembered and have no effect."""

    def __init__(self) -> None:
        self.time, self.speed = 1000.0, 20.0
        self.units = [Unit(id=1, type="airbase", lon=0.0, lat=0.0, state="fighters", fighters=5, bombers=5, nukes=10), Unit(id=2, type="airbase", lon=0.0, lat=40.0, state="fighters", fighters=5, bombers=5)]
        self.cities = [City(id=100000 + arc, name=f"City {arc}", team=1, lon=float(arc), lat=0.0, population=1_000_000) for arc in (10, 20, 30, 40, 44, 60)]
        self.attacks: list[dict[str, Any]] = []
        self.landed: list[tuple[int, int]] = []
        self.moved: list[int] = []
        self.answer: dict[str, Any] = {"flight_time": 100.0}
        self.enemies = [Enemy(id=9, type="carrier", team=1, lon=35.0, lat=0.0)]

    def status(self) -> Status:
        return Status(phase="playing", team=0, defcon=3, speed=self.speed, time=self.time)

    def state(self, *_: str) -> State:
        return State(time=self.time, defcon=3, me=Me(team=0), units=list(self.units), cities=self.cities, teams=[Team(id=1, name="Red", population=5_000_000)], enemies=list(self.enemies))

    def events(self, since: int = 0, limit: int = 100) -> tuple[list[Any], int]:
        return [], 0

    def unit(self, id: int) -> UnitDetails:
        unit = next(unit for unit in self.units if unit.id == id)
        return UnitDetails(id=id, type=unit.type, states=STATES.get(unit.type, []))

    def request(self, method: str, params: dict[str, Any]) -> Any:
        self.attacks += [order["params"] for order in params["orders"]]
        for order in params["orders"]:
            next(unit for unit in self.units if unit.id == order["params"]["id"]).queue += 1
        return {"results": [{"result": self.answer} for _ in params["orders"]]}

    def set_state(self, id: int, state: str) -> None:
        next(unit for unit in self.units if unit.id == id).state = state

    def move(self, id: int, lon: float, lat: float) -> None:
        self.moved.append(id)

    def land(self, id: int, target: int) -> None:
        self.landed.append((id, target))


@pytest.fixture
def seat() -> tuple[Toolbox, Game]:
    game = Game()
    tools = Toolbox(Board(game), confirm_for=0.0)                   # type: ignore[arg-type]
    tools.board.refresh()
    return tools, game


def test_a_scout_that_can_come_back(seat: tuple[Toolbox, Game]) -> None:
    text = seat[0].order(["u1"], "attack", state="fighters", to="City 20").text
    assert text == "Fighters to City 20: 1 from u1 (20 degrees, 100 s)."


def test_a_scout_that_cannot(seat: tuple[Toolbox, Game]) -> None:
    text = seat[0].order(["u1"], "attack", state="fighters", to="City 40", count=2).text
    assert text == "Fighters to City 40: 2 from u1 (40 degrees, 100 s, no fuel to come back)."


def test_a_scout_that_would_not_even_get_there(seat: tuple[Toolbox, Game]) -> None:
    """The game says 65 degrees and takes the order. The fighter has fuel for 45."""
    tools, game = seat
    with pytest.raises(ToolFailure, match="City 60 is 60 degrees from u1, and a fighter has fuel for 45: it would be lost on the way."):
        tools.order(["u1"], "attack", state="fighters", to="City 60")
    assert not game.attacks


def test_bombers_fly_farther(seat: tuple[Toolbox, Game]) -> None:
    text = seat[0].order(["u1"], "attack", state="bombers", target="e9").text
    assert text == "Bombers to e9 carrier: 1 from u1 (35 degrees, 100 s)."


def fighter(goal: tuple[float, float] | None, fuel: float = 44.0, lon: float = 1.0, **more: Any) -> Unit:
    return Unit(id=50, type="fighter", lon=lon, lat=0.0, state="attack", fuel=fuel, destination={"lon": goal[0], "lat": goal[1]} if goal else None, **more)


def fly(tools: Toolbox, game: Game, plane: Unit, reflexes: Reflexes, by: float = 1.0) -> None:
    """The plane flies on towards its goal, and the reflexes look at it after every degree."""
    game.units = [*game.units[:2], plane]
    while plane.fuel and plane.fuel > by and not game.landed:
        tools.board.refresh()
        reflexes.run()
        plane.lon += by
        plane.fuel -= by


def test_a_scout_that_was_sent_one_way_is_not_called_back(seat: tuple[Toolbox, Game]) -> None:
    """9 of 11 scouts of the first playtest were called home half-way, against an order that had been meant."""
    tools, game = seat
    fly(tools, game, fighter((40.0, 0.0)), Reflexes(tools))
    assert not game.landed


def test_a_plane_that_could_come_back_is_called_before_it_is_too_late(seat: tuple[Toolbox, Game]) -> None:
    tools, game = seat
    plane = fighter((21.0, 0.0))
    fly(tools, game, plane, Reflexes(tools))
    assert game.landed == [(50, 1)]
    assert plane.fuel is not None and plane.fuel > geo.distance(plane.lon, 0.0, 0.0, 0.0)


def test_a_new_order_is_judged_anew(seat: tuple[Toolbox, Game]) -> None:
    """Half-way out somebody sends it farther. That was meant, too."""
    tools, game = seat
    reflexes, plane = Reflexes(tools), fighter((15.0, 0.0))
    game.units = [*game.units[:2], plane]
    tools.board.refresh()
    reflexes.run()
    plane.lon, plane.fuel, plane.destination = 14.0, 31.0, {"lon": 44.0, "lat": 0.0}
    fly(tools, game, plane, reflexes)
    assert not game.landed


def test_a_plane_that_hunts_is_looked_after(seat: tuple[Toolbox, Game]) -> None:
    """What it hunts moves on and on. Only what it was sent after at the start counts."""
    tools, game = seat
    reflexes, plane = Reflexes(tools), fighter((12.0, 0.0), target=9)
    game.units = [*game.units[:2], plane]
    while plane.fuel and plane.fuel > 1 and not game.landed:
        tools.board.refresh()
        reflexes.run()
        plane.lon += 1.0
        plane.fuel -= 1.0
        plane.destination = {"lon": plane.lon + 11.0, "lat": 0.0}
    assert game.landed == [(50, 1)]


def test_the_player_hears_which_planes_do_not_get_there(seat: tuple[Toolbox, Game]) -> None:
    tools, game = seat
    game.units.append(fighter(None, fuel=12.0, lon=20.0))
    text = tools.order(["u50"], "move", to="City 40").text
    assert game.moved == [50] and "Lost on the way: u50 (fuel for 12 degrees, 20 to fly)." in text
    game.units[-1].fuel = 25.0
    assert "No fuel for the way back: u50 (fuel for 25 degrees, 20 to fly)." in tools.order(["u50"], "move", to="City 40").text


def test_what_the_fuel_was_seen_to_be() -> None:
    assert FUEL == {"fighter": 45.0, "bomber": 150.0}


def test_options_tell_how_far_fighters_really_fly(seat: tuple[Toolbox, Game]) -> None:
    tools, game = seat
    game.targets = lambda *_: []                                    # type: ignore[attr-defined]
    text = tools.options("u1").text
    assert "state fighters: 5 left, flies 45 degrees, half of that if it shall come back" in text and "65" not in text


# ---------------------------------------------------------------------------------------------------------------------
# Many come home at once


def fighters(game: Game, *places: tuple[float, float], landing: int | None, fuel: float = 20.0) -> None:
    game.units += [Unit(id=100 + index, type="fighter", lon=lon, lat=lat, fuel=fuel, landing=landing, state="attack") for index, (lon, lat) in enumerate(places)]


def test_room_that_others_on_their_way_will_take_is_no_room(seat: tuple[Toolbox, Game]) -> None:
    tools, game = seat
    game.units[0].fighters = 8                                      # Room for ten
    fighters(game, (3.0, 0.0), (4.0, 0.0), landing=1)
    game.units.append(Unit(id=200, type="fighter", lon=2.0, lat=0.0, fuel=5.0))
    tools.board.refresh()
    assert [pad.id for pad in tools.landing_pads(game.units[-1])] == [2]
    game.units[0].fighters = 7
    tools.board.refresh()
    assert [pad.id for pad in tools.landing_pads(game.units[-1])] == [1, 2]


def test_fighters_do_not_crash_beside_a_full_airbase(seat: tuple[Toolbox, Game]) -> None:
    """In a match on the engine nine fell within a minute around two bases of ours that were full, and others had room."""
    tools, game = seat
    game.units[0].fighters = 8
    fighters(game, (1.0, 25.0), (1.0, 20.0), (1.0, 28.0), (1.0, 22.0), landing=1)
    tools.board.refresh()
    assert Reflexes(tools).run() == ["no room where they were going to land: u100, u102 sent to other bases"]
    assert game.landed == [(100, 2), (102, 2)], "the two that are nearer to it get the room that is left"


def test_whoever_cannot_reach_another_base_flies_on(seat: tuple[Toolbox, Game]) -> None:
    tools, game = seat
    game.units[0].fighters = 10
    fighters(game, (1.0, 3.0), landing=1, fuel=5.0)
    tools.board.refresh()
    assert Reflexes(tools).run() == [] and not game.landed


# ---------------------------------------------------------------------------------------------------------------------
# One order, several goals


def test_several_places_get_a_plane_each_from_the_nearest_base(seat: tuple[Toolbox, Game]) -> None:
    tools, game = seat
    text = tools.order(["u2", "u1"], "attack", state="fighters", to="City 20; 0,30").text
    assert text == "Fighters to City 20: 1 from u1 (20 degrees, 100 s). Fighters to 30N 0E: 1 from u2 (10 degrees, 100 s)."
    assert [order["id"] for order in game.attacks] == [1, 2]


def test_places_for_which_nobody_is_left(seat: tuple[Toolbox, Game]) -> None:
    tools, game = seat
    text = tools.order(["u1"], "attack", state="fighters", to="City 10; City 20; City 30", count=2).text
    assert "Fighters to City 10: 1 from u1" in text and "Fighters to City 20: 1 from u1" in text
    assert "Nobody was left for City 30: several targets are shared out among the units. Name more units, or a higher count." in text and len(game.attacks) == 2


def test_a_place_that_no_base_reaches_among_others(seat: tuple[Toolbox, Game]) -> None:
    tools, game = seat
    text = tools.order(["u1", "u2"], "attack", state="fighters", to="City 60; City 20").text
    assert "City 60 is 60 degrees from u1, and a fighter has fuel for 45: it would be lost on the way." in text
    assert "Fighters to City 20: 1 from u1 (20 degrees, 100 s), 1 from u2" in text and len(game.attacks) == 2


def test_towards_a_place_goes_as_far_as_the_fuel_lasts(seat: tuple[Toolbox, Game]) -> None:
    tools, game = seat
    text = tools.order(["u1"], "attack", state="fighters", to="towards City 60").text
    assert text == "Fighters towards City 60: 1 from u1 (as far as Western Indian Ocean 0N 44E, 44 degrees, 100 s, no fuel to come back)."
    assert game.attacks[0]["lon"] == pytest.approx(44.0, abs=0.1) and game.attacks[0]["lat"] == pytest.approx(0.0, abs=0.1)
    game.attacks.clear()
    assert "Fighters towards City 20: 1 from u1 (20 degrees" in tools.order(["u1"], "attack", state="fighters", to="towards City 20").text


def test_a_ship_goes_on_firing_and_says_so(seat: tuple[Toolbox, Game]) -> None:
    """The game takes the order for as long as the target lives. Two models gave it again and again, with a count of five."""
    tools, game = seat
    game.units += [Unit(id=30, type="battleship", lon=30.0, lat=0.0, state="attack", fleet=2), Unit(id=31, type="battleship", lon=20.0, lat=0.0, state="attack", fleet=2)]
    game.answer = {"odds": 20.0, "pursuing": True}
    text = tools.order(["u30", "u31"], "attack", target="e9", count=5).text
    assert text == "u30, u31 attack e9 carrier, 20% to hit with each shot. They go on until it is sunk or out of sight. It is out of reach, so f2 sails there with all ships."
    assert len(game.attacks) == 2


def test_a_word_for_all_does_not_call_those_who_are_far_away(seat: tuple[Toolbox, Game]) -> None:
    """ "all bombers" at a submarine near the Azores took two over Chad and Siberia off their missions."""
    tools, game = seat
    game.units += [Unit(id=40, type="bomber", lon=30.0, lat=0.0, state="naval", fuel=90.0), Unit(id=41, type="bomber", lon=100.0, lat=0.0, state="naval", fuel=90.0)]
    text = tools.order(["all bombers"], "attack", target="e9").text
    assert [order["id"] for order in game.attacks] == [40] and "Left alone, because they are far from there: u41 (65 degrees). Name them if you mean them." in text
    tools.order(["all bombers", "u41"], "move", to="35,0")
    assert game.moved == [40, 41], "whoever is named goes"
    game.units = [unit for unit in game.units if unit.id != 40]
    game.attacks.clear()
    tools.order(["all bombers"], "attack", target="e9")
    assert [order["id"] for order in game.attacks] == [41], "if all are far away, they are meant"


def test_aircraft_in_the_air_share_several_places(seat: tuple[Toolbox, Game]) -> None:
    """The description of `to` promised it for all aircraft, and `move` answered that it knows no place called "Bogota; Brasilia; Lima"."""
    tools, game = seat
    game.units += [Unit(id=40, type="bomber", lon=9.0, lat=0.0, state="naval", fuel=90.0), Unit(id=41, type="bomber", lon=29.0, lat=0.0, state="naval", fuel=90.0)]
    text = tools.order(["u40", "u41"], "move", to="City 30; City 10").text
    assert text.startswith("u41 flies to City 30; u40 flies to City 10.") and game.moved == [41, 40]


# ---------------------------------------------------------------------------------------------------------------------
# Found by the test kit in a recorded session


def test_a_fleet_attacks_one_target_with_all_its_ships(seat: tuple[Toolbox, Game]) -> None:
    """Three targets were shared out ship by ship. The answer said that f1 sails to one and also to another, and ten fleets ended up at one spot, where four battleships went down at one blow."""
    tools, game = seat
    game.enemies = [Enemy(id=9, type="carrier", team=1, lon=35.0, lat=0.0), Enemy(id=8, type="battleship", team=1, lon=0.0, lat=-35.0)]
    game.units += [Unit(id=30 + index, type="battleship", lon=30.0 if index < 3 else 0.0, lat=0.0 if index < 3 else -25.0, state="attack", fleet=1 if index < 3 else 2) for index in range(6)]
    game.answer = {"odds": 20.0, "pursuing": True}
    text = tools.order(["all battleships"], "attack", target="e9, e8").text
    assert {(order["id"], order["target"]) for order in game.attacks} == {(30, 9), (31, 9), (32, 9), (33, 8), (34, 8), (35, 8)}
    assert text.count("so f1 sails there") == text.count("so f2 sails there") == 1
    game.attacks.clear()
    assert "They will be close together, and one missile sinks every ship within two degrees." in tools.order(["all battleships"], "attack", target="e9").text


def test_aircraft_land_at_the_nearest_of_the_bases_that_were_named(seat: tuple[Toolbox, Game]) -> None:
    """`to="airbase"` sent a fighter that was over its own base to another one, 21 degrees away."""
    tools, game = seat
    fighters(game, (0.0, 38.0), (1.0, 3.0), landing=None)
    tools.order(["all fighters"], "land", to="all airbases")
    assert game.landed == [(100, 2), (101, 1)]
    with pytest.raises(ToolFailure, match="all fighters is neither an airbase nor a carrier"):
        tools.order(["u100"], "land", to="all fighters")


def test_an_order_is_carried_out_by_those_who_are_left(seat: tuple[Toolbox, Game]) -> None:
    """Two players lost a volley each in the middle of a battle, because one of the units that they had named had been destroyed a moment before."""
    tools, game = seat
    text = tools.order(["u77", "u1", "f9"], "attack", state="fighters", to="City 20").text
    assert text == "Fighters to City 20: 1 from u1 (20 degrees, 100 s). Not there any more: u77, f9."
    with pytest.raises(ToolFailure, match=r"You have no unit u77\. It may have been destroyed\. You have no fleet f9"):
        tools.order(["u77", "f9"], "attack", state="fighters", to="City 20")
    with pytest.raises(ToolFailure, match="I do not understand the units"):
        tools.order(["u1", "the brave ones"], "attack", state="fighters", to="City 20")


def test_a_goal_that_nobody_is_left_for_is_no_refusal(seat: tuple[Toolbox, Game]) -> None:
    """Somebody had meant a list: first this one, then that one. "Refused" alarmed him, although everything he wanted for now was done."""
    tools, game = seat
    game.units.append(Unit(id=60, type="battleship", state="attack", lon=30.0, lat=0.0, fleet=3))
    game.enemies.append(Enemy(id=8, type="battleship", team=1, lon=36.0, lat=0.0))
    text = tools.order(["u60"], "attack", target="e9, e8").text
    assert "Refused" not in text and "Nobody was left for e" in text and "a fleet attacks one at a time" in text


def test_when_a_bomber_can_be_sent_is_worked_out() -> None:
    told = plain("Bombers can drop nukes from DEFCON 1 on, and that is in 506 seconds. This one would arrive in 74 seconds and turn back.")
    assert told.endswith("This one would arrive in 74 seconds and turn back. Only what is at least 50 degrees away can be ordered now. For this one, send it in 432 s.")
    assert plain(told) == told, "said once, also when two pass it on"


def test_who_hunts_a_submarine_that_is_out_of_sight() -> None:
    """Fourteen orders to attack a submarine that shows itself for less than a second at a time were refused, and nobody said that others hunt it without being told."""
    assert "attack it by themselves" in plain("You do not see that sub any more, for 1 seconds now.") and "by themselves" not in plain("You do not see that carrier any more, for 1 seconds now.")


def test_a_ceasefire_is_not_broken_by_an_order() -> None:
    """The game says that it is, eight times in one match, and the missile flies and the ceasefire stays."""
    assert plain("You have a cease fire with this team. Your order breaks it.").startswith("You have a ceasefire with this team. The order is carried out all the same, and the ceasefire stays")
