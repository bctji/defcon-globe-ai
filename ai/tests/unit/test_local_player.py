"""`defcon-player` with a model at home: the choice of how it plays, how long conversations get, what the loop does when the model or the game is slow,
and how a match is entered and left."""

from __future__ import annotations

import io
import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable

import pytest

from defcon_ai import guide
from defcon_ai.autopilot import Autopilot, Reflexes
from defcon_ai.errors import ConnectionLost, RequestTimeout
from defcon_ai.models import Seat, Status, Waited
from defcon_ai.player import brain
from defcon_ai.player import main as program
from defcon_ai.player.brain import IN_SHORT, REMINDER, Player, Settings, in_short
from defcon_ai.player.budget import Budget
from defcon_ai.player.chat_completions import ChatCompletions
from defcon_ai.player.commander import Commander
from defcon_ai.player.journal import Journal, Replay

from .local_endpoint import Endpoint, call, obey, refuse, say
from .small_game import SmallGame, seat


class Table:
    """A full player at a server at home. Time passes when it waits, 30 seconds at a time, and the match ends at `until`."""

    def __init__(self, server: Endpoint, until: float = 2600.0, **settings: Any) -> None:
        self.game, self.server, self.log = SmallGame(), server, io.StringIO()
        self.until = until
        model = ChatCompletions(server.model, server.url, effort="none")
        model.check()
        self.cockpit = seat(self.game)
        self.cockpit._autopilot, self.cockpit._reflexes = Autopilot(self.cockpit.toolbox), Reflexes(self.cockpit.toolbox)
        self.game.wait = self.wait                                      # type: ignore[method-assign]
        self.player = Player(self.cockpit, model, Budget(), Journal(None, "test", echo=self.log),
                             Settings(**{"name": "Qwen", "eyes_every": 0, "linger": 0.0, "retry_first": 0.0, "min_gap": 0.0, "min_game_gap": 0.0, "chat": False, **settings}))

    def wait(self, *_: Any, **__: Any) -> Waited:
        if self.game.speed == 0:
            time.sleep(0.01)
            return Waited(reason="timeout", time=self.game.time)
        self.game.time += 30.0
        if self.game.time >= self.until:
            self.game.phase = "finished"
        self.cockpit.board.refresh()
        return Waited(reason="timeout", time=self.game.time, last=len(self.game.happened))

    def play(self) -> Status:
        """The whole match. A player that has given up waits for the end of a match in which no time passes, and one evening the whole suite waited with it. So a match that takes half a minute has failed."""
        ends: list[Any] = []

        def play() -> None:
            try:
                ends.append(self.player.play())
            except BaseException as error:  # noqa: BLE001 - it belongs to the test
                ends.append(error)

        match = threading.Thread(target=play, daemon=True)
        match.start()
        match.join(timeout=30.0)
        assert ends, f"This match does not come to its end. The last that was heard of it:\n{self.log.getvalue()[-1500:]}"
        if isinstance(ends[0], BaseException):
            raise ends[0]
        return ends[0]      # type: ignore[no-any-return]

    def said(self, number: int) -> str:
        content = self.server.requests[number]["messages"][-1]["content"]
        return str(content)


def waits_only(body: dict[str, Any], number: int) -> Any:
    return say("", call("wait"))


# ---------------------------------------------------------------------------------------------------------------------
# How it plays


@pytest.mark.parametrize("window, parameters, reads, writes, warning", [
    (131072, 9.0e9, 4600.0, 85.0, ""),                                  # hearth on a graphics card
    (4096, 9.0e9, 4600.0, 85.0, "holds only 4,096 tokens"),             # Ollama as it comes
    (16384, 9.0e9, 90.0, 4.0, "seconds to begin a conversation"),       # The same model on the processor
    (131072, 4.2e9, 4600.0, 85.0, "4.2 billion parameters"),            # A model that is too small for ten tools
])
def test_a_model_at_home_commands_and_who_wants_all_tools_hears_what_speaks_against_it(window: int, parameters: float, reads: float, writes: float, warning: str) -> None:
    with Endpoint(lambda body, number: say("silo50 radar50 fleet50 silo51"), window=window, parameters=parameters, reads=reads, writes=writes) as server:
        model = ChatCompletions("local", server.url, effort="none")
        program.get_ready(model, lambda _: None)
        assert program.profile_of("auto", model) == program.profile_of("commander", model) == ("commander", "")
        chosen, why = program.profile_of("full", model)
        assert chosen == "full" and warning in why and bool(why) == bool(warning), "whoever says what he wants gets it"


