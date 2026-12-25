"""Placing and sailing: where things end up when there is no room where they were wanted. The game here is a flat rule: some places are free, others are not."""

from __future__ import annotations

from typing import Any, Callable

import pytest

from defcon_ai import geo
from defcon_ai.board import Board
from defcon_ai.errors import ApiError
from defcon_ai.models import Fleet, Me, Spot, State, Status, Unit
from defcon_ai.resolver import around
from defcon_ai.toolbox import BETWEEN_FLEETS, Toolbox
from defcon_ai.tooling import ToolFailure


class Game:
    """Land lies east of the meridian, sea west of it. Everything that is placed stands there at once."""

    def __init__(self, land: Callable[[float, float], bool] = lambda lon, lat: 0 <= lon < 30, sea: Callable[[float, float], bool] = lambda lon, lat: -40 < lon < -5) -> None:
        self.land, self.sea = land, sea
        self.units: list[Unit] = []
        self.fleets: list[Fleet] = []
        self.left = {"silo": 6, "radar": 7, "airbase": 4, "battleship": 12, "carrier": 12, "sub": 12}
        self.sailed: list[tuple[int, float, float]] = []
        self.questions = 0                      # About fleets
        self.drops = 0                          # So many orders for buildings are accepted and forgotten

    def status(self) -> Status:
        return Status(phase="playing", team=0, defcon=5, speed=1)

    def state(self, *_: str) -> State:
        return State(time=1.0, defcon=5, me=Me(team=0, units_left=dict(self.left)), units=list(self.units), fleets=list(self.fleets))

    def events(self, since: int = 0, limit: int = 100) -> tuple[list[Any], int]:
        return [], 0

    def can_place(self, type: str, lon: float, lat: float) -> tuple[bool, str]:
        if type in ("silo", "radar", "airbase"):
            if any(geo.distance(lon, lat, unit.lon, unit.lat) <= 5 for unit in self.units):
                return False, "Too close to silo 1: 2.0 degrees, and it has to be more than 5."
            return (True, "") if self.land(lon, lat) else (False, f"That is sea. A {type} has to be on land. Try suggest_placement.")
        return (True, "") if self.sea(lon, lat) else (False, "That is land, or water too narrow for ships. Try suggest_placement.")

    def suggest_placement(self, type: str, count: int = 1, near: tuple[float, float] | None = None) -> list[Spot]:
        assert count <= 20, "the game gives twenty at most"
        spots = [Spot(lon=lon, lat=lat, max_ships=6) for lat in range(0, 60, 8) for lon in range(-60, 60, 8) if self.can_place(type, lon, lat)[0]]
        return sorted(spots, key=lambda spot: geo.distance(spot.lon, spot.lat, *(near or (0.0, 40.0))))[:count]

    def request(self, method: str, params: dict[str, Any]) -> Any:
        assert method == "batch"
        for order in params["orders"]:
            place = order["params"]
            if self.drops:
                self.drops -= 1
                continue
            self.units.append(Unit(id=len(self.units) + 1, type=place["type"], lon=place["lon"], lat=place["lat"], state="defend"))
            self.left[place["type"]] -= 1
        return {"results": [{"result": {}} for _ in params["orders"]]}

    def place_fleet(self, ships: list[str], lon: float, lat: float) -> int:
        if not (self.sea(lon - 3, lat) and self.sea(lon + 3, lat)):
            raise ApiError("A formation of 6 ships does not fit there.", "invalid_position")
        self.fleets.append(Fleet(id=len(self.fleets), lon=lon, lat=lat, units=[]))
        for ship in ships:
            self.left[ship] -= 1
        return len(self.fleets) - 1

    def can_move_fleet(self, fleet: int, lon: float, lat: float) -> dict[str, Any]:
        self.questions += 1
        ok = self.sea(lon - 3, lat) and self.sea(lon + 3, lat)
        here = self.fleets[fleet]
        arc = geo.distance(here.lon, here.lat, lon, lat)
        return {"ok": ok, "distance": 2 * arc, "eta": 2 * arc / 0.03, "reason": None if ok else "Too close to the coast for a formation of 6 ships."}

    def move_fleet(self, fleet: int, lon: float, lat: float) -> None:
        self.sailed.append((fleet, lon, lat))
        self.fleets[fleet].moving, self.fleets[fleet].target = True, {"lon": lon, "lat": lat}


