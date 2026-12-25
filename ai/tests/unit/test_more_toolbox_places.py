"""Placing and sailing once more, at a coast made by hand that keeps the rules of the real game: who gets what when there is less than was wanted, what becomes of an order
that the game refuses or forgets, where fleets go that are sent to one another or to a full sea, how they go on from place to place, and whether the answer is true."""

from __future__ import annotations

import copy
import re
from typing import Any, Callable, Sequence

import pytest

from defcon_ai import geo, toolbox
from defcon_ai.autopilot import Autopilot
from defcon_ai.board import Board
from defcon_ai.doctrine import Doctrine
from defcon_ai.errors import ApiError, DefconError
from defcon_ai.models import BUILDINGS, City, Fleet, Me, Spot, State, Status, Team, Unit
from defcon_ai.toolbox import BETWEEN_FLEETS, Toolbox
from defcon_ai.tooling import ToolFailure, tools_of
from defcon_testkit import defect
from defcon_testkit.world import Clock

Place = tuple[float, float]


class Coast:
    """Our land lies east of the meridian, our waters west of it. The game answers as the real one was seen to (docs/AGENT_API_OBSERVED.md). It suggests twenty places at
    most. Buildings need more than five degrees between them, and the second of two that are ordered in one go nearer than that is accepted and never stands. Six ships need
    three degrees of water around them. A fleet comes to lie a few hundredths of a degree before its goal. Nobody can give orders while the match is paused."""

    def __init__(self, **left: int) -> None:
        self.left = {"silo": 6, "radar": 7, "airbase": 4, "battleship": 12, "carrier": 12, "sub": 12, **left}
        self.units: list[Unit] = []
        self.fleets: list[Fleet] = []
        self.time = 400.0
        self.good: list[Place] = [(float(lon), float(lat)) for lat in range(24, 70, 8) for lon in range(4, 40, 8)]          # Where the game would build, the best first
        self.room: Callable[[float, float], int] = lambda lon, lat: max(0, min(6, int(-2 * lon)))       # How many ships of a formation fit there
        self.forgets: Callable[[float, float], bool] = lambda lon, lat: False           # Where a building is accepted and never stands
        self.clock, self.late = Clock(), 0.0            # A building stands so many seconds after its order. The clock stands still unless the tools have it, too
        self.coming: list[tuple[float, tuple[str, float, float]]] = []
        self.deaf: set[int] = set()                     # Fleets for which the game takes an order and forgets it
        self.sinking: set[int] = set()                  # Fleets that go down when the next order is given
        self.pause_after: int | None = None             # So many orders are still taken, then somebody pauses the match
        self.ordered: list[tuple[str, float, float]] = []           # Buildings, whatever became of them
        self.sent: list[tuple[int, float, float]] = []              # Fleets and aircraft
        self.tools = Toolbox(Board(self), confirm_for=0.0)          # type: ignore[arg-type]
        self.look()

    # What a language model does and reads

    def use(self, tool: str, **arguments: Any) -> str:
        return tools_of(self.tools, [tool])[0].call(arguments).text

    def heard(self, tool: str, **arguments: Any) -> str:
        """The same, also when it is refused."""
        try:
            return self.use(tool, **arguments)
        except DefconError as refusal:
            return refusal.message

    def sail(self, to: str, *fleets: str) -> str:
        return self.use("order", units=list(fleets) or ["all fleets"], action="move", to=to)

    # What a test makes happen

    def look(self) -> None:
        self.tools.board.refresh()

    def lies(self, lon: float, lat: float, ships: int = 6, type: str = "battleship", state: str = "") -> None:
        """One more fleet of ours: f0, f1 and so on, with the units u100, u101 ..., u200 ..."""
        number = len(self.fleets)
        self.fleets.append(Fleet(id=number, lon=lon, lat=lat, units=[100 * (number + 1) + index for index in range(ships)]))
        self.units += [Unit(id=id, type=type, lon=lon, lat=lat, state=state, fleet=number) for id in self.fleets[-1].units]
        self.look()

    def arrive(self) -> None:
        """Everybody who sails is there: 0.05 degrees before his goal, as the tapes show it."""
        for fleet in self.fleets:
            if fleet.moving and fleet.target:
                goal = fleet.target["lon"], fleet.target["lat"]
                fleet.lon, fleet.lat = geo.destination(*goal, geo.bearing(*goal, fleet.lon, fleet.lat), 0.05)
                fleet.moving, fleet.target = False, None
        self.look()

    # What a test wants to know

    def buildings(self) -> list[tuple[str, float, float]]:
        self.look()
        return [(unit.type, unit.lon, unit.lat) for unit in self.units if unit.type in BUILDINGS]

    def goals(self) -> dict[int, Place]:
        """Where each fleet was sent last."""
        return {id: (lon, lat) for id, lon, lat in self.sent}

    # What the game does

    def status(self) -> Status:
        return Status(phase="playing", team=0, defcon=4, next_defcon_in=300.0, speed=1.0, time=self.time)

    def state(self, *_: str) -> State:
        for due, (type, lon, lat) in self.coming:       # The server looks at each of them once more, and says nothing
            if due <= self.clock.now and not self._against(type, lon, lat) and not self.forgets(lon, lat):
                self.units.append(Unit(id=len(self.units) + 1, type=type, lon=lon, lat=lat, state="defend"))
                self.left[type] -= 1
        self.coming = [entry for entry in self.coming if entry[0] > self.clock.now]
        teams = [Team(id=1, name="Red", kind="cpu"), Team(id=2, name="Blue", kind="cpu")]
        cities = [City(id=100000 + team, name=name, team=team, lon=lon, lat=lat, population=10_000_000)
                  for team, (name, lon, lat) in enumerate((("Home", 20.0, 50.0), ("Red Town", 60.0, 60.0), ("Blue Town", -90.0, 40.0)))]
        return copy.deepcopy(State(time=self.time, defcon=4, me=Me(team=0, units_left=dict(self.left)), teams=teams, cities=cities, units=self.units, fleets=self.fleets))

    def events(self, since: int = 0, limit: int = 100) -> tuple[list[Any], int]:
        return [], 0

    def _take_order(self) -> None:
        if self.pause_after == 0:
            raise ApiError("The game is paused, and nobody can give orders until it goes on. Somebody has asked for speed 0, see speed_requests in status.", "not_permitted")
        self.pause_after = self.pause_after - 1 if self.pause_after else None
        self.fleets = [fleet for fleet in self.fleets if fleet.id not in self.sinking]

    def _against(self, type: str, lon: float, lat: float) -> str:
        """What is wrong with this place for a building."""
        for unit in self.units:
            if unit.type in BUILDINGS and (far := geo.distance(lon, lat, unit.lon, unit.lat)) < 5.0 + 1e-6:
                return f"Too close to {unit.type} {unit.id}: {far:.1f} degrees, and it has to be more than 5. Try suggest_placement."
        return "" if 0 <= lon < 40 else f"That is sea. A {type} has to be on land. Try suggest_placement."

    def can_place(self, type: str, lon: float, lat: float) -> tuple[bool, str]:
        return not self._against(type, lon, lat), self._against(type, lon, lat)

    def suggest_placement(self, type: str, count: int = 1, near: Place | None = None) -> list[Spot]:
        if not 1 <= count <= 20:
            raise ApiError("The parameter 'count' has to be between 1 and 20.", "bad_params")
        if type in BUILDINGS:
            places = [place for place in self.good if not self._against(type, *place)]
        else:
            places = [(float(lon), float(lat)) for lat in range(24, 70, 8) for lon in range(-40, 0, 8) if self.room(lon, lat)]
        if near:
            x, y = near
            places.sort(key=lambda place: geo.distance(place[0], place[1], x, y))
        return [Spot(lon=lon, lat=lat, max_ships=None if type in BUILDINGS else self.room(lon, lat)) for lon, lat in places[:count]]

    def request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        assert method == "batch"
        answers: list[dict[str, Any]] = []
        for order in params["orders"]:
            try:
                self._take_order()
                answers.append({"result": self._build(**order["params"]) if order["method"] == "place" else {}})
            except ApiError as error:
                answers.append({"error": {"code": error.code, "message": error.message}})
        return {"results": answers}

    def _build(self, type: str, lon: float, lat: float) -> dict[str, Any]:
        """Held against what stands already, and not against what is on its way."""
        self.ordered.append((type, lon, lat))
        if wrong := self._against(type, lon, lat):
            raise ApiError(wrong, "invalid_position")
        self.coming.append((self.clock.now + self.late, (type, lon, lat)))
        return {"left": self.left[type] - 1}

    def place_fleet(self, ships: Sequence[str], lon: float, lat: float) -> int:
        self._take_order()
        if len(ships) > self.room(lon, lat) or any(geo.distance(lon, lat, fleet.lon, fleet.lat) < (len(ships) + len(fleet.units)) / 2 for fleet in self.fleets):
            raise ApiError(f"A formation of {len(ships)} ships does not fit there. That is land, or water too narrow for ships. Try suggest_placement.", "invalid_position")
        self.lies(lon, lat, len(ships), ships[0])
        for ship in ships:
            self.left[ship] -= 1
        return self.fleets[-1].id

    def can_move_fleet(self, fleet: int, lon: float, lat: float) -> dict[str, Any]:
        there = next((entry for entry in self.fleets if entry.id == fleet), None)
        if there is None:
            raise ApiError(f"You have no fleet {fleet}, or its ships are lost or not placed yet. See 'fleets' in state.", "no_such_unit")
        way = geo.distance(there.lon, there.lat, lon, lat)
        if len(there.units) > self.room(lon, lat):
            return {"ok": False, "distance": None, "eta": None, "reason": "That is land, or water too narrow for ships."}
        return {"ok": True, "distance": round(way, 1), "eta": round(way / 0.03), "reason": None}

    def move_fleet(self, fleet: int, lon: float, lat: float) -> None:
        self._take_order()
        if not self.can_move_fleet(fleet, lon, lat)["ok"]:
            raise ApiError("That is land, or water too narrow for ships.", "invalid_position")
        self.sent.append((fleet, lon, lat))
        if fleet not in self.deaf:
            there = next(entry for entry in self.fleets if entry.id == fleet)
            there.moving, there.target = True, {"lon": round(lon, 3), "lat": round(lat, 3)}

    def move(self, id: int, lon: float, lat: float) -> None:
        self._take_order()
        self.sent.append((id, lon, lat))


