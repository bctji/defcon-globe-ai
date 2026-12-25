"""The loop in which a language model plays a match, once more: what the model is told, what wakes it, what it may cost, and services and game
clients that fail on the way.

The model says what the test has written down. Nobody waits for real: time passes when somebody sleeps or waits, and the match runs on meanwhile."""

from __future__ import annotations

import io
import itertools
import re
from typing import Any, Callable, NamedTuple, Sequence

import pytest

from defcon_ai import guide, pace, toolbox
from defcon_ai.autopilot import Autopilot, Reflexes
from defcon_ai.errors import ConnectionLost, DefconError, NotReachable, RequestTimeout
from defcon_ai.models import Status, Waited
from defcon_ai.player import brain
from defcon_ai.player.brain import Player, Settings
from defcon_ai.player.budget import Budget, Prices, Usage
from defcon_ai.player.journal import Journal
from defcon_ai.player.model import Message, ModelFailure, Reply, ToolCall
from defcon_ai.player.persona import NO_CHAT, commander_prompt
from defcon_ai.tooling import ToolFailure
from defcon_testkit import defect
from defcon_testkit.world import Clock

from .small_game import SmallGame, seat

LONGEST = 1500.0                        # Real seconds. Who has not come to an end by then waits for ever
FORGOTTEN = "4 units forgot their waiting orders."
_numbers = itertools.count(1)


def do(name: str, **arguments: Any) -> ToolCall:
    return ToolCall(f"call_{next(_numbers)}", name, arguments)


def forget_orders() -> list[ToolCall]:
    """An order that changes nothing. Its answer is FORGOTTEN."""
    return [do("order", units=["all silos"], action="cancel")]


class Game(SmallGame):
    """A small game whose client can be away, and in which anybody can win."""

    def __init__(self, **options: Any) -> None:
        super().__init__(**options)
        self.away: type[DefconError] | None = None      # How every request fails
        self.stalls = 0                                 # So many requests get no answer
        self.winner: int | None = 0
        self.happen("phase", phase="playing")

    @property
    def connected(self) -> bool:                        # type: ignore[override]
        return self.away in (None, RequestTimeout)

    def status(self) -> Status:
        if self.away:
            raise self.away("The game client is away.")
        if self.stalls:
            self.stalls -= 1
            raise RequestTimeout("The game did not answer status within 10 seconds.")
        status = super().status()
        if status.phase == "finished":
            status.winner, status.draw = self.winner, self.winner is None
        return status


class Asked(NamedTuple):
    real: float
    game: float
    speed: float


class Mind:
    """A language model that follows a script, one answer after the other, and then only waits. An entry is a list of tool calls, a reply, a failure,
    or a function that makes one of them of the message. It keeps its conversation as the real services do: a failure leaves it as it was, and
    a tool call that has no answer is refused."""

    provider, name, sees = "nobody", "scripted", False

    def __init__(self, table: "Table", script: Sequence[Any]) -> None:
        self.table, self.script = table, list(script)
        self.prompt, self.begun = "", 0                 # What it was told first, and how many conversations there were
        self.heard: list[Message] = []                  # What has reached it
        self.asked: list[Asked] = []                    # When somebody asked it, whether it answered or not
        self.gaps = 0                                   # Requests with a tool call that had no answer
        self.grows = 1000                               # Tokens that a message adds to the conversation
        self._tokens, self._owed = 0, list[str]()

    def check(self) -> None: ...

    def begin(self, system: str, tools: Any) -> None:
        self.prompt, self.begun, self._tokens, self._owed = system, self.begun + 1, 0, []

    def context(self) -> int:
        return self._tokens

    def send(self, message: Message, timeout: float) -> Reply:
        self.asked.append(Asked(self.table.clock.now, self.table.game.time, self.table.game.speed))
        if [result.call.id for result in message.results] != self._owed:
            self.gaps += 1
            raise ModelFailure("There is a tool call without an answer in this conversation.", "rejected")
        entry = self.script.pop(0) if self.script else [do("wait")]
        answer = entry(message) if callable(entry) else entry
        if isinstance(answer, ModelFailure):
            raise answer
        self.heard.append(message)
        reply = answer if isinstance(answer, Reply) else Reply("", "", answer, "tools", Usage(self._tokens + self.grows, 100))
        if reply.stop in ("end", "tools"):
            self._tokens, self._owed = self._tokens + self.grows, [call.id for call in reply.calls]
        return reply


