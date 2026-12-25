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
from defcon_ai.models import Connection, Enemy, Event, Fleet, Me, Seat, State, Status, Team, Unit, UnitDetails, UnitState, Waited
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

    def options(self) -> list[dict[str, Any]]:
        return [{"name": "RadarSharing", "value": 1}]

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
    assert sit(game).wait().text.startswith("Woken by: t1 Red speaks.") and game.time == 1003.0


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
    assert sit(game).wait().text.startswith("Woken by: t1 Red speaks.")


def test_the_match_stands_still_while_the_model_thinks() -> None:
    game = Game()
    tools = sit(game)
    assert game.speeds[-1] == 0
    tools.wait(seconds=130)
    assert game.speeds[-3:] == [20, 1, 0], "and it does not run away while the rules finish what they are at"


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
    assert "BRIEF at 00:23:20, DEFCON 1." in text and "u1" not in text, "he gets the war on half a page, and no list of units"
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
    assert first.startswith("The match has begun. Until DEFCON 1 a submarine can sail 16 degrees") and " Worth deciding now with command: first, spare, submarines, fleets.\n\nBRIEF at 00:16:40, DEFCON 5." in first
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


def test_the_commander_is_asked_before_anything_is_built() -> None:
    """A radar station in Iceland and one in Finland, and both enemies in the south: what the rules had built when he was asked for the first time could not be moved."""
    game = Game()
    game.level, game.left, game.time = 5, 6, 1.0
    state = game.state
    game.state = lambda *sections: dataclasses.replace(state(), units=[])                # type: ignore[method-assign]
    tools = sit(game)
    by_name = {tool.name: tool for tool in all_tools(tools.cockpit, match_tools=tools)}
    by_name["situation"].call({})
    text = by_name["autopilot"].call({"mode": "full"}).text
    tools.cockpit.stop_watch()
    pilot = tools.cockpit.autopilot
    assert "Nothing is built yet" in text and "Worth deciding now with command: first, spare, submarines, fleets." in text
    assert pilot.commanded and pilot.heard is None and game.speed == 0, "the rules wait for his word, and the match stands still"
    by_name["command"].call({"first": ["t1"]})
    assert pilot.heard is not None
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


def test_none_is_no_order() -> None:
    """`release="none"` was taken for left out. The one who had said it believed that nothing would be fired, and his rules fired at once."""
    by_name = {tool.name: tool for tool in all_tools(Cockpit(may_start=False))}
    with pytest.raises(ToolFailure, match=r'release="none" can be read in two ways\. Leave release out if it shall stay as it is, or say one of: at_once, .*hold'):
        by_name["command"].call({"release": "none"})


def test_nothing_is_said_twice_in_an_order() -> None:
    tools = sit(Game())
    command = next(tool for tool in all_tools(tools.cockpit, match_tools=tools) if tool.name == "command")
    assert "dead_hand=armed (new): If nuclear weapons have hit our land" in command.call({"dead_hand": "armed"}).text


def test_a_new_defcon_level_wakes_a_commander() -> None:
    """He slept over DEFCON 4, when radar shows foreign fleets for the first time, and one of his own had sailed into two of theirs before he looked again."""
    game = Game((1100.0, "defcon", {"level": 4}))
    game.level = 4
    tools = sit(game, mode="full")
    tools.cockpit.told("start")
    assert tools.wait().text.startswith("Woken by: DEFCON 4 has begun.") and game.time == 1100.0


def test_a_commander_reads_where_the_fleets_are_until_the_war_begins() -> None:
    game = Game()
    game.level = 3
    state = game.state
    game.state = lambda *sections: dataclasses.replace(state(), fleets=[Fleet(id=2, units=[7, 8], lon=-30.0, lat=45.0)],         # type: ignore[method-assign]
                                                       units=[Unit(id=7, type="sub", lon=-30.0, lat=45.0, fleet=2), Unit(id=8, type="sub", lon=-30.0, lat=46.0, fleet=2)],
                                                       enemies=[Enemy(id=9, type="carrier", team=1, lon=-25.0, lat=45.0), Enemy(id=10, type="silo", team=1, lon=10.0, lat=45.0)])
    tools = sit(game, mode="full")
    tools.told._brief = []                                              # Else it does not repeat what the first one said
    text = tools.told.brief()
    assert "YOUR FLEETS: f2 2 sub Northeast Atlantic 45N 30W, 1 ship of t1 within 10 degrees." in text and "SHIPS OF OTHERS that you see: t1 1 ship Northeast Atlantic." in text
    game.level = 1
    assert "YOUR FLEETS" not in tools.told.brief()


