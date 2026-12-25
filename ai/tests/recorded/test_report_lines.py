"""Lines of the report that players missed, on moments of real matches."""

from __future__ import annotations

import re
from collections import Counter
from types import SimpleNamespace
from typing import Callable

import pytest

from defcon_ai import geo
from defcon_ai.board import CITY_SEES
from defcon_ai.models import City, Enemy, Missile
from defcon_ai.report import CLOSE, SHOWN_MIRVS, SHOWN_PLANES
from defcon_ai.tooling import ToolFailure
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
    subs = [enemy for enemy in here.board.state.enemies if enemy.type == "sub" and enemy.team == 1]

    def launching(report: str) -> list[int]:
        return [int(id) for ids in re.findall(r"launching subs? ((?:e\d+ ?)+)", line(report, "ENEMIES", "t1 ships: ")) for id in re.findall(r"\d+", ids)]

    assert sorted(launching(here.reporter.full())) == sorted(sub.id for sub in subs) and len(subs) == 6
    subs[0].state = "passive"
    assert sorted(launching(here.reporter.changes())) == sorted(sub.id for sub in subs[1:]), "and it is news when one stops"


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


def test_whoever_only_watches_has_neither_weapons_nor_enemies(seat: Seat) -> None:
    here = seat("spectator", "watching")
    here.board.state.defcon = here.board.status.defcon = 1
    here.board.state.nukes = [Missile(id=number, team=team, visible=True) for number, team in enumerate((0, 1, 1))]
    report = here.reporter.full()
    assert section(report, "MISSILES IN THE AIR") == ["  1 of t0, 2 of t1"] and section(report, "UNITS OF ALL TEAMS")
    assert not re.search(r"\byour?s?\b", report, re.IGNORECASE)


def test_a_match_that_is_over_is_over_in_every_report(seat: Seat) -> None:
    """The game says it once, in an event. Whoever asked again read "DEFCON 1, speed paused" and what he had not fired yet."""
    here = seat("match", "finished")
    for report in (here.reporter.full(), here.reporter.full(), here.reporter.changes()):
        assert "SITUATION at 02:03:25 (7406 s): the match is over, you win" in report.splitlines()
        assert not re.search("^(INCOMING|FLEETS|LAUNCHES|NOT FIRED YET)", report, re.MULTILINE)
    here.board.status.winner = 2
    assert '(7406 s): the match is over, t2 "Player 2" wins' in here.reporter.full()
    here.board.status.draw = True
    assert "(7406 s): the match is over, nobody wins" in here.reporter.full()


@pytest.mark.parametrize(("moment", "unseen"), [("defcon1_begins", 0), ("defcon1_late", 0), ("victory_timer", 25)])
def test_cities_that_nobody_watches(seat: Seat, moment: str, unseen: int) -> None:
    """A player lost Moscow to missiles that were in no list, because the radars in the west were dead by then."""
    here = seat("match", moment)
    dark, report = here.board.unwatched(), here.reporter.full()
    assert len(dark) == unseen and [city.population for city in dark] == sorted((city.population for city in dark), reverse=True)
    assert ("no radar of yours reaches c35 Athens 1.0M, " in line(report, "YOUR FORCES", "no radar") if unseen else "no radar" not in report)
    assert not unseen or line(report, "YOUR FORCES", "no radar").endswith(" and 20 more of your cities: what comes down there you see only 25 s before")


def test_a_fleet_beside_foreign_warships_is_held_up_and_not_far_away(seat: Seat) -> None:
    """The game divides the way by the speed of the moment. Three players took its numbers for wrong ones: "f4 414, 479, 514, 1049, 1150, 218 s from report to report"."""
    here = seat("match", "defcon4_sailing")
    fleet = next(fleet for fleet in here.board.state.fleets if fleet.id == 5)
    assert fleet.eta and fleet.eta > 3000
    told = line(here.reporter.full(), "YOUR FORCES", "f5 ")
    seconds = int(re.findall(r", sailing to [^,]+, (\d+) s", told)[0])
    assert 640 < seconds < 700 and "; 2 degrees from e146, a carrier of t1, and so near to foreign warships it makes only 21% of its speed; " in told
    assert f"f5 {seconds} s held up" in here.reporter.full().splitlines()[2]


@pytest.mark.parametrize(("name", "moment"), [("match", "defcon1_strike"), ("match", "defcon1_incoming"), ("match", "defcon1_cities_hit"), ("match", "defcon1_late"), ("russia", "defcon1_incoming"),
                                              ("russia", "defcon1_late")])
def test_the_game_shows_the_missiles_that_a_unit_of_ours_can_see(seat: Seat, name: str, moment: str) -> None:
    """All of them and no others, except what is close to a city of ours: those see five degrees far by themselves. That is what makes `Board.unwatched` true."""
    here = seat(name, moment)
    state = here.board.state
    for missile in state.nukes:
        if not missile.mine:
            inside = max((unit.radar or 0.0) - geo.distance(missile.lon, missile.lat, unit.lon, unit.lat) for unit in state.units if unit.radar)
            city = min(geo.distance(missile.lon, missile.lat, city.lon, city.lat) for city in here.board.my_cities())
            assert missile.visible == (inside > 0 or city < CITY_SEES) or abs(inside) < 1 or abs(city - CITY_SEES) < 1, f"m{missile.id} {inside:.1f}"


