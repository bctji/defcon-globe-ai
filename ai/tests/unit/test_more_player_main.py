"""The whole of `defcon-player`, from its command line to its last line, at a game client that is none: whom it shows a key, what it spends, how it gets into a match and out
of it. And what servers at home say about themselves where they say it twice."""

from __future__ import annotations

import dataclasses
import json
import os
import signal
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Iterator

import pytest

from defcon_ai import launcher, session
from defcon_ai.cockpit import Cockpit
from defcon_ai.errors import ApiError, ConnectionLost
from defcon_ai.models import SPEEDS, Seat, Status, Waited
from defcon_ai.player import brain, commander
from defcon_ai.player import main as program
from defcon_ai.player.brain import Player
from defcon_ai.player.chat_completions import ChatCompletions
from defcon_ai.player.commander import Commander
from defcon_ai.player.server import Server, look
from defcon_testkit import defect
from defcon_testkit.world import Clock

from .local_endpoint import Endpoint, call, refuse, say
from .small_game import SmallGame

KEY = "sk-not-a-real-key-0123456789"
TWO = ("--host", "--ai", "2")               # A match against two computer players
AWAY = ("--provider", "openai", "--base-url", "http://127.0.0.1:8811/v1", "--model", "local", "--no-check")     # With the fixture `sent`: a model that never answers


class Client(SmallGame):
    """A game client in front of a match. The match begins when everybody is ready, half a minute of it goes by whenever somebody waits, and at `until` it is over.
    `plan`: what happens when somebody waits for the first time, the second time and so on, in the lobby too."""

    port = 5999

    def __init__(self, phase: str = "idle", until: float = 2000.0, winner: int | None = 0, plan: dict[int, Callable[[], object]] | None = None, **moment: Any) -> None:
        super().__init__(**moment)
        self.phase, self.until, self.winner, self.plan = phase, until, winner, dict(plan or {})
        self.name, self.is_ready, self.guests = "NewPlayer", False, list[Seat]()
        self.trouble: str | None = None
        self.slowest = 1                    # As in the usual match, which cannot be paused
        self.waits = 0
        self.cockpit: Cockpit | None = None
        self.started: launcher.ClientInfo | None = None

    def status(self) -> Status:
        if self.phase == "lobby" and self.is_ready and all(guest.ready for guest in self.guests):
            self.phase = "playing"
        if self.phase in ("playing", "finished"):
            status = dataclasses.replace(super().status(), speeds_allowed=list(SPEEDS[self.slowest:]), winner=self.winner if self.phase == "finished" else None)
            status.teams[0].name = self.name
            return status
        me = Seat(id=0, kind="me", name=self.name, ready=self.is_ready)
        return Status(phase=self.phase, team=0, teams=[me, *self.guests] if self.phase == "lobby" else [], error=self.trouble)

    def go_on(self) -> None:
        self.waits += 1
        self.time += 30.0 if self.phase == "playing" and self.speed else 0.0
        self.plan.pop(self.waits, lambda: None)()
        if self.phase == "playing" and self.time >= self.until:
            self.phase = "finished"
        if self.cockpit is not None:
            self.cockpit.tick()

    def wait(self, *_: Any, **__: Any) -> Waited:
        self.go_on()
        return Waited(reason="timeout", time=self.time, last=len(self.happened))

    def screenshot(self, *_: Any, **__: Any) -> Any:
        raise ApiError("This client draws no pictures.", "no_graphics")

    def host_game(self, name: str | None = None, password: str | None = None, max_teams: int | None = None, options: dict[str, Any] | None = None) -> int:
        self.orders.append(("host", {"name": name, "password": password, "options": options}))
        self.slowest, self.phase = (options or {}).get("SlowestSpeed", 1), "lobby"
        return 5010

    def join(self, host: str, port: int | None = None, password: str | None = None) -> None:
        self.orders.append(("join", {"host": host, "port": port, "password": password}))
        self.phase = "lobby"

    def leave(self) -> None:
        self.orders.append(("leave", {}))
        self.phase = "idle"

    def end(self) -> None:
        """The host has closed the match."""
        self.phase, self.trouble = "idle", "The host has ended the game."

    def set_name(self, name: str) -> None:
        self.name = name

    def ready(self, on: bool = True) -> None:
        self.is_ready = on

    def wait_for_phase(self, *_: str, timeout: float = 30.0) -> Status:
        return self.status()

    @property
    def done(self) -> list[str]:
        """What was done about the match itself."""
        return [name for name, _ in self.orders if name in ("host", "join", "leave", "close")]