@pytest.mark.parametrize("asked, parameters, looks", [("auto", 4.2e9, False), ("auto", 9.0e9, True), ("on", 4.2e9, True), ("off", 9.0e9, False)])
def test_who_may_choose_what_it_looks_at(asked: str, parameters: float, looks: bool) -> None:
    with Endpoint(parameters=parameters) as server:
        model = ChatCompletions("local", server.url)
        model.check()
        assert program.looks_of(asked, model) is looks
    assert program.looks_of("auto", ChatCompletions("gpt", "https://api.openai.com/v1")) is True


def test_others_play_as_before() -> None:
    assert program.profile_of("auto", ChatCompletions("gpt", "https://api.openai.com/v1")) == ("full", "")
    assert program.limit_of(None, None) == 60000 and program.limit_of(9000, None) == 9000


@pytest.mark.parametrize("window, limit", [(262144, 60000), (131072, 60000), (32768, 26215), (16384, 11884), (None, 24000)])
def test_conversations_are_as_long_as_the_server_holds(window: int | None, limit: int) -> None:
    with Endpoint(window=window or 5000, kind="llama.cpp" if window else "silent") as server:
        model = ChatCompletions("local", server.url)
        model.check()
        assert model.window == window and program.limit_of(None, model) == limit


def test_a_model_at_home_has_no_token_limit() -> None:
    """3,000,000 tokens are 60 calls with long conversations, and nobody sends a bill for them."""
    words = program.build_parser().parse_args(["--provider", "openai", "--model", "local"])
    assert program.make_budget(words, ChatCompletions("local", "http://127.0.0.1:8811/v1")).max_tokens == 0
    assert program.make_budget(words, ChatCompletions("local", "https://example.com/v1")).max_tokens == program.DEFAULT_TOKENS


def test_thinking_is_off_at_home_unless_it_is_asked_for() -> None:
    def model_for(*words: str) -> Any:
        return program.make_model(program.build_parser().parse_args(["--provider", "openai", "--model", "m", *words]))[0]

    assert model_for("--base-url", "http://127.0.0.1:8811/v1").effort == "none"
    assert model_for("--base-url", "http://127.0.0.1:8811/v1", "--effort", "high").effort == "high"
    assert model_for("--base-url", "https://openrouter.ai/api/v1").effort is None


def test_a_server_that_does_not_run_is_noticed_before_the_match() -> None:
    said: list[str] = []
    with pytest.raises(program.Misuse) as caught:
        program.get_ready(ChatCompletions("local", "http://127.0.0.1:9/v1"), said.append)
    told = str(caught.value)
    assert "Is the server running at http://127.0.0.1:9/v1" in told and "--no-check" in told, "whoever has mistyped the port can see it"
    assert not said, "nobody is there, so it is not about models"
    assert "refused. Is the server" in told


# ---------------------------------------------------------------------------------------------------------------------
# The loop


def test_a_window_that_turns_out_smaller_makes_shorter_conversations() -> None:
    """The refusal is no reason to give the seat to the autopilot, and no strike against the model."""
    with Endpoint(lambda body, number: say("", call("situation", full=True), call("wait")), kind="hearth", tells=False, window=7000) as server:
        table = Table(server, context_limit=60000, until=9000.0)
        table.play()
        assert 400 in server.answers and server.answers[-1] == 200 and table.player.gone is None
        assert table.player.settings.context_limit <= 0.75 * 7000, "0.7 of what the player itself had counted, because this server does not say how much it holds"
        assert "Conversations are kept below" in table.log.getvalue() and "AUTOPILOT" not in table.log.getvalue()


