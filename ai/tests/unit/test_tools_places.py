"""Placing and sailing: where things end up when there is no room where they were wanted. The game here is a flat rule: some places are free, others are not."""

from __future__ import annotations

import dataclasses
import re
from typing import Any, Callable

import pytest

from defcon_ai import geo, ground
from defcon_ai.board import Board
from defcon_ai.errors import ApiError
from defcon_ai.models import Enemy, Fleet, Me, Spot, State, Status, Unit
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
        self.defcon = 5
        self.drops = 0                          # So many orders for buildings are accepted and forgotten
        self.lands = list[str]()                # Our territories, for what goes by the real map

    def status(self) -> Status:
        return Status(phase="playing", team=0, defcon=self.defcon, speed=1)

    def state(self, *_: str) -> State:
        return State(time=1.0, defcon=self.defcon, me=Me(team=0, territories=self.lands, units_left=dict(self.left)), units=list(self.units), fleets=list(self.fleets))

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


def real_seat(territory: str) -> tuple[Toolbox, Game]:
    """The same with the land and the waters of a real territory."""
    land, sea = set(ground.spots([territory], afloat=False)), set(ground.spots([territory], afloat=True))

    def among(points: set[tuple[float, float]]) -> Callable[[float, float], bool]:
        return lambda lon, lat: (float((round(lon / 3) * 3 + 180) % 360 - 180), float(round(lat / 3) * 3)) in points

    tools, game = seat(land=among(land), sea=among(sea))
    game.lands = [territory]
    return tools, game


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
    with pytest.raises(ToolFailure, match=r"There is no room for a fleet of 6 within 5 degrees of 40N 60E\. A formation of 6 ships does not fit there\. There is room at "):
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
    assert "Close together will be f1 and f0 (0 degrees). That is good in a battle. From DEFCON 1 on, one missile sinks every ship within two degrees." in text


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


@pytest.mark.parametrize("told, straight, words", [
    (1030, 995, "1030 s"), (1399, 743, "about 802 s"), (3427, 2135, "about 2306 s"), (1465, 460, "about 690 s, as there is no straight way"), (15502, 2475, "up to 15502 s, because it has to go a long way round")])
def test_how_long_a_voyage_really_takes(told: float, straight: float, words: str) -> None:
    """The game plans over a coarse net. The first four were measured: they took 1001, 847, 2292 and 662 s. "1468 to 2391 s" left a player in doubt whether his submarines would be there in time."""
    assert geo.sailing_time(told, straight)[1] == words


def test_the_time_of_the_game_is_an_upper_limit() -> None:
    tools, game = seat()
    game.place_fleet(["battleship"] * 6, -20.0, 10.0)
    game.fleets[0].units = [1]
    game.units.append(Unit(id=1, type="battleship", lon=-20.0, lat=10.0, fleet=0))
    assert "about 1080 s" in tools.order(["f0"], "move", to="-20,40").text


def test_a_fleet_goes_as_near_as_its_formation_fits() -> None:
    tools, game = seat()
    game.place_fleet(["battleship"] * 6, -20.0, 40.0)
    game.fleets[0].units = [1]
    game.units.append(Unit(id=1, type="battleship", lon=-20.0, lat=40.0, fleet=0))
    text = tools.order(["f0"], "move", to="-6,40").text             # Only two degrees of water are left there
    assert game.sailed[0][1] <= -8 and "degrees from 40N 6W, because too close to the coast" in text
    with pytest.raises(ToolFailure, match="No fleet of this size can go there, nor within 9 degrees of it."):
        tools.order(["f0"], "move", to="40,40")


def test_a_fleet_starts_beside_another_if_the_place_is_given_in_numbers() -> None:
    """Somebody asked for a place seven degrees from another fleet and got one nine degrees from there. That is 450 of the 1800 seconds that a submarine has, and nothing can be taken back."""
    tools, game = seat()
    tools.place("fleet", 1, "-20,40", ["sub"] * 4)
    text = tools.place("fleet", 1, "-15,40", ["sub"] * 4).text
    assert [(fleet.lon, fleet.lat) for fleet in game.fleets] == [(-20.0, 40.0), (-15.0, 40.0)] and "degrees from" not in text
    tools.place("fleet", 1, "Northeast Atlantic", ["battleship"] * 3)
    tools.place("fleet", 1, "Northeast Atlantic", ["battleship"] * 3)
    first, second = [(fleet.lon, fleet.lat) for fleet in game.fleets[2:]]
    assert geo.distance(*first, *second) >= BETWEEN_FLEETS, "whoever names a sea leaves it to the tool"