class Table:
    """A player at the small game: the clock, the model, the budget and the log."""

    def __init__(self, *script: Any, game: Game | None = None, budget: Budget | None = None, until: float = 2600.0, alone: bool = False,
                 **settings: Any) -> None:
        self.game, self.until, self.budget, self.log = game or Game(), until, budget or Budget(), io.StringIO()
        self.clock = Clock()
        self.began = self.clock.now
        self.clock.sleep = self.pass_by                 # type: ignore[method-assign]
        self.later: list[tuple[float, Callable[[], None]]] = []
        self.always: Callable[[], None] = lambda: None  # What happens every time that somebody waits
        self.mind = Mind(self, script)
        self.cockpit = seat(self.game)
        self.cockpit._autopilot, self.cockpit._reflexes = Autopilot(self.cockpit.toolbox), Reflexes(self.cockpit.toolbox)
        self.game.wait = self.wait                      # type: ignore[method-assign]
        self.player = Player(self.cockpit, None if alone else self.mind, self.budget, Journal(None, "test", echo=self.log),
                             Settings(**{"name": "Tester", "eyes_every": 0, "linger": 0.0, **settings}))

    def play(self) -> Status:
        return self.player.play()

    def at(self, time: float, action: Callable[[], Any]) -> None:
        """Something that happens at a moment of the match."""
        self.later = sorted([*self.later, (time, action)], key=lambda entry: entry[0])

    def goes_away(self, how: type[DefconError], begins: float, ends: float = 1e9) -> None:
        self.at(begins, lambda: setattr(self.game, "away", how))
        self.at(ends, lambda: setattr(self.game, "away", None))

    def pass_by(self, seconds: float) -> None:
        """So many real seconds. The match runs on, and the watch looks at it as the thread of a real seat does (`Cockpit._keep_watch`)."""
        self.clock.now += seconds
        self.game.time += seconds * self.game.speed
        self.always()
        while self.later and self.later[0][0] <= self.game.time:
            self.later.pop(0)[1]()
        if self.game.time >= self.until:
            self.game.phase = "finished"
        try:
            self.cockpit.tick()
            self.cockpit.trouble = None
        except Exception as error:  # noqa: BLE001
            self.cockpit.trouble = error.message if isinstance(error, DefconError) else f"{type(error).__name__}: {error}"
        assert self.clock.now - self.began < LONGEST, "the player waits for ever"

    def wait(self, seconds: float, until: Sequence[str], timeout: float, since: int | None = None) -> Waited:
        """As the game answers `wait`: at once if one of the events has come after `since`, otherwise when the game seconds or the real ones are over."""
        first, began = len(self.game.happened) if since is None else since, self.game.time
        if not self.game.away and not any(event.event in until for event in self.game.happened[first:]):
            self.pass_by(min(timeout, seconds / self.game.speed) if self.game.speed else timeout)
        if self.game.away:
            raise self.game.away("The game client is away.")
        events = self.game.happened[first:]
        reason = "phase" if self.game.phase != "playing" else "event" if any(event.event in until for event in events) else \
            "time" if self.game.time - began >= seconds else "timeout"
        return Waited(reason=reason, time=self.game.time, events=events, last=len(self.game.happened))


Sit = Callable[..., Table]


@pytest.fixture
def table(monkeypatch: pytest.MonkeyPatch) -> Sit:
    def sit(*script: Any, **options: Any) -> Table:
        found = Table(*script, **options)
        monkeypatch.setattr(brain, "time", found.clock)
        monkeypatch.setattr(pace, "time", found.clock)
        monkeypatch.setattr(toolbox, "time", Clock())
        return found

    return sit


def between(asked: Sequence[Asked]) -> list[float]:
    """Real seconds from one question to the next."""
    return [later.real - earlier.real for earlier, later in zip(asked, asked[1:])]


