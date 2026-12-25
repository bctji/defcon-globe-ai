"""What a person or a model calls things, on the boards of real matches: every name that a report gives has to work as an answer."""

from __future__ import annotations

import re
from types import SimpleNamespace
from typing import Callable

import pytest

from defcon_ai import geo
from defcon_ai.board import Board, city_ref, ref
from defcon_ai.models import AIRCRAFT, SHIPS, City
from defcon_ai.places import SEAS, PlaceNotFound, find_place
from defcon_ai.resolver import seas_near
from defcon_ai.tooling import ToolFailure
from defcon_testkit.tape import tape
from defcon_testkit.world import World

Seat = Callable[..., SimpleNamespace]


def all_cities() -> dict[str, City]:
    """Every city that is on any tape, three hundred of them, from all six territories."""
    found = {}
    for name, moment in (("worlds", "six_teams"), ("worlds", "three_lands"), ("match", "defcon5_empty"), ("russia", "defcon5_empty"), ("seats", "allies")):
        for city in World.at(name, moment).result("state", sections=["cities"])["cities"]:
            found[city["name"]] = City.read(city)
    return found


CITIES = all_cities()
WITH_COMMA = [name for name in CITIES if "," in name]


# ---------------------------------------------------------------------------------------------------------------------
# Cities


def test_there_are_names_of_every_kind() -> None:
    assert len(CITIES) >= 300
    assert WITH_COMMA and any("'" in name for name in CITIES) and any("-" in name for name in CITIES) and any("." in name for name in CITIES)


@pytest.mark.parametrize("name, moment", [("worlds", "six_teams"), ("worlds", "three_lands"), ("match", "defcon1_incoming"), ("russia", "defcon4_sailing"), ("seats", "alone")])
def test_every_city_is_found_by_name_and_by_short_name(seat: Seat, name: str, moment: str) -> None:
    """As a target and as a place, written as in the report, in capitals and in small letters."""
    here = seat(name, moment)
    resolver = here.tools.resolver
    for city in here.board.state.cities:
        for text in (city.name, city.name.upper(), f" {city.name.lower()} ", city_ref(city.id), city_ref(city.id).upper(), f"#{city_ref(city.id)}"):
            assert resolver.target(text).id == city.id, text
            assert resolver.place(text)[1:] == (city.lon, city.lat), text
        assert resolver.places(city.name) == [(city.lon, city.lat)], city.name


def test_one_order_may_name_several_places(seat: Seat) -> None:
    """The ways in which models write lists."""
    resolver = seat("worlds", "six_teams").tools.resolver
    paris, moscow = (CITIES[name] for name in ("Paris", "Moscow"))
    both = [(paris.lon, paris.lat), (moscow.lon, moscow.lat)]
    first, second = (city_ref(next(city.id for city in seat("worlds", "six_teams").board.state.cities if city.name == name)) for name in ("Paris", "Moscow"))
    for text in ("Paris; Moscow", "Paris, Moscow", "Paris and Moscow", f"{first}; {second}", f"{first}, {second}", f'["{first}", "{second}"]', f"({first}), ({second})", f"{first} and Moscow",
                 "Paris, Moscow,", f"{paris.lon},{paris.lat}; {moscow.lon},{moscow.lat}"):
        assert [position for place in resolver.places(text) for position in place] == pytest.approx([position for place in both for position in place]), text
    assert resolver.places("9.1,48.2") == [(9.1, 48.2)], "one position, not two places"
    assert resolver.places("Paris; 9.1,48.2") == [both[0], (9.1, 48.2)]


@pytest.mark.parametrize("name", WITH_COMMA)
def test_every_city_can_be_struck_by_the_name_that_the_report_gives(seat: Seat, name: str) -> None:
    moment = next((source, moment) for source, moment in (("worlds", "six_teams"), ("match", "defcon1_begins"), ("russia", "defcon1_incoming"))
                  if any(city.name == name for city in seat(source, moment).board.state.cities))
    here = seat(*moment)
    for text, number in ((name, 1), (f"{name}, {name}*3", 2), (f"{name.lower()}; c1", 2)):
        aims = [aim for group in here.tools.resolver.targets(text) for aim in group.aims]
        assert len(aims) == number and aims[0].label.split(" ", 1)[1] == name, text


def test_a_name_that_is_nearly_right(seat: Seat) -> None:
    resolver = seat("worlds", "six_teams").tools.resolver
    for wrong, right in (("Moskow", "Moscow"), ("Washington", "Washington, D.C."), ("Rio de Janiero", "Rio De Janeiro"), ("Sankt Petersburg", "Saint Petersburg"), ("NDjamena", "N'Djamena")):
        assert resolver.target(wrong).label.endswith(right), wrong


@pytest.mark.parametrize("text, guess", [("India", "Indianapolis"), ("Poland", "Portland"), ("not Moscow", "Moscow"), ("Mos", "Moscow")])
def test_a_guess_is_no_target(seat: Seat, text: str, guess: str) -> None:
    """Whoever wanted India destroyed fired at Indianapolis, and "not Moscow" was Moscow. A question costs a turn, and this can cost a match."""
    with pytest.raises(ToolFailure, match=f'"{text}" is not a target\\. Did you mean .*{guess}'):
        seat("worlds", "six_teams").tools.resolver.target(text)