@pytest.fixture
def coast() -> Coast:
    return Coast()


# ---------------------------------------------------------------------------------------------------------------------
# Buildings


def test_what_is_left_is_shared_out_in_turns(coast: Coast) -> None:
    """Nine silos are asked for, and six are left."""
    text = coast.use("place", what="silo", count=9, near="20,30; 20,60")
    assert [sum(geo.distance(lon, lat, *place) < 10 for _, lon, lat in coast.buildings()) for place in ((20, 30), (20, 60))] == [3, 3]
    assert len(coast.ordered) == 6 and "You had only 6." in text and "Refused" not in text


def test_a_place_without_room_does_not_cost_the_buildings_for_the_other_places(coast: Coast) -> None:
    text = coast.use("place", what="silo", near="-30,40; 20,30; 20,60")
    assert text.startswith("Placed 2 silo") and coast.buildings() == [("silo", 20.0, 30.0), ("silo", 20.0, 60.0)]
    assert "Refused: There is no legal spot for a silo within 5 degrees of 40N 30W. That is sea. A silo has to be on land. There is room at " in text


def test_a_place_where_the_game_forgets_a_building_is_left_alone(coast: Coast) -> None:
    """It says yes, and nothing stands there. Tried again, it would say yes again."""
    coast.forgets = lambda lon, lat: (lon, lat) == (20.0, 40.0)
    assert coast.use("place", what="silo", count=2, near="20,40").startswith("Placed 2 silo") and len(coast.buildings()) == 2
    assert coast.ordered.count(("silo", 20.0, 40.0)) == 1


