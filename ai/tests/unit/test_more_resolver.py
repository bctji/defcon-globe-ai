"""What is meant by a name, in a small match made by hand: who gets an order, who is fired at, and where something goes. A name that is taken for another one costs a
match, and one that is refused although nobody can doubt it costs a turn."""

from __future__ import annotations

from collections import Counter
from typing import Any, Callable

import pytest

from defcon_ai.board import Board
from defcon_ai.models import Fleet, Spot, State, Status
from defcon_ai.places import TERRITORIES
from defcon_ai.toolbox import Toolbox
from defcon_ai.tooling import ToolFailure
from defcon_testkit import defect

from .small_game import SmallGame

MOSCOW, PETERSBURG, OMSK, CAIRO, LAGOS, DURBAN = 100025, 100026, 100027, 100066, 100067, 100068
FIGHTER = {"id": 31, "type": "fighter", "lon": 12.0, "lat": 55.0, "state": "attack", "fuel": 30.0, "queue": 0}
BOMBER = {"id": 32, "type": "bomber", "lon": 12.0, "lat": 56.0, "state": "naval", "fuel": 90.0, "nukes": 1, "queue": 0}


class Land(SmallGame):
    """The match at its beginning, with land everywhere, and six silos to build on it."""

    def __init__(self) -> None:
        super().__init__(defcon=5, time=10.0)
        self.units, self.units_left = [], {"silo": 6}

    def can_place(self, type: str, lon: float, lat: float) -> tuple[bool, str]:
        return True, ""

    def suggest_placement(self, type: str, count: int = 1, near: Any = None) -> list[Spot]:
        return []

    def place(self, type: str, lon: float, lat: float) -> None:
        self.units.append({"id": 1 + len(self.units), "type": type, "lon": lon, "lat": lat, "state": "defend"})
        self.units_left[type] -= 1


class Guest(SmallGame):
    """The same match for somebody who is not the first team, as everybody is who has joined one: the enemy in Russia is t0, and we are t2."""

    SEATS = {0: 2, 1: 1, 2: 0}

    def status(self) -> Status:
        status = super().status()
        status.team = self.SEATS[0]
        return status

    def state(self, *sections: str) -> State:
        state = super().state(*sections)
        for city in state.cities:
            city.team = self.SEATS[city.team]
        for enemy in state.enemies:
            enemy.team = self.SEATS[enemy.team]
        for team in state.teams:
            team.id = self.SEATS[team.id]
        assert state.me
        state.me.team = self.SEATS[0]
        return state


class Navy(SmallGame):
    """The match with four fleets of two battleships each: f1 and f2 lie still, f3 and f4 are on their way to the south."""

    def __init__(self) -> None:
        super().__init__()
        self.goals: dict[int, dict[str, float] | None] = {1: None, 2: None, 3: {"lon": -20.0, "lat": 0.0}, 4: {"lon": -40.0, "lat": 0.0}}
        self.units = [{"id": 10 * fleet + ship, "type": "battleship", "lon": -10.0 * fleet, "lat": 40.0, "state": "attack", "queue": 0, "fleet": fleet}
                      for fleet in self.goals for ship in (0, 1)]

    def state(self, *sections: str) -> State:
        state = super().state(*sections)
        state.fleets = [Fleet(id=id, lon=-10.0 * id, lat=40.0, units=[10 * id, 10 * id + 1], moving=goal is not None, target=goal) for id, goal in self.goals.items()]
        return state

    def move_fleet(self, fleet: int, lon: float, lat: float) -> None:
        self.orders.append(("move_fleet", {"fleet": fleet}))
        self.goals[fleet] = {"lon": lon, "lat": lat}


def sit(game: SmallGame | None = None) -> tuple[Toolbox, Any]:
    game = game or SmallGame()
    board = Board(game)                                         # type: ignore[arg-type]
    board.refresh()
    return Toolbox(board, confirm_for=0.0), game


def hear(tool: Callable[..., Any], *arguments: Any, **more: Any) -> str:
    """The answer of a tool, also when it refuses."""
    try:
        return str(tool(*arguments, **more).text)
    except ToolFailure as refused:
        return refused.message


