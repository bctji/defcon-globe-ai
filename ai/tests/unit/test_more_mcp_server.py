"""The MCP server once more: what a language model hears between two of its calls and what it does not, the clock that stands still while it thinks, who plays meanwhile,
the way into a match and out of it, and the words of the protocol and of the command line. The match is made by hand, and the real client asks it."""

from __future__ import annotations

import math
import sys
from types import ModuleType, SimpleNamespace
from typing import Any, Callable, Iterator

import pytest

from defcon_ai import launcher, logbook, mcp_server, pace, session, toolbox
from defcon_ai.client import GameClient
from defcon_ai.cockpit import Cockpit
from defcon_ai.errors import ApiError, ConnectionLost, DefconError
from defcon_ai.mcp_server import MatchTools, all_tools
from defcon_ai.models import Hello, State
from defcon_ai.tooling import ToolFailure
from defcon_testkit import defect
from defcon_testkit.world import Clock

from .small_game import SmallGame

NEVER = 3600.0                          # An interval at which the watch does not look before the test is over. Every look is one of the test's own
TAKE_TIME = ("place", "place_fleet", "set_state", "attack", "move", "land", "move_fleet", "clear_orders", "batch")      # What the game refuses while it is paused
HOST_IS_GONE = "The host has ended the game"


class Match(SmallGame):
    """A match that goes on while somebody waits. At speed 0 it stands still and takes no orders, like the real one. `script` says what will happen: at what time, what, and its
    data, or something to call. It takes the place of the connection, so that the real client asks it. Nobody waits for real: the clock of the test is moved on instead."""

    alive = True

    def __init__(self, *script: tuple[Any, ...], phase: str = "playing", **moment: Any) -> None:
        super().__init__(**moment)
        self.phase, self.script, self.clock = phase, list(script), Clock()
        self.error: str | None = None                   # Why the last match is gone
        self.trouble: Exception | None = None           # What the next wait ends with
        self.fleets: list[dict[str, Any]] = [{"id": 1, "lon": 20.0, "lat": 58.0, "units": [11, 12], "moving": False}]
        self.asked = 0
        self.happen("phase", phase=phase)

    def enter(self, phase: str, error: str | None = None) -> None:
        if phase == "playing":
            self.time, self.defcon, self.soon, self.speed = 5.0, 5, 355.0, 5.0
        self.phase, self.error = phase, error
        self.happen("phase", phase=phase)

    def finish(self) -> None:
        self.happen("finished", winner=0, draw=False, scores={"0": 3, "1": 0, "2": 1})
        self.enter("finished")

    def close(self, why: str = "") -> None:
        self.alive = False

    def call(self, method: str, params: dict[str, Any] | None, timeout: float) -> Any:
        given, self.asked = dict(params or {}), self.asked + 1
        assert self.asked < 5000, "this call never comes back"
        if method in TAKE_TIME and self.phase == "playing" and not self.speed:
            raise ApiError("The game is paused, and nobody can give orders until it goes on. Somebody has asked for speed 0, see speed_requests in status.", "not_permitted")
        if method == "status":
            nothing = {} if self.phase in ("playing", "finished") else {"time": None, "defcon": None, "next_defcon_in": None, "speed": None}
            return {**self.status().raw, "error": self.error, **nothing, **({"team": None, "teams": []} if self.phase == "idle" else {})}
        if method == "state":
            return self.state().raw
        if method == "unit":
            return self.unit(**given).raw
        if method == "events":
            news = self._after(given["since"])[:given["limit"]]
            return {"events": news, "last": news[-1]["seq"] if news else len(self.happened)}
        if method == "wait":
            return self.go_on(**given)
        if method in ("targets", "options"):
            return {method: []}
        if method == "suggest_placement":
            return {"places": [{"lon": -20.0, "lat": 50.0, "max_ships": 6}]}
        if method in ("host", "leave"):
            self.orders.append((method, given))
            self.enter({"host": "lobby", "leave": "idle"}[method])
            return {"port": 5010}
        if method == "ready":
            self.script = [(self.time + 4.0, lambda: self.enter("playing"))]
        answer = super().request(method, given)
        return answer if isinstance(answer, dict) else {}

    def _after(self, since: int) -> list[dict[str, Any]]:
        return [{"event": event.event, "seq": event.seq, "time": event.time, "data": event.data} for event in self.happened if event.seq > since]

    def go_on(self, timeout_real: float, seconds: float = math.inf, until: Any = (), since: int | None = None) -> dict[str, Any]:
        """Until something of `until` happens, the phase changes, or one of the two times is over. In the lobby a second is a second."""
        if self.trouble:
            trouble, self.trouble = self.trouble, None
            raise trouble
        if self.phase == "idle":
            raise ApiError("You are not in a match. Call host to open one, or join to enter one.", "not_connected")
        since, phase, end, left = len(self.happened) if since is None else since, self.phase, self.time + seconds, timeout_real
        while True:
            news = self._after(since)
            reason = next((name for name, true in (("event", any(event["event"] in until for event in news)), ("phase", self.phase != phase), ("time", self.time >= end),
                                                   ("timeout", left < 1e-6)) if true), None)
            if reason:
                break
            speed = self.speed if phase == "playing" else 1.0
            then = max(self.time, min([end, self.time + speed * left, *(when for when, *_ in self.script)]))
            left -= (then - self.time) / speed if speed else left
            self.time = then
            for entry in [entry for entry in self.script if entry[0] <= then]:
                self.script.remove(entry)
                entry[1]() if callable(entry[1]) else self.happen(entry[1], **entry[2])
        self.clock.now += timeout_real - left
        return {"reason": reason, "time": self.time, "events": news[-200:], "last": news[-1]["seq"] if news else since}

    def state(self, *sections: str) -> State:
        return State.read({**super().state(*sections).raw, "fleets": self.fleets})

    def move_fleet(self, fleet: int, lon: float, lat: float) -> None:
        self.orders.append(("move_fleet", {"fleet": fleet}))
        self.fleets[0].update(moving=True, target={"lon": lon, "lat": lat})

    def place_fleet(self, ships: list[str], lon: float, lat: float) -> dict[str, int]:
        self.orders.append(("place_fleet", {"ships": ships}))
        self.fleets.append({"id": 2, "lon": lon, "lat": lat, "units": [], "moving": False})
        return {"fleet": 2}