def test_a_name_that_fits_several_cities_is_asked_back(seat: Seat) -> None:
    resolver = seat("worlds", "six_teams").tools.resolver
    with pytest.raises(ToolFailure, match=r'"San" is not a target. Did you mean .*San .* or .*San'):
        resolver.target("San")


def test_two_cities_with_the_same_name_are_asked_back(seat: Seat) -> None:
    here = seat("match", "defcon1_begins")
    mine, theirs = here.board.my_cities()[0], here.board.enemy_cities()[0]
    here.board.state.cities.append(City(id=100900, name=theirs.name, team=mine.team, lon=mine.lon, lat=mine.lat))
    with pytest.raises(ToolFailure, match=f"{city_ref(theirs.id)}|{city_ref(100900)}"):
        here.tools.resolver.target(theirs.name)


def test_cities_of_other_matches_are_unknown_and_not_somewhere_else() -> None:
    """Models know the world by heart and name cities that this match does not have. Everybody of the six territories is asked for in a match with three of them."""
    here = [(city["name"], city["lon"], city["lat"]) for city in World.at("match", "defcon5_empty").result("state", sections=["cities"])["cities"]]
    known = {name for name, _, _ in here}
    wrong = {}
    for name, city in CITIES.items():
        if name in known:
            continue
        try:
            found, lon, lat = find_place(name, here)
        except PlaceNotFound:
            continue
        if geo.distance(city.lon, city.lat, lon, lat) > 15:
            wrong[name] = found
    assert wrong == {}


@pytest.mark.parametrize("name", ["North America", "South America", "Europe", "Russia", "South Asia", "Southern Asia", "Africa"])
def test_a_territory_is_a_place(name: str) -> None:
    """ "Scouts to South America": the city that is nearest to it has to be one of that territory. Both are names that a model reads in our own texts."""
    state = World.at("worlds", "six_teams").result("state")
    wanted = {"southern_asia": "south_asia"}.get(slug := name.lower().replace(" ", "_"), slug)
    owner = {territory: team["id"] for team in state["teams"] for territory in team["territories"]}[wanted]
    found, lon, lat = find_place(name, [(city["name"], city["lon"], city["lat"]) for city in state["cities"]])
    nearest = min(state["cities"], key=lambda city: geo.distance(lon, lat, city["lon"], city["lat"]))
    assert nearest["team"] == owner, f"{name} was taken for {found}, which is near {nearest['name']}"


# ---------------------------------------------------------------------------------------------------------------------
# Units


@pytest.mark.parametrize("name, moment", [("match", "defcon3_fighting"), ("match", "defcon1_incoming"), ("russia", "defcon1_late")])
def test_every_unit_is_found_by_its_short_name(seat: Seat, name: str, moment: str) -> None:
    here = seat(name, moment)
    resolver, state = here.tools.resolver, here.board.state
    for unit in state.units:
        assert resolver.units([ref("u", unit.id)]) == resolver.units([str(unit.id)]) == [unit]
        assert resolver.place(ref("u", unit.id))[1:] == (unit.lon, unit.lat)
    for fleet in state.fleets:
        assert [unit.id for unit in resolver.units([ref("f", fleet.id)])] == fleet.units
    for enemy in state.enemies:
        aim = resolver.target(ref("e", enemy.id))
        assert (aim.id, aim.type, aim.team, aim.lon, aim.lat) == (enemy.id, enemy.type, enemy.team, enemy.lon, enemy.lat)
        with pytest.raises(ToolFailure, match="is not one of your units"):
            resolver.units([ref("e", enemy.id)])


def test_a_fleet_is_where_it_is(seat: Seat) -> None:
    """ "Sail to f7" and "look at f7" mean our fleet 7."""
    for moment in ("defcon5_placed", "defcon3_fighting", "defcon1_incoming"):
        for name in ("match", "russia"):
            if moment in tape(name).moments:
                here = seat(name, moment)
                for fleet in here.board.state.fleets:
                    assert here.tools.resolver.place(ref("f", fleet.id))[1:] == (fleet.lon, fleet.lat), f"{name}, {moment}: f{fleet.id}"


def test_only_an_enemy_or_a_city_is_a_target(seat: Seat) -> None:
    here = seat("match", "defcon3_fighting")
    enemy = here.board.state.enemies[0]
    for letter in "fmt":
        try:
            aim = here.tools.resolver.target(f"{letter}{enemy.id}")
        except ToolFailure:
            continue
        pytest.fail(f"{letter}{enemy.id} was taken for {aim.label}")


