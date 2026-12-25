"""What is known of the game's own computer players, once more: whether the two tables can be right at all, whose waters are whose, and about whom they say nothing."""

from __future__ import annotations

import pytest

from defcon_ai import geo, habits
from defcon_ai.autopilot import Autopilot
from defcon_ai.board import Board
from defcon_ai.doctrine import Doctrine
from defcon_ai.models import TERRITORY_NAMES
from defcon_ai.places import AREAS, CLOSED_SEAS, region_name
from defcon_ai.toolbox import Toolbox
from defcon_ai.worldmap import is_land
from defcon_testkit import defect

from .small_game import SmallGame

MIDDLE = dict(zip(TERRITORY_NAMES, AREAS))                  # Of the cities in each territory


@pytest.mark.parametrize("land", TERRITORY_NAMES)
def test_the_likeliest_places_come_first_and_all_together_account_for_nearly_six_silos(land: str) -> None:
    """A digit too many, and the best place of all is one that is not worth a missile."""
    chances = [chance for _, _, _, chance in habits.silos(land)]
    assert chances == sorted(chances, reverse=True) and 5 < sum(chances) < 6


def test_the_waters_from_which_they_fire_are_water_and_not_far_from_our_land() -> None:
    """A minus that is lost, and our carriers wait for the submarines of Europe near Volgograd."""
    waters = [(ours, theirs, lon, lat) for ours in TERRITORY_NAMES for theirs in TERRITORY_NAMES for lon, lat, _ in habits.waters(ours, theirs)]
    assert len({(ours, theirs) for ours, theirs, _, _ in waters}) > 12
    for ours, theirs, lon, lat in waters:
        where = f"{theirs} against {ours}: {lon}, {lat}"
        assert not is_land(lon, lat) and all(geo.distance(lon, lat, sea.lon, sea.lat) > sea.size for sea in CLOSED_SEAS), where
        assert geo.distance(lon, lat, MIDDLE[ours].lon, MIDDLE[ours].lat) < 45, where


def test_the_waters_are_those_from_which_they_fire_at_us_and_not_we_at_them() -> None:
    lon, lat, chance = habits.waters("russia", "europe")[0]
    assert region_name(lon, lat, "fleet") == "Norwegian Sea" and chance > 0.9, "in nearly every match between the two"
    likeliest = {(ours, theirs): region_name(*habits.waters(ours, theirs)[0][:2], "fleet") for ours, theirs in (("africa", "south_asia"), ("south_asia", "africa"))}
    assert likeliest == {("africa", "south_asia"): "Western Indian Ocean", ("south_asia", "africa"): "Arabian Sea"}, "each before the coast of the other"


def test_an_enemy_whose_submarines_do_not_reach_us_has_no_waters() -> None:
    """Those of Russia fire at Europe later than in the first two minutes. That is no reason for the rules to end."""
    assert habits.waters("europe", "russia") == habits.waters("europe", "atlantis") == habits.waters("atlantis", "europe") == []


def fired_at_places(while_he_builds: str, at_the_end: str) -> int:
    """How many missiles the rules fire at mere places in the land of Blue when DEFCON 1 begins, by what the game calls him before and then."""
    game = SmallGame(defcon=4, time=400.0)
    game.enemies = []
    blue = next(team for team in game.teams if team["id"] == 2)
    blue["kind"] = while_he_builds
    board = Board(game)                                         # type: ignore[arg-type]
    board.refresh()
    pilot = Autopilot(Toolbox(board, confirm_for=0.0), seed=1, doctrine=Doctrine(spare=["t1"], fighters="stay", bombers="stay"))
    pilot.step()
    if at_the_end != while_he_builds:
        game.happen("chat", **{"from": None, "name": None, "to": "public", "text": "Blue has Left the Game"})
    blue["kind"], game.defcon, game.time = at_the_end, 1, 1805.0
    board.refresh()
    pilot.step()
    return sum(order.get("target") is None for order in game.given("attack"))


@defect("autopilot.py:883, habits.py:1-7", "the game calls a player `human` until he leaves, and `cpu` from then on. What he is gets asked when the missiles are fired, and not when the "
                                           "silos were built, so a table that says nothing about people is used against what a person has built. On the tape `seats` it was so with the "
                                           "third player: one of his six silos stands within reach of any of its places")
def test_a_person_who_has_left_has_not_built_by_habit() -> None:
    assert fired_at_places("cpu", "cpu") > 0 and fired_at_places("human", "human") == 0
    assert fired_at_places("human", "cpu") == 0