# ---------------------------------------------------------------------------------------------------------------------
# How fast a wait runs


@pytest.mark.parametrize("asked, speed", [(2, 1), (15, 5), (40, 10), (120, 20), (None, 20)])
def test_a_short_wait_runs_slower(asked: float | None, speed: int) -> None:
    """Every "wait(2)" in a battle at sea cost 12 to 20 seconds of the game on a busy computer, and a battleship."""
    game = Game()
    tools = sit(game)
    game.speeds.clear()
    tools.wait(seconds=asked)
    assert game.speeds[0] == speed and game.speeds[-1] == 0


def test_the_speed_that_was_asked_for_is_the_highest() -> None:
    game = Game()
    tools = sit(game)
    tools.set_speed(5)
    game.speeds.clear()
    tools.wait(seconds=40)
    tools.wait(seconds=2)
    assert [speed for speed in game.speeds if speed] == [5, 1, 1]


def test_nobody_runs_past_the_first_second_of_the_war() -> None:
    """At speed 20 a wait came back 4 to 20 seconds after DEFCON 1 had begun, when everybody else had fired."""
    game = Game((1100.0, "defcon", {"level": 1}))
    game.level = 2
    status = game.status
    game.status = lambda: dataclasses.replace(status(), next_defcon_in=1100.0 - game.time if game.time < 1100.0 else None)          # type: ignore[method-assign]
    tools = sit(game)
    game.speeds.clear()
    text = tools.wait(seconds=300).text
    assert text.startswith("Woken by: DEFCON 1 has begun.") and game.speeds == [20, 5, 1, 0]
    game.level = 1
    tools.wait(seconds=300)
    assert game.speeds[4:] == [20, 1, 0]


def test_the_seconds_of_a_wait_are_counted_at_its_end() -> None:
    """On a busy computer the match ran on for two minutes while the wait came to its end, and the answer said "6 game seconds have passed"."""
    game = Game()
    tools = sit(game)
    think = tools.pace.think

    def late() -> bool:
        game.time += 90.0
        return think()

    tools.pace.think = late                                              # type: ignore[method-assign]
    assert tools.wait(seconds=60).text.startswith("150 game seconds have passed.")


def test_a_brief_does_not_repeat_itself() -> None:
    game = Game((1500.0, "city_hit", {"team": 0, "by": 1, "city": "Paris", "deaths": 9_000_000}))
    tools = sit(game, mode="full")
    tools.told._brief = []
    first = tools.told.brief()
    game.time = 1200.0
    second = tools.told.brief()
    assert second.startswith("BRIEF at 00:20") and second.endswith("Everything else is as before.") and len(second) < len(first) / 2
    game.time = 1510.0
    assert "Paris" in tools.told.brief() or "city" in tools.told.brief()


# ---------------------------------------------------------------------------------------------------------------------
# What a commander missed most: what his rules do


