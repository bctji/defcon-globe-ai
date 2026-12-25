"""What a language model reads: the briefing, the full report and the reports of what changed, at every stage of real matches.

The golden files are the texts themselves. They are worth reading once in a while: everything that a model knows about a match is in them.
"""

from __future__ import annotations

import re
from types import SimpleNamespace
from typing import Any, Callable

import pytest

from defcon_ai.board import Board, city_ref, parse_ref
from defcon_ai.models import Event
from defcon_ai.report import ON_ORDER, Reporter, summarise_events
from defcon_testkit.golden import check_golden
from defcon_testkit.tape import tape
from defcon_testkit.world import RecordedClient, World

Seat = Callable[..., SimpleNamespace]

MOMENTS = [(name, moment) for name in ("match", "russia", "seats", "worlds", "spectator") for moment in tape(name).moments if moment not in ("idle", "lobby", "watching_later", "second_match", "allies", "three_allies")]
ALWAYS = ("SITUATION at ", "SCORE ")
SECTIONS = ["CEASEFIRE", "FLEETS", "THE WORLD AFTER IT", "MISSILES IN THE AIR", "INCOMING MISSILES", "LAUNCHES DETECTED", "NOT FIRED YET", "NEVER FIRED", "YOUR PEOPLE NOW", "YOUR FORCES", "YOUR ALLIES",
            "ENEMIES YOU KNOW OF", "UNITS OF ALL TEAMS", "BEST TARGETS", "WHAT HAPPENED", "CHAT"]


@pytest.mark.parametrize("name, moment", MOMENTS)
def test_the_whole_report(seat: Seat, name: str, moment: str) -> None:
    here = seat(name, moment)
    check_golden(f"report/{name}-{moment}.txt", f"{here.reporter.briefing()}\n\n{here.reporter.full()}")


def test_the_news_from_stage_to_stage() -> None:
    """One reporter through a whole match: what it says at each stage is what a model gets that has read all the reports before."""
    client = RecordedClient(World.at("match", "defcon5_empty"))
    board = Board(client)
    reporter = Reporter(board)
    parts = []
    for moment in [moment for moment in tape("match").moments if moment not in ("idle", "lobby", "second_match")]:
        client.go_to(World.at("match", moment))
        board.refresh()
        parts.append(f"### {moment}\n{reporter.changes()}")
    check_golden("news.txt", "\n\n".join(parts))


# ---------------------------------------------------------------------------------------------------------------------
# What holds for every report


@pytest.mark.parametrize("name, moment", MOMENTS)
def test_every_name_in_a_report_can_be_used(seat: Seat, name: str, moment: str) -> None:
    """Names of units, fleets, enemies and cities in the lists of a report are known to the tools. (What was lost or destroyed is told in WHAT HAPPENED.)"""
    here = seat(name, moment)
    board: Board = here.board
    text = here.reporter.full().split("WHAT HAPPENED")[0]
    for reference in set(re.findall(r"\b([ufec]\d+)\b", text)):
        found = parse_ref(reference)
        assert found is not None
        look = {"u": board.unit, "f": board.fleet, "e": board.enemy, "c": board.city}[reference[0]]
        assert look(found[1]) is not None, f"{reference} is in the report, and nowhere on the board"


@pytest.mark.parametrize("name, moment", MOMENTS)
def test_reports_have_their_parts_in_the_same_order(seat: Seat, name: str, moment: str) -> None:
    lines = seat(name, moment).reporter.full().splitlines()
    assert lines[0].startswith(ALWAYS[0]) and lines[1].startswith(ALWAYS[1])
    titles = [next(index for index, title in enumerate(SECTIONS) if line.startswith(title)) for line in lines[2:] if not line.startswith((" ", "NOT PLACED YET"))]
    assert titles == sorted(set(titles)), [SECTIONS[index] for index in titles]
    assert all(line == line.rstrip() and line.isascii() for line in lines)


@pytest.mark.parametrize("name, moment", MOMENTS)
def test_nothing_new_is_a_short_report(seat: Seat, name: str, moment: str) -> None:
    """Right after a report nothing has changed: time and scores, and what is urgent, are all that is said again."""
    reporter = seat(name, moment).reporter
    full = reporter.full()
    lines = reporter.changes().splitlines()
    assert lines[0] == "Only what changed. Anything that is not mentioned is as before, but whatever sails or flies has moved on."
    assert lines[1].startswith(ALWAYS[0]) and lines[2].startswith(ALWAYS[1])
    for title in ("YOUR FORCES", "ENEMIES YOU KNOW OF", "BEST TARGETS", "WHAT HAPPENED", "LAUNCHES DETECTED"):
        assert not any(line.startswith(title) for line in lines), title
    assert set(lines[1:]) <= set(full.splitlines())