def test_seas_that_no_ship_can_enter_are_called_so() -> None:
    tools, game = navy(1)
    with pytest.raises(ToolFailure, match="No ship can enter the Eastern Mediterranean. Seas near there: ") as refused:
        tools.order(["f0"], "move", to="Eastern Mediterranean")
    assert "of this size" not in refused.value.message


def test_where_fleets_can_start_is_told_before_anything_is_placed() -> None:
    """Two models learned it from the answer to their first order, which had put six submarines into the wrong ocean."""
    tools, _ = real_seat("europe")
    tools.board.refresh()
    text = tools.waters()
    assert text.startswith("Your fleets start in your own waters: ") and "No ship can enter: " in text and "Mediterranean" in text
    assert "Norwegian Sea 63-69N 12W-9E" in text, "how far it goes, because a fleet cannot be taken back and somebody asked with real ones"
    assert "own waters" not in tools.place("silo", 1).text, "that belongs into the first report, and not under every building"


def test_waters_across_the_date_line() -> None:
    text = "; ".join(ground.waters(["russia"]))
    assert "North Pacific 24-54N 165E-162W" in text and "Barents Sea 72-78N 27-54E" in text


@pytest.mark.parametrize("territory", ["africa", "europe", "north_america", "russia", "south_america", "south_asia"])
def test_every_territory_has_ground_and_water(territory: str) -> None:
    """And its largest cities stand on it, which no net of three degrees can miss by more than one of its steps."""
    land, sea = ground.spots([territory], afloat=False), ground.spots([territory], afloat=True)
    assert len(land) > 90 and len(sea) > 90 and not set(land) & set(sea)


@pytest.mark.parametrize("what, wish, lon, lat, most", [("fleet", "towards London", 0.0, 52.0, 40.0), ("radar", "towards Mexico City", -99.0, 19.0, 68.0), ("silo", "towards New York", -74.0, 41.0, 62.0)])
def test_towards_is_never_the_other_side_of_the_country(what: Any, wish: str, lon: float, lat: float, most: float) -> None:
    """Russia's fleet "towards London" stood in the Bering Sea, 73 degrees from there, because three others lay in the Arctic. Its radar station "towards Mexico City" was in the Kara Sea."""
    tools, game = real_seat("russia")
    tools.resolver.place = lambda text, exact=False: (text, lon, lat)                   # type: ignore[method-assign, assignment]  # There are no cities in this game
    if what == "fleet":
        for x, y in ((33.0, 75.0), (42.0, 75.0), (36.0, 84.0)):
            game.place_fleet(["sub"] * 4, x, y)
    tools.place(what, 1, wish, ["battleship"] * 6 if what == "fleet" else None)
    thing = game.fleets[-1] if what == "fleet" else game.units[0]
    assert geo.distance(thing.lon, thing.lat, lon, lat) < most


@pytest.mark.parametrize("name, lon, lat", [("Europe", 8, 54), ("south asia", 90, 21), ("North America", -108, 46), ("Africa", 15, 0)])
def test_territories_are_places(name: str, lon: float, lat: float) -> None:
    """The briefing says "you hold Europe", and "Europe" was no place to look at."""
    found = seat()[0].resolver.place(name)
    assert found[0] == f"the middle of {name.title()}" and geo.distance(found[1], found[2], lon, lat) < 3


def test_towards_a_place_is_the_nearest_water_and_not_another_ocean() -> None:
    """Two fleets "towards New York" stood in two oceans. The game's first suggestion is where a fleet can manoeuvre best."""
    tools, game = seat()
    real = game.suggest_placement

    def worst_first(type: str, count: int, near: Any = None) -> Any:
        return sorted(real(type, count, near), key=lambda spot: -geo.distance(spot.lon, spot.lat, *(near or (0.0, 0.0))))

    game.suggest_placement = worst_first                                # type: ignore[method-assign]
    tools.place("fleet", 2, "towards -60,40", ["sub"] * 4)
    ways = [geo.distance(fleet.lon, fleet.lat, -60.0, 40.0) for fleet in game.fleets]
    nearest = min(geo.distance(spot.lon, spot.lat, -60.0, 40.0) for spot in real("sub", 12, (-60.0, 40.0)))
    assert ways[0] == pytest.approx(nearest, abs=0.1) and geo.distance(game.fleets[0].lon, game.fleets[0].lat, game.fleets[1].lon, game.fleets[1].lat) >= BETWEEN_FLEETS