def fired(game: SmallGame) -> dict[int, int]:
    """How many missiles were ordered at each city and building."""
    return dict(Counter(order["target"] for order in game.missiles()))


def scouted(game: SmallGame) -> list[tuple[float, float]]:
    """Where aircraft were sent."""
    return sorted((order["lon"], order["lat"]) for order in game.given("attack"))


def switched(game: SmallGame) -> list[int]:
    """Who was told to change his state."""
    return [order["id"] for order in game.given("set_state")]


# ---------------------------------------------------------------------------------------------------------------------
# Our own units


def test_planes_are_fighters_and_bombers() -> None:
    for text, planes in (("all planes", [31, 32]), ("all aircraft", [31, 32]), ("my jets", [31]), ("every bomber", [32])):
        tools, game = sit()
        game.units += [dict(FIGHTER), dict(BOMBER)]
        heard = hear(tools.order, [text], "land")
        assert [order[0] for order in game.given("land")] == planes, f"{text}: {heard}"


@pytest.mark.parametrize("text", ["silos of t1", "silos near Moscow", "all silos but u3", "fleets of the enemy"])
def test_words_that_only_begin_like_a_group_are_not_all_of_our_units(text: str) -> None:
    """An order for all silos takes all of them out of defence, and they need six minutes to get back."""
    tools, game = sit()
    assert "I do not understand the units" in hear(tools.order, [text], "set_state", state="launch")
    assert not switched(game)


def test_idle_is_who_has_no_order_and_can_act() -> None:
    tools, game = sit()
    game.units[0]["queue"] = 2                                  # Has orders, and could take more
    game.units[1]["ready_in"] = 20.0                            # Has none, and is busy
    tools.order(["idle silos"], "set_state", state="launch")
    assert switched(game) == [3, 4]


def test_a_fleet_that_has_lost_a_ship_still_hears_its_orders() -> None:
    tools, game = sit()
    game.units = [unit for unit in game.units if unit["id"] != 12]                  # The fleet still counts it
    tools.order(["f1"], "set_state", state="active")
    assert switched(game) == [11]


@defect("resolver.py:99, 107", "a number in front of fleets counts their ships. Of 2 fleets only one sails, because its first two ships are the two that are meant")
def test_so_many_fleets_are_fleets_and_not_ships() -> None:
    tools, game = sit(Navy())
    heard = hear(tools.order, ["2 fleets"], "move", to="Norwegian Sea")
    assert len({order["fleet"] for order in game.given("move_fleet")}) == 2, heard


@defect("resolver.py:100-101", "whether a ship is idle is seen by the shots that it has orders for, and not by the voyage of its fleet. An order for the idle fleets "
                               "turns round those that are on their way, too")
@pytest.mark.parametrize("text", ["idle fleets", "all idle battleships"])
def test_a_fleet_that_sails_is_not_idle(text: str) -> None:
    tools, game = sit(Navy())
    heard = hear(tools.order, [text], "move", to="Norwegian Sea")
    assert {order["fleet"] for order in game.given("move_fleet")} == {1, 2}, heard


@defect("resolver.py:18-21", "`base` and `warship` have an entry among the words for units, but the pattern in front of it lets neither of them through. Radar "
                             "stations, as our own rules call them, and aircraft carriers are not understood either, although a strike and the ships of a new fleet "
                             "may be written so")
@pytest.mark.parametrize("text, unit", [("all bases", 21), ("all warships", 41), ("all aircraft carriers", 42), ("all radar stations", 43)])
def test_units_are_known_by_all_words_that_we_use_for_them(text: str, unit: int) -> None:
    tools, game = sit()
    game.units += [{"id": id, "type": type, "lon": -20.0, "lat": 50.0, "queue": 0} for id, type in ((41, "battleship"), (42, "carrier"), (43, "radar"))]
    heard = hear(tools.order, [text], "cancel")
    assert unit in [order["id"] for order in game.given("clear_orders")], heard


@defect("resolver.py:21, 102-106", "the word after `in` is taken for a state, whatever it is, and no unit is in it. Whoever asks for the submarines in f1 reads that "
                                   "he has none at the moment, and may think that they are lost")