def test_the_first_report_is_full_whoever_asks(seat: Seat) -> None:
    here = seat("match", "defcon3_fighting")
    assert here.reporter.changes() == Reporter(here.board).full()


def test_what_is_gone_is_said_once() -> None:
    client = RecordedClient(World.at("match", "defcon3_scouting"))
    board = Board(client)
    board.refresh()
    reporter = Reporter(board)
    assert "fighters in the air" in reporter.full()
    client.go_to(World.at("match", "defcon1_late"))
    board.refresh()
    for unit in board.units("fighter"):
        board.state.units.remove(unit)
    assert re.search(r"none any more: .*fighters in the air", reporter.changes())
    assert "none any more" not in reporter.changes()


def test_the_best_targets_can_be_shot_at(seat: Seat) -> None:
    for moment in ("defcon2_waiting", "defcon1_begins", "defcon1_strike"):
        here = seat("match", moment)
        listed = here.reporter.full().split("BEST TARGETS")[1].split("WHAT HAPPENED")[0]
        targets = re.findall(r"^  ([ce]\d+) ", listed, re.MULTILINE)
        assert 1 <= len(targets) <= 8
        allowed = {team.id for team in here.board.enemies()}
        assert all(here.tools.resolver.target(target).team in allowed for target in targets)


def test_where_our_people_live_is_told_when_it_has_changed(seat: Seat) -> None:
    """Before the first hit the briefing says it. After that the report does, and again after every hit, but not in between."""
    assert "YOUR PEOPLE NOW" not in seat("match", "defcon1_incoming").reporter.full()

    here = seat("match", "victory_timer")

    def told(report: str) -> list[tuple[str, float]]:
        line = report.split("YOUR PEOPLE NOW, in millions\n")[1].splitlines()[0]
        return [(name, float(people)) for name, people in re.findall(r"(c\d+) [^,]*? (\d+\.\d)(?=,| and |$)", line)]

    report = here.reporter.full()
    people = {city_ref(city.id): city.population / 1e6 for city in here.board.my_cities()}
    named = told(report)
    assert len(named) > 3 and [number for _, number in named] == sorted((number for _, number in named), reverse=True), "the largest first"
    assert all(number == pytest.approx(people[name], abs=0.051) for name, number in named)
    rest = re.search(r" and (\d+) more cities together (\d+\.\d)\n", report)
    if rest:
        assert float(rest[2]) == pytest.approx(sum(people.values()) - sum(people[name] for name, _ in named), abs=0.051)
    assert "YOUR PEOPLE NOW" not in here.reporter.changes()
    largest = next(city for city in here.board.my_cities() if city_ref(city.id) == named[0][0])
    largest.population = 0
    assert named[0][0] not in dict(told(here.reporter.changes())), "told again after every hit"


def test_who_only_watches_is_no_team(seat: Seat) -> None:
    """The report does not break."""
    here = seat("spectator", "watching")
    assert here.reporter.full().startswith("SITUATION at 00:00:0")


def test_a_spectator_hears_that_he_only_watches(seat: Seat) -> None:
    here = seat("spectator", "watching")
    assert "t-1" not in here.reporter.briefing()
    assert "watch" in here.reporter.briefing().lower()


# ---------------------------------------------------------------------------------------------------------------------
# Events in words


def events_of(name: str) -> list[Event]:
    return [Event.read(event) for event in tape(name).events]


@pytest.mark.parametrize("name", ["match", "russia", "seats", "tools", "lobby", "spectator"])
def test_every_real_event_has_words_or_is_told_elsewhere(seat: Seat, name: str) -> None:
    """One event at a time: whatever the game sends, nothing breaks, and nothing is silently left out but what shows elsewhere in the report."""
    moment = [moment for moment in tape(name).moments if moment not in ("idle", "lobby")][-1] if tape(name).moments else None
    board = seat(name, moment).board if moment and name != "lobby" else seat("match", "defcon1_late").board
    missiles = [event for event in events_of(name) if event.event == "sighted" and event.data["type"] == "nuke"]            # Those are under INCOMING MISSILES
    empty = [event for event in events_of(name) if event.event == "idle" and (event.data["left"] == 0 or event.data["state"] not in ON_ORDER)]      # It shows in the numbers of the unit, or the unit goes on by itself
    silent = {event.event for event in events_of(name) if event not in missiles + empty and not summarise_events([event], board)}
    assert silent <= {"phase", "speed", "chat", "launch", "placed", "arrived"}