def test_groups_of_units(seat: Seat) -> None:
    here = seat("match", "defcon3_fighting")
    board: Board = here.board
    units = here.tools.resolver.units
    everything = board.state.units
    assert units(["all silos"]) == units(["silos"]) == units(["my silos"]) == units(["every silo"]) == units(["ALL SILOS"]) == board.units("silo")
    assert units(["all submarines"]) == board.units("sub")
    assert units(["all ships"]) == units(["all fleets"]) == [unit for unit in everything if unit.type in SHIPS]
    assert units(["all aircraft"]) == units(["planes"]) == [unit for unit in everything if unit.type in AIRCRAFT]
    assert units(["all units"]) == everything
    assert units(["2 silos"]) == board.units("silo")[:2] and units(["99 silos"]) == board.units("silo")
    assert units(["idle airbases"]) == [unit for unit in board.units("airbase") if not unit.queue and unit.busy_for <= 0]
    assert units(["silos in defend"]) == units(["defending silos"]) == units(["silos in defend mode"]) == board.units("silo")
    assert units(["all silos and all radars"]) == units(["all silos, all radars"]) == units(["all silos", "all radars"]) == [*board.units("silo"), *board.units("radar")]
    silo = board.units("silo")[1]
    assert units([f"u{silo.id}", "all silos"])[0] is silo and len(units([f"u{silo.id}", "all silos"])) == len(board.units("silo")), "each once, in the order in which they were named"


@pytest.mark.parametrize("text, refusal", [("silos in launch", 'You have no "silos in launch" at the moment.'), ("launching silos", "at the moment"), ("all tanks", "I do not understand the units"),
                                           ("u4711", "You have no unit u4711. It may have been destroyed."), ("f200", "You have no fleet f200. Your fleets: f0"), ("c3", "c3 is not one of your units."), ("", "Say which units"),
                                           (",;", "Say which units"), ("0 silos", "Say which units")])
def test_units_that_are_not_there(seat: Seat, text: str, refusal: str) -> None:
    with pytest.raises(ToolFailure, match=re.escape(refusal)):
        seat("match", "defcon3_fighting").tools.resolver.units([text])


# ---------------------------------------------------------------------------------------------------------------------
# Teams and seas


def test_teams_by_number_and_by_name(seat: Seat) -> None:
    team = seat("seats", "allies").tools.resolver.team
    assert team("t1") == team("1") == team("Ally") == team(" ally ") == 1
    assert team("player 3") == 3
    for nobody in ("t0", "Tester", "t9", "", "c1"):
        with pytest.raises(ToolFailure, match="There is no other team .*Teams: t1 Ally, t2 Third, t3 Player 3."):
            team(nobody)


def test_no_team_at_all(seat: Seat) -> None:
    with pytest.raises(ToolFailure) as refused:
        seat("worlds", "nobody_else").tools.resolver.team("t1")
    assert "Teams: ." not in refused.value.message


@pytest.mark.parametrize("lon, lat, first", [(37.6, 55.8, "Barents Sea"), (180.0, 60.0, "Bering Sea"), (-179.9, 60.0, "Bering Sea"), (0.0, 90.0, "Arctic Ocean"), (-74.0, 40.7, "US East Coast waters")])
def test_the_seas_that_are_nearest(lon: float, lat: float, first: str) -> None:
    names = seas_near(lon, lat).split(", ")
    assert names[0] == first and len(names) == 3
    assert set(names) <= {sea.name for sea in SEAS}, "only seas that a fleet can go to"


@pytest.mark.parametrize("text, wanted", [
    ("37.6,55.7", [(37.6, 55.7, None)]), ("37.6, 55.7", [(37.6, 55.7, None)]), ("-70.5,-12*3", [(-70.5, -12.0, 3)]), ("48.2N 9.1E", [(9.1, 48.2, None)]),
    ("37.6,55.7; 10,20", [(37.6, 55.7, None), (10.0, 20.0, None)])])
def test_a_position_is_a_target(seat: Seat, text: str, wanted: list[tuple[float, float, int | None]]) -> None:
    """For what somebody suspects somewhere, or saw there a while ago."""
    groups = seat("match", "defcon1_begins").tools.resolver.targets(text)
    assert [(aim.lon, aim.lat, group.hits) for group in groups for aim in group.aims] == wanted
    assert all(aim.params() == {"lon": aim.lon, "lat": aim.lat} and aim.id < 0 for group in groups for aim in group.aims)


def test_positions_and_names_in_one_entry(seat: Seat) -> None:
    here = seat("match", "defcon1_begins")
    enemy = max(here.board.enemy_cities(), key=lambda city: city.population)
    aims = [aim for group in here.tools.resolver.targets(f"{city_ref(enemy.id)}, 37.6,55.7*2, {enemy.name}") for aim in group.aims]
    assert [aim.id for aim in aims if aim.id >= 0] == [enemy.id, enemy.id] and [(aim.lon, aim.lat) for aim in aims if aim.id < 0] == [(37.6, 55.7)]


def test_a_place_that_is_not_on_the_map_can_be_given_in_numbers(seat: Seat) -> None:
    """The names that come to mind for "Winnipeg" are no help. Models know where it is."""
    with pytest.raises(ToolFailure, match="longitude,latitude"):
        seat("match", "defcon3_scouting").tools.resolver.place("Winnipeg")