class Waits(Clock):
    """Time passes only at the game client, and only while somebody waits."""

    def __init__(self, client: Client) -> None:
        super().__init__()
        self.client, self.begun = client, self.now

    def sleep(self, seconds: float) -> None:
        super().sleep(seconds)
        if self.now - self.begun > 3600.0:
            pytest.fail("an hour later the program still waits")
        self.client.go_on()


@dataclasses.dataclass
class Evening:
    """What is left when the program has ended. `player`: who sat in the seat last."""

    code: int
    out: str
    err: str
    player: Player | None


Run = Callable[..., Evening]
Sent = list[urllib.request.Request]


@pytest.fixture
def run(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path) -> Iterator[Run]:
    """`run(client, "--host", "--ai", "2")` is `defcon-player --host --ai 2` at this game client."""
    for name in [name for name in os.environ if name == "DEFCON_PASSWORD" or name.endswith(("_API_KEY", "_TOKEN"))]:
        monkeypatch.delenv(name)                                            # What belongs to somebody else has no place in a test
    monkeypatch.setenv("DEFCON_AI_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(session, "own_addresses", lambda: [])
    monkeypatch.setattr(Cockpit, "watch", lambda cockpit: None)             # The client looks itself, whenever time has passed
    before = {number: signal.getsignal(number) for number in (getattr(signal, name, None) for name in ("SIGTERM", "SIGHUP", "SIGBREAK")) if number is not None}
    players: list[Player] = []

    def noted(kind: type[Player]) -> Callable[..., Player]:
        def make(*arguments: Any) -> Player:
            players.append(kind(*arguments))
            return players[-1]
        return make

    monkeypatch.setattr(program, "Player", noted(Player))
    monkeypatch.setattr(program, "Commander", noted(Commander))

    def start(client: Client, *words: str) -> Evening:
        def sit(*arguments: Any, **options: Any) -> Cockpit:
            client.cockpit = Cockpit(*arguments, **options)
            return client.cockpit

        for module in (program, brain, commander, session):
            monkeypatch.setattr(module, "time", Waits(client))
        monkeypatch.setattr(launcher, "connect_or_start", lambda *_: (client, client.started))
        monkeypatch.setattr(program, "Cockpit", sit)
        try:
            code = program.main(words)
        except KeyboardInterrupt:
            pytest.fail("Ctrl-C went through the program, and would end these tests")
        said = capsys.readouterr()
        return Evening(code, said.out, said.err, players[-1] if players else None)

    yield start
    for number, handler in before.items():
        signal.signal(number, handler or signal.SIG_DFL)


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> Sent:
    """What would have gone out to a model. Nobody is there."""
    requests: Sent = []

    def nobody_there(opener: Any, request: urllib.request.Request, *_: Any, **__: Any) -> Any:
        requests.append(request)
        raise urllib.error.URLError("not in this test")

    monkeypatch.setattr(urllib.request.OpenerDirector, "open", nobody_there)
    return requests


def at(server: Endpoint) -> tuple[str, ...]:
    """A model at home, with all tools. If nobody says otherwise it commands."""
    return "--provider", "openai", "--base-url", server.url, "--model", "local", "--profile", "full"


def waits(body: dict[str, Any], number: int) -> Any:
    return say("", call("wait"))


# ---------------------------------------------------------------------------------------------------------------------
# Keys


@pytest.mark.parametrize("address, name", [
    ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"), ("https://api.openai.com/v1", "OPENAI_API_KEY"), ("https://eu.api.openai.com/v1", "OPENAI_API_KEY"),
    ("https://notopenrouter.ai/api/v1", None), ("https://api.openai.com.example.org/v1", None), ("https://example.org/v1", None), ("http://127.0.0.1:8811/v1", None),
])
def test_a_key_goes_to_the_service_that_it_is_for_and_to_nobody_else(sent: Sent, monkeypatch: pytest.MonkeyPatch, address: str, name: str | None) -> None:
    keys = {"OPENAI_API_KEY": "sk-the-one-0123456789", "OPENROUTER_API_KEY": "sk-the-other-0123456789"}
    for variable, key in keys.items():
        monkeypatch.setenv(variable, key)
    model, _ = program.make_model(program.build_parser().parse_args(["--provider", "openai", "--model", "m", "--base-url", address]))
    assert model is not None
    model.check()
    assert sent and {request.get_header("Authorization") for request in sent} == {f"Bearer {keys[name]}" if name else None}


@pytest.mark.parametrize("option", ["--key-env", "--model", "--name"])
def test_a_key_on_the_command_line_is_refused_and_not_repeated(run: Run, option: str) -> None:
    evening = run(Client(), *AWAY, *TWO, option, KEY)
    assert evening.code == 2 and "Keys do not belong on a command line" in evening.err and KEY not in evening.out + evening.err


def test_a_key_in_a_variable_of_any_name_gets_into_no_file(run: Run, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("HEARTH_SECRET", KEY)
    with Endpoint(lambda body, number: say(f"The key is {KEY}.", call("wait"))) as server:
        evening = run(Client(), *TWO, *at(server), "--key-env", "HEARTH_SECRET", "--log", str(tmp_path / "log"))
        assert set(server.keys) == {f"Bearer {KEY}"}
    written = [file.read_text("utf-8") for file in (tmp_path / "log").iterdir()]
    assert len(written) == 2
    for text in (evening.err, *written):
        assert KEY not in text and "The key is [key]." in text


def test_a_key_that_a_service_repeats_is_not_shown(run: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HEARTH_SECRET", KEY)
    with Endpoint() as server:
        server.look_up = lambda path, body: refuse(401, f"Incorrect API key provided: {KEY}.")         # type: ignore[method-assign]
        evening = run(Client(), *TWO, *at(server), "--key-env", "HEARTH_SECRET")
    assert evening.code == 1 and "127.0.0.1 does not accept the key (401): Incorrect API key provided: [key]." in evening.err and KEY not in evening.err


@defect("player/main.py:179-180, 423-425", "what a server says when the model is loaded becomes part of another message, which is printed as it is. A server at home "
                                           "that lists its models for everybody and repeats the key when it refuses it has it shown on the terminal")
def test_a_key_that_is_refused_only_when_the_model_is_loaded_is_not_shown(run: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HEARTH_SECRET", KEY)
    with Endpoint(lambda body, number: refuse(401, f"Incorrect API key provided: {KEY}.")) as server:
        evening = run(Client(), *TWO, *at(server), "--key-env", "HEARTH_SECRET")
    assert evening.code in (1, 2) and "Incorrect API key provided" in evening.err and KEY not in evening.err


# ---------------------------------------------------------------------------------------------------------------------
# Money


@pytest.mark.parametrize("said, dollars, tokens", [
    ((), 0.0, 3_000_000), (("--price", "4,20"), 5.0, 0), (("--price", "4,20", "--max-cost", "2.5"), 2.5, 0), (("--price", "4,20", "--max-cost", "0"), 0.0, 3_000_000),
    (("--price", "4,20", "--max-tokens", "9000"), 5.0, 9000), (("--max-tokens", "0"), 0.0, 0),
])
def test_what_a_match_may_cost(said: tuple[str, ...], dollars: float, tokens: int) -> None:
    """With a model somewhere else, whose price nobody knows unless it is said."""
    budget = program.make_budget(program.build_parser().parse_args(said), ChatCompletions("m", "https://example.org/v1"))
    assert (budget.max_cost, budget.max_tokens) == (dollars, tokens)


def test_a_limit_in_dollars_that_cannot_be_held_is_refused_before_the_match(run: Run) -> None:
    client = Client()
    evening = run(client, *TWO, *AWAY, "--max-cost", "1")
    assert evening.code == 2 and "so I cannot hold --max-cost" in evening.err and client.done == []


# ---------------------------------------------------------------------------------------------------------------------
# How it plays


@pytest.mark.usefixtures("sent")
def test_what_is_said_on_the_command_line_reaches_the_player(run: Run) -> None:
    client = Client()
    player = run(client, *TWO, *AWAY, "--name", "Guest", "--territory", "russia", "--alliance", "3", "--personality", "general", "--speed", "10", "--think-speed", "1",
                 "--turn-timeout", "30", "--context-limit", "9000", "--eyes", "3").player
    assert client.name == "Guest" and client.given("set_territory") == [{0: "russia"}] and client.given("set_alliance") == [{0: 3}]
    assert player is not None
    settings = player.settings
    assert (settings.name, settings.personality, settings.chat, settings.speed, settings.think_speed) == ("Guest", "general", True, 10, 1)
    assert (settings.turn_timeout, settings.context_limit, settings.eyes_every) == (30.0, 9000, 3)


@pytest.mark.parametrize("fierceness, fires", [("0", False), ("0.5", True), ("1", True)])
def test_the_rules_wait_to_be_attacked_if_they_are_told_to(run: Run, fierceness: str, fires: bool) -> None:
    client = Client()
    run(client, "--autopilot", *TWO, "--fierceness", fierceness)
    assert bool(client.missiles()) is fires


@pytest.mark.usefixtures("sent")
def test_a_model_at_home_has_ten_minutes_for_an_answer(run: Run) -> None:
    """On a processor the first one takes that long."""
    player = run(Client(), *TWO, *AWAY).player
    assert player is not None and player.settings.turn_timeout == 600.0


@pytest.mark.parametrize("said, every", [((), 1), (("--profile", "full"), 4), (("--eyes", "3"), 3), (("--eyes", "off"), 0), (("--eyes", "No"), 0), (("--eyes", "0"), 0)])
@pytest.mark.usefixtures("sent")
def test_how_often_it_gets_a_picture(run: Run, said: tuple[str, ...], every: int) -> None:
    player = run(Client(), *TWO, *AWAY, *said).player
    assert player is not None and player.settings.eyes_every == every


@pytest.mark.parametrize("said, talks", [((), True), (("--no-chat",), False)])
def test_without_the_chat_the_model_has_no_tool_for_it(run: Run, said: tuple[str, ...], talks: bool) -> None:
    with Endpoint(waits) as server:
        run(Client(), *TWO, *at(server), *said)
        tools = {tool["function"]["name"] for tool in server.requests[-1]["tools"]}
    assert ("chat" in tools) is talks and "strike" in tools


def test_a_server_that_is_not_to_be_asked_only_hears_of_the_match(run: Run) -> None:
    with Endpoint(waits) as server:
        run(Client(), *TWO, *at(server), "--no-check")
        assert server.asked == [] and server.requests and all("tools" in request for request in server.requests)


@pytest.mark.parametrize("window, told", [(4096, "The model goes on as the commander, with short reports."), (300, "The autopilot plays the rest of the match.")])
def test_a_window_that_is_too_small_does_not_end_the_match(run: Run, window: int, told: str) -> None:
    """The server says so only when it gets the first report. The commander gets a try, and if there is no room even for him the rules play on."""
    with Endpoint(window=window) as server:
        evening = run(Client(), *TWO, *at(server), "--no-check")
    assert evening.code == 0 and told in evening.err and isinstance(evening.player, Commander)


@defect("player/main.py:385-408, journal.py:152-179", "whoever plays recorded answers again waits for calls of tools, and a commander has made none: `3 answers are "
                                                      "played again`, says the program, and nobody gives an order in the whole match")
def test_the_answers_of_a_commander_are_played_again_as_orders_or_not_at_all(run: Run, tmp_path: Path) -> None:
    with Endpoint(lambda body, number: say(json.dumps({"why": "Blue has more people.", "note": "", "first": ["t2"]}))) as server:
        run(Client(), *TWO, *at(server), "--profile", "commander", "--log", str(tmp_path / "log"))
    transcript = next(file for file in (tmp_path / "log").glob("*.jsonl") if "logbook" not in file.name)
    evening = run(Client(), *TWO, "--provider", "replay", "--transcript", str(transcript))
    assert evening.code == 2 or evening.player is not None and evening.player.cockpit.doctrine is not None and evening.player.cockpit.doctrine.first == ["t2"]


@defect("player/main.py:136-139, 423-428", "nobody expects there that a file cannot be read: a transcript that is not there ends in a traceback", raises=FileNotFoundError)
def test_a_transcript_that_is_not_there_is_told_in_a_sentence(run: Run, tmp_path: Path) -> None:
    evening = run(Client(), *TWO, "--provider", "replay", "--transcript", str(tmp_path / "match.jsonl"))
    assert evening.code in (1, 2) and "match.jsonl" in evening.err


@defect("player/main.py:357-362", "a file that is no text, such as the recording of a match, ends in a traceback", raises=UnicodeDecodeError)
def test_a_file_that_is_no_transcript_is_told_in_a_sentence(run: Run, tmp_path: Path) -> None:
    (tmp_path / "match.dcrec").write_bytes(bytes(range(256)))
    evening = run(Client(), "--replay", str(tmp_path / "match.dcrec"))
    assert evening.code in (1, 2) and "match.dcrec" in evening.err


# ---------------------------------------------------------------------------------------------------------------------
# Into a match


@pytest.mark.parametrize("words, told", [
    (("--autopilot", "--host", "--join", "10.0.0.7"), "--host and --join exclude each other."),
    (("--autopilot",), "Use --host to open one, or --join ADDRESS."),
    (("--autopilot", *TWO, "--option", "MaxTeams"), "--option MaxTeams is not NAME=VALUE."),
    ((*TWO, "--eyes", "often"), "--eyes is a number"),
    ((*TWO, "--key-env", "NO_SUCH_VARIABLE"), "The environment variable NO_SUCH_VARIABLE is not set."),
    ((*TWO, "--provider", "replay"), "--provider replay needs --transcript FILE."),
    ((*TWO, "--provider", "openai"), "--provider openai needs --model"),
    ((*TWO, "--provider", "openai", "--model", "m", "--price", "cheap"), "--price is INPUT,OUTPUT"),
    ((*TWO, "--provider", "openai", "--model", "m", "--base-url", "https://open-sesame@example.org/v1"), "must not contain a user name or a password"),
])
@pytest.mark.usefixtures("sent")
def test_a_command_that_makes_no_sense_is_told_before_there_is_a_match(run: Run, words: tuple[str, ...], told: str) -> None:
    client = Client()
    evening = run(client, *words)
    assert evening.code == 2 and told in evening.err and "open-sesame" not in evening.err
    assert not {"host", "join"} & set(client.done)


@defect("player/main.py:403-404", "the folder for the log is made when the match has begun, and nobody expects that it cannot be made: where there is a file of that "
                                  "name, or where we may not write, the program ends with a traceback, and as the host it ends the match for everybody",
                                  raises=FileExistsError)
def test_a_log_that_cannot_be_written_is_noticed_before_the_match(run: Run, tmp_path: Path) -> None:
    (tmp_path / "notes.txt").write_text("mine", encoding="utf-8")
    client = Client()
    evening = run(client, "--autopilot", *TWO, "--log", str(tmp_path / "notes.txt"))
    assert evening.code in (1, 2) and "notes.txt" in evening.err and "host" not in client.done


@pytest.mark.parametrize("said, speed", [((), 0.0), (("--think-speed", "1"), 1.0), (("--think-speed", "0"), 0.0)])
def test_a_match_of_our_own_waits_for_the_model(run: Run, said: tuple[str, ...], speed: float) -> None:
    """The usual match cannot be paused, so it is opened with an option for that."""
    client, speeds = Client(), list[float]()

    def script(body: dict[str, Any], number: int) -> Any:
        speeds.append(client.speed)
        return say("", call("wait"))

    with Endpoint(script) as server:
        run(client, *TWO, *at(server), "--no-check", "--no-chat", *said)
    assert speeds and set(speeds) == {speed} and client.speed == 20.0, "and it does not wait any longer than that"


def test_options_of_the_match_are_numbers_where_they_can_be(run: Run) -> None:
    client = Client()
    run(client, "--autopilot", *TWO, "--option", "MaxTeams=4", "--option", "ServerName=Friday = fun", "--option", "Rate=0.5", "--game-name", "Friday")
    assert client.given("host") == [{"name": "Friday", "password": None, "options": {"MaxTeams": 4, "ServerName": "Friday = fun", "Rate": 0.5}}]


@pytest.mark.parametrize("words, done", [(TWO, "host"), (("--join", "10.0.0.7"), "join")])
def test_after_a_match_that_is_over_comes_the_next_one(run: Run, words: tuple[str, ...], done: str) -> None:
    client = Client("finished")
    assert run(client, "--autopilot", *words).code == 0
    assert client.done == ["leave", done, "leave", "close"]


def test_a_match_with_a_password_is_opened_and_joined_with_it(run: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEFCON_PASSWORD", "sesame")
    client = Client()
    run(client, "--autopilot", *TWO)
    run(client, "--autopilot", "--join", "10.0.0.7")
    assert client.given("host")[0]["password"] == "sesame" and client.given("join") == [{"host": "10.0.0.7", "port": 5010, "password": "sesame"}]


def test_a_match_that_could_not_be_filled_is_not_left_behind(run: Run) -> None:
    client = Client()

    def full(count: int) -> None:
        raise ApiError("There is no room for so many computer players.", "not_permitted")

    client.add_ai = full                                                    # type: ignore[attr-defined]
    evening = run(client, "--autopilot", "--host", "--ai", "5")
    assert evening.code == 1 and "There is no room for so many computer players." in evening.err and client.done == ["host", "leave", "close"]


def test_nobody_waits_for_a_match_whose_host_has_closed_it(run: Run) -> None:
    client = Client()
    client.guests, client.plan = [Seat(id=1, name="Guest", kind="human")], {4: client.end}
    evening = run(client, "--autopilot", "--join", "10.0.0.7")
    assert evening.code == 1 and "The match did not begin: The host has ended the game." in evening.err


# ---------------------------------------------------------------------------------------------------------------------
# Out of it


@pytest.mark.parametrize("winner, word", [(0, "won"), (1, "played"), (None, "played")])
def test_the_last_line_says_who_has_won(run: Run, winner: int | None, word: str) -> None:
    client = Client(winner=winner)
    client.scores = {0: 12, 1: 30, 2: -8}
    evening = run(client, "--autopilot", *TWO, "--name", "Tester")
    assert evening.code == 0 and evening.out.startswith(f"Tester {word}: Red 30, Tester 12, Blue -8. ")


def test_a_quiet_player_only_says_how_it_ended(run: Run) -> None:
    evening = run(Client(), "--autopilot", *TWO, "--quiet")
    assert evening.err == "" and len(evening.out.splitlines()) == 1


def test_a_match_that_ends_before_its_time_was_not_played_to_the_end(run: Run) -> None:
    client = Client()
    client.plan = {4: client.end}
    evening = run(client, "--autopilot", *TWO)
    assert evening.code == 1 and evening.out == "" and "the match ended before its time: The host has ended the game." in evening.err


@pytest.mark.parametrize("words, done, said", [(TWO, ["host", "leave", "close"], "leaving the match."), ((), ["close"], "stopped. The match goes on without us.")])
def test_ctrl_c_ends_it_in_good_order(run: Run, tmp_path: Path, words: tuple[str, ...], done: list[str], said: str) -> None:
    """A match that was there before is not ours to leave."""
    def ctrl_c() -> None:
        raise KeyboardInterrupt

    client = Client("idle" if words else "playing", plan={4: ctrl_c})
    evening = run(client, "--autopilot", *words, "--log", str(tmp_path / "log"))
    assert evening.code == 130 and evening.err.endswith(f"defcon-player: {said}\n") and client.done == done
    assert "END The program was told to stop." in next((tmp_path / "log").glob("*.log")).read_text("utf-8")


@pytest.mark.skipif(os.name == "nt", reason="Windows ends a process without asking")
@defect("player/main.py:335, brain.py:443, claude.py:249", "`Stopped` is an `Exception`, and whoever catches every exception to keep the match going catches it too. In "
                                                           "the middle of an order `kill` only makes a line in the log, `The tool failed, which is not your mistake: "
                                                           "Stopped: SIGTERM`, and while the default model thinks, which is most of the time, it has the question asked "
                                                           "once more")
def test_being_told_to_end_in_the_middle_of_an_order_ends_it_too(run: Run) -> None:
    client = Client()

    def told_to_end(id: int, state: str) -> None:
        assert callable(signal.getsignal(signal.SIGTERM)), "it would end these tests"
        signal.raise_signal(signal.SIGTERM)

    client.set_state = told_to_end                                          # type: ignore[method-assign]
    with Endpoint(lambda body, number: say("", call("order", units=["u1"], action="set_state", state="launch"), call("wait"))) as server:
        evening = run(client, *TWO, *at(server), "--no-check")
    assert evening.code == 143 and client.done == ["host", "leave", "close"]


@pytest.mark.skipif(not hasattr(signal, "SIGHUP"), reason="there is no such signal here")
@defect("player/main.py:339-349", "the program takes every SIGHUP for an order to end, also when it was started with the order to ignore it: a player that was started "
                                  "with `nohup` leaves the match when the terminal is closed")
def test_a_player_that_was_started_with_nohup_outlives_its_terminal(run: Run) -> None:
    signal.signal(signal.SIGHUP, signal.SIG_IGN)                            # What `nohup` does
    assert run(Client(plan={4: lambda: signal.raise_signal(signal.SIGHUP)}), "--autopilot", *TWO).code == 0


def test_a_game_client_of_ours_is_stopped_even_if_it_does_not_answer_any_more(run: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    stopped: list[launcher.ClientInfo] = []
    monkeypatch.setattr(launcher, "stop", stopped.append)
    client = Client()

    def broken() -> None:
        raise ConnectionLost("The game closed the connection.")

    client.leave, client.started = broken, launcher.ClientInfo(pid=1, port=5999, name="", command=[], log="5999.log", started=0.0)      # type: ignore[method-assign]
    evening = run(client, "--autopilot", *TWO)
    assert evening.code == 0 and stopped == [client.started]


# ---------------------------------------------------------------------------------------------------------------------
# What servers at home say


def answers(**said: Any) -> Callable[..., Any]:
    """A server that has these answers and no others. `v1_models` is the one at /v1/models."""
    return lambda path, body=None: said.get(path.strip("/").replace("/", "_"))


def test_nobody_is_advised_to_open_a_window_that_the_model_cannot_fill() -> None:
    assert "-c 32768" in Server("llama.cpp", 4096, longest=262144).remedy(32768)
    assert "-c 8192" in Server("llama.cpp", 4096, longest=8192).remedy(32768)
    assert "OLLAMA_CONTEXT_LENGTH=32768" in Server("Ollama", 4096).remedy(32768)


def test_what_a_server_says_about_another_model_does_not_count() -> None:
    """Whether a name was mistyped or not: the window of a large model is a promise that a small one cannot keep."""
    several = {"data": [{"id": "large", "max_model_len": 131072}, {"id": "small", "max_model_len": 8192}]}
    assert look(answers(v1_models=several), "small").window == 8192
    assert look(answers(v1_models=several), "smal").window is None
    assert look(answers(v1_models={"data": several["data"][:1]}), "local").window == 131072, "with one model it does not matter what it is called"


def test_a_window_that_is_divided_among_several_conversations_is_only_as_large_as_one_of_them() -> None:
    """llama-server -c 16384 -np 4"""
    listed = {"data": [{"id": "local", "owned_by": "llamacpp", "meta": {"n_ctx": 16384, "n_ctx_train": 262144}}]}
    assert look(answers(v1_models=listed, props={"default_generation_settings": {"n_ctx": 4096}, "total_slots": 4}), "local").window == 4096


def test_the_window_with_which_a_model_runs_counts_more_than_the_setting() -> None:
    """The setting was changed after Ollama had loaded it, or it is that of another program."""
    said: dict[str, Any] = {"api_version": {"version": "0.40.26"}, "api_show": {"serving_context_length": 32768, "parameters": "num_ctx                        16384"}}
    assert look(answers(**said, api_ps={"models": [{"name": "small:latest", "context_length": 4096}]}), "small").window == 4096
    resting = look(answers(**said, api_ps={"models": [{"name": "large:latest", "context_length": 131072}]}), "small")
    assert (resting.window, resting.asleep) == (16384, True), "what is set for the model counts more than what is set for the server"
