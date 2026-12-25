"""What the report says about events: nothing important is left out, the sums are right, and losses come with a place and a name."""

from __future__ import annotations

import re
from typing import Any

import pytest

from defcon_ai.board import Board, Launch, switching
from defcon_ai.models import City, Event, Fleet, Me, State, Status, Team, Unit, UnitDetails
from defcon_ai.report import SHOWN_EVENTS, Reporter, summarise_events


class OldGame:
    """Knows nothing of second magazines."""

    def unit(self, id: int) -> UnitDetails:
        return UnitDetails(id=id)


def board_with(*units: Unit, dead: int = 0, fleets: tuple[Fleet, ...] = ()) -> Board:
    """We are t0 and hold the cities 0 to 9, t3 holds the cities 10 to 29."""
    board = Board(OldGame())                                # type: ignore[arg-type]
    cities = [City(id=100000 + number, name=f"Town{number}", team=0 if number < 10 else 3, lon=float(number), lat=50.0 if number < 10 else -30.0) for number in range(30)]
    board.state = State(time=2400.0, defcon=1, me=Me(team=0, population=100_000_000 - dead, population_start=100_000_000), cities=cities, units=list(units), fleets=list(fleets),
                        teams=[Team(id=2, name="Ann"), Team(id=3, name="Bob")])
    board.status = Status(phase="playing", team=0)
    return board


def event(name: str, seq: int = 1, time: float = 2390.0, **data: Any) -> Event:
    return Event(event=name, seq=seq, time=time, data=data)


def hit(number: int, deaths: int, by: int | None = 3, **more: Any) -> Event:
    return event("city_hit", id=100000 + number, city=f"Town{number}", team=0 if number < 10 else 3, deaths=deaths, left=deaths, by=by, **more)


def people(text: str) -> int:
    """12.3M as a number of tenths of a million."""
    return round(float(text) * 10)


def test_nothing_of_twenty_hits_and_the_timer_is_left_out() -> None:
    hits = [hit(number, 100_000 * (number + 1)) for number in range(10)] + [hit(number, 100_000 * number, by=0) for number in range(12, 22)]
    lines = summarise_events([*hits, event("victory_timer", seconds=2700)], board_with(dead=5_500_000))
    assert lines[0] == "few missiles are left in the world, the match ends in 2700 s"
    ours = lines[1]
    assert ours.startswith("YOUR DEAD 5.5M: c9 Town9 hit by t3: 1.0M dead, 1.0M left; c8 Town8 hit by t3: 0.9M dead")
    assert sum(people(dead) for dead in re.findall(r"([\d.]+)M dead", ours)) == 55, "the total is the sum of the worst cities and the rest"
    assert ours.endswith("and 2 more cities, 0.3M dead")
    others = lines[2:]
    assert len(others) == 9 and others[0] == "c21 Town21 hit by you: 2.1M dead, 2.1M left" and others[-1] == "and 2 more cities, 2.5M dead"
    assert sum(people(dead) for line in others for dead in re.findall(r"([\d.]+)M dead", line)) == sum(range(12, 22))


def test_hits_on_one_city_are_one_entry() -> None:
    lines = summarise_events([hit(1, 23_700_000), hit(1, 7_900_000, by=2)], board_with(dead=31_600_000))
    assert lines == ["YOUR CITY c1 Town1 hit 2 times by t2 and t3: 31.6M dead, 7.9M left"]


def test_what_is_cut_is_the_least_important_and_the_report_says_so() -> None:
    board = board_with(Unit(id=5, type="sub", state="launch"))
    reporter = Reporter(board)
    board.events.extend([*(event("vote", seq, vote=seq, by=2, what="join", team=2) for seq in range(1, 15)), event("finished", 15, winner=0), event("sighted", 16, type="fighter", team=2),
                         event("idle", 17, id=5, type="sub", state="launch"), event("arrived", 18, fleet=1), event("destroyed", 19, type="nuke", team=2)])
    lines = [line.text for line in reporter._events().lines]
    assert len(lines) == SHOWN_EVENTS + 1
    assert "  the match is over, you win" in lines and "  nothing left to do for: u5" in lines
    assert lines[-1] == "  ... and 3 more"
    board.events.pop()
    board.events.pop()
    assert [line.text for line in reporter._events().lines][-1] == "  new on radar: 1 fighter of t2", "one line too many takes no more room than a word about it"