def test_a_radar_that_an_ally_shares_watches_our_cities_too(seat: Seat) -> None:
    board = seat("seats", "allies").board
    board.state.units = []
    everybody = {city.id for city in board.my_cities()}
    ally = next(team for team in board.state.teams if team.ally)
    assert ally.shares_radar
    ally.shares_radar = False
    assert {city.id for city in board.unwatched()} == everybody
    ally.shares_radar = True
    radars = [other for other in board.state.allies if other.type == "radar"]
    seen = everybody - {city.id for city in board.unwatched()}
    assert radars and seen == {city.id for city in board.my_cities()
                               if any(geo.distance(city.lon, city.lat, other.lon, other.lat) < {"radar": 40, "silo": 10, "airbase": 15, "carrier": 15, "battleship": 10}.get(other.type, 0) for other in board.state.allies)}


def test_foreign_ships_are_told_as_fleets(seat: Seat) -> None:
    """A player had to sort 24 positions by hand to see that three fleets were coming."""
    here = seat("match", "defcon3_fighting")
    told = line(here.reporter.full(), "ENEMIES", "t2 ships: ")
    ships = [enemy for enemy in here.board.state.enemies if enemy.type in ("battleship", "carrier", "sub") and enemy.team == 2]
    assert sorted(int(id) for id in re.findall(r"e(\d+)", told)) == sorted(ship.id for ship in ships), "every ship once"
    assert told.startswith("  t2 ships: round Tropical Atlantic 3N 24W, sailing north-west: battleships e88 e90, carriers e92 e93 e115 e116 e117; ") and told.count("sailing north-west") == 2
    assert "battleship e102 seen 142 s ago, carrier e104 seen 80 s ago" in told


def test_late_in_a_war_the_briefing_has_the_people_of_now(seat: Seat) -> None:
    briefing = seat("russia", "defcon1_late").reporter.briefing()
    assert "YOUR CITIES, millions of people now (of so many at the start), position:\nc27 Novosibirsk 4.2 55N 83E; " in briefing
    assert "; c25 Moscow 2.5 of 31.6 56N 38E; " in briefing
    assert "millions of people at the start, position:" in seat("match", "defcon1_begins").reporter.briefing()


def test_nobody_is_sent_to_a_city_that_is_empty(seat: Seat) -> None:
    here = seat("match", "defcon1_late")
    for city in here.board.enemy_cities():
        city.population = 40_000
    assert not any(re.match(r"  c\d+ ", told) for told in section(here.reporter.full(), "BEST TARGETS"))


ALLIES = "YOUR ALLIES, as far as the game shows you what they have"


def test_what_an_ally_has_and_what_nobody_tells_of_him(seat: Seat) -> None:
    """At a table of four language models three could not check a claim of their ally ("three of my boats are at Tokyo"), because his units were in no text."""
    here = seat("seats", "allies")
    allies, told = here.board.state.allies, section(here.reporter.full(), ALLIES)
    assert told[0] == ('  t1 "Ally": 284 nuclear weapons ready to fly, not counting MIRVs and doomsday missiles; you see what its radar sees; '
                       "where its submarines are is not shown to you")
    assert sorted(int(id) for text in told for id in re.findall(r"\be(\d+)\b", text)) == sorted(ally.id for ally in allies), "every unit that the game lists, and once"
    assert [text.split(":")[0].strip() for text in told[1:]] == ["t1 airbase", "t1 radar", "t1 ships", "t1 silo"] and not any(ally.type == "sub" for ally in allies)
    assert ALLIES not in here.reporter.changes(), "and again when something has changed"
    silo = next(ally for ally in allies if ally.type == "silo")
    silo.state = "launch"
    assert section(here.reporter.changes(), ALLIES)[0].startswith(f"  t1 silo: e{silo.id} ") and " launch; " in section(here.reporter.full(), ALLIES)[4]
    here.board.state.teams[0].shares_radar = False
    assert "it does not share its radar, so you know only what yours sees" in section(here.reporter.changes(), ALLIES)[0]


def test_the_names_of_an_allys_units_can_be_used_but_not_to_fire_at_him(seat: Seat) -> None:
    here = seat("seats", "allies")
    carrier = next(ally for ally in here.board.state.allies if ally.id == 112)
    assert here.tools.resolver.place("e112") == ("e112", carrier.lon, carrier.lat)
    with pytest.raises(ToolFailure, match="your ally"):
        here.tools.order(["f6"], "attack", target="e112")


def test_two_allies_and_none(seat: Seat) -> None:
    assert [text[:4] for text in section(seat("seats", "three_allies").reporter.full(), ALLIES)] == ["  t1"] * 5 + ["  t2"] * 5
    assert "YOUR ALLIES" not in seat("seats", "alone").reporter.full() and "YOUR ALLIES" not in seat("match", "defcon1_incoming").reporter.full()


def test_a_fleet_in_the_middle_of_an_allys(seat: Seat) -> None:
    """Only a picture had told a player that his boats lay in his partner's fleet."""
    here = seat("seats", "allies")
    assert "; 0 degrees from e112, a carrier of your ally t1; " in line(here.reporter.full(), "YOUR FORCES", "f6 ")
    here.board.state.allies = [ally for ally in here.board.state.allies if ally.type != "carrier" and ally.type != "battleship"]
    assert "of your ally" not in "".join(section(here.reporter.full(), "YOUR FORCES"))


def test_an_ally_whose_submarine_is_up_shows_it(seat: Seat) -> None:
    here = seat("seats", "allies")
    here.board.state.allies.append(Enemy(id=999, type="sub", team=1, lon=140.0, lat=30.0, visible=True, state="launch"))
    told = section(here.reporter.full(), ALLIES)
    assert "submarines" not in told[0] and any("launching sub e999" in text for text in told)