# ---------------------------------------------------------------------------------------------------------------------
# What it is told


def test_a_long_plan_comes_back_word_for_word_when_the_conversation_begins_anew(table: Sit) -> None:
    plan = " ".join(f"Point {number}: hold the silos back until Blue has fired, and spare Red as long as he does." for number in range(1, 13))
    here = table([do("plan", text=plan), do("wait")], context_limit=1)
    here.play()
    assert len(plan) > 1000 and f"YOUR PLAN, as you wrote it down\n  {plan}" in here.mind.heard[1].text


@defect("player/brain.py:115-119", "a plan is cut after 1,500 characters, and the model reads \"Noted.\" all the same. What it must not forget often stands at "
                                   "the end, and that is gone when the conversation begins anew")
def test_a_plan_that_is_too_long_is_not_cut_without_a_word(table: Sit) -> None:
    plan = "Hold the silos back until Blue has fired. " * 40 + "And never fire at Red: he is our ally."
    here = table([do("plan", text=plan)], context_limit=1)
    here.play()
    answer, later = here.mind.heard[1].results[0].text, here.mind.heard[2].text
    assert "YOUR PLAN" in later and ("he is our ally" in later or answer != "Noted.")


@pytest.mark.parametrize("script", [[forget_orders(), ModelFailure("Too many requests.")], [forget_orders()] * 8],
                         ids=["the service fails after the orders", "the turn is ended for the model after eight answers"])
def test_the_model_hears_what_became_of_every_order(table: Sit, script: list[Any]) -> None:
    """Every service refuses a conversation in which a tool call has no answer, and with it all that the model remembers is lost."""
    here = table(*script)
    here.play()
    answered = next(message for message in here.mind.heard if message.results and message.text)
    assert [result.text for result in answered.results] == [FORGOTTEN] and "SITUATION" in answered.text
    assert here.mind.gaps == 0 and here.mind.begun == 1


@defect("player/brain.py:376-377", "between two answers of a turn the game is asked to stand still again. When it does not answer, the turn is left, and what the "
                                   "model is owed for its tool calls is forgotten: only a failure of the model keeps it (208-213)")
def test_a_game_that_stalls_in_the_middle_of_a_turn_loses_no_answer(table: Sit) -> None:
    here = table(forget_orders(), think_speed=0)
    give = here.game.request

    def then_stalls(method: str, parameters: dict[str, Any] | None = None) -> Any:
        here.game.stalls = 1
        return give(method, parameters)

    here.game.request = then_stalls                     # type: ignore[method-assign]
    here.play()
    assert here.mind.gaps == 0 and here.mind.begun == 1


@pytest.mark.parametrize("trouble", [ModelFailure("The service refused the request.", "rejected"), Reply("", "", [], "length", Usage(1000, 16000)),
                                     Reply("", "", [], "refusal", Usage(1000, 5))], ids=["refused", "cut off", "declined"])
def test_after_an_answer_that_cannot_be_used_a_new_conversation_begins(table: Sit, trouble: Any) -> None:
    """The same one again would only end in the same way, and after the third time the model is out of the match."""
    here = table([do("wait")], trouble)
    here.play()
    assert here.mind.begun == 2 and here.mind.gaps == 0 and here.player.gone is None
    assert "The autopilot plays, the model is asked again in 20 s." in here.log.getvalue()
    assert between(here.mind.asked)[1] == pytest.approx(20, abs=1.0)
    again = next(message.text for message in here.mind.heard[1:] if "BRIEFING" in message.text)
    assert again.startswith("The older part of this conversation was dropped to keep it short. This is the full situation again.\n\nBRIEFING")


@defect("player/brain.py:327-334", "whether a conversation is the first one is told by the number of the turn. If the game does not answer when the first report "
                                   "is written, the second try is turn 2: the model reads that the older part of the conversation was dropped, and the log says "
                                   "`A new conversation begins, because .`")
def test_a_first_report_that_comes_late_is_still_the_first(table: Sit) -> None:
    here = table()
    begin = here.mind.begin

    def begins(system: str, tools: Any) -> None:
        here.game.stalls = 0 if here.mind.begun else 1
        begin(system, tools)

    here.mind.begin = begins                            # type: ignore[method-assign]
    here.play()
    assert "because ." not in here.log.getvalue() and here.mind.heard[0].text.startswith("BRIEFING")