def test_who_fights_by_himself_does_not_wait_for_orders() -> None:
    """The game sends `idle` when an order has left the queue. A battleship goes on shooting, and so does a carrier that hunts submarines."""
    events = [event("idle", id=1, type="battleship", state="attack"), event("idle", id=2, type="carrier", state="antisub"), event("idle", id=3, type="sub", state="passive"),
              event("idle", id=4, type="sub", state="launch", left=8), event("idle", id=5, type="silo", state="launch", left=1), event("idle", id=6, type="airbase", state="fighters")]
    assert summarise_events(events, board_with()) == ["nothing left to do for: u4 u5 u6"]
    assert not summarise_events([*events[3:4], event("idle", id=4, type="sub", state="launch", left=0)], board_with()), "it has fired everything"


def test_the_report_names_only_units_that_still_wait() -> None:
    """Between the event and the report some get new orders, are set to something else, or are lost."""
    board = board_with(Unit(id=1, type="sub", state="launch"), Unit(id=2, type="sub", state="launch", queue=2), Unit(id=3, type="sub", state="passive"))
    board.events.extend(event("idle", seq=id, id=id, type="sub", state="launch", left=5) for id in (1, 2, 3, 4))
    assert [line.text for line in Reporter(board)._events().lines] == ["  nothing left to do for: u1"]


def test_what_changed_twice_is_told_as_it_is_now() -> None:
    events = [event("defcon", time=360.0, level=4), event("vote", vote=0, by=2, what="join", alliance=1), event("defcon", time=720.0, level=3),
              event("vote", vote=0, by=2, what="join", alliance=1, result="yes")]
    assert summarise_events(events, board_with()) == ["DEFCON 3 since 00:12:00", "vote 0 (t2: join alliance 1) accepted"]


def test_one_missile_on_three_fleets() -> None:
    """As it was in a real match: two missiles took ten ships, and the report said "YOU LOST battleship u38, battleship u45, battleship u51, bomber u460"."""
    sunk = [event("lost", id=id, type="battleship", lon=-123.39 + number, lat=32.32, fleet=fleet, by=2) for number, (id, fleet) in enumerate(((38, 3), (45, 4), (51, 5)))]
    lines = summarise_events([*sunk, event("lost", id=460, type="bomber", lon=-123.0, lat=32.0, by=2)], board_with())
    assert lines == ["YOU LOST 3 battleships of f3 f4 f5 at one blow near US West Coast waters 32N 123W by t2; 1 bomber by t2"]


def test_losses_that_have_nothing_to_do_with_each_other() -> None:
    lines = summarise_events([event("lost", id=57, type="silo", lon=7.6, lat=48.5, by=2), event("lost", id=33, type="battleship", lon=3.0, lat=67.0, fleet=2, by=0),
                              event("lost", id=70, type="fighter", lon=0.0, lat=0.0, reason="fuel"), event("lost", id=71, type="fighter", lon=0.0, lat=0.0, reason="fuel"),
                              event("lost", id=301, type="nuke", lon=0.0, lat=0.0, by=3)], board_with())
    assert lines == ["YOU LOST silo u57 at Germany 48N 8E by t2; battleship of f2 at Norwegian Sea 67N 3E; 2 fighters out of fuel", "1 missile of yours shot down"]


def test_every_lost_building_has_its_name() -> None:
    """Also next to ships, and however many there are."""
    lost = [event("lost", time=2300.0, id=70, type="carrier", lon=4.0, lat=66.0, fleet=3, by=1), event("lost", time=2300.0, id=28, type="airbase", lon=-3.0, lat=58.0, by=1)]
    assert summarise_events(lost, board_with()) == ["YOU LOST airbase u28 at Britain 58N 3W by t1; carrier of f3 at Norwegian Sea 66N 4E by t1"]
    lost += [event("lost", time=2310.0 + 40 * number, id=number, type="radar", lon=10.0 * number, lat=-20.0, by=1 + number % 2) for number in range(9)]
    assert summarise_events(lost, board_with()) == ["YOU LOST airbase u28 by t1; 9 radars u0 u1 u2 u3 u4 u5 u6 u7 u8 by t1 and t2; carrier of f3 at Norwegian Sea 66N 4E by t1"]


def test_of_aircraft_only_the_number_counts() -> None:
    lost = [event("lost", id=1, type="fighter", by=1), event("lost", id=2, type="fighter", by=2), event("lost", id=4, type="fighter", reason="fuel")]
    assert summarise_events(lost, board_with()) == ["YOU LOST 2 fighters by t1 and t2; 1 fighter out of fuel"]