class Bell:
    """Takes the place of `threading.Timer`. It rings when the test says so."""

    def __init__(self, seconds: float, ring: Callable[[], None]) -> None:
        self.seconds, self.ring, self.daemon, self.waits = seconds, ring, False, False

    def start(self) -> None:
        self.waits = True

    def cancel(self) -> None:
        self.waits = False


def client_of(game: Match) -> GameClient:
    """The real client, with this match where others have a connection."""
    client = GameClient(name="test")
    client.server, client._link, client._waiter = Hello(protocol=1), game, client      # type: ignore[assignment]
    return client


def nobody_waits(monkeypatch: pytest.MonkeyPatch, game: Match, bell: Callable[..., Bell] = Bell) -> None:
    for module in (mcp_server, pace, session, toolbox):
        monkeypatch.setattr(module, "time", game.clock)
    monkeypatch.setattr(mcp_server, "threading", SimpleNamespace(Timer=bell))


class Seat:
    """What a language model has in its hands, and what the test sees of it."""

    def __init__(self, game: Match, cockpit: Cockpit, written: bool) -> None:
        self.game, self.cockpit, self.own = game, cockpit, MatchTools(cockpit, logbook=written)
        self.tools = {tool.name: tool for tool in all_tools(cockpit, match_tools=self.own)}
        self.bells: list[Bell] = []

    def use(self, tool: str, **arguments: Any) -> str:
        return self.tools[tool].call(arguments).text

    def read(self, tool: str, **arguments: Any) -> str:
        """The same where the answer may be a refusal: the model reads it in any case."""
        try:
            return self.use(tool, **arguments)
        except DefconError as error:
            return error.message

    def begin(self) -> None:
        """The first report, after which these turns of the war are no news any more. The small match is full of them."""
        self.use("wait")
        for name in ("silos_fire_t1", "nobody_fires", "first_exchange_over"):
            self.cockpit.told(name)


Sit = Callable[..., Seat]


@pytest.fixture
def sit(monkeypatch: pytest.MonkeyPatch) -> Iterator[Sit]:
    seats: list[Seat] = []

    def at(game: Match, mode: Any = "reflexes", written: bool = False) -> Seat:
        seat = Seat(game, Cockpit(mode=mode, interval=NEVER), written)

        def bell(seconds: float, ring: Callable[[], None]) -> Bell:
            seat.bells.append(Bell(seconds, ring))
            return seat.bells[-1]

        nobody_waits(monkeypatch, game, bell)
        monkeypatch.setattr(launcher, "connect_or_start", lambda *_, **__: (client_of(game), None))
        seats.append(seat)
        return seat

    yield at
    for seat in seats:
        seat.cockpit.close()


def says(text: str) -> dict[str, Any]:
    return {"from": 1, "name": "Red", "to": "public", "text": text}


# ---------------------------------------------------------------------------------------------------------------------
# Between two waits


def test_what_has_ended_one_wait_does_not_end_the_next(sit: Sit) -> None:
    seat = sit(Match((1910.0, "chat", says("Peace?")), (2000.0, "chat", says("War."))))
    seat.use("wait")
    assert seat.use("wait").startswith('Woken by: t1 says "Peace?".') and seat.game.time == 1910
    assert seat.use("wait").startswith('Woken by: t1 says "War.".') and seat.game.time == 2000
    assert seat.use("wait").startswith("120 game seconds have passed.") and seat.game.time == 2120


@pytest.mark.parametrize("phase, answer", [("playing", "500 game seconds have passed. That is as long as one wait can take, so call wait() again."),
                                           ("lobby", "The match has not started yet.")], ids=["playing", "lobby"])
def test_a_wait_comes_back_before_the_client_of_the_model_gives_up(sit: Sit, phase: str, answer: str) -> None:
    """Clients of the protocol give a tool about a minute. A friend in the lobby can take longer to be ready."""
    seat = sit(Match(phase=phase))
    if phase == "playing":
        seat.use("wait")
    began = seat.game.clock.now
    assert seat.use("wait", seconds=3600).startswith(answer) and 20 < seat.game.clock.now - began < 30
    assert "It never takes longer than 25 real seconds, which is 500 game seconds at speed 20" in seat.tools["wait"].description


def test_who_plays_by_hand_hears_what_his_reflexes_have_done(sit: Sit) -> None:
    game = Match()
    game.units[0]["state"] = "launch"
    seat = sit(game)
    seat.use("wait")
    game.script = [(1910.0, "launch", {"team": 2, "lon": 40.0, "lat": 55.0, "more": False}), (1912.0, seat.cockpit.tick)]
    assert "\n\nDone for you meanwhile:\n  missiles are coming in: u1 back to defence" in seat.use("wait") and game.units[0]["state"] == "defend"
    assert "Done for you" not in seat.use("wait"), "once"


def test_who_asks_for_the_names_again_gets_them(sit: Sit) -> None:
    """A conversation that was cut off or begun anew has forgotten what c66 is, and the server does not know that."""
    seat = sit(Match())
    seat.use("wait")
    assert "Cairo" not in seat.use("situation")
    text = seat.use("situation", briefing=True)
    assert text.startswith("BRIEFING\nYou are t0") and 't1 is "Red", the computer, holds Africa: enemy.' in text and "c66 Cairo" in text