def test_who_holds_little_is_told_less() -> None:
    """The instructions had grown with every improvement, each time by a little, until a model that holds 7,000 tokens had nothing left to play with. Now that is a rule and no luck."""
    shorter = []
    for window in (131072, 12000, 9000, 7000):
        with Endpoint(waits_only, window=window) as server:
            table = Table(server, context_limit=60000, staff=True)
            table.play()
            system, tools = server.requests[0]["messages"][0]["content"], server.requests[0]["tools"]
            brevity = table.player._brevity
            assert set(server.answers) == {200}, "nothing is refused, because it is known before"
            assert ("# DEFCON: the rules that matter" in system) is (brevity < 2) and ("THE RULES IN SHORT" in system) is (brevity > 1) and (guide.strategy().strip() in system) is (brevity < 1)
            assert ("AUTOPILOT" not in table.log.getvalue()) and (not brevity or IN_SHORT[brevity] in table.log.getvalue())
            shorter.append((brevity, len(system) + len(str(tools))))
    assert [brevity for brevity, _ in shorter] == sorted(brevity for brevity, _ in shorter) and shorter[0][0] == 0 and shorter[-1][0] == len(IN_SHORT) - 1
    assert shorter[-1][1] < 0.6 * shorter[0][1]


def test_a_server_that_does_not_say_what_it_holds_is_told_less_each_time_it_refuses() -> None:
    with Endpoint(waits_only, kind="hearth", tells=False, window=5200) as server:
        table = Table(server, context_limit=60000)
        table.play()
        assert server.answers[0] == 400 and server.answers[-1] == 200 and table.player._brevity > 0 and table.player.gone is None
        assert "AUTOPILOT" not in table.log.getvalue()


def test_a_tool_in_short_is_the_same_tool() -> None:
    with Endpoint(waits_only) as server:
        table = Table(server, staff=True)
        for tool in table.player._make_tools():
            short = in_short(tool)
            assert short.name == tool.name and short.function == tool.function and type(short) is type(tool)
            assert set(short.schema["properties"]) == set(tool.schema["properties"]) and len(str(short.schema)) <= len(str(tool.schema)) and len(short.description) <= len(tool.description)
            assert [part.get("enum") for part in short.schema["properties"].values()] == [part.get("enum") for part in tool.schema["properties"].values()]


def test_a_server_that_forgets_the_beginning_gets_a_new_conversation() -> None:
    with Endpoint(lambda body, number: say("", call("situation", full=True), call("wait")), kind="old ollama", window=7000) as server:
        table = Table(server, context_limit=60000, until=9000.0)
        table.play()
        assert "has dropped the beginning of the conversation" in table.log.getvalue() and "the server had dropped its beginning" in table.log.getvalue()


def test_with_a_window_too_small_for_all_tools_a_commander_takes_over() -> None:
    with Endpoint(obey, window=4096) as server:
        table = Table(server, hands_over=True)
        status = table.play()
        assert status.phase == "playing" and table.player.too_small and not table.game.given("attack")
        commander = Commander(table.cockpit, table.player.model, Budget(), Journal(None, "test", echo=table.log), Settings(name="Qwen", eyes_every=0))
        commander.tools = {tool.name: tool for tool in commander._make_tools()}
        commander._take_turn()
        assert server.answers[-1] == 200 and commander.note


def test_a_slow_model_gets_more_time_while_the_match_waits_for_it() -> None:
    """It used to be asked again only after the match had run on for minutes without it, and to start from the beginning."""
    def script(body: dict[str, Any], number: int) -> Any:
        time.sleep(0.5 if number < 1 else 0.0)
        return say("", call("wait"))

    with Endpoint(script) as server:
        table = Table(server, turn_timeout=0.2, think_speed=0, until=1950.0)
        began = table.game.time
        table.player._make_tools()
        table.player.tools = {tool.name: tool for tool in table.player._make_tools()}
        table.player._take_turn()
        assert len(server.requests) == 2 and table.player._patience == pytest.approx(0.6)
        assert table.player.away_until is None and table.game.time == began and "AUTOPILOT" not in table.log.getvalue()


