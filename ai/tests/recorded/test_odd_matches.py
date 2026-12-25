"""Real matches, bent a little: teams with other numbers, a game that leaves fields out or sends null, events that lack something.

The game may do any of this some day, or did it in an older version. Whatever happens, a report has to come out, and a true one.
"""

from __future__ import annotations

import re
from typing import Any, Callable, Iterator

import pytest

from defcon_ai import cli
from defcon_ai.board import Board
from defcon_ai.eyes import text_map
from defcon_ai.models import Event
from defcon_ai.report import Reporter, summarise_events
from defcon_ai.toolbox import Toolbox
from defcon_testkit import defect
from defcon_testkit.tape import tape
from defcon_testkit.world import RecordedClient, World

MOMENTS = [("match", moment) for moment in ("defcon5_empty", "defcon3_fighting", "defcon1_incoming", "defcon1_cities_hit", "finished")] + [("seats", "open_vote"), ("seats", "alone")]


class BentClient(RecordedClient):
    """Every answer goes through a function before anybody sees it."""

    def __init__(self, world: World, bend: Callable[[str, Any], Any]) -> None:
        super().__init__(world)
        self._bend = bend

    def request(self, method: str, params: dict[str, Any] | None = None, timeout: float | None = None) -> Any:
        return self._bend(method, super().request(method, params, timeout))


def report_of(client: RecordedClient) -> str:
    board = Board(client)
    board.refresh()
    reporter = Reporter(board)
    return f"{reporter.briefing()}\n\n{reporter.full()}"


# ---------------------------------------------------------------------------------------------------------------------
# Teams with other numbers


def shift(value: Any, by: int) -> Any:
    """Every number of a team, somewhere in an answer, a few higher."""
    if isinstance(value, list):
        return [shift(entry, by) for entry in value]
    if not isinstance(value, dict):
        return value
    bent = {}
    for name, entry in value.items():
        if name in ("team", "by", "from", "winner") and isinstance(entry, int):
            entry += by
        elif name == "teams" and isinstance(entry, list):
            entry = [{**shift(team, by), "id": team["id"] + by} for team in entry]
        elif name in ("speed_requests", "scores") and isinstance(entry, dict):
            entry = {str(int(team) + by): wish for team, wish in entry.items()}
        else:
            entry = shift(entry, by)
        bent[name] = entry
    return bent


@pytest.mark.parametrize("name, moment", MOMENTS)
def test_teams_may_have_any_number(name: str, moment: str) -> None:
    """With teams 11 to 14 instead of 0 to 3 the report is the same, but for the numbers."""
    usual = report_of(RecordedClient(World.at(name, moment)))
    other = report_of(BentClient(World.at(name, moment), lambda method, answer: shift(answer, 11)))
    assert re.sub(r"\bt(\d+)\b", lambda match: f"t{int(match[1]) - 11}", other) == usual


def test_a_team_with_two_digits_can_be_talked_to() -> None:
    client = BentClient(World.at("seats", "open_vote"), lambda method, answer: shift(answer, 11))
    board = Board(client)
    board.refresh()
    tools = Toolbox(board)
    assert tools.resolver.team("t12") == tools.resolver.team("Ally") == 12
    assert board.me == 11 and board.is_ally(12) and not board.is_ally(13)


# ---------------------------------------------------------------------------------------------------------------------
# An older game


NEW_IN_5B = {"threats", "earth", "impact_error", "estimate", "fraction", "mirv", "split_in", "threatens", "heading", "seen_ago", "speed", "can_see", "newest", "life", "ready_in", "switching_in"}


def older(method: str, answer: Any, null: bool) -> Any:
    """Without the fields that not every version has, or with null in them."""
    if isinstance(answer, list):
        return [older(method, entry, null) for entry in answer]
    if not isinstance(answer, dict):
        return answer
    return {name: None if name in NEW_IN_5B else older(method, entry, null) for name, entry in answer.items() if null or name not in NEW_IN_5B}


@pytest.mark.parametrize("null", [False, True], ids=["left out", "null"])
@pytest.mark.parametrize("name, moment", MOMENTS)
def test_an_older_game_gets_a_report_too(name: str, moment: str, null: bool) -> None:
    text = report_of(BentClient(World.at(name, moment), lambda method, answer: older(method, answer, null)))
    usual = report_of(RecordedClient(World.at(name, moment)))
    assert text.split("\n\n")[0] == usual.split("\n\n")[0], "the briefing needs none of this"
    for title in ("SITUATION at", "SCORE you", "YOUR FORCES", "ENEMIES YOU KNOW OF"):
        assert (title in text) == (title in usual)
    assert "None" not in text


# ---------------------------------------------------------------------------------------------------------------------
# Events that lack something


def kinds_of_events() -> dict[str, dict[str, Any]]:
    """One event of every kind and shape that the game has sent."""
    found = {}
    for name in ("match", "russia", "seats", "lobby"):
        for event in tape(name).events:
            found.setdefault(f"{event['event']} {'+'.join(sorted(event['data']))}", event)
    return found


KINDS = kinds_of_events()