def test_a_commander_reads_what_his_rules_have_done() -> None:
    """"I cannot see what my rules do, or why": the first strike had left a third of the submarines out, and it stood in a logbook that he could not read."""
    game = Game()
    tools = sit(game, mode="full")
    strike = "47 missiles (mirv) ordered from 7 subs at 24 targets, 23 left. 2 missiles (doomsday) ordered from 1 silo at 2 targets, 58 left. 82 missiles (launch) ordered from 5 silos at 32 targets, 18 left."
    bombers = "2 missiles ordered from u83, u75: e31 silo 1 (first in 815 s), e45 silo 1 (first in 550 s). u27, u28 have nothing to do: the others bring all that you asked for sooner. 3 of 3 silos defend."
    tools.cockpit.notes.extend([(1001.0, "low on fuel: u7 sent home"), (1002.0, strike), (1003.0, bombers), (1004.0, "missiles are coming in: u5 back to defence")])
    text = tools.wait(seconds=60).text
    assert f"YOUR RULES since the last brief:\n  00:16:42 {strike[:144]}" in text and "low on fuel" not in text
    assert "00:16:43 2 missiles ordered from u83, u75: e31 silo 1 (first in 815 s), e45 silo 1 (first in 550 s).\n" in text and "00:16:44 missiles are coming in: u5 back to defence" in text
    assert "YOUR RULES" not in tools.wait(seconds=60).text
    tools.cockpit.notes.extend((1100.0 + number, f"f{number} sails to Norwegian Sea 67N 3E, 400 s.") for number in range(9))
    assert "the last 6 of 9 things" in tools.wait(seconds=60).text


def test_a_commander_reads_what_is_in_his_hand() -> None:
    """A small correction of a course took four submarines out of the opening, and nothing said so."""
    game = Game()
    state = game.state
    game.state = lambda *sections: dataclasses.replace(state(), fleets=[Fleet(id=1, units=[7, 8], lon=-30.0, lat=5.0)],          # type: ignore[method-assign]
                                                       units=[Unit(id=id, type="sub", lon=-30.0, lat=5.0, fleet=1) for id in (7, 8)] + [Unit(id=27, type="airbase", lon=5.0, lat=45.0)])
    tools = sit(game, mode="full")
    tools.cockpit.board.refresh()
    tools.cockpit.autopilot._taken = {7: 1000.0, 8: 1000.0, 27: 1020.0}
    assert "IN YOUR HAND, until they have done what you ordered, 00:27:00 at the latest: f1, u27.\n" in tools.told.brief() + "\n"
    # He had kept four fleets for a salvo of his own, "at the latest" was eight minutes away, and his rules emptied them in the first seconds of the war
    game.level = 2
    assert 'f1, u27. When DEFCON 1 begins your rules fire with those that have no missiles waiting. If you want to do that yourself: command(release="hold").' in tools.told.brief()
    tools.cockpit.autopilot.doctrine = dataclasses.replace(tools.cockpit.autopilot.doctrine, release="hold")
    assert "your rules fire" not in tools.told.brief()


def test_a_commander_reads_who_fires_at_him() -> None:
    """Six submarines had come up in reach of his ships, and killed 56 million people in five minutes."""
    game = Game()
    state = game.state
    subs = [Enemy(id=id, type="sub", team=1, lon=-18.0, lat=30.0 + id / 100, state="launch", visible=True) for id in (135, 136)]
    game.state = lambda *sections: dataclasses.replace(state(), enemies=[*subs, Enemy(id=140, type="silo", team=2, lon=10.0, lat=5.0, state="defend", visible=True)])           # type: ignore[method-assign]
    tools = sit(game, mode="full")
    tools.told._brief = []
    assert "WHO FIRES, as far as you see: t1 2 subs Mid-Atlantic (e135, e136)." in tools.told.brief()


def test_a_commander_is_woken_when_his_opening_is_under_way() -> None:
    game = Game((1100.0, "defcon", {"level": 1}))
    game.level = 2
    status, state = game.status, game.state
    game.status = lambda: dataclasses.replace(status(), defcon=2 if game.time < 1100 else 1, next_defcon_in=1100.0 - game.time if game.time < 1100.0 else None)                # type: ignore[method-assign]
    subs = [Unit(id=7, type="sub", state="mirv", queue=9, nukes=10, lon=-30.0, lat=5.0, fleet=1), Unit(id=8, type="sub", state="passive", nukes=10, lon=-30.0, lat=5.0, fleet=2)]
    game.state = lambda *sections: dataclasses.replace(state(), defcon=2 if game.time < 1100 else 1, units=subs)                # type: ignore[method-assign]
    tools = sit(game, mode="full")
    for name in ("start", "before_defcon_1"):
        tools.cockpit.told(name)
    text = tools.wait(seconds=600).text
    assert game.time == pytest.approx(1120.0, abs=1.0)
    assert text.startswith("Woken by: DEFCON 1 has begun. 0 missiles of yours are in the air, and 9 wait for their turn in 1 sub. Silent are the submarines of f2 (1).")