def test_a_wait_that_was_given_up_leaves_the_news_to_the_next(sit: Sit) -> None:
    """The person presses Escape. What the first wait still says is read by nobody."""
    seat = sit(Match())
    seat.use("wait")
    seat.game.script = [(1904.0, seat.own.give_up), (1904.0, "lost", {"id": 3, "type": "silo", "lon": 11.0, "lat": 50.0, "by": 2})]
    assert "silo" not in seat.use("wait")
    text = seat.use("wait")
    assert text.startswith("Woken by: you lost silo u3 to t2.") and "YOU LOST silo u3" in text


@defect("mcp_server.py:430-433", "with its answer the game gives the latest 200 events, also if the one for which it answers is older (docs/AGENT_API_OBSERVED.md, section 7). On the tape "
        "`match` as many happen within 174 seconds, which are nine real ones at 20x, and with people in it a match does not wait for a model that thinks. `reason` says event then, nothing "
        "is found among the 200, and the wait goes on although what it waits for is there")
def test_an_answer_is_not_overlooked_because_much_has_happened_since(sit: Sit) -> None:
    game = Match(humans=True)
    seat = sit(game)
    seat.use("wait")
    game.happen("chat", **says("Agreed."))
    for missile in range(250):
        game.happen("sighted", id=300 + missile, type="nuke", team=2, lon=40.0, lat=55.0)
    text = seat.use("wait", until=["chat"])
    assert 'CHAT, said by other players\n  t1 Red to all: "Agreed."' in text
    assert text.startswith('Woken by: t1 says "Agreed.".')


@defect("mcp_server.py:148-153, 433", "the alarm remembers every event that a wait has read, also of a wait that was given up and has told nobody. The first launch of an enemy, who "
        "fires on for minutes, does not end the next wait either: it comes back when its time is over")
def test_a_launch_that_only_a_wait_that_was_given_up_has_seen_is_still_news(sit: Sit) -> None:
    seat = sit(Match())
    seat.use("wait")
    seat.game.script = [(1903.0, "launch", {"team": 2, "lon": 40.0, "lat": 55.0, "more": False}), (1905.0, seat.own.give_up)]
    assert "launches" not in seat.use("wait") and seat.game.time == 1905
    text = seat.use("wait")
    assert "LAUNCHES DETECTED since the last report\n  t2 from Moscow region" in text, "nobody has heard of it before"
    assert text.startswith("Woken by: t2 Blue launches missiles from Moscow region.")


@defect("mcp_server.py:433, alarm.py:128", "the dead that a wait has counted before it was given up are counted again by the next one: 5 million become 10, and a commander is called for a "
        "heavy loss that there was not")
def test_nobody_dies_twice_because_a_person_has_interrupted(sit: Sit) -> None:
    game = Match()
    seat = sit(game, mode="full")
    seat.begin()
    game.script = [(1904.0, lambda: game.hit(0, 5.0, by=2)), (1905.0, seat.own.give_up)]
    seat.use("wait")
    text = seat.use("wait", seconds=100)
    assert "17 of 22 million people alive" in text, "five are dead"
    assert "10.0M of your people have died" not in text


# ---------------------------------------------------------------------------------------------------------------------
# What a commander hears


def test_a_brief_does_not_forget_what_an_enemy_has_done(sit: Sit) -> None:
    game = Match()
    game.hit(0, 5.0, by=2)
    seat = sit(game, mode="full")
    first, second = seat.use("wait"), seat.use("wait", seconds=30)
    assert "NEWS: t2 hit your city London, 5.0 million dead." in first and "NEWS" not in second
    for brief in (first, second):
        assert "He killed 5.0 million of yours." in next(line for line in brief.splitlines() if line.startswith("t2 "))


def test_a_commander_is_asked_for_the_opening_at_once(sit: Sit) -> None:
    """Even if he had a brief a moment ago. These are the last two minutes in which a missile can be aimed at leisure."""
    game = Match(defcon=2, time=1675.0)
    seat = sit(game, mode="full")
    assert "allowed in" not in seat.use("wait").splitlines()[0]

    def two_minutes_left() -> None:
        game.soon = 120.0
        seat.cockpit.board.refresh()

    game.script = [(1680.0, two_minutes_left)]
    assert seat.use("wait").startswith("Woken by: Nuclear weapons are allowed in 120 s.") and game.time == 1715, "after one look of two real seconds"


def test_a_commander_can_ask_to_be_called_when_he_loses_a_ship(sit: Sit) -> None:
    game = Match((1950.0, "lost", {"id": 11, "type": "sub", "by": 2}))
    seat = sit(game, mode="full")
    seat.begin()
    assert seat.use("wait", until=["lost"]).startswith("Woken by: you lost sub u11 to t2.") and game.time == 1950


@defect("player/brief.py:255-264, mcp_server.py:141-144", "a brief has the last four lines of the chat and does not say that there were more, and all of them count as told: what was said "
        "before those never reaches a commander")
def test_a_commander_hears_of_it_when_the_others_have_said_more_than_a_brief_holds(sit: Sit) -> None:
    seat = sit(Match(*((1910.0 + number, "chat", says(f"Line {number}.")) for number in range(6))), mode="full")
    seat.begin()
    briefs = [seat.use("wait", seconds=60, until=["finished"]), seat.use("wait", seconds=60)]
    assert briefs[0].count('t1 "Red" says: "Line ') == 4 and "CHAT" not in briefs[1]
    assert "Line 0." in briefs[0] or "2 more" in briefs[0]


@defect("mcp_server.py:422-424", "`until` says: Come back only for these. If the rules play, or if nothing is left to fire, the turns of the war end the wait all the same")
def test_a_commander_who_waits_for_an_answer_is_called_for_nothing_else(sit: Sit) -> None:
    game = Match((2200.0, "chat", says("Agreed.")), time=2100.0)
    seat = sit(game, mode="full")
    seat.use("wait")
    game.script.append((2170.0, seat.cockpit.board.refresh))                # DEFCON 1 lasts for six minutes, and nobody has fired: a turn of the war
    assert "Come back only for these" in seat.tools["wait"].schema["properties"]["until"]["description"]
    assert seat.use("wait", until=["chat"]).startswith('Woken by: t1 says "Agreed.".')