def seat(**rules: Any) -> tuple[Toolbox, Game]:
    game = Game(**rules)
    return Toolbox(Board(game), confirm_for=0.05), game             # type: ignore[arg-type]


def test_rings_go_from_the_inside_out() -> None:
    ways = [(far, geo.distance(10.0, 60.0, lon, lat)) for far, lon, lat in around(10.0, 60.0, 9.0)]
    assert ways[0] == (0.0, 0.0) and [far for far, _ in ways] == sorted(far for far, _ in ways)
    assert all(told == pytest.approx(real, abs=0.01) for told, real in ways) and ways[-1][0] == 9.0


def test_a_building_goes_where_it_is_wanted() -> None:
    tools, game = seat()
    text = tools.place("silo", 2, "10,40; 20,50").text
    assert [(unit.lon, unit.lat) for unit in game.units] == [(10.0, 40.0), (20.0, 50.0)]
    assert "degrees from" not in text and "Still to place: 4 silo" in text


def test_a_building_that_cannot_be_there_goes_beside_it_and_says_so() -> None:
    tools, game = seat()
    text = tools.place("silo", 1, "-2.5,40").text                   # At sea, about two degrees from the coast
    assert 0 <= game.units[0].lon < 2
    assert "(2 degrees from 40N 2W. That is sea. A silo has to be on land)" in text and "suggest_placement" not in text


def test_a_building_does_not_go_far_away_without_being_asked() -> None:
    """The domino of the first playtest: Crete became Romania, and nobody said a word."""
    tools, game = seat()
    with pytest.raises(ToolFailure, match=r"There is no legal spot for a silo within 5 degrees of 40N 30W\. That is sea.* There is room at .*\(2\d degrees away\)"):
        tools.place("silo", 1, "-30,40")
    assert not game.units


def test_several_at_one_place_stand_side_by_side() -> None:
    tools, game = seat()
    tools.place("silo", 3, "10,40")
    assert len(game.units) == 3 and max(geo.distance(unit.lon, unit.lat, 10, 40) for unit in game.units) < 8
    assert all(geo.distance(a.lon, a.lat, b.lon, b.lat) > 5 for a in game.units for b in game.units if a is not b)


def test_towards_a_place_is_as_near_as_one_may() -> None:
    tools, game = seat()
    tools.place("silo", 1, "towards 100,10")
    tools.place("fleet", 1, "towards -90,10", ["sub"] * 6)
    assert game.units[0].lon >= 20 and game.fleets[0].lon <= -30


def test_more_than_the_game_suggests_at_once() -> None:
    tools, game = seat()
    game.left["radar"] = 21                                         # Three territories
    text = tools.place("radar", 21).text
    assert text.startswith("Placed 21 radar")


def test_a_fleet_starts_where_it_is_wanted_or_nowhere() -> None:
    tools, game = seat()
    assert "f0" in tools.place("fleet", 1, "-20,40", ["battleship"] * 6).text and (game.fleets[0].lon, game.fleets[0].lat) == (-20.0, 40.0)
    with pytest.raises(ToolFailure, match=r"There is no room for a fleet of 6 within 9 degrees of 40N 60E\. A formation of 6 ships does not fit there\. There is room at "):
        tools.place("fleet", 1, "60,40", ["sub"] * 6)
    assert len(game.fleets) == 1


def navy(number: int, ships: int = 6) -> tuple[Toolbox, Game]:
    """So many fleets that lie on top of each other in the south."""
    tools, game = seat()
    game.left = dict.fromkeys(game.left, 200)
    for id in range(number):
        game.place_fleet(["battleship"] * 6, -20.0, 5.0)
        game.fleets[id].units = [1000 + 10 * id + ship for ship in range(ships)]
        game.units += [Unit(id=unit, type="battleship", lon=-20.0, lat=5.0, fleet=id) for unit in game.fleets[id].units]
    return tools, game