def test_only_what_stands_is_told_as_placed(coast: Coast) -> None:
    coast.forgets = lambda lon, lat: (lon, lat) != (20.0, 40.0)
    text = coast.use("place", what="silo", count=2, near="20,40")
    assert text.startswith("Placed 1 silo: u1 ") and "Refused: The game accepted 1 order more and did not carry them out. Look again in a moment." in text
    with pytest.raises(ToolFailure, match=r"Refused: The game accepted 2 orders more and did not carry them out\. Look again in a moment\."):
        coast.use("place", what="silo", count=2, near="20,60")


def test_two_places_that_the_game_likes_and_that_are_too_near_to_each_other_are_not_both_ordered(coast: Coast) -> None:
    """Exactly five degrees apart, it accepts both and builds one. The tool would notice three seconds later."""
    coast.good = [(20.0, 40.0), (20.0, 45.0), (20.0, 52.0)]
    coast.use("place", what="radar", count=2)
    assert coast.ordered == coast.buildings() == [("radar", 20.0, 40.0), ("radar", 20.0, 52.0)]


@defect("toolbox.py:596-598, 634-640", "for a place \"towards\" somebody, and for none at all, the game is asked for as many suggestions as buildings are missing. "
                                       "When another wish of the same order has just taken one of them, or the game has forgotten a building there, none is left. The "
                                       "answer is that there is no legal spot left, and the building is not placed")