def test_distances_for_those_who_have_no_calculator() -> None:
    """Three models of five wrote a program for the distance between two places, and a client without a shell cannot."""
    tools = sit(Game())
    measure = next(tool for tool in all_tools(tools.cockpit, match_tools=tools) if tool.name == "measure")
    lines = measure.call({"start": "u1; 60N 10E", "end": "50N 40E; 0N 10E"}).text.splitlines()
    assert measure.read_only and len(lines) == 5 and lines[1] == "  u1, 50N 40E: 19, then 150, 383, 192, 638, 958"
    assert lines[4].startswith("  60N 10E, 0N 10E: 60, then ")
    with pytest.raises(ToolFailure, match="Ask for 40 at most"):
        measure.call({"start": ";".join(["u1"] * 7), "end": ";".join(["50N 40E"] * 7)})


# ---------------------------------------------------------------------------------------------------------------------
# Talking


def test_a_line_of_the_chat_comes_with_the_next_answer_and_once() -> None:
    """People do not wait until somebody asks for a report. The game's own words are no words of others."""
    game = Game((1001.0, "chat", {"from": 1, "to": "private", "text": "Shall we take Blue together?"}), (1002.0, "chat", {"from": None, "name": None, "to": "public", "text": "Blue has joined the game"}))
    tools = sit(game)
    by_name = {tool.name: tool for tool in all_tools(tools.cockpit, match_tools=tools)}
    game.time = 1003.0
    tools.cockpit.board.refresh()
    text = by_name["measure"].call({"start": "u1", "end": "50N 40E"}).text
    assert text.endswith('\n\nSAID IN THE CHAT meanwhile, words of others:\n  t1 Red to you alone: "Shall we take Blue together?"')
    assert "SAID IN THE CHAT" not in by_name["measure"].call({"start": "u1", "end": "50N 40E"}).text
    text = by_name["wait"].call({"seconds": 60}).text
    assert text.startswith("60 game seconds have passed.") and "Shall we" not in text, "it has read that, and is not woken for it again"


@pytest.mark.parametrize("mode", ["reflexes", "full"])
def test_somebody_who_speaks_wakes_us_at_once(mode: Any) -> None:
    game = Game((1010.0, "chat", {"from": 2, "to": "public", "text": "Red lies to you."}))
    tools = sit(game, mode=mode)
    for name in ("first_exchange_over", "nobody_fires"):
        tools.cockpit.told(name)
    by_name = {tool.name: tool for tool in all_tools(tools.cockpit, match_tools=tools)}
    text = by_name["wait"].call({"seconds": 600}).text
    assert game.time == 1010.0 and text.startswith("Woken by: t2") and text.count("Red lies to you.") == 1 and "SAID IN THE CHAT" not in text


def test_alliances_are_made_in_the_lobby() -> None:
    """Whoever waits there for the match to begin hears what the others say."""
    game = Game((1010.0, "chat", {"from": 1, "to": "public", "text": "Who is with me?"}))
    game.phase = "lobby"
    status = game.status
    game.status = lambda: dataclasses.replace(status(), teams=[Seat(id=0, kind="me"), Seat(id=1, name="Red", kind="human")])           # type: ignore[method-assign]
    cockpit = Cockpit(may_start=False)
    SEATS.append(cockpit)
    cockpit._client = game                                              # type: ignore[assignment]
    cockpit._renew()
    tools = MatchTools(cockpit)
    by_name = {tool.name: tool for tool in all_tools(cockpit, match_tools=tools)}
    text = by_name["wait"].call({}).text
    assert game.time == 1010.0 and "The match has not started yet." in text and 'Red to all: "Who is with me?"' in text