def test_a_whole_war_in_a_few_lines(seat: Seat) -> None:
    """More than a thousand events of a match, told at once."""
    here = seat("match", "finished")
    over = next(index for index, event in enumerate(events_of("match")) if event.event == "finished") + 1
    lines = summarise_events(events_of("match")[:over], here.board)
    assert len(lines) < 120
    check_golden("war.txt", "\n".join(lines))


def test_what_matters_most_is_never_cut_off() -> None:
    """From stage to stage of a match: every change of DEFCON, the victory timer and the end of the match are in the news."""
    client = RecordedClient(World.at("match", "defcon5_empty"))
    board = Board(client)
    board.refresh()
    reporter = Reporter(board)
    reporter.full()
    seen = board.events[-1].seq
    for moment in [moment for moment in tape("match").moments if moment not in ("idle", "lobby", "defcon5_empty", "second_match")]:
        client.go_to(World.at("match", moment))
        board.refresh()
        news = reporter.changes()
        great = [event for event in board.events if event.seq > seen and event.event in ("defcon", "victory_timer", "finished")]
        for line in summarise_events(great, board):
            assert line in news, f"at {moment} the news leave out: {line}"
        seen = board.events[-1].seq


def test_the_full_report_of_a_finished_match_says_who_has_won(seat: Seat) -> None:
    for name in ("match", "russia"):
        assert "the match is over" in seat(name, "finished").reporter.full()


def test_a_silo_that_is_firing_is_not_switching(seat: Seat) -> None:
    here = seat("match", "defcon1_begins")
    here.board.client.world.suppose("silo", state="launch", queue=5, nukes=12, ready_in=20, switching_in=0)      # They have launched several missiles, and have more to do
    here.board.refresh()
    line = next(line for line in here.reporter.full().splitlines() if "silos in launch mode" in line and "NOT FIRED" not in line)
    assert "switching" not in line


def test_only_units_that_are_there_wait_for_orders(seat: Seat) -> None:
    for name, moment in MOMENTS:
        here = seat(name, moment)
        idle = re.search(r"nothing left to do for: (.*)", here.reporter.full())
        for reference in (idle[1].split() if idle else []):
            found = parse_ref(reference)
            assert found and here.board.unit(found[1]), f"{name}, {moment}: {reference} is waiting for orders, and does not exist"


def test_votes_and_alliances_in_words(seat: Seat) -> None:
    here = seat("seats", "alone")
    told = summarise_events([event for event in events_of("seats") if event.event in ("vote", "alliance")], here.board)
    check_golden("votes.txt", "\n".join(told))


def test_messages_are_quoted(seat: Seat) -> None:
    """What other players say stands in quotes and on one line, with who said it and to whom."""
    text = seat("seats", "open_vote").reporter.full()
    chat = text.split("CHAT, said by other players\n")[1].splitlines()
    assert '  t1 "Ally" to the alliance: "I cover the south"' in chat
    assert '  t2 "Third" to you alone: "Tester, let me in and we finish them together"' in chat
    assert '  t2 "Third" to all: "Hello everybody"' in chat
    assert "  open vote 0: t2 proposes to join alliance 0" in chat


# ---------------------------------------------------------------------------------------------------------------------
# While somebody else looks at the board


def test_events_that_come_in_while_a_report_is_written_are_told_with_the_next(seat: Seat) -> None:
    """The reflexes refresh the board twice a second, in another thread."""
    here = seat("match", "defcon3_scouting")
    here.reporter.full()
    news = Event.read({"event": "defcon", "seq": 100000, "time": 1200.0, "data": {"level": 2}})

    class Lock:
        """Takes the place of the board's lock: somebody who has waited for it adds an event as soon as it is free."""

        def __enter__(self) -> None: ...

        def __exit__(self, *_: Any) -> None:
            if news not in here.board.events:
                here.board.events.append(news)

    here.board.lock = Lock()
    told = here.reporter.changes() + here.reporter.changes()
    assert "DEFCON 2 since 00:20:00" in told
