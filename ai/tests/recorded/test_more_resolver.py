"""The names that people and models know by heart, on the boards of real matches: a strike must not hit another city, and what is found as a place has to be found as
a target."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Callable

import pytest

from defcon_ai import geo
from defcon_ai.board import Board
from defcon_ai.places import AREAS, LANDS
from defcon_ai.toolbox import Toolbox
from defcon_ai.tooling import ToolFailure
from defcon_testkit import defect
from defcon_testkit.world import RecordedClient, World

Seat = Callable[..., SimpleNamespace]
SOURCES = (("worlds", "six_teams"), ("worlds", "three_lands"), ("match", "defcon1_begins"), ("russia", "defcon1_incoming"), ("seats", "allies"))


def everywhere() -> dict[str, tuple[float, float]]:
    """All cities on the tapes, three hundred of them."""
    return {city["name"]: (city["lon"], city["lat"]) for source in SOURCES for city in World.at(*source).result("state", sections=["cities"])["cities"]}


def aimed_at(here: SimpleNamespace, text: str) -> list[tuple[float, float]] | str:
    """Where the missiles would go, or why none does."""
    try:
        return [(aim.lon, aim.lat) for group in here.tools.resolver.targets(text) for aim in group.aims]
    except ToolFailure as refused:
        return refused.message


@defect("resolver.py:142-146", "a name that is not on the board is taken for the only one that begins with it or is three quarters like it, however far away that is. "
                               "Missiles for Asmara go to Samara, 39 degrees from there, those for Porto to Porto Alegre and those for Orsk to Omsk, all of them "
                               "cities of the game's own list. Places were cured of this (places.py), targets were not")
def test_a_strike_at_a_city_that_is_not_in_this_match_hits_no_other_one(seat: Seat) -> None:
    """Models know the world by heart, and every match has other cities."""
    cities, wrong = everywhere(), {}
    assert len(cities) >= 300
    for source in SOURCES:
        here = seat(*source)
        for name in cities.keys() - {city.name for city in here.board.state.cities}:
            aims = aimed_at(here, name)
            if isinstance(aims, list) and geo.distance(*cities[name], *aims[0]) > 1:
                wrong[name] = here.board.city(here.tools.resolver.target(name).id).name
    assert wrong == {}


@defect("resolver.py:142-146", "the same with countries, which are no targets at all. A strike at India hits Indianapolis, one at Poland Portland, one at Vietnam "
                               "Vienna and one at Laos Lagos. Nobody who writes that means them, and they may belong to somebody with whom there is a ceasefire")
def test_a_strike_at_a_country_hits_no_city_that_sounds_like_it(seat: Seat) -> None:
    wrong = {}
    for source in SOURCES:
        here = seat(*source)
        for land in (*LANDS, *AREAS):
            aims = aimed_at(here, land.name)
            if isinstance(aims, list) and geo.distance(land.lon, land.lat, *aims[0]) > land.size + 1:
                wrong[land.name] = here.board.city(here.tools.resolver.target(land.name).id).name
    assert wrong == {}


@defect("resolver.py:160-172", "a target is cut at every comma, unless a city on the board has exactly this comma in its name or the parts are bare numbers. The "
                               "strike is refused because DC, USA, Egypt or 74W is not a target, although the same words are understood where a place is asked for")
@pytest.mark.parametrize("text, city", [("Washington, DC", "Washington, D.C."), ("New York, USA", "New York"), ("Cairo, Egypt", "Cairo"), ("40.7N, 74W", None)])
def test_a_comma_in_a_name_or_a_position_does_not_make_two_targets(seat: Seat, text: str, city: str | None) -> None:
    here = seat("match", "defcon1_begins")
    where = next(((entry.lon, entry.lat) for entry in here.board.state.cities if entry.name == city), (-74.0, 40.7))
    assert here.tools.resolver.places(text)[0] == where
    assert aimed_at(here, text) == [where]


@defect("resolver.py:137-145", "the other names of a city are only known where a place is asked for (places.py). Scouts find Bombay, Peking and NYC, and a strike "
                               "there is refused because that is not a target")
@pytest.mark.parametrize("text, city", [
    ("NYC", "New York"), ("LA", "Los Angeles"), ("Bombay", "Mumbai"), ("Peking", "Beijing"), ("Leningrad", "Saint Petersburg"), ("Saigon", "Ho Chi Minh City")])
def test_a_city_can_be_struck_by_every_name_by_which_it_is_found(seat: Seat, text: str, city: str) -> None:
    here = seat("worlds", "six_teams")
    where = next((entry.lon, entry.lat) for entry in here.board.state.cities if entry.name == city)
    assert here.tools.resolver.places(text) == [where]
    assert aimed_at(here, text) == [where]


@defect("resolver.py:269, 276", "the other teams are only looked for on the board, which is empty before the match begins. In a lobby where Zoe has a seat, whoever "
                                "wants to say something to her alone hears that there is no other team in this match")
def test_in_the_lobby_the_others_are_there_already() -> None:
    board = Board(RecordedClient(World.at("lobby", "lobby", obliging=True)))
    assert (1, "Zoe") in [(seat.id, seat.name) for seat in board.refresh().teams]
    tools = Toolbox(board)
    for zoe in ("Zoe", "t1"):
        try:
            heard = tools.chat("Shall we go for the third one?", to=zoe).text
        except ToolFailure as refused:
            heard = refused.message
        assert "There is no other team in this match" not in heard