def test_a_server_that_is_being_restarted_costs_no_game_time(monkeypatch: pytest.MonkeyPatch) -> None:
    """In the first real match the engine was killed for lack of memory and was back after 20 seconds. The war went on for 20 minutes without the model."""
    with Endpoint(lambda body, number: refuse(503, "Loading model") if 0 < number < 4 else say("", call("wait"))) as server:
        monkeypatch.setattr(brain, "KNOCK", 0.01)
        table = Table(server, think_speed=0, until=2300.0)
        table.play()
        log = table.log.getvalue()
        assert "AUTOPILOT" not in log and log.count("we wait for the server") == 1 and len(server.requests) > 4
        assert len({request["messages"][-1]["content"] for request in server.requests[1:5]}) == 1, "the same report, not a second of the match was lost"


def test_a_server_that_does_not_come_back_is_given_up_for_a_while(monkeypatch: pytest.MonkeyPatch) -> None:
    with Endpoint(lambda body, number: refuse(503, "Loading model") if number < 8 else say("", call("wait"))) as server:
        monkeypatch.setattr(brain, "KNOCK", 0.01)
        table = Table(server, think_speed=0, until=2300.0, server_patience=0.035)
        table.play()
        log = table.log.getvalue()
        assert log.count("we wait for the server") == 1 and log.count("The autopilot plays, the model is asked again") == 4, "four looks and the first request, then three more"
        assert "The model is back and plays again." in log


def test_a_model_that_only_talks_is_reminded_and_then_replaced() -> None:
    with Endpoint(lambda body, number: say("I will place my silos near the largest cities and wait.")) as server:
        table = Table(server, until=2300.0)
        table.play()
        assert table.said(1) == REMINDER and table.said(3) == REMINDER
        assert "The model only talks and calls no tool" in table.log.getvalue() and table.cockpit.mode == "full"


def test_a_model_that_comes_back_to_the_tools_gets_the_seat_back() -> None:
    with Endpoint(lambda body, number: say("Hm.") if number < 4 else say("", call("wait"))) as server:
        table = Table(server, until=2500.0)
        table.play()
        assert table.cockpit.mode == "reflexes"


def test_one_that_has_called_a_tool_may_end_its_turn_with_words() -> None:
    with Endpoint(lambda body, number: say("", call("situation")) if number % 2 == 0 else say("Nothing to do.")) as server:
        table = Table(server, until=2100.0)
        table.play()
        assert all(REMINDER not in str(message["content"]) for request in server.requests for message in request["messages"])


def test_the_plan_survives_when_the_first_message_of_a_conversation_is_lost() -> None:
    def script(body: dict[str, Any], number: int) -> Any:
        if number == 0:
            return say("", call("plan", text="Blue first, then Red."), call("wait"))
        return refuse(503, "Loading model") if number == 1 else say("", call("wait"))

    with Endpoint(script) as server:
        table = Table(server, context_limit=1, until=2600.0)
        table.play()
        assert server.answers[1] == 503 and "Blue first, then Red." in table.said(2)


@pytest.mark.parametrize("error", [RequestTimeout("The game did not answer status within 10 seconds."), ConnectionLost("The game closed the connection.")])
def test_a_game_client_that_stalls_does_not_end_the_match(error: Exception) -> None:
    """As host we would end it for everybody."""
    with Endpoint(lambda body, number: say("", call("wait"))) as server:
        table = Table(server, until=2300.0)
        stalls = iter([True, True, False])
        wait = table.game.wait

        def stumble(*arguments: Any, **options: Any) -> Any:
            if table.game.time > 2000 and next(stalls, False):
                raise error
            return wait(*arguments, **options)

        table.game.wait = stumble                                       # type: ignore[method-assign]
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr("defcon_ai.player.brain.time.sleep", lambda _: None)
            assert table.play().phase == "finished"
        assert "The game client does not answer" in table.log.getvalue()