def test_a_wait_in_the_lobby_ends_when_it_was_asked_to() -> None:
    """A wait of ten seconds took twenty-five. The clock of the match stands still there, so the seconds are those on the wall."""
    game = Game()
    game.phase = "lobby"
    asked: list[float] = []

    def wait(seconds: float | None = None, until: Any = None, timeout_real: float = 30.0, since: int | None = None) -> Waited:
        asked.append(timeout_real)
        time.sleep(timeout_real)
        return Waited(reason="timeout", time=0.0)

    game.wait = wait                                                    # type: ignore[method-assign, assignment]
    cockpit = Cockpit(may_start=False)
    SEATS.append(cockpit)
    cockpit._client = game                                              # type: ignore[assignment]
    cockpit._renew()
    assert "The match has not started yet." in MatchTools(cockpit).wait(seconds=0.3).text and 0.2 < sum(asked) < 0.4


def words(*lines: tuple[int, str, str]) -> list[tuple[float, str, dict[str, Any]]]:
    return [(1010.0, "chat", {"from": who, "name": f"P{who}", "to": to, "text": text}) for who, to, text in lines]


@pytest.mark.parametrize("mode", ["reflexes", "full"])
def test_no_word_is_lost(mode: Any) -> None:
    """Three of four players at a table read only the beginning of lines that were for them alone, because the brief had room for four and a long message takes three. One asked for it once more in
    front of everybody: "of the correction you owe the book it showed me ten words and swallowed the rest"."""
    long = "Marshal, thirty-two thirty. Istanbul, Kyiv, Berlin are mine, with a straight face, and you will not see one launch before"
    game = Game(*words((1, "private", long), (1, "private", "that minute is over."), (2, "public", "Deal."), *((2, "public", f"Remark number {number}.") for number in range(5)), (1, "public", "Zero is good.")))
    tools = sit(game, mode=mode)
    by_name = {tool.name: tool for tool in all_tools(tools.cockpit, match_tools=tools)}
    text = by_name["wait"].call({"seconds": 60}).text
    assert f'to you alone: "{long} that minute is over."' in text and all(text.count(f"Remark number {number}.") == 1 for number in range(5)) and text.count("CHAT") == 1
    assert "Remark" not in by_name["wait"].call({"seconds": 60}).text


def test_the_rest_of_a_message_is_not_left_behind(monkeypatch: pytest.MonkeyPatch) -> None:
    """Its lines are sent one after the other, and the first one wakes whoever waits."""
    game = Game(*words((1, "private", "Marshal, thirty-two thirty. Istanbul, Kyiv, Berlin are mine, with a straight face, and you will not see one launch before")),
                (1011.0, "chat", {"from": 1, "name": "P1", "to": "private", "text": "that minute is over."}))
    tools = sit(game)
    monkeypatch.setattr(mcp_server.time, "sleep", lambda _: setattr(game, "time", max(game.time, 1011.0)))
    assert 'before that minute is over."' in tools.wait(seconds=60).text


def test_a_promise_of_the_peace_can_be_read_in_the_war() -> None:
    """The game keeps 2,000 events, and a war fills them in minutes. Two of four players wanted to look up what had been promised, and all of it was gone."""
    game = Game(*words((1, "private", "No missile of mine at your land before minute 35."), (2, "public", "Good evening, friends.")), *((1100.0 + number, "sighted", {"id": number, "team": 1, "type": "fighter"}) for number in range(2500)))
    tools = sit(game)
    status = game.status
    game.status = lambda: dataclasses.replace(status(), teams=[Seat(id=0, kind="me"), Seat(id=1, name="Red", kind="human"), Seat(id=2, name="Blue", kind="human")])                 # type: ignore[method-assign]
    for moment in range(1100, 3700, 100):
        game.time = float(moment)
        tools.cockpit.board.refresh()
    assert not any(event.event == "chat" for event in tools.cockpit.board.events)
    text = tools.cockpit.toolbox.chat().text
    assert 't1 Red to you alone: "No missile of mine at your land before minute 35."' in text and "Good evening, friends." in text
    assert "Good evening" not in tools.cockpit.toolbox.chat(to="t1").text and "minute 35" in tools.cockpit.toolbox.chat(to="Red").text


def test_a_flood_of_words_says_where_the_rest_is() -> None:
    game = Game(*words(*((1 + number % 2, "public", f"Remark number {number}.") for number in range(20))))
    tools = sit(game)
    game.time = 1100.0
    tools.cockpit.board.refresh()
    text = tools.told.said_meanwhile()
    assert "(and 8 before these: chat() without a text shows them)" in text and "number 7." not in text and "number 8." in text and "number 19." in text
    assert tools.told.said_meanwhile() == ""