@defect("mcp_server.py:113-116, 137", "the first brief says that situation(full=true) lists all short names. After a first report of any kind that has no list of cities any more, only "
        "briefing=true has it")
def test_a_commander_finds_the_names_where_the_first_brief_says_that_they_are(sit: Sit) -> None:
    """He needs them for `first` and `spare`: "cities (c31) or buildings (e210)"."""
    seat = sit(Match(defcon=4, time=400.0), mode="full")
    assert "situation(full=true) lists them all" in seat.use("wait")
    assert "c66 Cairo" in seat.use("situation", full=True)


@defect("mcp_server.py:500-503, cockpit.py:358", "names are held against the board as it was read last, and before the first report it was never read. Whoever goes on with a match after "
        "the server was started anew, and mistypes a city that he wants to spare, reads that his order is in force")
def test_a_name_that_nobody_has_is_refused_also_before_the_first_report(sit: Sit) -> None:
    seat = sit(Match())
    seat.use("wait")
    assert "I know nothing called c999" in seat.read("command", spare=["c999"])
    assert "I know nothing called c999" in sit(Match()).read("command", spare=["c999"])


@defect("doctrine.py:102-109", "command writes t1 Red and c25 Moscow, and nobody where there is none, as all reports do. Whoever writes the same is refused: `first takes short names from "
        "the report ... \"moscow\" is none`. strike understands c25 Moscow")
@pytest.mark.parametrize("names, meant", [(["t1 Red"], ["t1"]), ("c25 Moscow", ["c25"]), ("nobody", [])])
def test_command_understands_the_names_that_it_writes_itself(sit: Sit, names: Any, meant: list[str]) -> None:
    seat = sit(Match())
    seat.use("wait")
    assert "first: t2 Blue, c66 Cairo (new)" in seat.use("command", first=["t2", "c66"])
    seat.read("command", first=names)
    assert seat.cockpit.autopilot.doctrine.first == meant


# ---------------------------------------------------------------------------------------------------------------------
# The clock that stands still


@pytest.mark.parametrize("tool, arguments, order", [
    ("order", {"units": ["f1"], "action": "move", "to": "Northeast Atlantic"}, "move_fleet"),
    ("order", {"units": ["u1"], "action": "set_state", "state": "launch"}, "set_state"),
    ("order", {"units": ["u1"], "action": "cancel"}, "clear_orders"),
    ("order", {"units": ["u31"], "action": "move", "to": "Paris"}, "move"),
    ("order", {"units": ["u31"], "action": "land"}, "land"),
    ("strike", {"targets": ["c25"]}, "attack"),
    ("place", {"what": "fleet", "ships": ["battleship"]}, "place_fleet")], ids=lambda value: value if isinstance(value, str) else "")
def test_every_kind_of_order_can_be_given_while_the_match_stands_still(sit: Sit, tool: str, arguments: dict[str, Any], order: str) -> None:
    """The game takes none in a pause. So it runs for the moment of the order, and stands still again for the next thought."""
    game = Match(defcon=4, time=400.0) if tool == "place" else Match()
    game.units.append({"id": 31, "type": "fighter", "lon": 12.0, "lat": 50.0, "fuel": 30.0, "state": "attack"})
    game.units_left = {"battleship": 1}
    seat = sit(game)
    seat.use("wait")
    assert game.speed == 0
    seat.use(tool, **arguments)
    assert game.given(order) and game.speed == 0


def test_a_commander_who_falls_silent_has_two_minutes(sit: Sit) -> None:
    seat = sit(Match(), mode="full")
    seat.use("wait")
    bell, = [bell for bell in seat.bells if bell.waits]
    assert bell.seconds == 120 and "for two minutes of real time after your last call, then it runs on without you" in seat.tools["autopilot"].description
    assert seat.game.speed == 0
    bell.ring()
    assert seat.game.speed == 20


@pytest.mark.parametrize("mode, bells", [("reflexes", 0), ("full", 1)])
def test_the_match_stops_when_a_person_interrupts_a_wait(sit: Sit, mode: str, bells: int) -> None:
    """He presses Escape and says something. Nobody plays on meanwhile, and a commander has his two minutes from then on."""
    seat = sit(Match(), mode=mode)
    seat.begin()
    speeds = [seat.game.speed]

    def escape() -> None:
        speeds.append(seat.game.speed)
        seat.own.give_up()
        speeds.append(seat.game.speed)

    seat.game.script = [(1910.0, escape)]
    seat.use("wait")
    assert speeds == [0, 20, 0] and seat.game.time == 1910 and sum(bell.waits for bell in seat.bells) == bells


@defect("mcp_server.py:353-360", "a wait lets the match run, and only one that comes to its end stops it again. If the connection breaks in it, or the game is too slow to answer, the model "
        "reads an error and thinks about it while the match goes on at 20x")
def test_a_wait_that_fails_does_not_leave_the_match_running(sit: Sit) -> None:
    seat = sit(Match())
    seat.use("wait")
    seat.game.trouble = ConnectionLost("The game closed the connection.")
    with pytest.raises(ConnectionLost):
        seat.use("wait")
    assert seat.cockpit.client.status().phase == "playing", "it was only that one answer"
    assert seat.game.speed == 0


@defect("mcp_server.py:183-193", "wait says: Against computer players only, it is the only time that passes at all. But nothing else stops the match, so it runs on for a model that "
        "begins with situation(), in a match that was there before the server or that it has come back to")
def test_the_match_stands_still_for_a_model_that_looks_first(sit: Sit) -> None:
    seat = sit(Match())
    assert "BRIEFING" in seat.use("situation", full=True)
    assert seat.game.speed == 0


@defect("mcp_server.py:183-193", "nothing but wait stops the match, also when it has run on because nobody said anything for two minutes: a commander who comes back then and gives orders "
        "thinks about the next ones while it runs on at 20x")