@pytest.mark.parametrize("text", ["subs in f1", "silos in Germany", "fighters in flight"])
def test_nobody_hears_that_he_has_none_of_what_he_has(text: str) -> None:
    tools, game = sit()
    game.units.append(dict(FIGHTER))
    tools.board.refresh()
    assert tools.resolver.units([text.split()[0]])
    assert "You have no" not in hear(tools.order, [text], "cancel")


@defect("resolver.py:102", "armed and launching are the state launch alone. A submarine that is up with its MIRVs and a silo that fires its doomsday missiles are "
                           "neither, and the answer is that there are none")
@pytest.mark.parametrize("text, unit, state", [("armed subs", 11, "mirv"), ("launching silos", 3, "doomsday")])
def test_who_fires_his_extra_missiles_is_armed_too(text: str, unit: int, state: str) -> None:
    tools, game = sit()
    next(entry for entry in game.units if entry["id"] == unit)["state"] = state
    heard = hear(tools.order, [text], "cancel")
    assert [order["id"] for order in game.given("clear_orders")] == [unit], heard


@defect("resolver.py:71-78, 92, 106, 136", "the first name that leads to nothing ends the whole order, although every other refusal of the tools only stands beside "
                                           "what was done. One submarine that was sunk a second ago, a silo that was destroyed or no bomber in the air, and all the "
                                           "others that were named get no order either")
@pytest.mark.parametrize("order, done", [
    (("order", ["u1", "u999", "u3"], "set_state", "launch"), {"set_state": 2}), (("order", ["all fighters", "all bombers"], "land"), {"land": 1}),
    (("strike", ["c25", "e999", "c26"]), {"attack": 4})],
    ids=["a unit that is gone", "a kind that is not there", "a target that is gone"])
def test_what_is_gone_does_not_keep_the_others_from_their_orders(order: tuple[Any, ...], done: dict[str, int]) -> None:
    tools, game = sit()
    game.units.append(dict(FIGHTER))
    heard = hear(getattr(tools, order[0]), *order[1:])
    assert {kind: len(game.given(kind)) for kind in done} == done, heard


# ---------------------------------------------------------------------------------------------------------------------
# What to hit


def test_everybody_gets_as_many_hits_as_were_asked_for() -> None:
    tools, game = sit()
    tools.strike(["c25*5", "Cairo x 3", "c26"], weapons="silos", all_out=True)
    assert fired(game) == {MOSCOW: 5, CAIRO: 3, PETERSBURG: 2}


def test_the_silos_of_one_team_are_not_those_of_another() -> None:
    for text, silo in (("silos of t2", 201), ("t1's silos", 202), ("all silos in Africa", 202), ("Blue's silos", 201)):
        tools, game = sit()
        tools.strike([text])
        assert set(fired(game)) == {silo}, text


@pytest.mark.parametrize("land", [land for land in TERRITORIES if land != "south_asia"])
def test_a_team_is_known_by_its_land_as_the_briefing_calls_it(land: str) -> None:
    tools, game = sit()
    game.teams[0]["territories"] = [land]
    game.teams[1]["territories"] = []
    tools.strike([f"silos of {TERRITORIES[land].split(' (')[0]}"])
    assert set(fired(game)) == {202}


@defect("resolver.py:215", "a team is known by the code of its land in the lobby, south_asia, and not by the name that the briefing gives it, Southern Asia. The "
                           "answer is that there is no such team")
def test_whoever_holds_southern_asia_is_known_by_it_too() -> None:
    tools, game = sit()
    game.teams[0]["territories"] = ["south_asia"]
    tools.board.refresh()
    assert "holds Southern Asia (" in tools.reporter.briefing()
    heard = hear(tools.strike, ["silos of Southern Asia"])
    assert set(fired(game)) == {202}, heard


