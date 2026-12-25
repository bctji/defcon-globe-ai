"""The reflexes and the rules in a small match made by hand, where every distance and every number of people is known: who is called home and when, what is built, whom the
commander has in his hands, whom the dead hand strikes, and what a strike counts."""

from __future__ import annotations

from typing import Any, Sequence

import pytest

from defcon_ai import geo
from defcon_ai.autopilot import Autopilot, Reflexes
from defcon_ai.board import Board
from defcon_ai.doctrine import Doctrine
from defcon_ai.errors import ApiError
from defcon_ai.models import Spot, State
from defcon_ai.toolbox import Toolbox
from defcon_testkit import defect

from . import small_game
from .small_game import CITIES, SmallGame

MOSCOW, PETERSBURG, CAIRO, LAGOS = 100025, 100026, 100066, 100067
BASE = 21                       # Our airbase, at 48 north, 12 east
SUBS, SILOS = (11, 12), (1, 2, 3, 4)


class Field(SmallGame):
    """The small match with land to build on, with fleets that can be somewhere else, and with an end to every ceasefire."""

    def __init__(self, **options: Any) -> None:
        super().__init__(**options)
        self.extra: dict[str, list[dict[str, Any]]] = {}        # States that units of a type have besides
        self.fleets: dict[int, dict[str, Any]] = {}             # What is different about a fleet
        self.pause: list[str] = []                              # The game refuses the next order of this kind

    def state(self, *sections: str) -> State:
        state = super().state(*sections)
        for number, more in self.fleets.items():
            fleet = next((fleet for fleet in state.fleets if fleet.id == number), None)
            if fleet is None:
                state.fleets.append(fleet := type(state.fleets[0])(id=number))
            for name, value in more.items():
                setattr(fleet, name, value)
        return state

    def unit(self, id: int) -> Any:
        details = super().unit(id)
        details.states += [type(details.states[0]).read(state) for state in self.extra.get(details.type, [])]
        return details

    def suggest_placement(self, type: str, count: int = 1, near: Any = None) -> list[Spot]:
        if not 1 <= count <= 20:
            raise ApiError("The parameter 'count' has to be between 1 and 20.", "bad_params")
        return [Spot(lon=5.0 + index / 10, lat=50.0) for index in range(count)]

    def place(self, type: str, lon: float, lat: float) -> None:
        self.units_left[type] -= 1
        self.units.append({"id": 500 + len(self.units), "type": type, "lon": lon, "lat": lat, "state": "defend"})
        self.orders.append(("place", {"type": type}))

    def ceasefire(self, team: int, on: bool) -> None:
        next(entry for entry in self.teams if entry["id"] == team)["we_ceasefire"] = on

    def move_fleet(self, fleet: int, lon: float, lat: float) -> None:
        if "move_fleet" in self.pause:
            self.pause.remove("move_fleet")
            raise ApiError("The match is paused.", "not_permitted")
        self.orders.append(("move_fleet", {"fleet": fleet, "lon": lon, "lat": lat}))