@pytest.mark.parametrize("level, told", [(1, "WHILE YOU WERE THINKING 400 game seconds went by, and DEFCON 1 has begun."),
                                         (2, "WHILE YOU WERE THINKING 400 game seconds went by.")], ids=["a new DEFCON", "the same DEFCON"])
def test_after_a_long_thought_the_model_hears_first_what_has_changed(table: Sit, level: int, told: str) -> None:
    """Its orders met another situation than the one that it had seen."""
    def thinks(message: Message) -> list[ToolCall]:
        here.game.defcon = level
        here.pass_by(20.0)
        here.cockpit.notes.append((here.game.time, "low on fuel: u31 sent home"))
        return forget_orders()

    here = table(thinks, game=Game(defcon=2, time=1700.0))
    here.play()
    assert here.mind.heard[1].results[0].text.splitlines() == [told, "  low on fuel: u31 sent home", "", FORGOTTEN]


def test_a_mistake_of_ours_in_a_tool_does_not_end_the_match(table: Sit) -> None:
    here = table([do("strike", targets=["c25"])])
    here.cockpit.toolbox.strike = lambda **_: 1 / 0     # type: ignore[method-assign, assignment]
    assert here.play().phase == "finished"
    result = here.mind.heard[1].results[0]
    assert result.failed and result.text == "The tool failed, which is not your mistake: ZeroDivisionError: division by zero"


def test_the_short_names_mean_in_the_prompt_what_they_mean_in_the_report(table: Sit) -> None:
    here = table(until=2000.0)
    here.play()
    ours, theirs = here.mind.heard[0].text.split("YOUR FORCES")[1].split("ENEMIES YOU KNOW OF")
    assert re.findall(r"\b[uef]\d+", ours)[:4] == ["u1", "u2", "u3", "u4"] and "f1" in ours
    assert re.findall(r"\b[uef]\d+", theirs.split("BEST TARGETS")[0]) == ["e202", "e201"]
    told = dict(re.findall(r"\b([a-z])\d+ (?:is )?(your unit|your fleet|an enemy unit|a city|a team)\b", here.mind.prompt))
    assert told == {"u": "your unit", "f": "your fleet", "e": "an enemy unit", "c": "a city", "t": "a team"}


def test_the_commander_counts_points_as_the_rules_do() -> None:
    """What the rules say about it is held against real matches (test_rules.py)."""
    rules = re.search(r"get (\d+) points for every million people you kill and lose (\d+) point for every million of yours", guide.rules())
    told = re.search(r"(\d+) points? for every million enemy people you kill, minus (\d+) for every million of yours", commander_prompt("Tester"))
    assert rules and told and told.groups() == rules.groups()


# ---------------------------------------------------------------------------------------------------------------------
# What wakes it, and how often


@pytest.mark.parametrize("until, event, data, wakes", [
    (None, "city_hit", {"team": 0}, True), (None, "city_hit", {"team": 2}, False),
    (None, "launch", {"team": 2}, True), (None, "launch", {"team": 1}, False),              # t1 is an ally
    (None, "defcon", {"level": 1}, True), (None, "arrived", {"fleet": 1}, False),
    (["arrived"], "arrived", {"fleet": 1}, True), (["arrived"], "launch", {"team": 2}, False),
])
def test_what_wakes_the_model(table: Sit, until: list[str] | None, event: str, data: dict[str, Any], wakes: bool) -> None:
    """It wants to be left alone for ten minutes, unless something happens that needs it, or one of the events that it has named."""
    here = table([do("wait", seconds=600, **({"until": until} if until else {}))])
    here.game.teams[0]["ally"] = True
    here.at(2200.0, lambda: here.game.happen(event, **data))
    here.play()
    assert [asked.game for asked in here.mind.asked[:2]] == [1900.0, 2200.0 if wakes else 2500.0]