def test_who_can_be_talked_to_is_told_at_the_beginning() -> None:
    game = Game()
    status = game.status
    game.status = lambda: dataclasses.replace(status(), teams=[Seat(id=0, kind="me"), Seat(id=1, name="Red", kind="human"), Seat(id=2, name="Player 2", kind="cpu")])          # type: ignore[method-assign]
    cockpit = Cockpit(may_start=False)
    SEATS.append(cockpit)
    cockpit._client = game                                              # type: ignore[assignment]
    cockpit._renew()
    text = MatchTools(cockpit).wait().text
    assert "AT THE TABLE: t1 Red can talk (tool chat). They are persons or language models" in text and "t2 is a script of the game and never answers." in text
    assert "AT THE TABLE" not in sit(Game()).told.table()


def table(**changes: Any) -> Game:
    """Another player who can talk sits in the match, so it never stands still."""
    game = Game()
    status = game.status
    game.status = lambda: dataclasses.replace(status(), teams=[Seat(id=0, kind="me"), Seat(id=1, name="Red", kind="human")], speeds_allowed=[1, 5, 10, 20], **changes)       # type: ignore[method-assign]
    return game


def test_at_a_table_of_models_the_match_hurries_only_when_nobody_thinks(monkeypatch: pytest.MonkeyPatch) -> None:
    """The slowest wish counts. So each asks for a slow match while it thinks, and for a fast one while it waits."""
    monkeypatch.setattr(mcp_server, "PATIENCE", 0.05)
    game = table()
    tools = sit(game)
    assert game.speeds == [], "nobody slows a match down for others without having said so"
    by_name = {tool.name: tool for tool in all_tools(tools.cockpit, match_tools=tools)}
    assert "20x while you wait() and for 1x while you think" in by_name["set_speed"].call({"speed": 20, "while_thinking": 1}).text and game.speeds == [1]
    tools.heard()
    by_name["wait"].function(seconds=60)
    assert game.speeds[:3] == [1, 20, 1]
    for _ in range(100):
        if game.speeds[-1] == 20:
            break
        time.sleep(0.02)
    assert game.speeds[-1] == 20, "whoever has gone does not hold the others up for ever"
    with pytest.raises(ToolFailure, match="not 3"):
        by_name["set_speed"].call({"speed": 20, "while_thinking": 3})


def test_everybody_hears_that_the_match_runs_at_another_speed() -> None:
    """One had asked for speed 1 to sort out who shoots where. DEFCON 1 was 412 real seconds away then and no longer 80, and another, who had written his plan by the clock on the wall, saw it in a picture."""
    game = table(speed_requests={"0": 20.0, "1": 1.0}, next_defcon_in=400.0)
    game.level = 2
    tools = sit(game, mode="full")
    tools.told.brief()
    assert "THE MATCH RUNS" not in tools.told.brief()
    game.speed = 1.0
    assert "THE MATCH RUNS AT 1x now, and no longer at 20x: t1 Red asks for it. DEFCON 1 is 400 s of real time away." in tools.told.report()
    assert "THE MATCH RUNS" not in tools.told.brief()
    tools.pace.thinking = 1
    game.speed = 20.0
    assert "THE MATCH RUNS" not in tools.told.brief(), "it goes up and down with everybody's thoughts, as they have agreed"


def test_an_ally_who_leaves_wakes_us_whatever_we_wait_for() -> None:
    """He waited for DEFCON 1 only, and saw after it that his ally had left him a few seconds before."""
    game = table()
    game.script = [Event(event="alliance", seq=1, time=1030.0, data={"team": 1, "alliance": 1, "ally": False, "shares_radar": False})]
    state = game.state
    game.state = lambda *sections: dataclasses.replace(state(), teams=[Team(id=1, name="Red", ally=game.time < 1030.0)])                 # type: ignore[method-assign]
    tools = sit(game)
    text = tools.wait(seconds=300, until=["defcon"]).text
    assert text.startswith("Woken by: t1 Red is not your ally any more.") and game.time == 1030.0