def test_the_match_stands_still_again_when_a_commander_is_back(sit: Sit) -> None:
    seat = sit(Match(), mode="full")
    seat.use("wait")
    seat.bells[-1].ring()
    assert seat.game.speed == 20
    assert "release=hold (new)" in seat.use("command", release="hold")
    assert seat.game.speed == 0


def test_a_match_that_stands_still_from_before_takes_orders(sit: Sit) -> None:
    """Desktop programs start their servers anew whenever they are opened, and the match is in another process."""
    game = Match()
    game.speed = 0.0
    seat = sit(game)
    assert "speed paused" in seat.use("situation", full=True)
    answer = seat.read("order", units=["u1"], action="set_state", state="launch")
    assert game.given("set_state") == [{"id": 1, "state": "launch"}], answer


# ---------------------------------------------------------------------------------------------------------------------
# Who plays meanwhile


def test_the_dead_hand_hears_that_a_model_waits(sit: Sit) -> None:
    """It calls nothing but `wait`, every two minutes, for a quarter of an hour in which its cities burn."""
    game = Match()
    seat = sit(game)
    seat.begin()
    seat.use("command", release="hold", dead_hand="armed")
    game.hit(0, 5.0, by=2)
    game.script = [(1900.0 + 10 * look, seat.cockpit.tick) for look in range(1, 100)]
    for _ in range(9):
        seat.use("wait", seconds=120)
    assert game.time > 2800 and game.missiles() == [] and seat.cockpit.mode == "reflexes"


def test_a_commander_who_only_waits_is_not_taken_for_dead(sit: Sit) -> None:
    game = Match(humans=True)
    seat = sit(game, mode="full")
    seat.begin()
    seat.cockpit.told("dead_hand_counts")
    seat.use("command", release="hold", dead_hand="armed")
    game.hit(0, 1.0, by=2)
    game.script = [(1900.0 + 10.6 * look, seat.cockpit.tick) for look in range(1, 100)]
    assert seat.use("wait").startswith("300 game seconds have passed.") and game.missiles() == []
    game.go_on(timeout_real=1.0)                                            # He thinks
    seat.use("wait")
    assert game.missiles() == []


def test_whoever_waits_is_not_called_because_his_own_dead_hand_counts(sit: Sit) -> None:
    """He is there, so it does not strike. To be told that everything will be fired in 300 s, and that he should decide now, would cost him a turn for nothing."""
    game = Match()
    seat = sit(game)
    seat.use("wait")
    seat.use("command", release="hold", dead_hand="armed")
    game.script = [(1904.0, lambda: game.hit(0, 5.0, by=2)), *((1905.0 + 10 * look, seat.cockpit.tick) for look in range(60))]
    text = seat.use("wait", seconds=400, until=["finished"])
    assert game.time == 2300 and game.missiles() == [] and seat.cockpit.mode == "reflexes"
    assert "dead hand" not in text.lower() and "Worth deciding" not in text


@defect("mcp_server.py:370-371", "what was done meanwhile is told only to those who play by hand, and the first thing that the dead hand does is to give the seat to the rules. Whoever "
        "comes back reads a brief instead of his report, and finds his weapons gone. That they were fired for him, and that he does not play by hand any more, he is not told")
def test_who_comes_back_hears_that_the_dead_hand_has_struck(sit: Sit) -> None:
    game = Match()
    seat = sit(game)
    seat.begin()
    seat.use("command", release="hold", dead_hand="armed")
    game.speed = 20.0                                                       # He is silent, so the match runs on
    game.hit(0, 5.0, by=2)
    for game.time in (1905.0, 2210.0):
        seat.cockpit.tick()
    assert seat.cockpit.mode == "full" and game.missiles()
    assert "dead hand" in seat.use("wait").lower()


@defect("mcp_server.py:505-506", "that nobody carries the orders out is said of all of them. In mode reflexes the dead hand is carried out: it takes the seat and fires everything")
def test_an_armed_dead_hand_is_not_said_to_do_nothing(sit: Sit) -> None:
    seat = sit(Match())
    seat.use("wait")
    text = seat.use("command", dead_hand="armed")
    assert seat.cockpit.mode == "reflexes" and "dead_hand=armed (new)" in text
    assert "Nobody carries them out yet" not in text


@defect("mcp_server.py:578-586, tooling.py:64", "arguments are checked before the server says that it has heard the model, so a call with a wrong word is no call: the dead hand goes on "
        "counting, and so do the two minutes of a commander. The rules for models say: Any call of a tool tells it that you are there")
def test_a_call_with_a_wrong_word_is_heard_as_well(sit: Sit) -> None:
    seat = sit(Match())
    seat.use("command", dead_hand="armed")
    seat.game.time = 2000.0
    seat.cockpit.board.refresh()
    with pytest.raises(ToolFailure, match="action cannot be"):
        seat.use("order", units=["u1"], action="dance")
    assert seat.cockpit.autopilot.heard == 2000


@defect("mcp_server.py:111-112, 120-139", "only the first report starts the watch, and the first brief does not. With --autopilot full, in a match that was there before the server or that "
        "was opened in the window of the game, a commander gets one brief after the other, and nobody plays")
def test_the_rules_play_a_match_that_was_there_before_the_server(sit: Sit) -> None:
    seat = sit(Match(), mode="full")
    assert "BRIEF at 00:31" in seat.use("wait")
    assert seat.cockpit._watch is not None


@defect("mcp_server.py:360-374", "when the rules fail at every look, the watch notes why (cockpit.py:497) and goes on, and the server never reads the note: a commander gets his briefs, and "
        "nobody plays for the rest of the match")
def test_a_commander_hears_that_his_rules_do_not_work(sit: Sit, monkeypatch: pytest.MonkeyPatch) -> None:
    seat = sit(Match(), mode="full")
    seat.use("wait")

    def broken() -> None:
        raise KeyError("lon")

    looks = iter([False, True])
    monkeypatch.setattr(seat.cockpit, "tick", broken)
    seat.cockpit._keep_watch(SimpleNamespace(wait=lambda seconds: next(looks)))         # type: ignore[arg-type]
    assert seat.cockpit.trouble == "KeyError: 'lon'"
    assert "KeyError" in seat.use("wait")