def test_a_place_that_goes_on_firing_wakes_it_once(table: Sit) -> None:
    """A silo fires twenty times. Only somebody else who begins is news."""
    here = table([do("wait", seconds=600)], [do("wait", seconds=600)], [do("wait", seconds=600)], until=3500.0)
    for when, lon in ((2200.0, 38.0), (2230.0, 38.0), (2260.0, 39.0), (2500.0, 90.0)):
        here.at(when, lambda lon=lon: here.game.happen("launch", team=2, lon=lon, lat=56.0))             # type: ignore[misc]
    here.play()
    assert [asked.game for asked in here.mind.asked[:4]] == [1900.0, 2200.0, 2500.0, 3100.0]


def thinks_while_london_is_hit(here: Table) -> list[ToolCall]:
    """For four seconds. Then the model wants to be left alone for ten minutes."""
    here.pass_by(2.0)
    here.game.hit(0, 5.0, by=2)
    here.pass_by(2.0)
    return [do("wait", seconds=600)]


def test_what_happens_while_the_model_thinks_wakes_it(table: Sit) -> None:
    here: Table = table([do("wait", seconds=60)], lambda message: thinks_while_london_is_hit(here))
    here.play()
    assert here.mind.asked[1].game == 1960.0 and here.mind.asked[2].game < 2200.0


@defect("player/brain.py:86, 547", "`wait` is told from which event on only after it has come back once. The first turn is the longest, and what happens in it "
                                   "(somebody says hello, a new DEFCON) does not end the pause that follows, which can last for a quarter of an hour. "
                                   "mcp_server.py:210 has the same")
def test_what_happens_in_the_very_first_turn_wakes_it_too(table: Sit) -> None:
    here: Table = table(lambda message: thinks_while_london_is_hit(here))
    here.play()
    assert here.mind.asked[1].game < 2200.0


@pytest.mark.parametrize("speed, apart", [(20, 3.0), (1, 20.0)])
def test_in_a_war_the_model_is_not_asked_at_every_event(table: Sit, speed: int, apart: float) -> None:
    """There is one every second. Three real seconds and twenty of the match lie between two turns, whatever happens: every turn costs money."""
    here = table(speed=speed, until=1900.0 + 100 * speed)
    here.always = lambda: here.game.happen("city_hit", team=0, city="London", deaths=1000)
    here.play()
    found = between(here.mind.asked[:-1])               # The last word is said when the match is over
    assert len(found) >= 3 and apart <= min(found) and max(found) < apart + 1.5


@pytest.mark.parametrize("limits", [{"max_tokens": 90_000}, {"max_cost": 0.36, "prices": Prices(4.0, 20.0, 0.4)}], ids=["tokens", "dollars"])
def test_a_match_costs_no_more_than_was_allowed(table: Sit, limits: dict[str, Any]) -> None:
    """The model reads the whole conversation again with every message: 10,000, 20,000 and 30,000 tokens. The next 40,000 would be too much, however
    short the report is."""
    here = table(budget=Budget(**limits))
    here.mind.grows = 10_000
    assert here.play().phase == "finished"
    assert here.budget.spent.input == 60_000 and here.cockpit.mode == "full"
    assert "is used up" in str(here.player.gone) and "The autopilot plays the rest of the match." in here.log.getvalue()


# ---------------------------------------------------------------------------------------------------------------------
# Services and game clients that fail


def test_a_service_that_is_down_is_asked_less_and_less_often(table: Sit) -> None:
    """After 20 seconds, then after twice as long each time, but never later than after five minutes. Once it has answered, it begins with 20 again."""
    down = ModelFailure("The service is down.")
    here = table(*[down] * 6, [do("wait", seconds=30)], down, speed=1, until=2900.0)
    here.play()
    found = between(here.mind.asked)
    assert found[:6] == pytest.approx([20, 40, 80, 160, 300, 300], abs=1.0) and found[7] == pytest.approx(20, abs=1.0)
    assert here.cockpit.mode == "reflexes", "and the seat belongs to the model again"


@pytest.mark.parametrize("script, alone, tokens", [([], True, 0), ([ModelFailure("The key was refused.", "key")], False, 0), ([], False, 100)],
                         ids=["no model", "no key", "no budget"])