def test_fleets_that_are_sent_to_one_sea_keep_apart() -> None:
    """One missile sank three fleets that had been sent to the same point."""
    tools, game = navy(3)
    text = tools.order(["f0", "f1", "f2"], "move", to="Northeast Atlantic").text
    goals = [(lon, lat) for _, lon, lat in game.sailed]
    assert goals[0] == (-20.0, 50.0) and len(goals) == 3
    assert all(geo.distance(*a, *b) >= BETWEEN_FLEETS for a in goals for b in goals if a is not b)
    assert text.count("Fleets keep apart from each other") == 1


def test_no_two_fleets_are_ever_sent_to_one_point() -> None:
    """There were nine of them at one point when the room had run out, and three battleships went down there at one blow."""
    tools, game = navy(14)
    text = tools.order(["all fleets"], "move", to="Northeast Atlantic").text
    goals = [(lon, lat) for _, lon, lat in game.sailed]
    assert len(goals) >= 8 and all(geo.distance(*a, *b) >= 4 for a in goals for b in goals if a is not b)
    assert len(goals) == 14 or "so they stay where they are" in text
    assert game.questions <= 250 + 2 * len(goals), "the game is asked about each point once, not once for every fleet"


def test_numbers_are_meant_as_they_are_said() -> None:
    """Whoever wants two fleets in one place, to fight together, says where in numbers."""
    tools, game = navy(2)
    text = tools.order(["f0", "f1"], "move", to="-20,40").text
    assert [(lon, lat) for _, lon, lat in game.sailed] == [(-20.0, 40.0), (-20.0, 40.0)]
    assert "Close together will be f1 and f0 (0 degrees). One missile sinks every ship within two degrees." in text


def test_a_goal_on_land_does_not_cost_a_thousand_questions() -> None:
    tools, game = navy(12)
    with pytest.raises(ToolFailure, match=r"^Refused for f0, f1, f2, f3, f4, f5 and 6 more: No fleet of this size can go there, nor within 9 degrees of it\. .* Seas near there: ") as refused:
        tools.order(["all fleets"], "move", to="60,40")
    assert game.questions < 300 and len(refused.value.message) < 400


def test_what_stands_in_its_own_way_is_said_once() -> None:
    tools, _ = seat()
    text = tools.place("silo", 5, "10,40").text
    assert text.count("degrees from 40N 10E)") == 4 and text.count("Buildings keep 5 degrees between them.") == 1
    text = tools.place("fleet", 3, "-20,40", ["sub"] * 4).text
    assert text.count("degrees from 40N 20W)") == 2 and text.count("Fleets keep away from each other.") == 1


def test_an_order_that_the_game_drops_is_given_again_elsewhere() -> None:
    """It accepted a silo exactly five degrees from another one, and never built it."""
    tools, game = seat()
    game.drops = 1
    text = tools.place("silo", 2, "10,40").text
    assert text.startswith("Placed 2 silo") and len(game.units) == 2


def test_the_time_of_the_game_is_an_upper_limit() -> None:
    """It plans over a coarse net. Fleets that had been told 1465, 1259 and 2058 s were there after 662, 856 and 1218."""
    tools, game = seat()
    game.place_fleet(["battleship"] * 6, -20.0, 10.0)
    game.fleets[0].units = [1]
    game.units.append(Unit(id=1, type="battleship", lon=-20.0, lat=10.0, fleet=0))
    assert "1000 to 2000 s" in tools.order(["f0"], "move", to="-20,40").text


def test_a_fleet_goes_as_near_as_its_formation_fits() -> None:
    tools, game = seat()
    game.place_fleet(["battleship"] * 6, -20.0, 40.0)
    game.fleets[0].units = [1]
    game.units.append(Unit(id=1, type="battleship", lon=-20.0, lat=40.0, fleet=0))
    text = tools.order(["f0"], "move", to="-6,40").text             # Only two degrees of water are left there
    assert game.sailed[0][1] <= -8 and "degrees from 40N 6W, because too close to the coast" in text
    with pytest.raises(ToolFailure, match="No fleet of this size can go there, nor within 9 degrees of it."):
        tools.order(["f0"], "move", to="40,40")