@pytest.mark.parametrize("near, forgotten", [("Home; towards Home", False), ("towards Red Town; towards 60,61", False), (None, True), ("towards Red Town", True)])
def test_there_is_room_as_long_as_the_game_knows_another_place(coast: Coast, near: str | None, forgotten: bool) -> None:
    coast.good = [(20.0, 50.0), (36.0, 58.0), (4.0, 30.0), (12.0, 40.0), (28.0, 40.0)]
    best = coast.suggest_placement("radar", 1, (60.0, 60.0) if near else None)[0]
    coast.forgets = lambda lon, lat: forgotten and (lon, lat) == (best.lon, best.lat)
    text = coast.heard("place", what="radar", **({"near": near} if near else {}))
    assert "There is no legal spot left" not in text and len(coast.buildings()) == (near or "").count(";") + 1


@defect("toolbox.py:601", "a single building may stand five degrees from where it was wanted, and has to keep 5.05 from every other, and from a place where the game "
                          "has forgotten one. So it is always refused where one of ours stands, however much room is around: \"no legal spot for an airbase within 5 "
                          "degrees of Home ... There is room at Poland 55N 20E (5 degrees away)\". Two of them in one order would get it")
@pytest.mark.parametrize("forgotten", [False, True], ids=["a silo stands there", "the game forgets what is ordered there"])
def test_a_building_finds_room_beside_the_place_where_it_was_wanted(coast: Coast, forgotten: bool) -> None:
    """A silo for the capital, and then an airbase. "It goes to the nearest legal spot within a few degrees, and the answer says so", is what the tool says of itself."""
    coast.forgets = lambda lon, lat: forgotten and (lon, lat) == (20.0, 50.0)
    coast.good = [(20.0, 55.2), (28.0, 40.0)]
    if not forgotten:
        coast.use("place", what="silo", near="Home")
    text = coast.heard("place", what="airbase", near="Home")
    assert text.startswith("Placed 1 airbase") and geo.distance(*coast.buildings()[-1][1:], 20.0, 50.0) < 7


@defect("toolbox.py:611-622", "what does not stand three seconds after its order counts as forgotten, and the next one is ordered beside it. A client that is further "
                              "behind the server, as it was seen to be in the first moment of a match (by 6.3 and by 81.8 seconds), builds all of them in the end, "
                              "and nothing can be taken back. The answer is that the game did not carry out the orders")