def test_nobody_is_blamed_for_what_nobody_knows() -> None:
    """The game does not always say who it was. Then the others in the group do not answer for it."""
    lost = [event("lost", id=number, type="fighter", by=1 if number < 3 else None) for number in range(5)]
    assert summarise_events(lost, board_with()) == ["YOU LOST 5 fighters, 3 of them by t1"]
    assert summarise_events(lost[3:], board_with()) == ["YOU LOST 2 fighters"]
    hits = [hit(1, 5_000_000, by=2), hit(1, 2_500_000, by=None), hit(1, 1_200_000, by=3)]
    assert summarise_events(hits, board_with()) == ["YOUR CITY c1 Town1 hit 3 times, 2 of them by t2 and t3: 8.7M dead, 1.2M left"]
    radars = [event("lost", id=number, type="radar", by=2 if number else None) for number in range(9)]
    assert summarise_events(radars, board_with()) == ["YOU LOST 9 radars u0 u1 u2 u3 u4 u5 u6 u7 u8, 8 of them by t2"]


def test_many_losses_are_all_counted() -> None:
    ships = [event("lost", time=2300.0 + 5 * number, id=number, type="carrier", lon=-60.0 + 12 * number, lat=-20.0, fleet=number, by=2) for number in range(12)]
    text = summarise_events(ships, board_with())[0]
    assert text.count("carrier of f") == 8 and text.endswith("; and 4 carriers more of f8 f9 f10 f11")


def test_a_sea_battle_is_one_loss() -> None:
    types = ("carrier", "sub", "battleship", "carrier", "battleship", "carrier")
    lost = [event("lost", time=2300.0 + 20 * number, id=number, type=type, lon=-43.0 + number, lat=39.0, fleet=5 if number < 5 else 1, by=1) for number, type in enumerate(types)]
    assert summarise_events(lost, board_with()) == ["YOU LOST 3 carriers, 1 sub and 2 battleships of f5 f1 near Mid-Atlantic 39N 43W by t1"]


@pytest.mark.parametrize(("unit", "changes"), [
    (Unit(type="silo", state="defend", switching_in=300.0, ready_in=300.0), True),
    (Unit(type="silo", state="defend", switching_in=0.0, ready_in=40.0), False),                    # Has shot at something
    (Unit(type="silo", state="launch", switching_in=12.0, ready_in=12.0, nukes=20, queue=3), True),  # Has never fired
    (Unit(type="silo", state="launch", switching_in=33.0, ready_in=33.0, nukes=9, queue=3), True),   # No reload takes that long
    (Unit(type="silo", state="launch", switching_in=26.0, ready_in=26.0, nukes=17, queue=8), False),
    (Unit(type="sub", state="launch", switching_in=7.0, ready_in=7.0, nukes=4, queue=2), False),
    (Unit(type="sub", state="passive", switching_in=200.0, ready_in=200.0, nukes=4), True),
    (Unit(type="airbase", state="bombers", switching_in=90.0, ready_in=90.0, nukes=10), True),
])
def test_a_silo_that_reloads_is_not_changing_its_state(unit: Unit, changes: bool) -> None:
    assert switching(unit) is changes


def test_the_report_says_when_a_silo_fires_next_and_when_it_defends() -> None:
    board = board_with(Unit(id=2, type="silo", state="launch", switching_in=26.0, ready_in=26.0, nukes=17, queue=8), Unit(id=3, type="silo", state="launch", ready_in=12.0, nukes=17),
                       Unit(id=4, type="silo", state="defend", switching_in=240.0, ready_in=240.0, nukes=20), Unit(id=5, type="silo", state="defend", ready_in=40.0, nukes=20))
    lines = [line.text for line in Reporter(board)._forces().lines]
    assert "  silos in launch mode (cannot defend): u2 17 (9 free, 8 queued, next launch in 26 s), u3 17 missiles" in lines
    assert "  silos defending: u4 20 (defends in 240 s), u5 20 missiles" in lines


@pytest.mark.parametrize(("radar", "now", "expected"), [
    (True, 2400.0, "  not on your radar yet: what t2 launched from Mid-Atlantic may be for you, in 157 to 201 s"),
    (True, 2560.0, None),                                                                           # We would have seen it by now
    (False, 2560.0, "  not on your radar and you have none left: what t2 launched from Mid-Atlantic may be for you, in 0 to 41 s"),
    (False, 2610.0, None),
])
def test_launches_that_nobody_sees(radar: bool, now: float, expected: str | None) -> None:
    board = board_with(*[Unit(id=9, type="radar", lon=5.0, lat=50.0)] if radar else [])
    board.state.time = now
    board.launches.append(Launch(1, 2300.0, 2, -37.0, 32.0))
    lines = [line.text for line in Reporter(board)._incoming().lines]
    assert lines == ([expected] if expected else [])