def test_without_a_model_the_rules_play_to_the_end(table: Sit, script: list[Any], alone: bool, tokens: int) -> None:
    here = table(*script, alone=alone, budget=Budget(max_tokens=tokens))
    assert here.play().phase == "finished" and here.game.missiles()
    assert here.cockpit.mode == "full" and len(here.mind.asked) == len(script), "nobody asks the model again"


@defect("player/brain.py:530-532", "when the rules fail at every look, the watch notes why (cockpit.py:490) and goes on, and nobody reads the note as long as the "
                                   "game client is there: the seat does nothing for the rest of the match, and the log has no word about it")
def test_rules_that_fail_do_not_fail_in_silence(table: Sit) -> None:
    def broken() -> list[str]:
        raise KeyError("silo")

    here = table(alone=True)
    here.cockpit.autopilot.step = broken                # type: ignore[method-assign]
    here.play()
    assert not here.game.missiles() and "KeyError" in here.log.getvalue()


@pytest.mark.parametrize("how", [NotReachable, ConnectionLost, RequestTimeout])
def test_a_game_client_that_is_away_now_and_then_does_not_end_the_match(table: Sit, how: type[DefconError]) -> None:
    """Fifteen seconds, and two minutes later once more. We have patience for sixty, each time anew: a host who leaves too early ends the match for
    everybody."""
    here = table(until=6000.0)
    here.goes_away(how, 2100.0, 2400.0)
    here.goes_away(how, 4800.0, 5100.0)
    assert here.play().phase == "finished"
    assert any(2400.0 <= asked.game < 4800.0 for asked in here.mind.asked) and any(5100.0 <= asked.game < 6000.0 for asked in here.mind.asked)


@pytest.mark.parametrize("alone", [False, True], ids=["a model plays", "the rules play"])
def test_a_game_client_that_is_gone_for_good_is_given_up(table: Sit, alone: bool) -> None:
    here = table(alone=alone)
    here.goes_away(ConnectionLost, 2000.0)
    with pytest.raises(DefconError):
        here.play()
    assert here.clock.now - here.began < 120.0


@defect("player/brain.py:531-532", "while the rules have the seat (no model, no money, the service is down), only this line notices that the game client is away. "
                                   "What it raises is a plain DefconError and none of those that `play` has patience with, so the first look that fails ends the "
                                   "match, which `game_patience` allows for a minute", raises=DefconError)
def test_the_rules_have_patience_with_a_game_client_that_comes_back(table: Sit) -> None:
    here = table(alone=True)
    here.goes_away(NotReachable, 2000.0, 2300.0)
    assert here.play().phase == "finished"


@defect("player/brain.py:531-537", "a game client that hangs keeps its connection, and then nobody counts the time while the rules have the seat: the program waits "
                                   "for ever. With a model the match is given up after a minute")
def test_a_game_client_that_hangs_is_given_up_without_a_model_too(table: Sit) -> None:
    here = table(alone=True)
    here.goes_away(RequestTimeout, 2000.0)
    with pytest.raises(DefconError):
        here.play()


@pytest.mark.parametrize("alone", [False, True], ids=["a model plays", "the rules play"])
@defect("player/brain.py:523", "a game that was out of sync plays the match again from its beginning, and the seat makes a new board for it (cockpit.py:438). The "
                               "pause has looked up the board before its loop and stays with the old one, on which nothing changes any more: a model is not asked "
                               "again before the match is over, and without one the program never ends", at=("here.play()", "assert alone or"))
def test_a_match_that_is_played_again_from_its_beginning_does_not_lose_its_player(table: Sit, alone: bool) -> None:
    def again() -> None:
        now = here.game.time
        for time in (0.0, now / 2, now):
            here.game.time = time
            here.cockpit.tick()

    here = table(alone=alone, until=4000.0)
    here.at(2100.0, again)
    assert here.play().phase == "finished"
    assert alone or any(2200.0 < asked.game < 3900.0 for asked in here.mind.asked)