def test_the_name_of_a_player_or_of_a_land_alone_is_no_order_to_hit_all_of_it() -> None:
    """Somebody may call himself Moscow. Whoever wants all cities says so."""
    for text, hit in (("Russia", set()), ("Blue", set()), ("cities of Russia", {MOSCOW, PETERSBURG, OMSK}), ("Blue's cities", {MOSCOW, PETERSBURG, OMSK})):
        tools, game = sit()
        heard = hear(tools.strike, [text], missiles_each=4, weapons="silos", all_out=True)
        assert set(fired(game)) == hit, f"{text}: {heard}"


def test_the_largest_cities_of_a_team_come_first() -> None:
    """One missile is left, and it goes where most people are."""
    tools, game = sit()
    game.people[OMSK] = 40_000_000
    game.units = [{**unit, "nukes": 1} for unit in game.units if unit["id"] == 1]
    tools.strike(["t2"], weapons="silos", all_out=True, missiles_each=1)
    assert fired(game) == {OMSK: 1}


def test_silos_that_nobody_has_found_are_not_said_to_be_taken_care_of() -> None:
    tools, game = sit()
    game.enemies = game.enemies[1:]
    assert "You know of no silo of t2." in hear(tools.strike, ["silos of t2"]) and not fired(game)


def test_several_positions_in_one_strike_are_all_fired_at() -> None:
    tools, game = sit()
    tools.strike(["70,50", "80,50*2; 70,40"])
    assert Counter((order["lon"], order["lat"]) for order in game.given("attack")) == {(70.0, 50.0): 1, (80.0, 50.0): 2, (70.0, 40.0): 1}


@defect("resolver.py:142-146", "what stands beside a name is passed over, as long as the whole is three quarters like a city. `not Moscow` is a strike at Moscow, and "
                               "`Moscow (5)` gets the usual two missiles without a word about the five")
@pytest.mark.parametrize("text, hits", [("not Moscow", {}), ("Moscow (5)", {MOSCOW: 5}), ("5 Moscow", {MOSCOW: 5})])
def test_words_beside_the_name_of_a_target_are_not_passed_over(text: str, hits: dict[int, int]) -> None:
    """They are understood, or the target is refused."""
    tools, game = sit()
    heard = hear(tools.strike, [text])
    assert fired(game) in (hits, {}), heard


@defect("resolver.py:178", "a number of hits below one is made one. `c66*0`, as somebody writes who lists his targets with what each shall get, launches a missile")
def test_whoever_shall_get_no_missile_gets_none() -> None:
    tools, game = sit()
    tools.strike(["c25*2", "c66*0"])
    assert fired(game)[MOSCOW] == 2
    assert CAIRO not in fired(game)


@defect("resolver.py:134-135, 209-213", "a team that there is not, and our own, are only looked for among the others. The answer is that t9 is a team, and that one of "
                                        "its cities would be a target")
@pytest.mark.parametrize("team", ["t9", "t0"])
def test_nobody_is_sent_for_the_cities_of_a_team_that_is_none(team: str) -> None:
    tools, _ = sit()
    assert "is a team. Name one of its cities" not in hear(tools.strike, [team])


@defect("resolver.py:126, 136", "a number is only looked for among the enemy's units, and u201 only among ours. The answer is that the target may have been destroyed, "
                                "although c25 and e201 are there and the number fits nothing else. Two cities that are sent as [25, 26] arrive like that")
@pytest.mark.parametrize("text, meant", [("25", "c25"), ("u201", "e201")])
def test_a_wrong_letter_does_not_make_a_target_disappear(text: str, meant: str) -> None:
    tools, _ = sit()
    assert meant in hear(tools.strike, [text])


@defect("toolbox.py:811", "how many hits were asked for is only looked at where single targets were named. `t2*4` is understood (`resolver.Group.hits`), and then "
                          "every city gets as many as without it")
def test_a_number_of_hits_counts_for_a_whole_team_too() -> None:
    hits = {}
    for text in ("t2", "t2*1", "t2*4"):
        tools, game = sit()
        tools.strike([text], weapons="silos", all_out=True)
        hits[text] = sum(fired(game).values())
    assert hits["t2"] == 5, "two for each city, as nobody has said anything else"
    assert hits["t2*1"] < hits["t2"] < hits["t2*4"]