def test_two_short_stalls_are_not_one_long_one() -> None:
    """The game was there in between, so the second one starts to count from the beginning."""
    with Endpoint(lambda body, number: say("", call("wait", seconds=900))) as server:
        table = Table(server, until=2900.0, game_patience=0.1)
        calls, wait = 0, table.game.wait

        def stumble(*arguments: Any, **options: Any) -> Any:
            nonlocal calls
            calls += 1
            if calls in (3, 14):
                raise RequestTimeout("The game did not answer wait within 40 seconds.")
            time.sleep(0.02)
            return wait(*arguments, **options)

        table.game.wait = stumble                                       # type: ignore[method-assign]
        assert table.play().phase == "finished"
        assert calls > 14 and table.log.getvalue().count("The game client does not answer") == 2


def test_a_game_client_that_is_gone_for_good_is_given_up() -> None:
    with Endpoint(lambda body, number: say("", call("wait"))) as server:
        table = Table(server, game_patience=0.0)
        table.game.wait = lambda *_, **__: (_ for _ in ()).throw(ConnectionLost("The game closed the connection."))      # type: ignore[method-assign, assignment]
        with pytest.raises(ConnectionLost), pytest.MonkeyPatch.context() as patch:
            patch.setattr("defcon_ai.player.brain.time.sleep", lambda _: None)
            table.play()


def test_a_host_who_leaves_is_told_as_such() -> None:
    with Endpoint(lambda body, number: say("", call("wait"))) as server:
        table = Table(server)
        table.until = 1e9
        wait = table.game.wait

        def leave(*arguments: Any, **options: Any) -> Any:
            table.game.phase = "idle" if table.game.time > 2000 else "playing"
            return wait(*arguments, **options)

        table.game.wait = leave                                         # type: ignore[method-assign]
        assert table.play().phase == "idle"
        assert "END The match is over for us, but not finished" in table.log.getvalue()


# ---------------------------------------------------------------------------------------------------------------------
# Into the match and out of it


class Lobby:
    """A cockpit whose game is a lobby. Guests come when the test lets them."""

    def __init__(self, phase: str = "idle") -> None:
        self.phase, self.done, self.guests, self.ready = phase, [], [], False       # type: ignore[var-annotated]
        self.spectators: list[str] = []
        self.seats: int | None = None
        self.client = self
        self.on_look: Callable[[], None] = lambda: None

    def connect(self) -> "Lobby":
        return self

    def status(self) -> Status:
        self.on_look()
        if self.phase == "lobby" and self.ready and all(seat.ready for seat in self.guests):
            self.phase = "playing"
        return Status(phase=self.phase, team=0, teams=[Seat(id=0, kind="me", name="Qwen", ready=self.ready), *self.guests], spectators=self.spectators)

    def host(self, *_: Any, max_teams: int | None = None, **__: Any) -> tuple[Status, int]:
        self.done.append("host")
        self.phase, self.seats = "lobby", max_teams
        return self.status(), 5010

    def take_seat(self, *_: Any, ready: bool = True, **__: Any) -> list[str]:
        if ready:
            self.set_ready()
        return []

    def set_ready(self, on: bool = True) -> None:
        self.done.append("ready")
        self.ready = on

    def watch(self) -> None:
        self.done.append("watch")

    def leave(self) -> None:
        self.done.append("leave")

    def close(self) -> None:
        self.done.append("close")


@pytest.fixture
def lobby(monkeypatch: pytest.MonkeyPatch) -> Lobby:
    place = Lobby()
    place.__dict__["ready_order"] = place.set_ready
    monkeypatch.setattr(program, "Cockpit", lambda *_, **__: place)
    monkeypatch.setattr(program.time, "sleep", lambda _: None)
    return place


def test_a_match_that_was_running_before_is_neither_hosted_over_nor_left(lobby: Lobby, capsys: pytest.CaptureFixture[str]) -> None:
    lobby.phase = "playing"
    assert program.main(["--autopilot", "--host", "--ai", "2", "--no-log"]) == 2
    assert "leave" not in lobby.done and "host" not in lobby.done and "close" in lobby.done
    assert "leave out --host" in capsys.readouterr().err