# ---------------------------------------------------------------------------------------------------------------------
# On the way


def test_a_fleet_sails_from_place_to_place_by_itself() -> None:
    """Two players sailed every fleet by hand in two or three legs, and had to remember the next one whenever a fleet arrived."""
    tools, game = navy(1)
    text = tools.order(["f0"], "move", to="-20,20; -20,40; -25,30").text
    assert "and from there on by itself to 40N 20W, then to 30N 25W" in text
    fleet = game.fleets[0]
    assert (fleet.target["lon"], fleet.target["lat"]) == (-20.0, 20.0) and tools.sail_on() == [], "it is on its way"
    for goal in ((-20.0, 40.0), (-25.0, 30.0)):
        fleet.lon, fleet.lat, fleet.moving = fleet.target["lon"], fleet.target["lat"], False
        tools.board.refresh()
        assert len(tools.sail_on()) == 1 and (fleet.target["lon"], fleet.target["lat"]) == goal
    fleet.lon, fleet.lat, fleet.moving = -25.0, 30.0, False
    tools.board.refresh()
    assert tools.sail_on() == [] and not tools._ways


def test_a_new_order_or_a_stop_ends_the_way() -> None:
    tools, game = navy(2)
    tools.order(["f0", "f1"], "move", to="-20,20; -20,40")
    tools.order(["f0"], "move", to="-30,20")
    game.fleets[1].moving = False                                       # Its submarines came up in the middle of the way
    tools.board.refresh()
    assert tools.sail_on() == [] and not tools._ways


def test_an_order_that_the_game_forgets_is_given_again_and_then_told() -> None:
    """Twice a fleet "sailed" to a place seven degrees on, and stood still until the war came."""
    tools, game = navy(1)
    move, forgotten = game.move_fleet, [1]

    def forgetful(fleet: int, lon: float, lat: float) -> None:
        if forgotten[0]:
            forgotten[0] -= 1
        else:
            move(fleet, lon, lat)

    game.move_fleet = forgetful                                         # type: ignore[method-assign]
    assert "does not sail there" not in tools.order(["f0"], "move", to="-20,40").text and game.fleets[0].moving
    game.fleets[0].moving, forgotten[0] = False, 9
    assert "The game took the order for f0, but it does not sail there." in tools.order(["f0"], "move", to="-20,20").text


def test_every_place_that_is_refused_is_named() -> None:
    """ "Refused 2 times: ... c2" left out c3, because numbers were not looked at, and the 3 of c3 is one."""
    from defcon_ai.toolbox import Remarks
    remarks = Remarks()
    for reason, unit in (("There is no legal spot for a radar within 5 degrees of c2.", ""), ("There is no legal spot for a radar within 5 degrees of c3.", ""), ("No room within 10 degrees of 44N 39E.", ""),
                         ("No room within 10 degrees of 64N 31E.", ""), ("Carrier 57: that is 46.9 degrees away.", "u57"), ("Carrier 58: that is 51.2 degrees away.", "u58")):
        remarks.refuse(reason, unit)
    text = remarks.refusals
    assert all(name in text for name in ("c2", "c3", "44N 39E", "64N 31E")) and "Refused for u57, u58: " in text and text.count("degrees away") == 1


def test_what_was_never_placed_is_lost_and_not_placed() -> None:
    tools, game = seat()
    tools.place("silo", 4)
    game.defcon = 3
    game.left = dict.fromkeys(game.left, 0)
    with pytest.raises(ToolFailure, match=r"Nothing can be placed any more since DEFCON 3 began\. What was left then is lost: 2 silo, 7 radar, 4 airbase, 12 battleship, 12 carrier, 12 sub\."):
        tools.place("radar", 7)


def test_several_places_are_several_things() -> None:
    """ "Berlin; Moscow; Lagos" without a count was one silo in Berlin."""
    tools, game = seat()
    assert tools.place("silo", near="10,40; -5,40; 10,50").text.startswith("Placed 3 silo") and len(game.units) == 3
    assert tools.place("silo", near="10,60").text.startswith("Placed 1 silo")