@pytest.fixture(autouse=True)
def _usual_speeds(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every match sets them anew. These are the ones of the usual match."""
    for name, speed in (("NUKE_SPEED", 0.20), ("SHIP_SPEED", 0.03), ("SUB_SPEED", 0.02), ("BOMBER_SPEED", 0.05), ("FIGHTER_SPEED", 0.10)):
        monkeypatch.setattr(geo, name, speed)


def rules(game: SmallGame, **orders: Any) -> Autopilot:
    """The rules with these orders. Aircraft stay on the ground unless the orders say something about them. What is known about the places where computer players build is left
    out: here they stand where the test says."""
    board = Board(game)                                         # type: ignore[arg-type]
    board.refresh()
    return Autopilot(Toolbox(board, confirm_for=0.0), seed=1, doctrine=Doctrine(**{"fighters": "stay", "bombers": "stay", **orders}), use_habits=False)


def step(game: SmallGame, pilot: Autopilot, seconds: float = 0.0) -> list[str]:
    """What the rules do so many seconds later."""
    game.time += seconds
    pilot.board.refresh()
    return pilot.step()


def shots(game: SmallGame, keep: bool = False) -> list[tuple[int, int]]:
    """Who has fired at what, since the last time that somebody asked. `keep`: and somebody will ask once more."""
    fired = [(order["id"], order["target"]) for order in game.missiles()]
    if not keep:
        game.orders.clear()
    return fired


def reflexes(game: SmallGame) -> Reflexes:
    board = Board(game)                                         # type: ignore[arg-type]
    board.refresh()
    return Reflexes(Toolbox(board, confirm_for=0.0))


def look(game: SmallGame, watch: Reflexes) -> list[str]:
    watch.board.refresh()
    return watch.run()


# ---------------------------------------------------------------------------------------------------------------------
# Aircraft in the air


def plane(type: str, fuel: float, **more: Any) -> dict[str, Any]:
    """Ten degrees north of our airbase."""
    return {"id": 31, "type": type, "lon": 12.0, "lat": 58.0, "fuel": fuel, "state": "naval", **more}


@pytest.mark.parametrize("type, speed, late, early", [("fighter", 20, 16.9, 17.1), ("bomber", 20, 14.9, 15.1), ("fighter", 1, 13.1, 13.3), ("bomber", 1, 13.0, 13.2)])
def test_aircraft_turn_back_while_the_fuel_is_enough(type: str, speed: int, late: float, early: float) -> None:
    """Ten degrees to fly, three to turn round, and what it flies in two seconds until somebody looks again: a fighter 0.1 degrees per second of the game, a bomber half of it."""
    for fuel, called in ((late, [{0: 31, 1: BASE}]), (early, [])):
        game = SmallGame()
        game.speed = speed
        game.units.append(plane(type, fuel))
        look(game, reflexes(game))
        assert game.given("land") == called, f"{fuel} degrees left"


def test_a_bomber_with_a_missile_for_its_target_is_not_called_home() -> None:
    game = SmallGame()
    game.units.append(plane("bomber", 11.0, nukes=1, state="launch"))
    watch = reflexes(game)
    assert look(game, watch) == [] and game.given("land") == []
    game.units[-1]["nukes"] = 0                                 # It has fired
    assert look(game, watch) == ["low on fuel: u31 sent home"] and game.given("land") == [{0: 31, 1: BASE}]


def test_aircraft_get_another_base_when_theirs_is_gone() -> None:
    game = SmallGame()
    game.units.append(plane("fighter", 13.0))
    watch = reflexes(game)
    look(game, watch)
    assert look(game, watch) == [] and len(game.given("land")) == 1, "it is told once"
    game.units = [unit for unit in game.units if unit["id"] != BASE] + [{"id": 22, "type": "carrier", "lon": 12.0, "lat": 47.0, "state": "fighters", "fighters": 1}]
    look(game, watch)
    assert game.given("land") == [{0: 31, 1: BASE}, {0: 31, 1: 22}]


# ---------------------------------------------------------------------------------------------------------------------
# Building


@pytest.mark.parametrize("speed, soon, placed", [(1, 46.0, 0), (1, 44.0, 2), (20, 121.0, 0), (20, 119.0, 2)])
def test_what_nobody_has_placed_is_placed_just_before_defcon_3(speed: int, soon: float, placed: int) -> None:
    """Three quarters of a minute before, or six seconds of real time where that is more."""
    game = Field(defcon=4, time=720.0 - soon)
    game.units_left, game.soon, game.speed = {"silo": 2}, soon, speed
    done = look(game, reflexes(game))
    assert len(game.given("place")) == placed and bool(done) is bool(placed)


@pytest.mark.parametrize("defcon", [5, 3, 2])
def test_reflexes_build_only_at_defcon_4(defcon: int) -> None:
    """At DEFCON 5 there is time, and from DEFCON 3 on the game refuses it, again and again at every look."""
    game = Field(defcon=defcon)
    game.units_left, game.soon = {"silo": 2}, 20.0
    assert look(game, reflexes(game)) == [] and game.given("place") == []


def test_the_rules_build_as_long_as_the_game_lets_them() -> None:
    for defcon, placed in ((5, 2), (4, 2), (3, 0)):
        game = Field(defcon=defcon, time=400.0)
        game.units_left = {"silo": 2}
        step(game, rules(game))
        assert len(game.given("place")) == placed, f"DEFCON {defcon}"


def test_more_of_a_kind_than_the_game_suggests_at_once_is_placed_in_two_goes() -> None:
    """A team with three territories has 21 radar stations, and the game suggests 20 places at most."""
    game = Field(defcon=5, time=100.0)
    game.units_left = {"radar": 21}
    pilot = rules(game)
    done = [step(game, pilot, 6.0) for _ in range(2)]
    assert len(game.given("place")) == 21 and "Everything is placed." in done[1][0]


# ---------------------------------------------------------------------------------------------------------------------
# Fleets


def ocean(game: Field, *fleets: tuple[int, float, float]) -> Field:
    """Fleets of one submarine each, at these places, in the place of the fleet that the match has."""
    game.units = [unit for unit in game.units if unit["type"] != "sub"]
    for number, lon, lat in fleets:
        game.units.append({"id": 40 + number, "type": "sub", "lon": lon, "lat": lat, "state": "passive", "nukes": 5, "queue": 0, "fleet": number})
        game.fleets[number] = {"lon": lon, "lat": lat, "units": [40 + number], "moving": False}
    return game


def goals(game: SmallGame) -> dict[int, tuple[float, float]]:
    """Where each fleet was sent last."""
    return {order["fleet"]: (order["lon"], order["lat"]) for order in game.given("move_fleet")}


def way(place: tuple[float, float], city: int) -> float:
    lon, lat = next((lon, lat) for id, _, _, lon, lat, _ in CITIES if 100000 + id == city)
    return geo.distance(*place, lon, lat)


def test_fleets_turn_to_whoever_comes_first_now() -> None:
    """In the middle of the Atlantic, with t1 in Africa and t2 in Russia."""
    game = ocean(Field(defcon=4, time=800.0), (1, -30.0, 45.0))
    pilot = rules(game, first=["t1"])
    step(game, pilot)
    before = goals(game)[1]
    assert way(before, LAGOS) < way((-30.0, 45.0), LAGOS)
    assert step(game, pilot, 6.0) == [], "a fleet is told once"
    pilot.doctrine = pilot.doctrine.changed({"first": ["t2"]})
    step(game, pilot, 6.0)
    assert way(goals(game)[1], PETERSBURG) < way(before, PETERSBURG)
    pilot.doctrine = pilot.doctrine.changed({"first": [], "spare": ["t2"]})
    step(game, pilot, 6.0)
    assert way(goals(game)[1], LAGOS) < way((-30.0, 45.0), LAGOS)


def test_a_fleet_that_the_commander_has_sent_somewhere_is_left_alone() -> None:
    game = ocean(Field(defcon=4, time=800.0), (1, -30.0, 45.0))
    game.units.append({"id": 51, "type": "sub", "lon": -30.0, "lat": 45.0, "state": "passive", "nukes": 5, "queue": 0, "fleet": 1})
    game.fleets[1]["units"] = [41, 51]
    pilot = rules(game)
    pilot._sent[1] = None                                       # The rules had their say already
    step(game, pilot)
    pilot.toolbox.touched[41] = game.time                       # One ship of it is enough: a fleet sails together
    pilot.doctrine = pilot.doctrine.changed({"first": ["t1"]})
    assert step(game, pilot, 6.0) == [] and goals(game) == {}
    step(game, pilot, 601.0)
    assert list(goals(game)) == [1], "ten minutes later it is the rules' again"


def test_submarines_do_not_set_out_for_seas_that_they_reach_too_late() -> None:
    """900 seconds before DEFCON 1, from the Bay of Biscay. Into the Mediterranean they go only if the game says that they are there in time. On the open sea the way is as long as it
    looks, and what the game says is the longest that it can take: there they set out all the same."""
    for eta, inside in ((1200.0, False), (800.0, True)):
        game = ocean(Field(defcon=3, time=900.0), (1, -7.0, 45.0))
        game.can_move_fleet = lambda fleet, lon, lat, eta=eta: {"ok": True, "eta": eta}     # type: ignore[method-assign, misc]
        step(game, rules(game, first=["t1"]))
        lon, lat = goals(game)[1]
        assert (lon > -5.6) is inside and lat < 40, "east of Gibraltar or west of it"


def test_the_second_fleet_goes_to_other_people_than_the_first() -> None:
    """The first goes where nobody is far away, into the Mediterranean. The second would do little more there, and goes to the north of Russia."""
    game = ocean(Field(defcon=4, time=300.0), (1, -25.0, 45.0), (2, -25.0, 45.0))
    pilot = rules(game)
    step(game, pilot)
    step(game, pilot, 6.0)
    first, second = goals(game)[1], goals(game)[2]
    assert way(first, CAIRO) < 20 < way(second, CAIRO)
    assert way(second, PETERSBURG) < 12 and way(first, PETERSBURG) > 25


def test_warships_stand_between_us_and_whoever_comes_first() -> None:
    """If nobody does, it is the nearest enemy, also when hardly anybody is left there."""
    places = []
    for orders in ({"first": ["t1"]}, {"first": ["t2"]}, {}):
        game = ocean(Field(), (1, -15.0, 45.0))
        next(unit for unit in game.units if unit["id"] == 41)["type"] = "battleship"
        for id, _, team, *_ in CITIES:
            game.people[100000 + id] = {1: 9_000_000, 2: 1_000_000}.get(team, 5_000_000)
        step(game, rules(game, fleets="between", release="hold", **orders))
        places.append(goals(game)[1])
    red, blue, nobody = places
    assert way(red, CAIRO) < way(blue, CAIRO) and way(blue, MOSCOW) < way(red, MOSCOW) and nobody == blue


@defect("autopilot.py:474-502", "whoever gets the controls in the middle of the war has sent no fleet yet: the rules when a model is gone or `defcon autopilot` is started then, and the dead hand. "
                                "In one step they have the submarines fire and send their fleet to a better sea. It dives, what was ordered stays on board, and five seconds later the next fleet "
                                "follows. On the tape of a match these were 98 MIRVs, which count as fired all the same")
def test_submarines_that_were_just_told_to_fire_are_not_sent_away() -> None:
    game = Field()
    game.extra["sub"] = [MIRV]
    step(game, rules(game))
    assert {gun for gun, _ in shots(game, keep=True)} == set(SUBS)
    assert goals(game) == {}


def test_a_fleet_is_sent_again_when_the_game_has_refused_it_once() -> None:
    game = ocean(Field(defcon=4, time=800.0), (1, -30.0, 45.0))
    game.pause = ["move_fleet"]
    pilot = rules(game, first=["t1"])
    for _ in range(5):
        step(game, pilot, 6.0)
    assert list(goals(game)) == [1]


# ---------------------------------------------------------------------------------------------------------------------
# Fighters and bombers


def flown(game: SmallGame, pilot: Autopilot) -> list[tuple[float, float]]:
    """Where a fighter is sent half a minute later, when the one before is in the air."""
    game.orders.clear()
    for unit in game.units:
        unit["queue"] = 0
    step(game, pilot, 31.0)
    return [(order["lon"], order["lat"]) for order in game.given("attack") if "lon" in order]


def test_scouts_fly_from_defcon_3_on() -> None:
    for defcon, sent in ((4, 0), (3, 1), (2, 1)):
        game = SmallGame(defcon=defcon, time=1000.0)
        assert len(flown(game, rules(game, fighters="scout"))) == sent, f"DEFCON {defcon}"


def test_whoever_has_three_territories_has_eighteen_silos() -> None:
    """Six silos of an enemy are known. If that were all, nobody would look for the others."""
    for lands, sent in ((["russia"], False), (["russia", "south_asia", "north_america"], True)):
        game = SmallGame(defcon=3, time=1000.0)
        game.teams = [team | {"territories": lands} for team in game.teams if team["id"] == 2]
        game.enemies = [{"id": 201 + number, "type": "silo", "team": 2, "lon": 40.0, "lat": 55.0, "visible": True, "state": "defend"} for number in range(6)]
        assert bool(flown(game, rules(game, fighters="scout"))) is sent, lands


def round_of_scouts(monkeypatch: pytest.MonkeyPatch, cities: Sequence[str]) -> list[list[tuple[float, float]]]:
    monkeypatch.setattr(small_game, "CITIES", [city for city in CITIES if city[1] in cities])
    game = SmallGame(defcon=3, time=1000.0)
    pilot = rules(game, fighters="scout")
    return [flown(game, pilot) for _ in range(6)]


def test_scouts_fly_again_when_every_city_was_seen(monkeypatch: pytest.MonkeyPatch) -> None:
    """Not every fighter gets through, and what it did not see is not there for the rules."""
    flights = round_of_scouts(monkeypatch, ["London", "Moscow", "Cairo"])
    assert flights == [[(38.0, 56.0)], [(31.0, 30.0)], [(38.0, 56.0)], [(31.0, 30.0)], [(38.0, 56.0)], [(31.0, 30.0)]]


def test_scouts_fly_again_although_one_city_is_out_of_reach(monkeypatch: pytest.MonkeyPatch) -> None:
    flights = round_of_scouts(monkeypatch, ["London", "Moscow", "Cairo", "Durban"])           # Durban is 80 degrees from our airbase, and a fighter flies 44
    assert flights[:2] == [[(38.0, 56.0)], [(31.0, 30.0)]] and all(flights[2:])


def test_fighters_are_sent_only_at_bombers_that_they_can_reach() -> None:
    """They have fuel for 44 degrees and have to come back."""
    for lat, sent in ((69.0, 2), (71.0, 0)):                    # 21 and 23 degrees north of the airbase
        game = SmallGame(defcon=2, time=1300.0)
        game.enemies = [{"id": 230, "type": "bomber", "team": 2, "lon": 12.0, "lat": lat, "visible": True}]
        step(game, rules(game, fighters="guard"))
        assert len([order for order in game.given("attack") if order.get("target") == 230]) == sent, f"{lat} north"


def test_bombers_hunt_only_ships_from_which_they_come_back() -> None:
    for lat, sent in ((-11.0, 1), (-13.0, 0)):                  # 59 and 61 degrees south of the airbase
        game = SmallGame(defcon=2, time=1300.0)
        game.enemies = [{"id": 230, "type": "carrier", "team": 2, "lon": 12.0, "lat": lat, "visible": True}]
        step(game, rules(game, bombers="ships"))
        assert len([order for order in game.given("attack") if order.get("target") == 230]) == sent, f"{lat} north"


# ---------------------------------------------------------------------------------------------------------------------
# Whose units they are


def test_a_unit_that_the_rules_have_used_is_the_commanders_as_soon_as_he_orders_it() -> None:
    """And it stays his for ten minutes of the game."""
    game = SmallGame()
    pilot = rules(game)
    step(game, pilot)
    assert {gun for gun, _ in shots(game)} == set(SUBS)
    game.time += 30
    pilot.toolbox.touched[11] = game.time                       # What the toolbox notes when somebody gives an order with it
    for seconds, guns in ((0.0, {12}), (590.0, {12}), (20.0, {11, 12})):
        for unit in game.units:
            unit["queue"] = 0
        pilot._aimed.clear()                                    # So that there is always somebody to hit
        pilot._last_step = game.time + seconds - 10             # As if it had been asked all the while
        step(game, pilot, seconds)
        assert {gun for gun, _ in shots(game)} == guns, f"{seconds} seconds later"


def test_a_refusal_of_the_game_does_not_end_the_step() -> None:
    """Whatever comes after it is done all the same. The match can be paused between two orders."""
    game = ocean(Field(), (1, -30.0, 45.0))

    def refused(*_: Any) -> dict[str, Any]:
        raise ApiError("The match is paused.", "not_permitted")

    game.can_move_fleet = refused                               # type: ignore[method-assign]
    step(game, rules(game))
    assert shots(game)


# ---------------------------------------------------------------------------------------------------------------------
# The dead hand


def armed(game: SmallGame, **orders: Any) -> Autopilot:
    """Whoever said that nothing is to be fired is not there any more."""
    pilot = rules(game, release="hold", dead_hand="armed", **orders)
    step(game, pilot)
    assert shots(game) == []
    return pilot


def test_the_dead_hand_goes_first_at_who_killed_most_and_not_at_who_hit_most_often() -> None:
    game = SmallGame()
    pilot = armed(game)
    for _ in range(3):
        game.hit(0, 0.1, by=1)
    game.hit(1, 5.0, by=2)
    done = step(game, pilot, 301.0)
    assert "Everything goes at t2 Blue, then t1 Red." in done[0] and pilot.doctrine.first == ["t2", "t1"]
    assert shots(game)[0][1] == MOSCOW


def test_a_missile_of_an_ally_that_went_astray_is_no_reason_to_strike_at_him() -> None:
    game = SmallGame()
    game.teams[0]["ally"] = True
    pilot = armed(game)
    game.hit(0, 5.0, by=1)
    game.hit(1, 0.5, by=2)
    done = step(game, pilot, 301.0)
    assert "Everything goes at t2 Blue." in done[0] and pilot.doctrine.first == ["t2"]
    assert {target for _, target in shots(game)} <= {201, MOSCOW, PETERSBURG, 100027}


def test_the_dead_hand_ends_a_ceasefire_with_whoever_hit_us() -> None:
    """Otherwise our own units would not fire at him."""
    game = Field()
    game.teams[1]["we_ceasefire"] = True
    pilot = armed(game)
    game.hit(0, 5.0, by=2)
    step(game, pilot, 301.0)
    assert not game.teams[1]["we_ceasefire"]
    step(game, pilot, 21.0)
    fired = shots(game)
    assert fired and {target for _, target in fired} <= {201, MOSCOW, PETERSBURG, 100027}


def test_everything_that_is_left_takes_part_also_what_the_commander_had_ordered_by_hand() -> None:
    game = SmallGame()
    pilot = armed(game)
    game.hit(0, 5.0, by=2)
    step(game, pilot, 290.0)
    pilot.toolbox.touched.update({unit: game.time for unit in (11, 1, 2)})
    step(game, pilot, 5.0)
    assert shots(game) == []
    step(game, pilot, 6.0)                                      # The rules have looked for something to fire at five seconds ago, and are not due again yet
    assert {gun for gun, _ in shots(game)} >= {*SUBS, *SILOS}


def test_the_same_orders_read_once_more_are_no_sign_of_life() -> None:
    """Only a commander who arms the hand is there for sure. Whoever knows that he is says it with `heard`."""
    game = SmallGame()
    pilot = armed(game)
    game.time += 100.0
    pilot.board.refresh()
    pilot.doctrine = pilot.doctrine.changed({})
    assert pilot.heard is None


def test_the_silos_defend_again_when_the_commander_is_back_and_says_so() -> None:
    game = SmallGame()
    pilot = armed(game)
    game.hit(0, 5.0, by=2)
    step(game, pilot, 301.0)
    assert set(SILOS) <= {gun for gun, _ in shots(game)}
    pilot.doctrine = pilot.doctrine.changed({"silos": "defend", "ending": "keep_defending"})
    for unit in game.units:
        unit["state"], unit["queue"] = "defend" if unit["type"] == "silo" else unit["state"], 0
    pilot._aimed.clear()                                        # So that there is somebody to hit
    step(game, pilot, 60.0)
    assert {gun for gun, _ in shots(game)} == set(SUBS)


# ---------------------------------------------------------------------------------------------------------------------
# The strike


def test_a_city_that_is_named_before_its_team_comes_before_it() -> None:
    game = SmallGame()
    step(game, rules(game, first=["c67", "t1", "c25"]))
    aims = [target for _, target in shots(game)]
    assert aims[:6] == [LAGOS] * 6, "until less than 0.3 of its 10.3 million would be worth another one"
    assert aims[6] == CAIRO and set(aims[6:]) <= {CAIRO, 100068, 202}, "then the rest of t1, and Moscow after that"


MIRV = {"name": "mirv", "left": 10, "range": 180, "prepare": 20, "reload": 10}


@pytest.mark.parametrize("word, magazine", [("reserve", "mirv"), ("never", "launch")])
def test_the_end_comes_near_without_a_victory_timer_too(word: str, magazine: str) -> None:
    """The match only ends when most missiles are gone. 25 minutes after DEFCON 1 the submarines fire at whoever is left, with the MIRVs that were kept for the end if there are any."""
    for since, fired in ((1490.0, set()), (1510.0, {magazine})):
        game = Field(time=1800.0 + since)
        game.extra["sub"] = [MIRV]
        game.enemies = []
        game.people = dict.fromkeys(game.people, 250_000)       # Before the end a missile has to be worth 0.3 million
        step(game, rules(game, mirv=word))
        assert {order["state"] for order in game.given("set_state")} == fired, f"{since} s after DEFCON 1"


def test_silos_defend_to_the_last_while_many_missiles_come_in() -> None:
    """At the end they fire what they have, but not with more than six missiles in the air that may be for us."""
    for coming, fires in ((6, True), (7, False)):
        game = SmallGame()
        game.timer = 600.0
        game.nukes = [{"id": 900 + number, "team": 2, "lon": 30.0, "lat": 60.0, "visible": True, "estimate": {"quality": "none"}} for number in range(coming)]
        game.threats = {"inbound": coming, "unresolved": coming, "places": []}
        step(game, rules(game))
        assert (set(SILOS) <= {gun for gun, _ in shots(game)}) is fires, f"{coming} missiles"


def test_silos_that_have_nothing_to_do_go_back_to_defence() -> None:
    """They only go back by themselves when their usual missiles are gone."""
    game = SmallGame()
    for silo, queue in ((0, 0), (1, 3)):
        game.units[silo] |= {"state": "launch", "queue": queue}
    pilot = rules(game)
    pilot.toolbox.touched[1] = game.time                        # Somebody had it launch a moment ago, before the rules got the seat, and the game may not show the orders yet
    step(game, pilot)
    assert {"id": 1, "state": "defend"} not in game.given("set_state")
    step(game, pilot, 60.0)
    assert [order for order in game.given("set_state") if order["state"] == "defend"] == [{"id": 1, "state": "defend"}], "the other one still has orders"


@pytest.mark.parametrize("release", ["when_attacked", "after_their_silos"])
def test_whoever_waits_fires_at_the_end_even_if_nothing_has_come(release: str) -> None:
    for timer, fires in ((None, False), (600.0, True)):
        game = SmallGame()
        game.enemies = [enemy for enemy in game.enemies if enemy["team"] == 2]              # Its silo defends
        game.timer = timer
        step(game, rules(game, release=release))
        assert bool(shots(game)) is fires


def test_all_ten_warheads_of_a_mirv_are_counted() -> None:
    """There are six foreign cities, and every MIRV hits all of them, some twice. After five not even a million is left for a sixth, and the submarines have twenty."""
    game = Field()
    game.extra["sub"], game.enemies = [MIRV], []
    assert step(game, rules(game))[0] == "5 missiles (mirv) ordered from 2 subs at 2 targets, 15 left."


def test_no_mirv_is_fired_whose_warheads_would_hit_somebody_whom_we_spare() -> None:
    game = Field()
    game.extra["sub"] = [MIRV]
    step(game, rules(game, spare=["t1"]))
    assert {order["state"] for order in game.given("set_state")} == {"launch"}, "each would hit Cairo, Lagos and Durban as well"
    assert {target for _, target in shots(game)} <= {201, MOSCOW, PETERSBURG, 100027}


def test_a_target_is_not_fired_at_again_before_the_missiles_are_down_and_is_after_that() -> None:
    """Seven hits leave 0.25 of Moscow's 31.6 million. The submarines are ten degrees away: the last missile leaves after 50 seconds and flies for 81."""
    game = SmallGame()
    game.enemies = []
    pilot = rules(game, spare=["t1", "c26", "c27"])
    step(game, pilot)
    assert [target for _, target in shots(game)] == [MOSCOW] * 7
    fired = {}
    for later in (25, 50, 75, 100, 125, 150, 300):
        for unit in game.units:
            unit["queue"] = 0                                   # All have left
        pilot.board.refresh()
        step(game, pilot, 1900.0 + later - game.time)
        fired[later] = len(shots(game))
    assert fired == {25: 0, 50: 0, 75: 0, 100: 0, 125: 0, 150: 0, 300: 7}, "nothing has changed in Moscow, so they were all shot down"


def test_a_missile_is_counted_once_whether_it_was_ordered_or_is_in_the_air() -> None:
    game = SmallGame()
    game.enemies = []
    game.units = [unit for unit in game.units if unit["id"] != 12]
    pilot = rules(game, spare=["t1", "c26", "c27"])
    step(game, pilot)
    assert len(shots(game)) == 5, "one submarine has no more"
    game.nukes = [{"id": 900 + number, "team": 0, "mine": True, "lon": 25.0, "lat": 57.0, "target": {"id": MOSCOW, "lon": 38.0, "lat": 56.0}} for number in range(5)]
    game.units[-2]["queue"] = 0
    step(game, pilot, 60.0)
    assert len(shots(game)) == 2, "two more make the seven that are worth it"


def test_what_the_submarines_do_is_told_also_when_the_bombers_have_no_missiles() -> None:
    game = SmallGame()
    game.units[-1]["nukes"] = 0
    done = step(game, rules(game, bombers="strike"))
    assert done[0] == "10 missiles (launch) ordered from 2 subs at 5 targets, 0 left."