def words(*said: str) -> Any:
    return program.build_parser().parse_args(["--autopilot", *said])


def test_a_host_without_opponents_waits_for_somebody(lobby: Lobby) -> None:
    """Saying ready at once would start a match against nobody."""
    looks = 0

    def look() -> None:
        nonlocal looks
        looks += 1
        if looks == 3:
            lobby.guests = [Seat(id=1, kind="human", name="Anna", ready=False)]
        if looks == 5:
            assert not lobby.ready, "she is here, but not ready"
            lobby.guests[0].ready = True

    said: list[str] = []
    lobby.on_look = look
    lobby.ready_seen = None                                             # type: ignore[attr-defined]
    type(lobby).ready_call = None                                       # type: ignore[attr-defined]
    client = _Client(lobby)
    lobby.client = client                                               # type: ignore[assignment]
    program.enter(lobby, words("--host"), said.append, entered := [])   # type: ignore[arg-type]
    assert entered == ["hosted"]
    assert program.take_seat(lobby, words("--host"), "Qwen", said.append).phase == "playing"        # type: ignore[arg-type]
    assert looks >= 5 and any("Waiting in the lobby for 1 other person, 0 ready so far" in text for text in said)


class _Client:
    """What `take_seat` sees of the game: status, and the word ready."""

    def __init__(self, place: Lobby) -> None:
        self.place = place

    def status(self) -> Status:
        return self.place.status()

    def ready(self, on: bool = True) -> None:
        self.place.set_ready(on)


@pytest.mark.parametrize("said, waits", [(["--host", "--ai", "2"], False), (["--host", "--wait-for", "0"], False), (["--host", "--ai", "2", "--wait-for", "1"], True), (["--host"], True)])
def test_who_is_waited_for(lobby: Lobby, said: list[str], waits: bool) -> None:
    lobby.client = _Client(lobby)                                       # type: ignore[assignment]
    lobby.phase = "lobby"
    looks = 0

    def look() -> None:
        nonlocal looks
        looks += 1
        if looks == 4:
            lobby.guests = [Seat(id=1, kind="human", name="Anna", ready=True)]

    lobby.on_look = look
    program.take_seat(lobby, words(*said), "Qwen", lambda _: None)      # type: ignore[arg-type]
    assert (looks >= 4) == waits


def test_a_spectator_is_somebody_to_wait_for(lobby: Lobby) -> None:
    lobby.client = _Client(lobby)                                       # type: ignore[assignment]
    lobby.phase = "lobby"
    looks = 0

    def look() -> None:
        nonlocal looks
        looks += 1
        if looks == 3:
            assert not lobby.ready
            lobby.spectators = ["Album"]

    lobby.on_look = look
    program.take_seat(lobby, words("--host", "--ai", "5", "--wait-for", "1"), "Qwen", lambda _: None)      # type: ignore[arg-type]
    assert looks >= 3


@pytest.mark.parametrize("said, seats", [(["--ai", "2"], None), (["--ai", "5"], 6), (["--ai", "5", "--wait-for", "1"], 6), (["--ai", "2", "--wait-for", "1"], 4), (["--ai", "5", "--option", "MaxTeams=6"], None)])
def test_there_is_a_seat_for_everybody(lobby: Lobby, said: list[str], seats: int | None) -> None:
    """The game makes room for three. With five computer players the fourth one was refused."""
    program.enter(lobby, words("--host", *said), lambda _: None, [])    # type: ignore[arg-type]
    assert lobby.seats == seats


def test_standing_orders_of_the_command_line_are_checked_before_the_match() -> None:
    assert program.orders_of(words("--order", "release=hold", "--order", "dead_hand=Armed", "--order", "first=t1, c31")) == {"release": "hold", "dead_hand": "armed", "first": ["t1", "c31"]}
    assert program.orders_of(words()) == {}
    for wrong in ("release", "release=tomorrow", "mood=grim"):
        with pytest.raises(program.Misuse):
            program.orders_of(words("--order", wrong))


