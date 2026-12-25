"""What a commander asks the board: who has killed whom, who is left, what the others have shown, what is coming down where. On moments of real matches."""

from __future__ import annotations

import re
from collections import Counter
from types import SimpleNamespace
from typing import Callable

import pytest

from defcon_ai.board import Attack, Bombers, Shown
from defcon_ai.models import City, Event, Missile, Unit
from defcon_testkit import knows
from defcon_testkit.tape import tape

Seat = Callable[..., SimpleNamespace]
WAR = [(name, moment) for name in ("match", "russia") for moment in tape(name).moments if moment.startswith("defcon1") or moment in ("victory_timer", "finished")]


@pytest.mark.parametrize(("name", "moment"), WAR)
def test_how_many_people_are_left(seat: Seat, name: str, moment: str) -> None:
    board = seat(name, moment).board
    assert board.people(board.me) == (board.state.me.population, 100_000_000)
    for team in board.state.teams:
        alive, start = board.people(team.id)
        assert alive == team.population and start == pytest.approx(100_000_000, abs=1_000_000)
        assert sum(city.population for city in board.state.cities if city.team == team.id) == pytest.approx(alive, abs=1_300_000)
    assert board.people(77) == (0, 0)


@pytest.mark.parametrize(("name", "moment"), WAR)
def test_who_has_killed_whom_adds_up(seat: Seat, name: str, moment: str) -> None:
    """Hardly anybody dies without an event: less than one in a hundred."""
    board = seat(name, moment).board
    if board.events[0].seq > 1:
        pytest.skip("more has happened in this match than the game remembers, and this board comes late")
    killed = board.killed()
    for team in (board.me, *(team.id for team in board.state.teams)):
        alive, start = board.people(team)
        assert sum(dead for (_, whose), dead in killed.items() if whose == team) == pytest.approx(start - alive, abs=0.01 * start)

    middle = board.hits[len(board.hits) // 2].seq if board.hits else 0
    later = board.killed(since=middle)
    board.hits = [hit for hit in board.hits if hit.seq <= middle]
    assert board.killed() + later == killed


def test_the_game_does_not_always_know_whose_missile_it_was(seat: Seat) -> None:
    board = seat("match", "defcon1_begins").board
    board.hits.append(Event("city_hit", 9999, 1900.0, {"id": 100040, "city": "Paris", "team": 0, "deaths": 5_000_000, "left": 6_000_000, "by": None}))
    assert board.killed() == Counter({(-1, 0): 5_000_000})


@knows("match")
def test_what_another_team_has_shown(seat: Seat) -> None:
    board = seat("match", "defcon1_incoming").board
    for team in board.state.teams:
        shown = board.shown(team.id)
        assert shown.known == Counter(enemy.type for enemy in board.state.enemies if enemy.team == team.id) and shown.known["silo"]
        assert shown.launches == sum(launch.team == team.id for launch in board.launches) > 0
        assert shown.flying == sum(missile.team == team.id for missile in board.state.nukes if not missile.mine)
        assert shown.last_launch is not None and 1800 < shown.last_launch <= board.time
    assert board.shown(77) == Shown(Counter())


@knows("match")
def test_silos_that_launch_cannot_defend(seat: Seat) -> None:
    board = seat("match", "defcon1_late").board
    silos = [enemy for enemy in board.state.enemies if enemy.type == "silo" and enemy.team == 2]
    for silo, state in zip(silos, ("launch", "doomsday", "defend", None)):
        silo.state = state
    rest = sum(silo.state == "launch" for silo in silos[4:])
    assert board.shown(2).firing == 2 + rest


def test_bombers_that_could_start(seat: Seat) -> None:
    """A bomber needs a missile, and one that has an order already is not ours to give away."""
    board = seat("match", "defcon1_incoming").board
    board.state.units = [Unit(id=1, type="airbase", bombers=5, nukes=3), Unit(id=2, type="carrier", state="bombers", bombers=2, nukes=6, queue=1), Unit(id=3, type="airbase", bombers=2, nukes=0),
                         Unit(id=4, type="carrier", state="bombers", bombers=1, nukes=1, queue=3), Unit(id=5, type="bomber", nukes=0), Unit(id=6, type="bomber", nukes=1),
                         Unit(id=7, type="airbase", state="fighters", bombers=4, nukes=8, queue=3)]
    assert board.bombers_ready() == 3 + 1 + 4, "what waits at the last airbase are orders for fighters"
    assert board.bombers() == Bombers(ready=8, ordered=2, flying=1, spare=4 + 4)


@knows("match")
def test_attacks_are_sorted_by_what_they_hit(seat: Seat) -> None:
    board = seat("match", "defcon1_cities_hit").board
    attacks = board.attacks()
    assert sum(len(attack.tracks) for attack in attacks) == sum(track.aim is not None for track in board.tracks.values()) == board.state.threats.inbound
    kinds = [isinstance(attack.place, City) for attack in attacks]
    assert kinds == sorted(kinds, reverse=True) and True in kinds
    for kind in (True, False):
        firsts = [attack.tracks[0].impact_at for attack in attacks if isinstance(attack.place, City) == kind]
        assert firsts == sorted(firsts)
    assert all(attack.tracks == sorted(attack.tracks, key=lambda track: track.impact_at) for attack in attacks)
    rome = next(attack for attack in attacks if isinstance(attack.place, City) and attack.place.name == "Rome")
    assert isinstance(rome, Attack) and (rome.certain, len(rome.tracks)) == (4, 5)


def test_damaged_buildings_are_told_with_the_hits_that_they_still_stand(seat: Seat) -> None:
    """The game sends no event for the first four hits on a silo."""
    here = seat("match", "defcon1_incoming")
    assert "damaged buildings" not in here.reporter.full()
    silo, other, airbase = *here.board.units("silo")[:2], here.board.units("airbase")[0]
    silo.life, other.life, airbase.life = 35, 5, 8
    told = f"  damaged buildings, and how many more hits destroy them: u{silo.id} silo 4, u{other.id} silo 1, u{airbase.id} airbase 1"
    assert told in here.reporter.changes().splitlines()
    assert told not in here.reporter.changes().splitlines(), "only when it changes"


@knows("match")
def test_our_hits_know_what_a_mirv_will_release(seat: Seat) -> None:
    board = seat("match", "defcon1_begins").board
    assert not board.our_hits()
    new_york = next(city for city in board.state.cities if city.name == "New York")
    board.state.nukes = [Missile(id=9001, team=board.me, mine=True, mirv=True, target={"id": new_york.id, "lon": new_york.lon, "lat": new_york.lat}),
                         Missile(id=9002, team=board.me, mine=True, target={"id": new_york.id, "lon": new_york.lon, "lat": new_york.lat}), Missile(id=9003, team=1, mirv=True)]
    hits = board.our_hits()
    assert board.on_the_way() == {new_york.id: 2} and sum(hits.values()) == 1 + 10 and hits[new_york.id] >= 2
    assert {board.city(id).team for id in hits} == {1}, "its other warheads go to cities nearby, and those are American, too"


@pytest.mark.parametrize(("name", "moment"), [("match", "defcon2_waiting"), ("match", "defcon1_incoming"), ("match", "defcon1_cities_hit"), ("match", "defcon1_late"), ("russia", "defcon1_late")])
def test_the_best_targets_are_those_where_one_more_missile_does_most(seat: Seat, name: str, moment: str) -> None:
    here = seat(name, moment)
    board, hits = here.board, here.board.our_hits()
    listed = here.reporter.full().split("BEST TARGETS")[1].split("WHAT HAPPENED")[0]
    ids = [here.tools.resolver.target(name).id for name in re.findall(r"^  ([ce]\d+) ", listed, re.MULTILINE)]
    assert len(ids) == 8

    def dead(id: int) -> float:
        """Of one more missile, in people."""
        city = board.city(id)
        if city:
            return city.population * 0.5 ** (hits[id] + 1)
        kind = board.enemy(id).type
        return {"silo": 3.0e6, "airbase": 0.5e6, "radar": 0.3e6}[kind] * 0.5 ** (hits[id] + 1) if hits[id] < {"silo": 5, "airbase": 2, "radar": 1}[kind] else 0.0

    assert [dead(id) for id in ids] == sorted((dead(id) for id in ids), reverse=True)
    rest = [city.id for city in board.enemy_cities() if city.id not in ids] + [enemy.id for enemy in board.state.enemies if enemy.type in ("silo", "airbase", "radar") and enemy.id not in ids]
    assert max(map(dead, rest)) <= dead(ids[-1])