@defect("toolbox.py:811, 823, 826, 829", "whether a whole team was named is asked with `if group.team`, and the number of the first team is 0. For everybody who has "
                                         "joined a match the host is that team: large cities get no more missiles than small ones, and every town that is dead is told "
                                         "by its name")
def test_the_first_team_is_a_team_like_the_others() -> None:
    hits = {}
    for game, team in ((SmallGame(), "t2"), (Guest(), "t0")):
        game.people[OMSK] = 10_000
        tools, _ = sit(game)
        heard = tools.strike([team], weapons="silos", all_out=True).text
        hits[team] = fired(game), "Omsk has nobody left" in heard
    assert hits["t2"] == ({MOSCOW: 3, PETERSBURG: 2}, False)
    assert hits["t0"] == hits["t2"]


# ---------------------------------------------------------------------------------------------------------------------
# Where to go


def test_two_numbers_are_one_position_whatever_units_have_these_numbers() -> None:
    """u12 lies in the Baltic, and u21 is our airbase."""
    tools, game = sit()
    tools.order(["u21"], "attack", state="fighters", to="12,21", count=2)
    assert scouted(game) == [(12.0, 21.0)] * 2


def test_toward_a_place_is_towards_it() -> None:
    """In America it is written without the s."""
    flights = []
    for word in ("towards", "toward", "Toward"):
        tools, game = sit()
        heard = hear(tools.order, ["u21"], "attack", state="fighters", to=f"{word} Durban")
        assert "Fighters towards Durban: 1 from u21 (as far as " in heard
        flights.append(scouted(game))
    assert flights[0] == flights[1] == flights[2]


@defect("resolver.py:255-257", "a text with commas is a list wherever each part of it is a name by itself, and France, Russia and Egypt are names of regions. Paris, "
                               "France is two places: one silo more is built than was asked for, in the middle of the country, and half of the aircraft fly there")
@pytest.mark.parametrize("text, city", [("Paris, France", (2.0, 49.0)), ("Moscow, Russia", (38.0, 56.0)), ("Cairo, Egypt", (31.0, 30.0))])
def test_a_city_with_its_country_is_one_place(text: str, city: tuple[float, float]) -> None:
    """There are six silos, and nothing that is built can be taken back."""
    tools, game = sit(Land())
    assert len(tools.resolver.wishes("London, UK")) == 1
    heard = tools.place("silo", near=text).text
    assert [(unit["lon"], unit["lat"]) for unit in game.units] == [city], heard


@defect("resolver.py:255-260, places.py:268", "a list with commas is only taken apart where each name in it stands in the first tables. With one that does not "
                                              "(Denmark, UK, a position, a city that is not in this match) the whole text is looked up as one name, and that finds the "
                                              "first place and drops the others without a word: all scouts fly to Norway")
@pytest.mark.parametrize("text, places", [
    ("Norway, Denmark, Finland", 3), ("Paris, UK, Moscow", 3), ("Paris (c1), Moscow (c25)", 2), ("Moscow, 12.5,45", 2), ("Paris, Dresden, Moscow", 0)])
def test_a_list_of_places_loses_none_of_them(text: str, places: int) -> None:
    """It means what the same list means with semicolons. There a name that nobody knows is refused."""
    flights = []
    for written in (text.replace(", ", "; "), text):
        tools, game = sit()
        heard = hear(tools.order, ["u21"], "attack", state="fighters", to=written, count=5)
        flights.append(set(scouted(game)))
    assert len(flights[0]) == places
    assert flights[1] == flights[0], heard


@defect("resolver.py:251-257", "each part between commas is looked up by itself, and a number alone is the short name of a unit. Only a text of nothing but numbers is "
                               "kept together, so that a word beside them is enough: `towards 37,56`, where Moscow lies, sends half of the aircraft to our submarine "
                               "u37 and the others to our battleship u56. On the board of a real match that happens with half of all whole degrees in Europe")
