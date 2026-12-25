"""How the MCP server lets time pass: what ends a wait, what the model hears, and who fights meanwhile. The game here follows a script."""

from __future__ import annotations

import dataclasses
import time
from typing import Any, Iterator

import pytest

from defcon_ai import mcp_server
from defcon_ai.cockpit import Cockpit
from defcon_ai.doctrine import Doctrine
from defcon_ai.mcp_server import MatchTools, all_tools
from defcon_ai.models import Event, Me, Seat, State, Status, Team, Unit, UnitDetails, UnitState, Waited
from defcon_ai.tooling import ToolFailure


class Game:
    """A match in which things happen at given times. Nobody waits for real: a wait goes at once to the moment at which it ends."""

    port = 5030

    def __init__(self, *script: tuple[float, str, dict[str, Any]]) -> None:
        self.phase, self.time, self.speed = "playing", 1000.0, 20.0
        self.script = [Event(event=name, seq=number + 1, time=when, data=data) for number, (when, name, data) in enumerate(script)]
        self.speeds: list[float] = []
        self.missiles, self.level, self.left = 20, 1, 0

    def status(self) -> Status:
        return Status(phase=self.phase, team=0, defcon=self.level, speed=self.speed, time=self.time, speeds_allowed=[0, 1, 5, 10, 20], teams=[Seat(id=0, kind="me")])

    def state(self, *_: str) -> State:
        silo = Unit(id=1, type="silo", state="defend", nukes=self.missiles, lon=10.0, lat=50.0)
        return State(time=self.time, defcon=self.level, me=Me(team=0, population=90_000_000, population_start=100_000_000, units_left={"silo": self.left}), teams=[Team(id=1, name="Red"), Team(id=2, name="Blue")], units=[silo])

    def unit(self, id: int) -> UnitDetails:
        return UnitDetails(id=id, type="silo", states=[UnitState(name="launch", left=self.missiles), UnitState(name="doomsday", left=self.missiles // 2)])

    def targets(self, *_: Any) -> list[Any]:
        return []

    def happened(self) -> list[Event]:
        return [event for event in self.script if event.time <= self.time]

    def events(self, since: int = 0, limit: int = 100) -> tuple[list[Event], int]:
        found = [event for event in self.happened() if event.seq > since][:limit]
        return found, found[-1].seq if found else max((event.seq for event in self.happened()), default=0)

    def wait(self, seconds: float | None = None, until: Any = None, timeout_real: float = 30.0, since: int | None = None) -> Waited:
        end = self.time + min(seconds or 1e9, timeout_real * 20.0)
        coming = [event for event in self.script if event.seq > (since or 0) and event.event in (until or ()) and event.time <= end]
        reason = "event" if coming else "time" if seconds and self.time + seconds <= end else "timeout"
        self.time = max(self.time, coming[0].time if coming else end)
        found, last = self.events(since or 0)
        return Waited(reason=reason, time=self.time, events=found, last=last)

    def set_speed(self, speed: float) -> None:
        self.speeds.append(speed)
        self.speed = speed

    def measure(self, *_: Any) -> dict[str, Any]:
        return {}

    def close(self) -> None:
        pass


SEATS: list[Cockpit] = []


@pytest.fixture(autouse=True)
def nobody_keeps_watch_after_a_test() -> Iterator[None]:
    yield
    for cockpit in SEATS:
        cockpit.stop_watch()
    SEATS.clear()


def sit(game: Game, mode: Any = "reflexes") -> MatchTools:
    cockpit = Cockpit(may_start=False, mode=mode)
    SEATS.append(cockpit)
    cockpit._client = game                                              # type: ignore[assignment]
    cockpit._renew()
    tools = MatchTools(cockpit)
    tools.wait()                                                        # The first report
    return tools


LAUNCH = {"team": 1, "lon": 30.0, "lat": 55.0}


def test_a_war_does_not_end_a_wait_at_every_shot() -> None:
    """Fighters fall, a silo fires every thirty seconds, others hit each other: nothing of that needs anybody."""
    noise = [(1000.0 + 5 * index, *[("lost", {"id": 200 + index, "type": "fighter", "by": 1}), ("launch", LAUNCH), ("city_hit", {"team": 2, "by": 1, "deaths": 1})][index % 3]) for index in range(1, 100)]
    game = Game(*noise)
    tools = sit(game)
    assert tools.wait(seconds=250).text.startswith("Woken by: t1 Red launches missiles from") and game.time <= 1025, "the first launch is news"
    began = game.time
    assert tools.wait(seconds=200).text.startswith("200 game seconds have passed.") and game.time >= began + 200, "the others are not"


def test_a_loss_waits_until_the_last_report_is_a_while_ago() -> None:
    game = Game((1003.0, "lost", {"id": 33, "type": "carrier", "by": 1}), (1009.0, "lost", {"id": 34, "type": "carrier", "by": 1}))
    text = sit(game).wait().text
    assert game.time == pytest.approx(1020.0, abs=1.0)
    assert text.startswith("Woken by: you lost carrier u33 to t1, you lost carrier u34 to t1.")


def test_what_cannot_wait_does_not() -> None:
    game = Game((1003.0, "chat", {"from": 1, "name": "Red", "to": "public", "text": "Peace?"}))
    assert sit(game).wait().text.startswith('Woken by: t1 says "Peace?".') and game.time == 1003.0


def test_whoever_names_an_event_gets_it_at_once_and_nothing_else() -> None:
    game = Game((1002.0, "chat", {"from": 1, "name": "Red", "to": "public", "text": "Peace?"}), (1004.0, "lost", {"id": 33, "type": "carrier", "by": 1}))
    assert sit(game).wait(until=["lost"]).text.startswith("Woken by: you lost carrier u33 to t1.") and game.time == 1004.0


def test_a_quiet_time_ends_after_its_seconds_or_after_a_while(monkeypatch: pytest.MonkeyPatch) -> None:
    assert sit(Game()).wait(seconds=60).text.startswith("60 game seconds have passed.")
    monkeypatch.setattr(mcp_server, "LONGEST_WAIT", 0.0)
    assert sit(Game()).wait(seconds=3600).text.startswith("0 game seconds have passed. That is as long as one wait can take, so call wait() again.")


def test_whoever_has_nothing_left_to_fire_is_not_called_for_every_hit() -> None:
    """The last hour of a match took dozens of waits, and nothing could be done any more."""
    hits = [(1000.0 + 100 * index, "city_hit", {"team": 0, "by": 1, "city": "Paris", "deaths": 500_000}) for index in range(1, 30)]
    game = Game(*hits)
    game.missiles = 0
    tools = sit(game)
    for name in ("first_exchange_over", "nobody_fires"):
        tools.cockpit.told(name)
    text = tools.wait().text
    assert game.time == pytest.approx(1900.0, abs=1.0) and text.startswith("900 game seconds have passed.")
    game = Game(*hits, (1450.0, "chat", {"from": 1, "name": "Red", "to": "public", "text": "Good game"}))
    game.script.sort(key=lambda event: event.time)
    for number, event in enumerate(game.script):
        event.seq = number + 1
    game.missiles = 0
    assert sit(game).wait().text.startswith('Woken by: t1 says "Good game".')


def test_the_match_stands_still_while_the_model_thinks() -> None:
    game = Game()
    tools = sit(game)
    assert game.speeds[-1] == 0
    tools.wait(seconds=30)
    assert game.speeds[-2:] == [20, 0]


# ---------------------------------------------------------------------------------------------------------------------
# The rules play


def test_a_commander_is_woken_at_the_turns_of_the_war() -> None:
    losses = [(1000.0 + 10 * index, "lost", {"id": 30 + index, "type": "carrier", "by": 1}) for index in range(1, 20)]
    game = Game(*losses, (1400.0, "launch", LAUNCH))
    tools = sit(game, mode="full")
    for name in ("first_exchange_over", "victory_timer", "nobody_fires"):
        tools.cockpit.told(name)
    text = tools.wait(seconds=900).text
    assert game.time >= 1400 and "t1 Red launches missiles" in text.splitlines()[0]
    assert "BRIEF at 00:23, DEFCON 1." in text and "u1" not in text, "he gets the war on half a page, and no list of units"
    assert tools.situation().text.count("u1") == 1, "who asks for the report gets it"


def test_the_first_brief_says_what_can_be_decided() -> None:
    game = Game()
    game.level = 5
    cockpit = Cockpit(may_start=False, mode="full")
    SEATS.append(cockpit)
    cockpit._client = game                                              # type: ignore[assignment]
    cockpit._renew()
    tools = MatchTools(cockpit)
    first = tools.wait().text
    assert first.startswith("The match has begun. Until DEFCON 1 a submarine can sail 16 degrees") and " Worth deciding now with command: first, spare, submarines, fleets.\n\nBRIEF at 00:16, DEFCON 5." in first
    assert tools.wait().text.startswith("900 game seconds have passed."), "which was told, so it does not end the next wait. And nothing can be decided before DEFCON 3"


@pytest.mark.parametrize("mode, level, left, missiles, usual", [
    ("reflexes", 5, 6, 20, 120), ("reflexes", 4, 0, 20, 900), ("reflexes", 3, 0, 20, 120), ("reflexes", 1, 0, 20, 120), ("reflexes", 1, 0, 0, 900),
    ("full", 4, 0, 20, 900), ("full", 2, 0, 20, 900), ("full", 1, 0, 20, 300), ("full", 1, 0, 0, 900)])
def test_how_long_a_wait_is_if_nobody_says(mode: Any, level: int, left: int, missiles: int, usual: float) -> None:
    game = Game()
    game.level, game.left, game.missiles = level, left, missiles
    assert sit(game, mode)._usual_wait() == usual


def runs_on(game: Game, within: float = 3.0) -> bool:
    give_up = time.monotonic() + within
    while game.speed == 0 and time.monotonic() < give_up:
        time.sleep(0.01)
    return game.speed == 20


@pytest.mark.parametrize("last", ["wait", "command", "situation"])
def test_while_a_commander_thinks_the_match_stands_still_but_not_for_ever(monkeypatch: pytest.MonkeyPatch, last: str) -> None:
    """Whatever he called last. Somebody armed the dead hand and fell silent for four minutes to see it strike, and the match stood still for ever, because it waited only after a `wait`."""
    game = Game()
    tools = sit(game, mode="full")
    by_name = {tool.name: tool for tool in all_tools(tools.cockpit, match_tools=tools)}
    by_name["wait"].call({"seconds": 30})
    monkeypatch.setattr(mcp_server, "PATIENCE", 0.1)
    by_name[last].call({"seconds": 30} if last == "wait" else {})
    assert game.speed == 0
    assert runs_on(game), "nobody has answered, so the rules fight on"


def test_a_commander_who_answers_keeps_the_match_still(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mcp_server, "PATIENCE", 0.4)
    game = Game()
    tools = sit(game, mode="full")
    by_name = {tool.name: tool for tool in all_tools(tools.cockpit, match_tools=tools)}
    by_name["wait"].call({"seconds": 30})
    for _ in range(4):
        time.sleep(0.2)
        by_name["command"].call({})
        assert game.speed == 0
    tools._forget_patience()


def test_who_plays_by_hand_has_all_the_time_in_the_world_unless_a_dead_hand_waits(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mcp_server, "PATIENCE", 0.05)
    game = Game()
    tools = sit(game)
    by_name = {tool.name: tool for tool in all_tools(tools.cockpit, match_tools=tools)}
    by_name["wait"].call({"seconds": 30})
    assert not runs_on(game, within=0.4)
    by_name["command"].call({"dead_hand": "armed"})
    assert runs_on(game), "it could never strike in a match that waits for somebody who is not there any more"


def test_orders_are_told_with_what_is_new() -> None:
    tools = sit(Game())
    command = next(tool for tool in all_tools(tools.cockpit, match_tools=tools) if tool.name == "command")
    text = command.call({"release": "When Attacked", "first": "t2"}).text
    assert text.startswith("ORDERS IN FORCE\n  release=when_attacked (new): when an enemy has fired one\n  first: t2 Blue (new)\n") and 'autopilot(mode="full")' in text
    assert tools.cockpit.doctrine is not None and tools.cockpit.doctrine.release == "when_attacked"
    again = command.call({"silos": "half"}).text
    assert "  silos=half (new): half fire, the others defend\n" in again and "first: t2 Blue\n" in again and again.count("(new)") == 1, "only what is new is told as new"
    assert "As the rules do it anyway: spare: nobody, aim=both, mirv=at_once, " in again, "somebody who had ordered the same sees that it counts"
    everything = command.call({}).text
    assert "release=when_attacked (yours): when an enemy has fired one" in everything and "submarines=coasts: close to the enemy's people" in everything
    with pytest.raises(ToolFailure, match="release"):
        command.call({"release": "tomorrow"})


def test_a_target_that_is_destroyed_is_no_trouble_and_no_secret() -> None:
    game = Game()
    tools = sit(game)
    command = next(tool for tool in all_tools(tools.cockpit, match_tools=tools) if tool.name == "command")
    command.call({"first": ["t2"]})
    state = game.state
    game.state = lambda *sections: dataclasses.replace(state(), teams=[Team(id=1, name="Red")])      # type: ignore[method-assign]
    tools.cockpit.board.refresh()
    assert "t2 is not on the board any more" in command.call({"silos": "half"}).text


def test_the_schema_of_the_orders_is_the_doctrine() -> None:
    tool = next(tool for tool in all_tools(Cockpit(may_start=False)) if tool.name == "command")
    assert set(tool.schema["properties"]) == set(Doctrine.__dataclass_fields__) and not tool.schema["required"]


def test_full_says_that_the_match_runs_on_and_does_not_outlive_it() -> None:
    game = Game()
    tools = sit(game)
    text = tools.autopilot("full").text
    tools.cockpit.stop_watch()
    assert "runs on by itself now, at 20x" in text and game.speed == 20
    tools._new_match()
    assert tools.cockpit.mode == "reflexes"


def test_reflexes_that_are_off_are_not_forgotten() -> None:
    tools = sit(Game())
    assert "reflexes are off" not in tools.wait(seconds=20).text
    tools.autopilot("off")
    tools.cockpit.stop_watch()
    assert "Your reflexes are off: no silo goes back to defence" in tools.wait(seconds=20).text


def test_moments_come_together_and_with_the_numbers_of_the_brief() -> None:
    """Three answers within 45 seconds were nine tenths the same, and one named other numbers of the living than the brief below it."""
    game = Game((1010.0, "launch", LAUNCH), (1380.0, "city_hit", {"team": 0, "by": 1, "city": "Paris", "deaths": 9_000_000}))
    game.time = 1350.0
    tools = sit(game, mode="full")
    text = tools.wait().text
    assert game.time == pytest.approx(1410.0, abs=1.0), "a minute after the last report at the earliest"
    assert text.startswith("Woken by: 9.0M of your people have died since the last report; 7 minutes after the first missile, 1 cities are hit, 1 of them ours. People left: we 90M, ")
    assert text.split("\n")[0].endswith("Worth deciding now with command: first, spare, aim, silos.") and tools.cockpit.moment() is None


def test_questions_cost_no_time(monkeypatch: pytest.MonkeyPatch) -> None:
    """Twenty refused calls once took a minute of the twelve in which one can build."""
    game = Game()
    tools = sit(game)
    asked: list[tuple[str, float]] = []
    monkeypatch.setattr(type(game), "request", lambda self, method, params=None, timeout=None: asked.append((method, self.speed)) or {}, raising=False)

    def look_and_order(orders: int) -> Any:
        for _ in range(3):
            game.request("can_place")
        for _ in range(orders):
            game.request("place")
        return "done"

    from defcon_ai.tooling import Tool
    tool = tools.ordering(Tool("place", "", {}, look_and_order))
    assert tool.function(orders=0) == "done" and {speed for _, speed in asked} == {0} and game.speed == 0
    asked.clear()
    tool.function(orders=2)
    assert asked == [("can_place", 0)] * 3 + [("place", 1)] * 2 and game.speed == 0
    assert "request" not in vars(game), "and nothing is left behind"


# ---------------------------------------------------------------------------------------------------------------------
# The dead hand and whoever waits


def test_whoever_waits_is_there() -> None:
    """A commander with an armed dead hand asked whether wait(500) counts as silence. It did, and the hand would have struck while he waited for news."""
    game = Game((1010.0, "city_hit", {"team": 0, "by": 1, "city": "Paris", "deaths": 100_000}))
    tools = sit(game, mode="full")
    by_name = {tool.name: tool for tool in all_tools(tools.cockpit, match_tools=tools)}
    by_name["command"].call({"dead_hand": "armed", "release": "hold"})
    for name in ("first_exchange_over", "nobody_fires"):
        tools.cockpit.told(name)
    heard: list[float] = []
    tools.cockpit.heard = lambda: heard.append(game.time)               # type: ignore[method-assign]
    text = by_name["wait"].call({"seconds": 1200}).text
    assert text.startswith("1200 game seconds have passed.") and "dead hand" not in text.split("\n")[0]
    gaps = [later - earlier for earlier, later in zip(heard, heard[1:])]
    assert heard[-1] == game.time and max(gaps) < 300, "the clock of the hand never runs for five minutes while he waits, and begins anew with the answer"


def test_the_orders_at_the_start_are_in_the_description() -> None:
    tool = next(tool for tool in all_tools(Cockpit(may_start=False)) if tool.name == "command")
    assert "At the start: release=at_once, aim=both, mirv=at_once, doomsday=reserve, silos=defend, " in tool.description


def test_nothing_is_said_twice_in_an_order() -> None:
    tools = sit(Game())
    command = next(tool for tool in all_tools(tools.cockpit, match_tools=tools) if tool.name == "command")
    assert "dead_hand=armed (new): If nuclear weapons have hit our land" in command.call({"dead_hand": "armed"}).text