def test_a_game_that_is_behind_does_not_build_more_than_was_wanted(coast: Coast, monkeypatch: pytest.MonkeyPatch) -> None:
    """Two silos are asked for, and five of the six stand side by side."""
    monkeypatch.setattr(toolbox, "time", coast.clock)
    coast.tools.confirm_for, coast.late = 3.0, 4.0
    coast.heard("place", what="silo", count=2, near="20,40")
    coast.clock.now += 60.0
    assert coast.buildings()[0] == ("silo", 20.0, 40.0)
    assert len(coast.buildings()) <= 2


@defect("toolbox.py:610-622", "whatever the reason is for which the game refuses a building, its place counts as one where none can stand, and the next is tried. "
                              "While the match is paused this takes three seconds each time, and ends with the answer that there is no legal spot left")
def test_a_paused_match_is_not_told_as_a_land_without_room(coast: Coast) -> None:
    coast.pause_after = 0
    text = coast.heard("place", what="silo", count=2)
    assert "The game is paused" in text
    assert "no legal spot" not in text


# ---------------------------------------------------------------------------------------------------------------------
# Fleets that are placed


@pytest.mark.parametrize("left", [{"battleship": 36, "carrier": 36, "sub": 36}, {"battleship": 0, "carrier": 0, "sub": 12}], ids=["three territories", "only submarines"])
def test_the_first_report_says_where_our_fleets_can_start(left: dict[str, int]) -> None:
    """Whatever there is to place. The game refuses to suggest more than twenty places at once."""
    assert "Your fleets start in your own waters: " in Coast(**left).use("situation", full=True)


def test_fleets_take_turns_at_the_places_that_were_named(coast: Coast) -> None:
    coast.use("place", what="fleet", count=3, near="-20,30; -20,60", ships=["sub"] * 4)
    assert [(fleet.lon, fleet.lat) for fleet in coast.fleets[:2]] == [(-20.0, 30.0), (-20.0, 60.0)]
    assert geo.distance(coast.fleets[2].lon, coast.fleets[2].lat, -20.0, 30.0) < 10


def test_a_paused_match_is_not_told_as_a_sea_without_room(coast: Coast) -> None:
    """There is nothing wrong with the place, and another one would not help."""
    coast.pause_after = 0
    text = coast.heard("place", what="fleet", near="-20,40", ships=["sub"] * 4)
    assert "The game is paused" in text and "room" not in text


@defect("toolbox.py:690-692", "the first place without room ends the order for all fleets. Those for the places behind it are not placed, and the answer does not "
                              "mention them")
def test_a_place_without_room_does_not_cost_the_fleets_for_the_other_places(coast: Coast) -> None:
    text = coast.heard("place", what="fleet", near="Baltic Sea; -20,30; -20,60", ships=["sub"] * 4)
    assert "No ship can enter the Baltic Sea." in text
    assert [(fleet.lon, fleet.lat) for fleet in coast.fleets] == [(-20.0, 30.0), (-20.0, 60.0)]


@defect("toolbox.py:733-740", "an error that has nothing to do with the place ends the order without a word about the fleets that are placed already. They cannot be "
                              "taken back, and whoever does not know of them orders them once more")
def test_fleets_that_are_placed_are_told_of_whatever_happens_to_the_next(coast: Coast) -> None:
    coast.pause_after = 2
    text = coast.heard("place", what="fleet", count=3, near="-20,24; -20,44; -20,64", ships=["sub"] * 4)
    assert len(coast.fleets) == 2 and "The game is paused" in text
    assert "f0" in text and "f1" in text


# ---------------------------------------------------------------------------------------------------------------------
# Fleets that are sent somewhere


def test_a_fleet_that_is_told_to_go_where_it_is_stays_there(coast: Coast) -> None:
    coast.lies(-20.0, 50.0)
    assert coast.sail("Northeast Atlantic") == "f0 sails to Northeast Atlantic 50N 20W, 0 s." and coast.goals() == {0: (-20.0, 50.0)}


