"""Lines of the report that players missed, on moments of real matches."""

from __future__ import annotations

import re
from collections import Counter
from types import SimpleNamespace
from typing import Callable

import pytest

from defcon_ai import geo
from defcon_ai.models import City
from defcon_ai.report import CLOSE, SHOWN_MIRVS, SHOWN_PLANES
from defcon_testkit import knows

Seat = Callable[..., SimpleNamespace]


def section(report: str, title: str) -> list[str]:
    lines = report.splitlines()
    start = next(index for index, line in enumerate(lines) if line.startswith(title)) + 1
    return lines[start:next((index for index in range(start, len(lines)) if not lines[index].startswith(" ")), len(lines))]


def line(report: str, title: str, beginning: str) -> str:
    return next(line for line in section(report, title) if line.startswith(f"  {beginning}"))


def test_foreign_silos_with_what_they_do_and_what_is_on_the_way(seat: Seat) -> None:
    here = seat("match", "defcon1_cities_hit")
    silos = [enemy for enemy in here.board.state.enemies if enemy.type == "silo" and enemy.team == 2]
    silos[-1].state = "launch"
    told = line(here.reporter.full(), "ENEMIES", "t2 silo: ")
    hits = here.board.our_hits()
    assert told.startswith(f"  t2 silo: e{silos[-1].id} ") and " launch" in told.split(";")[0], "those that launch come first"
    for silo in silos:
        entry = next(entry for entry in told.split(": ")[1].split("; ") if entry.startswith(f"e{silo.id} "))
        assert geo.format_position(silo.lon, silo.lat) in entry
        assert (f", {hits[silo.id]} on the way" in entry) == bool(hits[silo.id])
    assert any(hits[silo.id] for silo in silos)


def test_nobody_takes_silos_that_he_has_not_seen_for_silos_that_are_not_there(seat: Seat) -> None:
    here = seat("match", "defcon3_fighting")
    here.board.state.enemies = [enemy for enemy in here.board.state.enemies if (enemy.team, enemy.type) != (1, "silo")]
    assert line(here.reporter.full(), "ENEMIES", "t1 silo: ") == "  t1 silo: none seen yet"
    here.board.state.defcon = 4
    assert "none seen yet" not in here.reporter.full(), "nobody can look for them before DEFCON 3"


@knows("match")
def test_submarines_that_launch_say_so(seat: Seat) -> None:
    """There is no better target. In this moment six of t1 are at it, and those of t2 have finished."""
    here = seat("match", "defcon1_incoming")
    told = line(here.reporter.full(), "ENEMIES", "t1 sub: ")
    assert told.startswith("  t1 sub: e108 Northwest Atlantic 43N 44W launching; e109 ") and told.count(" launching") == 6 == told.count("; ") + 1
    subs = [enemy for enemy in here.board.state.enemies if enemy.type == "sub" and enemy.team == 1]
    subs[0].state = "passive"
    assert line(here.reporter.changes(), "ENEMIES", "t1 sub: ").count(" launching") == 5, "and it is news when one stops"


@knows("match")
def test_of_many_aircraft_the_nearest(seat: Seat) -> None:
    here = seat("match", "defcon1_cities_hit")
    board, told = here.board, line(here.reporter.full(), "ENEMIES", "t2 bomber: ")
    bombers = [enemy for enemy in board.state.enemies if enemy.type == "bomber" and enemy.team == 2]
    shown = [int(id) for id in re.findall(r"e(\d+) ", told)]
    assert told.startswith(f"  t2 bomber: {len(bombers)}, the nearest to you are ") and len(shown) == SHOWN_PLANES < len(bombers)
    places = [(thing.lon, thing.lat) for thing in [*board.my_cities(), *board.state.fleets]]
    far = {bomber.id: min(geo.distance(bomber.lon, bomber.lat, *place) for place in places) for bomber in bombers}
    assert shown == sorted(far, key=lambda id: far[id])[:SHOWN_PLANES]


@knows("match")
def test_a_fleet_that_has_company(seat: Seat) -> None:
    here = seat("match", "defcon1_cities_hit")
    fleet = next(fleet for fleet in here.board.state.fleets if fleet.id == 1)
    assert "; 2 degrees from e107, a battleship of t1;" in line(here.reporter.full(), "YOUR FORCES", "f1 ")
    fleet.lon, fleet.lat = 100.0, -40.0
    near = min(geo.distance(fleet.lon, fleet.lat, enemy.lon, enemy.lat) for enemy in here.board.state.enemies)
    assert near > CLOSE and "degrees from" not in line(here.reporter.full(), "YOUR FORCES", "f1 ")


def test_our_missiles_in_the_air_by_what_they_are_for(seat: Seat) -> None:
    """Large cities first, and not one by one those where hardly anybody is left."""
    here = seat("match", "defcon1_cities_hit")
    board, flying = here.board, here.board.on_the_way()
    told = line(here.reporter.full(), "YOUR FORCES", "your missiles in the air, ")
    assert told.startswith(f"  your missiles in the air, {sum(flying.values())}: ")
    assert sum(int(number) for number in re.findall(r"(\d+) to ", told)) == sum(flying.values()), "all of them are told"
    named = [city for id in re.findall(r"\d+ to c(\d+) ", told) if (city := board.city(100000 + int(id)))]
    assert [city.population for city in named] == sorted((city.population for city in named), reverse=True) and len(named) == 12
    named[0].population = 10_000
    assert f"{flying[named[0].id]} to cities where hardly anybody is left" in line(here.reporter.full(), "YOUR FORCES", "your missiles in the air, ")


def test_a_salvo_of_mirvs_does_not_kill_the_same_people_twice(seat: Seat) -> None:
    here = seat("match", "defcon1_begins")
    told = line(here.reporter.full(), "BEST TARGETS", "with one MIRV after the other")
    entries = [(name, float(dead)) for name, dead in re.findall(r"c\d+ ([^,]+?) of t\d ([\d.]+)M", told)]
    assert len(entries) == SHOWN_MIRVS and [dead for _, dead in entries] == sorted((dead for _, dead in entries), reverse=True)
    assert entries[0][1] > 20, "one MIRV at the right place kills a fifth of a people"
    cities = {city.name: city for city in here.board.state.cities if isinstance(city, City)}
    places = [cities[name] for name, _ in entries]
    assert len({city.team for city in places}) == 2, "the next one goes to the other continent rather than to those who are dead"
    alone = [here.reporter._best_for_mirvs(Counter())[0], *(here.reporter._best_for_mirvs(Counter({city.id: 9 for city in here.board.enemy_cities() if city.team != team}))[0] for team in (1, 2))]
    assert max(dead for _, dead in alone) == alone[0][1]


def test_nobody_without_mirvs_hears_of_them(seat: Seat, monkeypatch: pytest.MonkeyPatch) -> None:
    here = seat("match", "defcon1_begins")
    here.board.arsenal._extra = {unit.id: 0 for unit in here.board.units("silo", "sub")}
    assert "MIRV" not in "".join(section(here.reporter.full(), "BEST TARGETS"))