def bent_events(event: dict[str, Any]) -> Iterator[tuple[str, dict[str, Any]]]:
    """The event without one of its fields, with null in it, and without all of them."""
    yield "no data", {**event, "data": {}}
    yield "null as data", {**event, "data": None}
    for name in event["data"]:
        yield f"no {name}", {**event, "data": {other: value for other, value in event["data"].items() if other != name}}
        yield f"null as {name}", {**event, "data": {**event["data"], name: None}}


class Listener:
    """A board and a reporter in the middle of a match, who hear one event after the other."""

    def __init__(self) -> None:
        self.client = RecordedClient(World.at("match", "defcon1_incoming"))
        self.board = Board(self.client)
        self.board.refresh()
        self.reporter = Reporter(self.board)
        self.reporter.full()
        self.last = self.board.events[-1].seq
        self.news: list[dict[str, Any]] = []
        status, state = self.client.status(), self.client.state()
        self.client.status, self.client.state = lambda: status, lambda *sections: state             # type: ignore[method-assign]     # Reading them again takes longest
        self.client.events = self.events                # type: ignore[method-assign]

    def events(self, since: int = 0, limit: int = 100) -> tuple[list[Event], int]:
        return [Event.read(event) for event in self.news if event["seq"] > since], self.last

    def hear(self, *events: dict[str, Any]) -> None:
        """All of them come with one look at the game, and are in one report."""
        self.news = [{**event, "seq": self.last + 1 + index} for index, event in enumerate(events)]
        self.last += len(events)
        self.board.refresh()
        self.reporter.changes()
        for event in events:
            summarise_events([Event.read(event)], self.board)


@pytest.fixture(scope="module")
def listener() -> Listener:
    return Listener()


@pytest.mark.parametrize("kind", [kind for kind in KINDS if not kind.startswith("launch")])
def test_events_may_lack_anything(listener: Listener, kind: str) -> None:
    bent = dict(bent_events(KINDS[kind]))
    try:
        listener.hear(*bent.values())
    except Exception:  # noqa: BLE001 - now one by one, because the message has to say which event it was
        for what, event in bent.items():
            try:
                Listener().hear(event)
            except Exception as error:  # noqa: BLE001
                pytest.fail(f"{kind.split()[0]} with {what}: {type(error).__name__}: {error}")
        raise


def test_a_launch_may_lack_anything() -> None:
    launch = next(event for kind, event in KINDS.items() if kind.startswith("launch"))
    listener = Listener()
    for _, event in bent_events(launch):
        listener.hear(event)


@pytest.mark.parametrize("kind", list(KINDS))
def test_watching_survives_every_real_event(kind: str, capsys: pytest.CaptureFixture[str]) -> None:
    show = watcher()
    show(Event.read(KINDS[kind]))
    line = capsys.readouterr().out
    assert line.count("\n") == 1 and "None" not in line.replace("winner=None", ""), line


def watcher() -> Callable[[Event], None]:
    board = Board(RecordedClient(World.at("match", "defcon1_incoming")))
    board.refresh()
    commands = cli.Commands(cli.build_parser().parse_args(["watch"]), cli.Printer(False, "never"))
    return lambda event: commands._show_event(event, board, set())


@defect("cli.py:412-418 _show_event", "`defcon watch` ends with a TypeError at a launch or a sighting with null as position or team", raises=TypeError)
@pytest.mark.parametrize("kind", [kind for kind in KINDS if kind.split()[0] in ("launch", "sighted")])
def test_watching_survives_events_that_lack_something(kind: str) -> None:
    show = watcher()
    for _, event in bent_events(KINDS[kind]):
        show(Event.read(event))


# ---------------------------------------------------------------------------------------------------------------------
# Unusual things in the state


def test_units_of_kinds_that_we_do_not_know() -> None:
    """A later version of the game may have other units."""

    def bend(method: str, answer: Any) -> Any:
        if method == "state":
            for part in ("units", "enemies"):
                for thing in answer.get(part) or []:
                    if thing["type"] in ("battleship", "radar"):
                        thing["type"] = "hovercraft"
        return answer

    client = BentClient(World.at("match", "defcon3_fighting"), bend)
    text = report_of(client)
    assert "hovercraft" in text
    board = Board(client)
    board.refresh()
    assert "?" in text_map(board, zoom=1)


def test_a_match_in_which_nothing_is_left() -> None:
    """Everything is destroyed, on both sides."""

    def bend(method: str, answer: Any) -> Any:
        if method == "state":
            for part in ("units", "fleets", "enemies", "nukes"):
                answer[part] = []
            for city in answer["cities"]:
                city["population"] = 0
        return answer

    text = report_of(BentClient(World.at("match", "defcon1_cities_hit"), bend))
    assert "NOT FIRED YET nothing, you are out of nuclear weapons" in text and "YOUR FORCES" not in text


def test_cities_without_people_and_without_owners() -> None:
    def bend(method: str, answer: Any) -> Any:
        if method == "state":
            for index, city in enumerate(answer["cities"]):
                city["team"] = None if index % 3 == 0 else city["team"]
                city["population"] = city["population_start"] = 0 if index % 5 == 0 else city["population"]
        return answer

    assert "BRIEFING" in report_of(BentClient(World.at("match", "defcon3_fighting"), bend))