def test_a_fleet_goes_beside_the_goal_of_another_one_and_not_to_where_that_one_is_now(coast: Coast) -> None:
    """Whether it is told to follow that fleet, or named the same sea."""
    for lat in (24.0, 26.0, 28.0):
        coast.lies(-38.0, lat)
    coast.sail("Northeast Atlantic", "f0")
    coast.sail("f0", "f1")
    coast.sail("Northeast Atlantic", "f2")
    first, second, third = coast.goals().values()
    assert first == (-20.0, 50.0) and all(BETWEEN_FLEETS <= geo.distance(*first, *other) < 10 for other in (second, third))
    assert geo.distance(*second, *third) >= 4


def test_each_fleet_is_told_how_long_it_takes_itself(coast: Coast) -> None:
    coast.lies(-20.0, 44.0)
    coast.lies(-20.0, 26.0)
    assert re.findall(r"(f\d) sails to [^,]*, (\d+) s", coast.sail("-20,50")) == [("f0", "200"), ("f1", "800")]


def test_all_fleets_that_will_lie_close_together_are_named(coast: Coast) -> None:
    """Whoever sends them to one point in numbers may mean it, and has to know what it can cost."""
    for lat in (24.0, 26.0, 28.0):
        coast.lies(-38.0, lat)
    assert "Close together will be f1 and f0 (0 degrees), f2 and f0 (0 degrees), f2 and f1 (0 degrees)." in coast.sail("-20,50")


def test_fleets_that_sail_already_are_told_of_when_the_game_refuses_the_others(coast: Coast) -> None:
    for lat in (24.0, 26.0, 28.0):
        coast.lies(-38.0, lat)
    coast.pause_after = 1
    text = coast.sail("Northeast Atlantic")
    assert text.startswith("f0 sails to Northeast Atlantic 50N 20W") and "Refused for f1, f2: The game is paused" in text and list(coast.goals()) == [0]


def test_a_fleet_that_is_too_large_for_a_place_is_told_so(coast: Coast) -> None:
    """A single ship goes there, and the six behind it do not. That is not for want of room beside it."""
    coast.room = lambda lon, lat: 1 if lon < 0 else 0
    coast.lies(-38.0, 24.0, 1)
    coast.lies(-38.0, 26.0, 6)
    text = coast.sail("-1,50")
    assert "Refused: No fleet of this size can go there, nor within 9 degrees of it. That is land, or water too narrow for ships." in text and list(coast.goals()) == [0]


@pytest.mark.parametrize("state", ["launch", "mirv"])
def test_submarines_that_cease_fire_because_they_sail_are_named(coast: Coast, state: str) -> None:
    coast.lies(-20.0, 30.0, 2, "sub", state)
    assert "u100, u101 dive and fire no more." in coast.sail("-20,50")
    coast.lies(-30.0, 30.0, 2, "sub", "passive")
    assert "fire no more" not in coast.sail("-30,50", "f1")


def test_an_order_that_the_game_forgets_while_the_fleet_sails_is_given_again(coast: Coast) -> None:
    """It goes on to where it was going before."""
    coast.lies(-20.0, 24.0)
    coast.sail("-20,60")
    coast.deaf = {0}
    assert "The game took the order for f0, but it does not sail there." in coast.sail("-38,30") and coast.sent[1:] == [(0, -38.0, 30.0)] * 2


def test_the_rules_leave_a_fleet_alone_that_was_sent_away_by_hand(monkeypatch: pytest.MonkeyPatch) -> None:
    """They play beside somebody who gives an order now and then. New standing orders send all fleets to new places, but not the one that he has in his hands."""
    monkeypatch.setattr(geo, "SHIP_SPEED", 0.03)        # Every match sets it anew
    coast = Coast(silo=0, radar=0, airbase=0, battleship=0, carrier=0, sub=0)
    coast.lies(-20.0, 30.0)
    coast.lies(-30.0, 40.0)
    rules = Autopilot(coast.tools, doctrine=Doctrine(fighters="stay", bombers="stay"))

    def play() -> None:
        for _ in range(2):                              # One fleet at a time
            coast.time += 6.0
            coast.look()
            rules.step()
        coast.arrive()

    play()
    assert set(coast.goals()) == {0, 1}
    coast.sail("-38,60", "f0")
    coast.arrive()
    coast.sent.clear()
    rules.doctrine = rules.doctrine.changed({"fleets": "home"})
    play()
    assert list(coast.goals()) == [1]