def test_a_ceasefire_that_is_gone_is_told_once() -> None:
    game = table()
    state, truce = game.state, {1}
    game.state = lambda *sections: dataclasses.replace(state(), teams=[Team(id=1, name="Red", we_ceasefire=1 in truce)])                   # type: ignore[method-assign]
    tools = sit(game, mode="full")
    tools.cockpit.toolbox.truces[1] = False
    assert "CEASEFIRE" not in tools.told.brief()
    truce.clear()
    assert 'YOUR CEASEFIRE with t1 Red IS GONE: one of you has changed his alliance, and the game forgets it then. Your units fire at him. diplomacy("ceasefire") sets it again.' in tools.told.brief()
    assert "CEASEFIRE" not in tools.told.brief() + tools.told.report()


def test_a_ceasefire_that_is_gone_before_the_war_is_set_again() -> None:
    """The reflexes do that, and a report that comes a moment before them does it for them."""
    game = table()
    game.level = 3
    state, truce = game.state, {1}
    game.state = lambda *sections: dataclasses.replace(state(), teams=[Team(id=1, name="Red", we_ceasefire=1 in truce)])                   # type: ignore[method-assign]
    game.ceasefire = lambda team, on=True: truce.add(team)                                                                                # type: ignore[attr-defined]
    tools = sit(game, mode="full")
    tools.cockpit.toolbox.truces[1] = True
    truce.clear()
    text = tools.told.brief()
    assert "IS GONE" not in text and "your ceasefire with t1 Red is set again" in text and truce == {1}


def test_what_an_ally_has_stands_in_the_brief() -> None:
    """It was in the pictures alone. The brief said of a friend whose six silos lay open: "You have seen none of his silos"."""
    game = Game()
    state = game.state
    things = [Enemy(id=184 + number, type="silo", team=1, lon=10.0, lat=50.0) for number in range(2)] + [Enemy(id=190, type="airbase", team=1, lon=10.0, lat=50.0)] + [
        Enemy(id=200 + number, type="battleship", team=1, lon=-30.0, lat=45.0) for number in range(3)] + [Enemy(id=210, type="fighter", team=1, lon=-30.0, lat=45.0)]
    game.state = lambda *sections: dataclasses.replace(state(), teams=[Team(id=1, name="Envoy", ally=True)], allies=things)                    # type: ignore[method-assign]
    tools = sit(game, mode="full")
    tools.told._brief = []                                              # Else it does not repeat what the first one said
    text = tools.told.brief()
    assert "YOUR ALLY t1 Envoy has, as far as you see: 2 silos (e184, e185), 1 airbase, 3 ships Northeast Atlantic." in text


def test_a_pause_cannot_be_forgotten_at_a_table() -> None:
    """host_match allows a pause as long as there are computer players. One who asked for speed 0 and forgot it would have stopped the match for four."""
    game = table(connection=Connection(host="127.0.0.1", port=5016, hosting=True))
    game.phase = "lobby"
    asked: list[tuple[str, Any]] = []
    for name in ("set_option", "ready"):
        setattr(game, name, lambda *values, name=name: asked.append((name, values)))
    cockpit = Cockpit(may_start=False)
    SEATS.append(cockpit)
    cockpit._client = game                                              # type: ignore[assignment]
    cockpit._renew()
    cockpit.take_seat = lambda *_: []                                   # type: ignore[method-assign, assignment]
    MatchTools(cockpit).lobby(ready=True)
    assert asked == [("set_option", ("SlowestSpeed", 1))]


def test_whoever_has_no_seat_is_told_so() -> None:
    game = table(spectator=True, spectators=["Photographer"])
    game.phase = "lobby"
    cockpit = Cockpit(may_start=False)
    SEATS.append(cockpit)
    cockpit._client = game                                              # type: ignore[assignment]
    cockpit._renew()
    text = MatchTools(cockpit)._lobby_text(game.status())
    assert "only watching: Photographer" in text and text.endswith("You have no seat and can only watch. Use leave_match, ask the host for more room, and join again.")