# ---------------------------------------------------------------------------------------------------------------------
# Into a match


def test_every_match_of_a_conversation_begins_with_its_briefing(sit: Sit) -> None:
    seat = sit(Match(phase="idle"))
    for _ in range(2):
        seat.use("host_match")
        seat.use("lobby", ready=True)
        text = seat.use("wait")
        assert text.startswith("The match has begun.\n\nBRIEFING") and "c66 Cairo" in text and seat.game.speed == 0
        seat.use("leave_match")


@defect("mcp_server.py:169-171, 352", "what a model has been told belongs to a match, but only host_match, join_match and leave_match begin a new one. When the person at the window of the "
        "game leaves a match that is over and opens the next, the first wait lets two minutes pass at once, and nobody says who plays and what the cities are called")
def test_the_next_match_that_a_person_opens_begins_with_its_briefing(sit: Sit) -> None:
    game = Match()
    game.units_left = {"silo": 6}
    seat = sit(game)
    assert "BRIEFING" in seat.use("wait")
    for phase in ("finished", "idle", "lobby", "playing"):
        game.enter(phase)
        seat.cockpit.tick()
    assert "BRIEFING" in seat.use("wait"), f"at {game.time:.0f} s"


def test_what_a_model_orders_is_written_down(sit: Sit) -> None:
    seat = sit(Match(phase="idle"), written=True)
    seat.use("host_match")
    seat.use("command", release="hold")
    book = logbook.read(launcher.home() / "seats" / f"logbook-{seat.cockpit.client.port}.jsonl")
    assert [(entry["kind"], entry.get("by")) for entry in book] == [("match", None), ("order", "model")]


@defect("mcp_server.py:169-175", "a logbook is only begun by host_match, join_match and leave_match. In a match that was there before the server, also when it was started anew in the "
        "middle of one of its own, nothing that is ordered is written down, and an album of that match has no story")
def test_what_a_model_orders_in_a_match_that_was_there_is_written_down_too(sit: Sit) -> None:
    seat = sit(Match(), written=True)
    seat.use("wait")
    assert "release=hold (new)" in seat.use("command", release="hold")
    assert seat.cockpit.logbook is not None


@defect("mcp_server.py:169-173, 368-374, 525-530", "standing orders hold in the next match, too, and nothing that a model reads at its beginning says so. Another conversation in the same "
        "program hands its match over, and the rules never fire, because somebody had said release=hold an hour before")
def test_orders_from_the_match_before_are_not_in_force_in_secret(sit: Sit) -> None:
    seat = sit(Match(phase="idle"))
    seat.use("host_match")
    seat.use("command", release="hold")
    seat.use("leave_match")
    told = [seat.use("host_match"), seat.use("lobby", ready=True), seat.use("wait"), seat.use("autopilot", mode="full"), seat.use("wait")]
    assert seat.cockpit.autopilot.doctrine.release == "hold"
    assert any("release=hold" in text or "not until this order is changed" in text for text in told)


@pytest.mark.parametrize("computers, options", [(2, {"SlowestSpeed": 0}), (0, None)])
def test_only_a_match_against_the_computer_is_opened_so_that_it_can_be_stopped(sit: Sit, computers: int, options: Any) -> None:
    seat = sit(Match(phase="idle"))
    seat.use("host_match", computer_players=computers)
    asked, = seat.game.given("host")
    assert asked.get("options") == options and seat.game.given("add_ai") == [{"count": 2}][:computers]