def test_the_picture_size_of_the_command_line() -> None:
    assert program.picture_of(words("--picture", "1092x546")) == (1092, 546) and program.picture_of(words()) is None
    for wrong in ("1092", "large", "10x10", "9000x9000"):
        with pytest.raises(program.Misuse):
            program.picture_of(words("--picture", wrong))


def test_what_the_staff_did_is_told_with_its_own_time() -> None:
    """While a slow model thinks, minutes go by. What happened then used to get the time at which the answer came."""
    game, log = SmallGame(time=2500.0), io.StringIO()
    cockpit = seat(game)
    cockpit.notes.append((2222.0, "DEAD HAND: nothing heard from the commander for 5 minutes"))
    player = Player(cockpit, None, Budget(), Journal(None, "test", echo=log), Settings(name="Qwen"))
    player._gather()
    assert "[00:37:02 D1]" in log.getvalue() and not cockpit.notes and player._meanwhile


@pytest.mark.parametrize("event, data, wakes", [
    ("lost", {"type": "fighter", "id": 5}, False), ("lost", {"type": "nuke", "id": 6}, False), ("lost", {"type": "silo", "id": 1}, True), ("city_hit", {"team": 1, "id": 100066}, False),
    ("city_hit", {"team": 0, "id": 100001, "deaths": 4_000_000}, True), ("alliance", {"team": 1, "ally": True}, True), ("chat", {"from": None, "text": "Red has joined"}, False)])
def test_only_what_concerns_the_model_ends_its_pause(event: str, data: dict[str, Any], wakes: bool) -> None:
    """Every fighter and every missile that was lost used to cost a turn, and a new ally none (drift report of the contract agent)."""
    with Endpoint(lambda body, number: say("", call("wait", seconds=600))) as server:
        table = Table(server)
        player, game = table.player, table.game
        player._wish = (600.0, None)
        game.happen(event, **data)
        game.wait = lambda *_, **__: Waited(reason="event", time=game.time, last=1, events=game.happened[-1:]) if not waited.append(1) and len(waited) == 1 else table.wait()   # type: ignore[method-assign, func-returns-value]
        waited: list[int] = []
        table.cockpit.board.refresh()
        player._pause()
        assert (len(waited) == 1) == wakes