def test_each_aircraft_flies_to_the_place_that_is_nearest_to_it(coast: Coast) -> None:
    coast.units += [Unit(id=id, type="fighter", lon=0.0, lat=lat, fuel=40.0) for id, lat in ((7, 30.0), (8, 50.0))]
    text = coast.use("order", units=["all fighters"], action="move", to="5,50; 5,30")
    assert coast.goals() == {8: (5.0, 50.0), 7: (5.0, 30.0)} and "u8 flies to 50N 5E" in text and "u7 flies to 30N 5E" in text


@defect("toolbox.py:148, 1146-1151", "a point where another fleet of ours lies or goes is never asked about. When all that would do are taken, a fleet of a size that "
                                     "nobody has asked for yet hears that none of its size can go there, with an empty reason, and with the same sea among those that "
                                     "it could go to instead")
def test_a_sea_that_is_full_of_our_ships_is_not_told_as_one_that_is_too_narrow(coast: Coast) -> None:
    coast.room = lambda lon, lat: 6 if geo.distance(lon, lat, -15.0, 40.0) < 2 or lat < 26 else 0           # Waters off Portugal, as a bay
    coast.lies(-15.0, 40.0)
    coast.lies(-20.0, 24.0, 4)
    text = coast.heard("order", units=["f1"], action="move", to="Waters off Portugal")
    assert coast.sent == []
    assert "No fleet of this size" not in text


@defect("toolbox.py:154-156", "one order asks the game 250 questions at most, and a fleet that does not fit anywhere uses up 147 of them. A smaller one behind two "
                              "such is not asked about any more, and hears that no fleet of its size can go there")
def test_a_small_fleet_goes_where_the_large_ones_before_it_do_not_fit(coast: Coast) -> None:
    coast.room = lambda lon, lat: 1 if lon < 0 else 0
    for ships in (6, 5, 1):
        coast.lies(-38.0, 24.0, ships)
    text = coast.heard("order", units=["all fleets"], action="move", to="-1,50")
    assert "Refused" in text and "f0" in text and "f1" in text
    assert coast.goals() == {2: (-1.0, 50.0)}


@defect("toolbox.py:1145", "the question where a fleet fits stands outside of the `try`. When one goes down while those before it get their orders, as it happens in "
                           "a battle, it ends the whole order: the fleets behind it stay where they are, and nobody hears of those that sail. The second order for "
                           "one that was forgotten (1171) stands outside, too")
def test_a_fleet_that_is_sunk_in_the_meantime_does_not_end_the_order_for_the_others(coast: Coast) -> None:
    for ships in (6, 5, 4):
        coast.lies(-38.0, 24.0, ships)
    coast.sinking = {1}
    text = coast.heard("order", units=["all fleets"], action="move", to="Northeast Atlantic")
    assert [fleet.id for fleet in coast.fleets] == [0, 2]
    assert set(coast.goals()) == {0, 2} and "f0 sails to" in text


# ---------------------------------------------------------------------------------------------------------------------
# From place to place


def test_a_fleet_that_was_sunk_on_its_way_does_not_stop_the_others(coast: Coast) -> None:
    """The reflexes ask for this at every look. If it failed, nothing would act by itself any more."""
    coast.lies(-20.0, 24.0)
    coast.lies(-30.0, 24.0)
    coast.sail("-20,30; -20,60")
    coast.arrive()
    del coast.fleets[0]
    coast.look()
    assert [text.split(",")[0] for text in coast.tools.sail_on()] == ["f1 sails to Northeast Atlantic 60N 20W"] and coast.tools.sail_on() == []