def test_cancel_stops_a_fleet() -> None:
    """Somebody wanted his ships to stay where they were, and there was no word for that."""
    tools, game = seat()
    game.place_fleet(["battleship"] * 2, -20.0, 40.0)
    game.fleets[0].units, game.units = [1, 2], [Unit(id=id, type="battleship", lon=-20.0, lat=40.0, fleet=0) for id in (1, 2)]
    tools.client.request = lambda method, params: {"results": [{"result": {}} for _ in params["orders"]]}           # type: ignore[method-assign, assignment, misc]
    tools.order(["f0"], "move", to="-30,40")
    assert game.fleets[0].moving
    game.fleets[0].lon = -24.0
    assert "f0 stops" in tools.order(["f0"], "cancel").text and game.sailed[-1] == (0, -24.0, 40.0)


# ---------------------------------------------------------------------------------------------------------------------
# Why a voyage takes longer than its way


class Strait(Game):
    """Open sea with an island at 60N 20W. The game sails far round it, unless both parts of the way keep clear of it."""

    def __init__(self) -> None:
        super().__init__(sea=lambda lon, lat: True)
        self.foes: list[Enemy] = []

    def state(self, *sections: str) -> State:
        return dataclasses.replace(super().state(*sections), enemies=list(self.foes))

    def straight(self, lon1: float, lat1: float, lon2: float, lat2: float) -> bool:
        return all(geo.distance(*geo.between(lon1, lat1, lon2, lat2, part / 40), -20.0, 60.0) > 2.0 for part in range(41))

    def can_move_fleet(self, fleet: int, lon: float, lat: float) -> dict[str, Any]:
        here = self.fleets[fleet]
        arc = geo.distance(here.lon, here.lat, lon, lat)
        far = arc if self.straight(here.lon, here.lat, lon, lat) else 2.4 * arc
        return {"ok": True, "distance": far, "eta": far / 0.0075, "reason": None}            # The speed of this moment, beside others

    def measure(self, start: tuple[float, float], end: tuple[float, float]) -> dict[str, Any]:
        return {"ship_distance": geo.distance(*start, *end) * (1.0 if self.straight(*start, *end) else 2.4)}


def strait(ships: str = "battleship") -> tuple[Toolbox, Strait]:
    game = Strait()
    game.fleets.append(Fleet(id=0, lon=-32.0, lat=60.0, units=[1]))
    game.units.append(Unit(id=1, type=ships, lon=-32.0, lat=60.0, fleet=0))
    return Toolbox(Board(game), confirm_for=0.0), game                       # type: ignore[arg-type]


def test_a_place_between_is_named_when_the_straight_way_is_blocked() -> None:
    """A fleet sailed north along Svalbard for "113 s" of way, and two models found out by themselves that a point between is the cure. Now the tool names it, ready to be given back."""
    tools, game = strait()
    text = tools.order(["f0"], "move", to="60N 8W").text
    match = re.search(r'\(by way of (\S+ \S+) it goes straight all the time and takes (\d+) s: to="([^"]+)"\)', text)
    assert match and match[3] == f"{match[1]}; 60N 8W" and 360 < int(match[2]) < 520, text
    text = tools.order(["f0"], "move", to=match[3]).text
    assert "as there is no straight way" not in text and "from there on by itself to 60N 8W" in text and game.straight(-32.0, 60.0, *game.sailed[-1][1:])


def test_the_speed_of_this_moment_does_not_count() -> None:
    """ "f5 sails to 45N 27W, 794 s" for six degrees: the game reckons with the speed that a fleet has just now, and among foreign ships that is a fifth."""
    tools, _ = strait()
    assert "f0 sails to Northeast Atlantic 54N 32W, 200 s." in tools.order(["f0"], "move", to="54N 32W").text


@pytest.mark.parametrize("ships, far, words", [("battleship", 7.0, ", and longer because warships of t1 are 7 degrees from it: that near, a fleet makes 49% of its speed."), ("battleship", 12.0, "s."), ("sub", 3.0, "s.")])
def test_foreign_warships_slow_a_fleet_down(ships: str, far: float, words: str) -> None:
    tools, game = strait(ships)
    game.foes = [Enemy(id=9, type="carrier", team=1, lon=-32.0, lat=60.0 + far, visible=True), Enemy(id=10, type="sub", team=1, lon=-32.0, lat=60.5, visible=True)]
    text = tools.order(["f0"], "move", to="50N 32W").text
    assert text.endswith(words) and ("speed" in text) == ("speed" in words)