def test_files_that_cannot_be_read_or_written_are_told_in_a_sentence_and_before_there_is_a_match(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(program, "Cockpit", lambda *_, **__: pytest.fail("there is no reason to touch a game yet"))
    recording, other = tmp_path / "match.dcrec", tmp_path / "notes.jsonl"
    recording.write_bytes(bytes(range(256)))
    other.write_text('{"kind": "shopping"}\n', encoding="utf-8")
    for command, code, told in [
        (["--replay", str(tmp_path / "gone.jsonl")], 1, "gone.jsonl: No such file"), (["--replay", str(recording)], 1, "match.dcrec: it is no text file"),
        (["--host", "--provider", "replay", "--transcript", str(tmp_path / "gone.jsonl")], 2, "I cannot read the transcript"),
        (["--host", "--provider", "replay", "--transcript", str(recording)], 2, "The transcripts of this program end in .jsonl"),
        (["--host", "--autopilot", "--log", str(other)], 2, "Name another folder with --log, or write none with --no-log."),
    ]:
        assert program.main(command) == code and told in capsys.readouterr().err


def test_a_key_that_a_server_repeats_is_not_shown(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """The one at home lists its models for everybody, and refuses only when it is asked something."""
    monkeypatch.setenv("MY_OWN_SECRET", "open-sesame-4711")
    with Endpoint(lambda body, number: refuse(401, "Incorrect API key provided: open-sesame-4711.")) as server:
        assert program.main(["--host", "--provider", "openai", "--base-url", server.url, "--model", "local", "--key-env", "MY_OWN_SECRET"]) in (1, 2)
    told = capsys.readouterr().err
    assert "Incorrect API key provided" in told and "open-sesame" not in told


def test_who_is_told_to_end_ends(monkeypatch: pytest.MonkeyPatch) -> None:
    """Whoever catches every exception so that the match goes on after a mistake must not catch this one. And `nohup` means that a closed terminal is no reason."""
    assert not issubclass(program.Stopped, Exception)
    if hasattr(signal, "SIGHUP"):
        before = {name: signal.getsignal(name) for name in (signal.SIGHUP, signal.SIGTERM)}
        try:
            signal.signal(signal.SIGHUP, signal.SIG_IGN)
            program._heed_signals()
            assert signal.getsignal(signal.SIGHUP) is signal.SIG_IGN and callable(signal.getsignal(signal.SIGTERM))
        finally:
            for name, handler in before.items():
                signal.signal(name, handler)


def test_the_answers_of_a_commander_are_played_again_as_orders(tmp_path: Path) -> None:
    transcript = tmp_path / "match.jsonl"
    transcript.write_text("\n".join(json.dumps(record) for record in (
        {"kind": "start", "profile": "commander"}, {"kind": "reply", "text": '{"why": "Blue is large.", "note": "", "first": ["t2"]}'})), encoding="utf-8")
    model = Replay(transcript)
    assert program.profile_of("auto", model) == ("commander", "") and "the orders of a commander" in str(model.check())       # type: ignore[arg-type]
    game = SmallGame()
    cockpit = seat(game)
    cockpit._autopilot, cockpit._reflexes = Autopilot(cockpit.toolbox), Reflexes(cockpit.toolbox)
    player = Commander(cockpit, model, Budget(), Journal(None, "test", echo=io.StringIO()), Settings(name="Again", eyes_every=0))
    player.tools = {tool.name: tool for tool in player._make_tools()}
    player._take_turn()
    assert cockpit.autopilot.doctrine.first == ["t2"]


def test_the_story_of_a_match_fits_into_any_code_page(tmp_path: Path) -> None:
    transcript = tmp_path / "match.jsonl"
    transcript.write_text(json.dumps({"t": 0, "time": 10, "defcon": 5, "kind": "reply", "text": "Привет \u2192 \U0001f680"}) + "\n", encoding="utf-8")
    run = subprocess.run([sys.executable, "-m", "defcon_ai.player.main", "--replay", str(transcript)], capture_output=True, env={**os.environ, "PYTHONIOENCODING": "cp1252"}, timeout=60)
    assert run.returncode == 0 and "SAYS Привет \u2192 \U0001f680" in run.stdout.decode("utf-8"), run.stderr.decode()


@pytest.mark.skipif(os.name == "nt", reason="Windows ends a process without asking")
@pytest.mark.parametrize("name", ["SIGTERM", "SIGHUP"])           # By their names: Windows does not have the second one, and would stop at this line
def test_being_told_to_end_leaves_the_match(name: str, tmp_path: Path) -> None:
    """Otherwise the game client goes on at full speed with nobody at the controls."""
    script = tmp_path / "run.py"
    script.write_text(f'''
import signal, sys, time
signal.signal(signal.{name}, signal.SIG_DFL)          # Who runs these tests with nohup ignores the one, and the player would do so too
sys.path.insert(0, {str(Path(__file__).parents[1])!r})
from unit.test_local_player import Lobby
from defcon_ai.player import main as program
place = Lobby()
def host(*_, **__):
    place.phase = "lobby"
    return place.status(), 5010
place.host, place.leave = host, lambda: print("left", flush=True)
place.on_look = lambda: print("looking", flush=True)
program.Cockpit = lambda *_, **__: place
sys.exit(program.main(["--autopilot", "--host", "--no-log"]))
''', encoding="utf-8")
    # With the usual signals: who runs the tests with `nohup` hands down that a closed terminal is no reason to end, and the program heeds that
    process = subprocess.Popen([sys.executable, str(script)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, preexec_fn=lambda: signal.signal(getattr(signal, name), signal.SIG_DFL))
    timer = threading.Timer(30, process.kill)
    timer.start()
    assert process.stdout
    for _ in range(4):
        assert "looking" in process.stdout.readline()
    process.send_signal(getattr(signal, name))
    out, err = process.communicate()
    timer.cancel()
    assert "left" in out and process.returncode == 143 and "leaving the match" in err