def test_a_fleet_that_cannot_go_on_is_told_of(coast: Coast) -> None:
    coast.lies(-20.0, 24.0)
    coast.sail("-20,30; Red Town")
    coast.arrive()
    done = coast.tools.sail_on()
    assert len(done) == 1 and "No fleet of this size can go there" in done[0]
    assert "Greenland Sea (" in done[0] and "Barents Sea" not in done[0], "of the seas near there only those that it can get to"


@defect("toolbox.py:106-110, 1110", "a refusal names those whom it is about only if there are several. What happens by itself is told one by one, so that nobody who "
                                    "reads \"Refused: No fleet of this size can go there\" in his report knows which fleet lies still, nor where it could not go")
def test_the_fleet_that_cannot_go_on_is_named(coast: Coast) -> None:
    coast.lies(-20.0, 24.0)
    coast.sail("-20,30; Red Town")
    coast.arrive()
    done = coast.tools.sail_on()
    assert len(done) == 1
    assert "f0" in done[0]


@defect("toolbox.py:1102", "a fleet counts as arrived only within nine degrees of the place that was named. The second fleet for a sea is sent to a point nine "
                           "degrees from its middle, and lies a little beside that point in the end. When that is farther out, its way ends there, and nobody is "
                           "told. In a large sea fleets are sent up to 21 degrees from the middle, and those for the North Sea, which no ship can enter, wait nine "
                           "degrees from it")
def test_every_fleet_goes_on_from_where_it_was_sent(coast: Coast) -> None:
    coast.lies(-20.0, 24.0)
    coast.lies(-20.0, 68.0)
    text = coast.sail("Northeast Atlantic; -38,30")
    assert text.count("and from there on by itself to 30N 38W") == 2
    coast.arrive()
    assert all(geo.distance(fleet.lon, fleet.lat, *coast.goals()[fleet.id]) < 0.06 for fleet in coast.fleets), "both are there"
    assert [text.split(" sails")[0] for text in coast.tools.sail_on()] == ["f0", "f1"]


@defect("toolbox.py:1109", "whoever sends a fleet on does not look where our other fleets lie or go, as `_move` does. All fleets with the same way are sent to one "
                           "and the same point, where one missile sinks them all")
def test_fleets_that_go_on_to_a_sea_keep_apart_there(coast: Coast) -> None:
    coast.lies(-20.0, 24.0)
    coast.lies(-30.0, 24.0)
    coast.sail("-20,30; Northeast Atlantic")
    coast.arrive()
    assert len(coast.tools.sail_on()) == 2
    assert geo.distance(*coast.goals()[0], *coast.goals()[1]) >= BETWEEN_FLEETS


@defect("toolbox.py:1075-1076", "the way of a fleet is forgotten before anybody knows whether the new order can be carried out. When it is refused, the fleet goes on "
                                "to the next place of its old way and stays there, and the refusal does not say so")
def test_an_order_that_is_refused_does_not_end_the_way_that_a_fleet_is_on(coast: Coast) -> None:
    coast.lies(-20.0, 24.0)
    coast.sail("-20,30; -20,60")
    with pytest.raises(ToolFailure, match="No fleet of this size can go there"):
        coast.sail("Red Town")
    coast.arrive()
    coast.tools.sail_on()
    assert coast.goals() == {0: (-20.0, 60.0)}


@defect("toolbox.py:1033-1037", "\"cancel: forget waiting orders\" leaves out the places to which a fleet goes on by itself, and which only the toolbox knows. The "
                                "answer is that all units forgot their waiting orders, and the fleet sails on")
def test_a_fleet_whose_orders_are_cancelled_does_not_go_on(coast: Coast) -> None:
    coast.lies(-20.0, 24.0)
    coast.sail("-20,30; -20,60")
    assert coast.use("order", units=["f0"], action="cancel") == "6 units forgot their waiting orders."
    coast.arrive()
    coast.tools.sail_on()
    assert coast.goals() == {0: (-20.0, 30.0)}