def test_a_private_match_asks_for_the_password_that_friends_are_told_of(sit: Sit, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(session, "own_addresses", lambda: [("192.168.1.5", "local network")])
    for password, words in (("sesame", ", with the password"), (None, "")):
        seat = sit(Match(phase="idle"))
        assert f"Friends can join at 192.168.1.5 (local network){words}, UDP port 5010." in seat.use("host_match", match_name="Friday", password=password)
        asked, = seat.game.given("host")
        assert asked.get("password") == password and asked["name"] == "Friday"


@pytest.mark.parametrize("tool, arguments", [("host_match", {}), ("join_match", {"address": "10.0.0.7"})])
def test_a_territory_that_does_not_exist_is_noticed_before_a_match_is_entered(sit: Sit, tool: str, arguments: dict[str, Any]) -> None:
    seat = sit(Match(phase="idle"))
    with pytest.raises(ToolFailure, match='There is no territory "Atlantis"'):
        seat.use(tool, territory="Atlantis", **arguments)
    assert seat.game.phase == "idle" and seat.game.orders == []


def test_the_first_alliance_can_be_chosen_too(sit: Sit) -> None:
    """Everybody begins in an alliance of his own, with the number of his team, and the host is t0."""
    seat = sit(Match(phase="lobby"))
    seat.use("lobby", alliance=0)
    assert seat.game.given("set_alliance") == [{"alliance": 0}]


@defect("mcp_server.py:172, 519-530", "autopilot is taken without a match, too, and says that the match runs on by itself now. Then host_match or join_match take the mode back without a "
        "word, and nobody plays")
def test_who_hands_over_a_match_before_there_is_one_is_not_forgotten(sit: Sit) -> None:
    seat = sit(Match(phase="idle"))
    answer = seat.read("autopilot", mode="full")
    seat.use("host_match")
    assert seat.cockpit.mode == "full" or "not in a match" in answer


# ---------------------------------------------------------------------------------------------------------------------
# The end


def test_a_match_that_the_host_closes_ends_the_wait(sit: Sit) -> None:
    game = Match()
    seat = sit(game)
    seat.use("wait")
    game.script = [(1910.0, lambda: game.enter("idle", HOST_IS_GONE))]
    began = game.clock.now
    text = seat.read("wait", seconds=900)
    assert game.phase == "idle" and game.clock.now - began < 5
    assert "Call host" not in text, "no tool has this name"


@defect("mcp_server.py:344-350, 362-367", "the game says why a match is gone (`status.error`), and nobody passes it on. In the lobby a model reads `The phase is idle.`, by hand `There is "
        "no match running, the phase is idle.`, a commander gets a brief, and whoever was thinking at that time reads `You are not in a match`, as if there had never been one")
@pytest.mark.parametrize("phase, mode, thinks", [("lobby", "reflexes", False), ("playing", "reflexes", False), ("playing", "full", False), ("playing", "reflexes", True)],
                         ids=["in the lobby", "by hand", "as a commander", "while it thinks"])
def test_who_loses_his_match_hears_why(sit: Sit, phase: str, mode: str, thinks: bool) -> None:
    game = Match(phase=phase)
    seat = sit(game, mode=mode)
    if phase == "playing":
        seat.use("wait")
    if thinks:
        game.enter("idle", HOST_IS_GONE)
    game.script = [(1910.0, lambda: game.enter("idle", HOST_IS_GONE))]
    text = seat.read("wait")
    assert game.phase == "idle" and seat.cockpit.client.status().error == HOST_IS_GONE
    assert HOST_IS_GONE in text


@defect("mcp_server.py:120-139, 364", "a brief is written without a look at the phase. When the host has closed the match, a commander reads that DEFCON is 5 at 00:00, that everybody "
        "builds, and that his weapons are used up")
def test_a_commander_does_not_take_the_end_of_a_match_for_the_beginning_of_another(sit: Sit) -> None:
    game = Match()
    seat = sit(game, mode="full")
    seat.use("wait")
    game.script = [(1910.0, lambda: game.enter("idle", HOST_IS_GONE))]
    text = seat.read("wait")
    assert game.phase == "idle"
    assert "DEFCON 5" not in text and "used up" not in text


@defect("mcp_server.py:364-367", "the last report is made, which counts as told, and thrown away. What the others have said since the one before (good game, another one?) never reaches a "
        "model: neither this wait nor any later one nor situation() has it, though one can still answer in the chat")
def test_the_last_words_of_the_others_are_not_lost(sit: Sit) -> None:
    game = Match((1910.0, "chat", says("Good game. Another one?")))
    seat = sit(game)
    seat.use("wait")
    game.script.append((1910.0, game.finish))
    texts = [seat.use("wait"), seat.use("wait"), seat.use("situation")]
    assert texts[0].startswith("THE MATCH IS OVER: you have won.")
    assert "Good game. Another one?" in " ".join(texts)


# ---------------------------------------------------------------------------------------------------------------------
# Through the protocol


Ask = Callable[[Cockpit, Callable[[Any], Any]], Any]


@pytest.fixture
def ask() -> Ask:
    """Talks to the server with the client of the MCP SDK, in this process."""
    pytest.importorskip("mcp", reason="the MCP SDK is an extra")
    import anyio
    from mcp import Client

    def talk(cockpit: Cockpit, call: Callable[[Any], Any]) -> Any:
        async def conversation() -> Any:
            async with Client(mcp_server.build_server(cockpit)) as client:
                return await call(client)

        return anyio.run(conversation)

    return talk


@pytest.mark.parametrize("trouble, words", [
    (launcher.LaunchFailure("There is no game here."), "There is no game here. Only the person at this computer can set that right, so tell them what it says."),
    (KeyError("lon"), "The tool failed, which is a mistake in defcon-mcp: KeyError: 'lon'")], ids=["no client", "our mistake"])
def test_what_goes_wrong_is_told_in_words(sit: Sit, ask: Ask, monkeypatch: pytest.MonkeyPatch, trouble: Exception, words: str) -> None:
    seat = sit(Match())

    def fail(*_: Any, **__: Any) -> None:
        raise trouble

    monkeypatch.setattr(launcher, "connect_or_start", fail)
    result = ask(seat.cockpit, lambda client: client.call_tool("lobby", {}))
    assert result.is_error and [part.text for part in result.content] == [words]


@pytest.mark.parametrize("wishes, wanted, unwanted", [
    ({}, ["Open a match with host_match(computer_players=2).", "you decide and give orders"], ["join_match", "command()"]),
    ({"computer_players": "4", "way": "By hand"}, ["host_match(computer_players=4)", "you decide and give orders"], ["command()"]),
    ({"address": "100.64.0.7", "territory": "russia", "way": "Commander", "style": "a polite diplomat"},
     ["Join the match at 100.64.0.7 with join_match.", "Take russia as your territory.", "give your standing orders with command()", "in this style: a polite diplomat."],
     ["host_match", "you decide and give orders"])], ids=["nothing", "by hand", "commander"])
def test_the_prompt_says_what_the_person_wants(sit: Sit, ask: Ask, wishes: dict[str, str], wanted: list[str], unwanted: list[str]) -> None:
    prompt = ask(sit(Match()).cockpit, lambda client: client.get_prompt("play_match", wishes))
    words = prompt.messages[0].content.text
    assert [text for text in wanted if text not in words] == [] == [text for text in unwanted if text in words]


@defect("mcp_server.py:691-692", "`You are not in a match` is only a guess before the first call of a tool: the server has not looked yet. Whoever opens his program anew in the middle of "
        "a match and gives the model this resource has it believe that, and it is told to open another one")
def test_the_situation_is_not_denied_before_anybody_has_looked(sit: Sit, ask: Ask) -> None:
    seat = sit(Match())

    def read() -> str:
        return str(ask(seat.cockpit, lambda client: client.read_resource("defcon://situation")).contents[0].text)

    before = read()
    seat.use("lobby")
    assert read().startswith("BRIEFING"), "there is a match"
    assert "You are not in a match" not in before


# ---------------------------------------------------------------------------------------------------------------------
# The command line


@pytest.fixture
def anyio(monkeypatch: pytest.MonkeyPatch) -> Any:
    pytest.importorskip("mcp", reason="the MCP SDK is an extra")
    for name in ("DEFCON_MCP_TOKEN", "DEFCON_API"):
        monkeypatch.delenv(name, raising=False)
    return pytest.importorskip("anyio")


def test_what_was_said_on_the_command_line_counts(anyio: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from mcp import Client

    game, asked, said, run = Match(phase="idle"), list[tuple[Any, ...]](), list[str](), anyio.run

    def connect(*seat: Any) -> tuple[GameClient, None]:
        asked.append(seat)
        return client_of(game), None

    async def play(server: Any) -> None:
        async with Client(server) as client:
            for tool, arguments in (("host_match", {}), ("lobby", {"ready": True}), ("wait", {})):
                said.append(str((await client.call_tool(tool, arguments)).content))

    nobody_waits(monkeypatch, game)
    monkeypatch.setattr(launcher, "connect_or_start", connect)
    monkeypatch.setattr(Cockpit, "watch", lambda self: None)
    monkeypatch.setattr(anyio, "run", lambda serve, server: run(play, server))
    assert mcp_server.main(["--api", "127.0.0.1:5999", "--no-start", "--name", "Tester", "--autopilot", "full"]) == 0
    assert asked == [("127.0.0.1:5999", "defcon-mcp", False, "Tester")] and game.given("set_name") == [{"name": "Tester"}]
    assert "BRIEF at 00:00, DEFCON 5." in said[-1], "the rules play, so this is for somebody who commands"


def test_a_server_that_other_computers_reach_needs_a_token(anyio: Any, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    started: list[tuple[Any, ...]] = []
    monkeypatch.setattr(anyio, "run", lambda serve, server, *where: started.append(where))
    for address in ("0.0.0.0:8765", "192.168.1.5:8765"):
        assert mcp_server.main(["--http", address]) == 2 and "it needs a token: set DEFCON_MCP_TOKEN" in capsys.readouterr().err
    assert mcp_server.main(["--http", "8765"]) == 0
    monkeypatch.setenv("DEFCON_MCP_TOKEN", "sesame")
    assert mcp_server.main(["--http", "0.0.0.0:8765"]) == 0
    assert started == [("127.0.0.1", 8765, None), ("0.0.0.0", 8765, "sesame")]


def test_nobody_gets_in_without_the_token(anyio: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    uvicorn = pytest.importorskip("uvicorn")
    answers: list[int] = []

    class Server:
        """Listens nowhere. Somebody asks four times for a page that is not there: whoever is let in hears that."""

        def __init__(self, config: Any) -> None:
            self.app = config.app

        async def serve(self) -> None:
            for word in (None, b"Bearer open", b"sesame", b"Bearer sesame"):
                await self.app({"type": "http", "method": "GET", "path": "/nowhere", "headers": [(b"authorization", word)] if word else [], "query_string": b""}, None, self.send)

        async def send(self, message: dict[str, Any]) -> None:
            answers.extend([message["status"]] if "status" in message else [])

    monkeypatch.setattr(uvicorn, "Server", Server)
    monkeypatch.setenv("DEFCON_MCP_TOKEN", "sesame")
    assert mcp_server.main(["--http", "8765"]) == 0 and answers == [401, 401, 401, 404]


def test_a_game_client_that_was_started_for_a_conversation_ends_with_it(anyio: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from mcp import Client

    ours, stopped, run = launcher.ClientInfo(pid=1, port=5999, name="", command=[], log="", started=0.0), list[launcher.ClientInfo](), anyio.run
    monkeypatch.setattr(launcher, "connect_or_start", lambda *_, **__: (client_of(Match()), ours))
    monkeypatch.setattr(launcher, "stop", stopped.append)

    async def talk(server: Any) -> None:
        async with Client(server) as client:
            assert "The match is running" in str((await client.call_tool("lobby", {})).content)
        assert stopped == []

    def interrupted(serve: Any, server: Any) -> None:
        run(talk, server)
        raise KeyboardInterrupt

    monkeypatch.setattr(anyio, "run", interrupted)
    assert mcp_server.main([]) == 0 and stopped == [ours]


def test_no_match_stands_still_for_a_conversation_that_is_over(anyio: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from mcp import Client

    game, run, speeds = Match(), anyio.run, list[float]()

    async def talk(server: Any) -> None:
        async with Client(server) as client:
            await client.call_tool("wait", {})
            speeds.append(game.speed)

    nobody_waits(monkeypatch, game)
    monkeypatch.setattr(launcher, "connect_or_start", lambda *_, **__: (client_of(game), None))
    monkeypatch.setattr(Cockpit, "watch", lambda self: None)
    monkeypatch.setattr(anyio, "run", lambda serve, server: run(talk, server))
    assert mcp_server.main([]) == 0 and speeds == [0]
    assert game.speed > 0


def test_without_the_sdk_the_server_says_what_to_install(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setitem(sys.modules, "mcp.server.lowlevel", None)
    assert mcp_server.main([]) == 2 and "defcon-mcp needs the MCP SDK in version 2" in capsys.readouterr().err


@defect("mcp_server.py:750-758, 593", "the module that is tried is in version 1 of the SDK as well. With that one, which other programs install, the server goes on and ends in a traceback: "
        "cannot import name 'MCPError'. What to install is not said", raises=ImportError)
def test_an_sdk_that_is_too_old_is_noticed(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """In version 1 the server is in the same place, and the error is called McpError."""
    old = {name: ModuleType(name) for name in ("anyio", "mcp", "mcp.types", "mcp.server", "mcp.server.lowlevel")}
    vars(old["mcp"]).update(types=old["mcp.types"], server=old["mcp.server"], McpError=Exception)
    vars(old["mcp.server.lowlevel"]).update(Server=object)
    for name, module in old.items():
        monkeypatch.setitem(sys.modules, name, module)
    assert mcp_server.main([]) == 2 and "defcon-mcp needs the MCP SDK in version 2" in capsys.readouterr().err