@pytest.mark.parametrize("text, places", [("towards 12,21", [(12.0, 21.0)]), ("Moscow, 12,21", [(12.0, 21.0), (38.0, 56.0)]), ("12,21 and 11,21", [(11.0, 21.0), (12.0, 21.0)])])
def test_the_numbers_of_a_position_are_not_two_of_our_units(text: str, places: list[tuple[float, float]]) -> None:
    tools, game = sit()
    assert tools.resolver.places("12,21") == [(12.0, 21.0)] and all(tools.board.unit(id) for id in (11, 12, 21))
    heard = hear(tools.order, ["u21"], "attack", state="fighters", to=text, count=5)
    assert sorted(set(scouted(game))) == places, heard


@defect("resolver.py:260", "brackets, quotation marks and commas are taken off each name of a list, but a list of one is looked up as it was written: `c25;` is "
                           "refused, although `c25; c26;` are two places")
@pytest.mark.parametrize("one, two", [("c25;", "c25; c26;"), ("c25,", "c25, c26,"), ("(c25)", "(c25), (c26)"), ('"c25"', '"c25", "c26"'), ("[c25]", "[c25, c26]")])
def test_one_place_may_be_written_as_a_list_of_several(one: str, two: str) -> None:
    tools, game = sit()
    assert tools.resolver.places(two) == [(38.0, 56.0), (30.0, 60.0)]
    heard = hear(tools.order, ["u21"], "attack", state="fighters", to=one)
    assert scouted(game) == [(38.0, 56.0)], heard


@defect("resolver.py:221-240", "words like near and around are only taken off names (places.py:201-207). A silo near=\"near Moscow\" is understood, and one "
                               "near=\"near c25\" is refused as a place that nobody knows")
@pytest.mark.parametrize("text", ["near {}", "around {}", "{} area"])
def test_near_a_short_name_is_near_the_city(text: str) -> None:
    tools, game = sit()
    assert tools.resolver.places(text.format("Moscow")) == [(38.0, 56.0)]
    heard = hear(tools.order, ["u21"], "attack", state="fighters", to=text.format("c25"))
    assert scouted(game) == [(38.0, 56.0)], heard


# ---------------------------------------------------------------------------------------------------------------------
# What we say ourselves


def answer(tools: Toolbox, question: str, text: str) -> Any:
    """Who or what is meant, or why nobody is."""
    try:
        if question == "units":
            return [unit.id for unit in tools.resolver.units([text])]
        if question == "target":
            return [aim.id for group in tools.resolver.targets(text) for aim in group.aims]
        return tools.resolver.places(text)
    except ToolFailure as refused:
        return refused.message


@defect("resolver.py:80-95, 120-145, 219-243", "a short name is only known alone. Where the reports and the answers of the tools write more beside it, `c66 Cairo`, "
                                               "`e201 silo` or `u1 silo`, it is refused when it is given back like that. (A long name such as c65 Kinshasa passes as a "
                                               "target, because it is alike enough)")
@pytest.mark.parametrize("label, question", [
    ("c66 Cairo", "target"), ("c66 Cairo", "place"), ("e201 silo", "target"), ("e201 silo", "place"), ("u1 silo", "units")])
def test_a_name_can_be_given_back_as_the_reports_write_it(label: str, question: str) -> None:
    tools, game = sit()
    game.units[0]["life"] = 10
    game.nukes = [{"id": 301, "team": 0, "mine": True, "lon": 30.0, "lat": 55.0, "target": {"id": 201}}]
    tools.board.refresh()
    assert label in f"{tools.reporter.briefing()}\n{tools.reporter.full()}"
    assert answer(tools, question, label) == answer(tools, question, label.split()[0])


@defect("resolver.py:219-243", "what the tools themselves call the middle of a team or of a land is no name that they know. After `the middle of t1 is 69 degrees from "
                               "u26, and a fighter has fuel for 45` somebody tries `towards the middle of t1`, and that is refused as a place that nobody knows")
@pytest.mark.parametrize("text", ["t1", "Africa"])
def test_a_place_can_be_given_back_as_the_answers_call_it(text: str) -> None:
    tools, _ = sit()
    label = tools.resolver.wishes(text)[0].label
    assert label.startswith("the middle of ")
    assert answer(tools, "place", label) == tools.resolver.places(text)