def test_a_match_that_stands_still_for_the_model_goes_on_when_it_has_spoken(table: Sit) -> None:
    here = table(think_speed=0, until=2300.0)
    assert here.play().phase == "finished"
    thinking = here.mind.asked[:-1]                     # The last word is said when the match is over
    assert len(thinking) >= 3 and {asked.speed for asked in thinking} == {0}
    assert [asked.game for asked in thinking] == sorted({asked.game for asked in thinking})


@defect("pace.py:49-55, player/brain.py:494-495", "`go` forgets that the match stands still before it asks for the usual speed, and nobody cares whether that has "
                                                  "arrived. If the connection breaks just then, the match stands still for good: we have stopped it, no time passes, "
                                                  "so nothing can happen that ends the pause, and the player waits for ever")
def test_a_match_goes_on_although_the_word_for_it_got_lost(table: Sit) -> None:
    here = table(think_speed=0, until=2300.0)
    set_speed, lost = here.game.set_speed, list[int]()

    def breaks(speed: int) -> None:
        if speed and here.game.speed == 0 and not lost:
            lost.append(speed)
            raise ConnectionLost("The game closed the connection.")
        set_speed(speed)

    here.game.set_speed = breaks                        # type: ignore[method-assign]
    assert here.play().phase == "finished"


# ---------------------------------------------------------------------------------------------------------------------
# The end


@pytest.mark.parametrize("winner, told, written", [(0, "You have won.", "Tester has won."), (2, "Blue has won.", "Blue has won."),
                                                   (None, "Nobody has won.", "Nobody has won.")])
def test_who_has_won_is_told_rightly(table: Sit, winner: int | None, told: str, written: str) -> None:
    here = table(until=2200.0)
    here.game.winner, here.game.scores = winner, {0: 12, 1: -3, 2: 40}
    here.play()
    assert f"THE MATCH IS OVER. {told} Final scores: Blue 40, Qwen 12, Red -3." in here.mind.heard[-1].text
    assert f"of game time. {written}\n    Scores: Blue 40, Qwen 12, Red -3\n" in here.log.getvalue()


@defect("player/brain.py:577-585", "for the last words the game is asked for one more report. If its client is closed or stalls by then, the error ends the program "
                                   "before the result has been written: the log has neither scores nor winner, and the match counts as failed", raises=NotReachable, at="here.play()")
def test_the_result_is_written_down_even_if_the_game_client_is_closed_by_then(table: Sit) -> None:
    here = table(until=2200.0)
    wait = here.game.wait

    def closed_at_the_end(*arguments: Any) -> Waited:
        waited = wait(*arguments)
        here.game.away = NotReachable if waited.reason == "phase" else None
        return waited

    here.game.wait = closed_at_the_end                  # type: ignore[method-assign]
    here.play()
    assert "END The match is over after" in here.log.getvalue() and "Scores: " in here.log.getvalue()


@defect("player/brain.py:562-564", "`wait` hears at once that the match has ended, the board only when the watch looks at it again. The pause returns without a look, "
                                   "`play` believes that the match is still on, and the next report fails: `There is no match running, the phase is idle` instead of "
                                   "what has become of the match", raises=ToolFailure, at="here.play()")
def test_a_host_who_leaves_while_the_player_waits_is_told_as_such(table: Sit) -> None:
    here = table()
    wait = here.game.wait

    def leaves(*arguments: Any) -> Waited:
        waited = wait(*arguments)
        if here.game.time < 2000.0:
            return waited
        here.game.phase = "idle"
        return Waited(reason="phase", time=here.game.time, last=waited.last)

    here.game.wait = leaves                             # type: ignore[method-assign]
    assert here.play().phase == "idle"
    assert "END The match is over for us, but not finished" in here.log.getvalue()


@defect("player/brain.py:577", "the personality `silent` is told not to use the chat (persona.py:75), and at the end, for the price of one more answer, to say a last "
                               "word in it. The commander is not asked (commander.py:379)")
def test_a_player_that_does_not_talk_is_not_asked_for_a_last_word(table: Sit) -> None:
    here = table(personality="silent", until=2200.0)
    here.play()
    assert NO_CHAT in here.mind.prompt and not any("Say a last word in the chat" in message.text for message in here.mind.heard)
