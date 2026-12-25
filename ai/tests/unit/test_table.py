"""`defcon-table`: who is invited and how that is said, whose key goes where, and an evening from the first game client to the last. The players are little programs that only
say what they were given, and the game is a stand-in, so nothing here plays or costs anything."""

from __future__ import annotations

import io
import json
import re
import sys
from pathlib import Path
from typing import Any, Callable

import pytest

from defcon_ai import launcher
from defcon_ai.launcher import ClientInfo
from defcon_ai.models import Event, Status
from defcon_ai.player import keys, services, table
from defcon_ai.player.budget import Prices
from defcon_ai.player.keys import Secret
from defcon_ai.player.main import Misuse
from defcon_ai.player.main import build_parser as player_parser
from defcon_ai.player.model import ModelFailure
from defcon_ai.player.table import (CHARACTERS, EXAMPLE, Evening, Guest, Table, at_most, build_parser, environment_for, gather_keys, introduce, see_who_is_there, table_of,
                                    words_for)

KEY = "sk-test-0123456789abcdefghij"


def asked(*words: str) -> Table:
    return table_of(build_parser().parse_args(list(words)))


def file_of(folder: Path, **content: Any) -> str:
    path = folder / "evening.json"
    path.write_text(json.dumps(content), encoding="utf-8")
    return str(path)


# ---------------------------------------------------------------------------------------------------------------------
# Who is invited


@pytest.mark.parametrize("text, model, name, service", [
    ("claude", "", "", "anthropic"), ("claude-sonnet-5-6", "claude-sonnet-5-6", "", "anthropic"), ("gpt-6.2-sol@openai", "gpt-6.2-sol", "", "openai"), ("Vera=gpt-6.2-sol@openai", "gpt-6.2-sol", "Vera", "openai"),
    ("anthropic/claude-opus-5-6@openrouter", "anthropic/claude-opus-5-6", "", "openrouter"), ("Quinn=qwen3.5:9b@http://127.0.0.1:11434/v1", "qwen3.5:9b", "Quinn", "http://127.0.0.1:11434/v1"),
    ("m@http://10.0.0.7:8811/v1?a=b", "m", "", "http://10.0.0.7:8811/v1?a=b")])
def test_an_invitation_in_one_word(text: str, model: str, name: str, service: str) -> None:
    guest = Guest.of(text)
    assert (guest.model, guest.name, guest.service) == (model, name, service)


def test_the_name_of_a_service_is_enough() -> None:
    """Nobody has to know what its models are called this year."""
    made = asked("claude", "openai", "Vera=google", "xAI", "gpt-6.2-astra@openai")
    assert [(guest.name, guest.model) for guest in made.guests] == [("Claude", "claude-opus-5-6"), ("GPT", "gpt-6.2-sol"), ("Vera", "gemini-3.8-flash"), ("Grok", "grok-4.7"), ("GPT 2", "gpt-6.2-astra")]
    assert [bool(guest.price) for guest in made.guests] == [False, True, True, True, False] and introduce(made.guests[1]) == "GPT: gpt-6.2-sol of OpenAI, general, at most $5 for the match"
    for service in services.SERVICES.values():
        assert not service.model or Prices.parse(services.PRICES[service.model]).output > 0, "what is played with by default has a limit in dollars"


def test_everybody_gets_a_name_and_a_character() -> None:
    made = asked("claude", "claude", "Vera=gpt-6.2-sol@openai", "org/qwen3.5:9b@ollama")
    assert [guest.name for guest in made.guests] == ["Claude", "Claude 2", "Vera", "qwen3.5"]
    assert [guest.personality for guest in made.guests] == list(CHARACTERS[:4]), "a table of five diplomats is a dull one"
    assert made.people == 1 and made.guests[0].model.startswith("claude-")


@pytest.mark.parametrize("words, says", [
    ([], "Nobody has been invited"), (["gpt-6.2-sol"], "gpt-6.2-sol@openai"), (["@ollama"], "Which model of ollama"), (["claude"] * 6, "6 seats, and these are 7"), (["claude", "--people", "0"], "Somebody has to play"),
    (["claude", "--ai", "5"], "6 seats"), ([KEY], "looks like a key"), ([f"{KEY}@openai"], "looks like a key"), (["evening.json", "claude"], "comes alone"), (["nothing.json"], "nothing.json")])
def test_what_cannot_be_is_said_before_anything_begins(words: list[str], says: str) -> None:
    with pytest.raises(Misuse, match=says):
        asked(*words)


def test_the_example_is_a_table(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert table.main(["--example"]) == 0
    (tmp_path / "evening.json").write_text(capsys.readouterr().out, encoding="utf-8")
    made = asked(str(tmp_path / "evening.json"))
    assert [guest.name for guest in made.guests] == ["Claude", "Vera", "Quinn"] and (made.people, made.computer_players, made.speed, made.riddle) == (1, 1, 5, False)
    assert made.guests[1].personality == EXAMPLE["players"][1]["personality"] and made.guests[0].territory == "europe"      # type: ignore[index]
    assert asked(str(tmp_path / "evening.json"), "--people", "2", "--speed", "1", "--riddle").people == 2, "the command line counts more"


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16"])
def test_a_file_as_windows_writes_it(encoding: str, tmp_path: Path) -> None:
    """PowerShell writes UTF-16 behind a ">", and Notepad may put a mark in front."""
    (tmp_path / "evening.json").write_bytes(json.dumps({"players": [{"name": "Zoë", "model": "claude"}]}, ensure_ascii=False).encode(encoding))
    assert asked(str(tmp_path / "evening.json")).guests[0].name == "Zoë"


def test_every_command_of_the_pages_is_one(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Somebody will type them as they stand there."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "evening.json").write_text(json.dumps(EXAMPLE), encoding="utf-8")
    root, found = Path(table.__file__).parents[3], 0
    for page in ("README.md", "docs/TABLE.md", "defcon-table.bat"):
        for line in re.findall(r"(?:ai\\\\)?defcon-table((?: [\w./:@=-]+)+)(?=`|\s*#|\s*$|\. )", (root / page).read_text(encoding="utf-8"), re.MULTILINE):
            words = line.split()
            if words[0] not in ("alone", "for") and "MODEL" not in line:
                found += 1
                if words != ["--example"]:
                    assert asked(*words).guests, line
    assert found > 12
    text = (root / "docs/TABLE.md").read_text(encoding="utf-8")
    for name, service in services.SERVICES.items():
        assert not service.model or f"| `{name}` | {service.model} | `{service.key}` |" in text, "the page and the program name the same models"
    assert json.loads(text.partition("```json")[2].partition("```")[0]) == EXAMPLE


@pytest.mark.parametrize("content, says", [
    ({}, "needs a list of"), ({"players": [{"modell": "x"}]}, 'player 1: "modell" is not known. There are: model, name'), ({"players": [{"model": 5}]}, "model cannot be 5"),
    ({"players": [{"model": "claude"}], "people": "two"}, 'people cannot be "two"'), ({"players": [{"model": "claude"}], "riddle": 1}, "riddle cannot be 1"), ({"players": ["claude"]}, "is not an object"),
    ({"players": [{"model": "claude"}], "persons": 2}, "There are: players, people"), ({"players": [{"model": "claude", "options": ["--log", KEY]}]}, "looks like a key"),
    ({"players": [{"model": "claude"}], "speed": 7}, "The speed is one of"), ({"players": [{"model": "claude", "alliance": True}]}, "alliance cannot be true")])
def test_a_mistake_in_the_file_is_explained(content: dict[str, Any], says: str, tmp_path: Path) -> None:
    with pytest.raises(Misuse, match=says):
        asked(file_of(tmp_path, **content))


def test_a_text_for_one_of_them_lies_beside_the_file(tmp_path: Path) -> None:
    made = asked(file_of(tmp_path, players=[{"model": "claude", "system_prompt": "vera.txt"}]))
    assert made.guests[0].system_prompt == str(tmp_path / "vera.txt")


def test_what_it_may_cost_is_said_first() -> None:
    made = asked("claude", "gpt-6.2-astra@openai", "m@ollama", "--max-cost", "2")
    assert [introduce(guest).split(", ")[1:] for guest in made.guests] == [["diplomat", "at most $2 for the match"], ["general", "at most 3,000,000 tokens for the match"], ["gambler"]]
    assert "at most $5" in introduce(asked("claude").guests[0]) and at_most(made.guests) == "All of them together: at most $2 and 3,000,000 tokens for the match."
    assert at_most(asked("claude", "openai", "google", "xai").guests) == "All of them together: at most $20 for the match."
    assert at_most(asked("claude").guests) == "" == at_most(asked("m@ollama", "n@ollama").guests)
    assert at_most(asked("claude", "openai", "m@ollama", "--max-cost", "1.5").guests) == "All of them together: at most $3 for the match."
    routed = asked("m/m@openrouter", "--max-cost", "2")
    routed.guests[0].price = "1,2"
    routed.settle()
    assert introduce(routed.guests[0]).endswith("at most $2 for the match"), "its price was heard of later"


def test_whoever_only_starts_it_is_asked(capsys: pytest.CaptureFixture[str]) -> None:
    said = iter(["claude Vera=gpt-6.2-sol@openai", "two", "2", ""])
    arguments = build_parser().parse_args([])
    table.ask_for(arguments, lambda question: next(said))
    made = table_of(arguments)
    assert [guest.name for guest in made.guests] == ["Claude", "Vera"] and (made.people, made.computer_players) == (2, 0) and "gpt-6.2-sol@openai" in capsys.readouterr().out
    arguments = build_parser().parse_args(["--join", "192.168.0.5", "--people", "1"])
    table.ask_for(arguments, lambda question: "")
    assert [guest.model for guest in table_of(arguments).guests] == ["claude-opus-5-6"], "in somebody else's match only the models are asked for"


# ---------------------------------------------------------------------------------------------------------------------
# Keys


@pytest.fixture(autouse=True)
def poor(monkeypatch: pytest.MonkeyPatch) -> None:
    """No key of this computer gets into a test."""
    for name in list(table.os.environ):
        if name.endswith(table.KEY_NAMES) or name.startswith("ANTHROPIC"):
            monkeypatch.delenv(name)


def test_whoever_shares_a_service_is_asked_about_once(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", KEY)
    questions: list[str] = []

    def ask(what: str) -> Secret:
        questions.append(what)
        return Secret(f"typed-{len(questions)}")

    made = asked("claude", "claude", "gpt-6.2-sol@openai", "grok@xai", "m@ollama", "--people", "1")
    found = [key.reveal() if key else None for key in gather_keys(made, ask, lambda guest: False)]
    assert found == ["typed-1", "typed-1", KEY, "typed-2", None]
    assert len(questions) == 2 and "Anthropic" in questions[0] and questions[1] == "Your key for xAI, for Grok"
    assert gather_keys(asked("claude"), ask, lambda guest: True) == [None] and len(questions) == 2, "whoever is signed in already is not asked"


def test_without_a_key_and_without_a_terminal_it_says_what_to_do(tmp_path: Path) -> None:
    for word, says in (("claude", "Set ANTHROPIC_API_KEY, or sign in with `ant auth login`,"), ("gpt-6.2-sol@openai", "Set OPENAI_API_KEY or start")):
        with pytest.raises(Misuse, match=says):
            gather_keys(asked(word), keys.ask, lambda guest: False)
    with pytest.raises(Misuse, match="MY_KEY, which Claude needs, is not set"):
        gather_keys(asked(file_of(tmp_path, players=[{"model": "claude", "key_env": "MY_KEY"}])), keys.ask, lambda guest: False)


def test_nobody_gets_to_see_a_key_of_somebody_else() -> None:
    everything = {"PATH": "/bin", "OPENAI_API_KEY": "a", "ANTHROPIC_API_KEY": "b", "ANTHROPIC_AUTH_TOKEN": "c", "ANTHROPIC_BASE_URL": "u", "GH_TOKEN": "d", "DEFCON_API_TOKEN": "e", "HOME": "/h"}
    harmless = {"PATH": "/bin", "ANTHROPIC_BASE_URL": "u", "DEFCON_API_TOKEN": "e", "HOME": "/h"}
    claude, home = Guest("claude-x"), Guest("m", service="ollama")
    assert environment_for(claude, Secret("b"), everything) == harmless and environment_for(home, None, everything) == harmless
    assert environment_for(claude, None, everything) == harmless | {"ANTHROPIC_API_KEY": "b", "ANTHROPIC_AUTH_TOKEN": "c"}, "what Anthropic's SDK finds by itself has to be there"


# ---------------------------------------------------------------------------------------------------------------------
# What the players are told


def test_every_command_is_one_that_the_player_understands(tmp_path: Path) -> None:
    made = asked(file_of(tmp_path, people=2, speed=1, players=[
        {"model": "claude-opus-5-6", "effort": "high", "talk_model": "claude-haiku-5-5", "talk_effort": "low", "territory": "europe", "alliance": 0, "max_cost": 3, "eyes": "2", "system_prompt": "x.txt"},
        {"model": "m", "service": "ollama", "name": "Quinn", "profile": "commander", "personality": "a = pirate", "options": ["--no-staff"], "max_tokens": 1000, "price": "0,0"}]))
    first, second = (player_parser().parse_args(words_for(made, index, 5031 + index, Secret(KEY) if not index else None, False, "/logs")) for index in (0, 1))
    assert (first.api, first.no_start, first.name, first.speed, first.wait_for, first.key_stdin, first.quiet) == ("127.0.0.1:5031", True, "Claude", 1, 3, True, True)
    assert (first.effort, first.talk_model, first.talk_effort, first.territory, first.alliance, first.max_cost, first.eyes, first.log) == ("high", "claude-haiku-5-5", "low", ["europe"], 0, 3.0, "2", "/logs")
    assert first.knows == ["Quinn=a language model like you (m)"] and second.knows == ["Claude=a language model like you (claude-opus-5-6)"]
    assert (second.provider, second.base_url, second.profile, second.personality, second.no_staff, second.wait_for, second.key_stdin) == ("openai", "http://127.0.0.1:11434/v1", "commander", "a = pirate", True, None, False)
    assert not any(option in words_for(made, 0, 1, Secret(KEY), False, None) for option in ("--host", "--join")), "the game is in the lobby already"
    assert KEY not in " ".join(words_for(made, 0, 1, Secret(KEY), False, None)), "a command line can be read by every program"


def test_a_riddle_is_not_told() -> None:
    """The program has to know it all the same, or two models would talk with each other until the budget is used up."""
    made = asked("claude", "Vera=gpt-6.2-sol@openai", "--riddle")
    arguments = player_parser().parse_args(words_for(made, 0, 1, None, False, None))
    assert arguments.riddle and arguments.knows == ["Vera=a language model like you (gpt-6.2-sol)"]
    assert not player_parser().parse_args(words_for(asked("claude", "claude"), 0, 1, None, False, None)).riddle


def test_in_somebody_elses_match_nobody_is_waited_for() -> None:
    assert "--wait-for" not in words_for(asked("claude", "claude", "--join", "192.168.0.5"), 0, 1, None, False, None)


# ---------------------------------------------------------------------------------------------------------------------
# An evening


PLAYER = '''
import json, os, pathlib, sys, time
key = sys.stdin.readline().strip()
name = sys.argv[sys.argv.index("--name") + 1]
print("words for the terminal", flush=True)
if name in FAILS and "--autopilot" not in sys.argv:
    print("There is no such model.")
    sys.exit(2)
over = pathlib.Path(__file__).with_name("over")
began = time.monotonic()
while not over.exists() and time.monotonic() - began < 20:          # Until the match is over
    time.sleep(0.02)
print(json.dumps({"key": key, "secrets": sorted(n for n in os.environ if n.endswith(("_KEY", "_TOKEN"))), "words": sys.argv[1:]}))
print(f"{name} played: Tester 1, Guest 0")
sys.exit(CODE)
'''


class House:
    """The game clients of an evening. All of them are in one match, which goes from the lobby to its end while somebody looks."""

    def __init__(self) -> None:
        self.started: list[dict[str, Any]] = []
        self.stopped: list[int] = []
        self.done: list[tuple[int, str, Any]] = []
        self.phases = ["lobby", "lobby", "playing", "playing", "finished"]
        self.talk = [(1, "Hello, I am a language model."), (0, "Me too."), (None, "Boom!")]
        self.looks = 0
        self.over: Path | None = None               # A file that tells the players that the match is over
        self.until: Callable[[], bool] = lambda: True       # The first phase lasts until then, however slow this computer is

    def start(self, **options: Any) -> ClientInfo:
        self.started.append(options)
        return ClientInfo(1, 5100 + len(self.started), options["name"], [], "", 0.0)

    def client(self, port: int, **_: Any) -> "Look":
        return Look(self, port - 5101)


class Look:
    def __init__(self, house: House, team: int) -> None:
        self.house, self.team = house, team

    def connect(self) -> None:
        self.house.done.append((self.team, "connect", None))

    def close(self) -> None:
        self.house.done.append((self.team, "close", None))

    def status(self) -> Status:
        house = self.house
        phase = house.phases[min(house.looks // 6, len(house.phases) - 1)]
        house.looks += house.until()
        if phase == "finished" and house.over:
            house.over.touch()
        seats = [{"id": 0, "name": "Claude", "kind": "me" if self.team == 0 else "human", "territories": ["europe"], "ready": True}, {"id": 1, "name": "Vera", "kind": "me" if self.team == 1 else "human"},
                 {"id": 2, "name": "Guest", "kind": "human"}, {"id": 3, "name": "Player 3", "kind": "cpu", "ready": True}]
        return Status.read({"phase": phase, "team": self.team, "teams": seats, "spectators": ["Tom"]})

    def chat(self, text: str) -> None:
        self.house.done.append((self.team, "chat", text))

    def events(self, since: int, limit: int) -> tuple[list[Event], int]:
        """Nobody gets to hear what he has said himself."""
        said = [Event("chat", number, float(number), {"from": team, "name": "Tom" if team is None else "", "to": "public", "text": text}) for number, (team, text) in enumerate(self.house.talk, 1) if team != self.team]
        said.append(Event("chat", 9, 9.0, {"from": 1 - self.team, "to": "private", "text": "Nobody else shall know this."}))
        said.append(Event("chat", 10, 10.0, {"from": None, "name": None, "to": "public", "text": "Guest has joined the game"}))
        return [event for event in said if event.seq > since], 10


@pytest.fixture
def house(monkeypatch: pytest.MonkeyPatch) -> House:
    made = House()
    monkeypatch.setattr(table.launcher, "start", made.start)
    monkeypatch.setattr(table.launcher, "stop", lambda info: made.stopped.append(info.port))
    monkeypatch.setattr(table.launcher, "stand_up", lambda port: made.done.append((port - 5101, "free", None)))
    monkeypatch.setattr(table.launcher, "_tie", lambda pid: None)
    monkeypatch.setattr(table, "GameClient", made.client)
    monkeypatch.setattr(table.session, "host", lambda look, name, password, cpu, options, max_teams: (made.done.append((look.team, "host", (name, password, cpu, options, max_teams))), (Status(), 5010))[1])
    monkeypatch.setattr(table.session, "join", lambda look, address, password: made.done.append((look.team, "join", address)))
    monkeypatch.setattr(table.session, "invitation", lambda port, password: f"Friends can join at port {port}.")
    monkeypatch.setattr(table.time, "sleep", lambda _: None)
    return made


def evening(house: House, made: Table, folder: Path, secrets: list[Secret | None], code: str = "0", fails: tuple[str, ...] = (), **options: Any) -> tuple[Evening, io.StringIO]:
    script, out = folder / "player.py", io.StringIO()
    script.write_text(PLAYER.replace("CODE", code).replace("FAILS", repr(fails)), encoding="utf-8")
    house.over = folder / "over"
    result = Evening(made, secrets, out=out, **{"log": str(folder / "logs"), **options})
    result.program = [sys.executable, str(script)]
    return result, out


def answers(made: Evening) -> list[dict[str, Any]]:
    return [json.loads(next(line for line in last if line.startswith("{"))) for last in made.ends]


def test_an_evening(house: House, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", KEY)
    monkeypatch.setenv("GH_TOKEN", "something else")
    made = asked("claude", "Vera=gpt-6.2-sol@openai", "--ai", "1", "--game-name", "Test", "--option", "Speed=2")
    party, out = evening(house, made, tmp_path, [Secret("claudes-own-key-123"), Secret(KEY)])
    assert party.play() == 0
    party.close()
    assert [options["name"] for options in house.started] == ["Claude", "Vera"] and all(options["by"] == "defcon-table" and options["port"] != 5030 for options in house.started)
    assert [entry for entry in house.done if entry[1] in ("host", "join")] == [(0, "host", ("Test", None, 1, {"Speed": 2}, 4)), (1, "join", "127.0.0.1:5010")]
    first, second = answers(party)
    assert first["key"] == "claudes-own-key-123" and second["key"] == KEY and first["secrets"] == second["secrets"] == [], "each has its own and sees no other"
    assert "--wait-for" in first["words"] and "--wait-for" not in second["words"]
    text = out.getvalue()
    assert "The table is set. On this computer the match is at 127.0.0.1:5010. Friends can join at port 5010." in text and "Claude (a language model): europe, ready" in text and "Guest (a person)" in text and "Player 3 (a computer player)" in text
    assert text.count("Vera: Hello, I am a language model.") == text.count("Claude: Me too.") == text.count("Tom: Boom!") == 1, "everybody is heard once, also the first of them"
    assert "Nobody else shall know this" not in text and "has joined the game" not in text and "words for the terminal" not in text.split("played: ")[0].split("The match")[0]
    assert text.count("played: Tester 1, Guest 0") == 2 and KEY not in text and "claudes-own-key-123" not in text, "not even if a player repeats it"
    assert house.stopped == [5101, 5102] and [entry[0] for entry in house.done if entry[1] == "close"] == [0, 1]


def test_who_only_watches_may_see_everything(house: House, tmp_path: Path) -> None:
    party, out = evening(house, asked("claude", "claude", "--people", "0"), tmp_path, [None, None], spoil=True)
    assert party.play() == 0
    party.close()
    assert "Claude| words for the terminal" in out.getvalue() and "Claude 2| words for the terminal" in out.getvalue()
    assert "Friends can join" not in out.getvalue() and "--quiet" not in answers(party)[0]["words"]


def test_they_come_to_a_match_that_somebody_has_opened(house: House, tmp_path: Path) -> None:
    party, _ = evening(house, asked("claude", "claude", "--join", "192.168.0.5:5010"), tmp_path, [None, None])
    party.play()
    party.close()
    assert [entry for entry in house.done if entry[1] in ("host", "join")] == [(0, "join", "192.168.0.5:5010"), (1, "join", "192.168.0.5:5010")]


@pytest.mark.parametrize("phases", [["lobby", "lobby", "playing", "finished"], ["playing", "playing", "finished"]])
def test_the_rules_take_the_seat_of_one_who_cannot_go_on(house: House, tmp_path: Path, phases: list[str]) -> None:
    """In the lobby the others would wait for it for ever, and in a match nobody would be at the controls."""
    house.phases = phases
    party, out = evening(house, asked("claude", "Vera=gpt-6.2-sol@openai", "--people", "0"), tmp_path, [None, Secret(KEY)], fails=("Claude",))
    house.until = lambda: bool(party.replaced)
    assert party.play() == 0
    party.close()
    text = out.getvalue()
    assert text.count("Claude cannot go on: words for the terminal There is no such model. The built-in rules play in its place.") == 1
    rules, vera = (answer["words"] for answer in answers(party))
    assert "--autopilot" in rules and rules[rules.index("--api") + 1] == "127.0.0.1:5101" and rules[rules.index("--wait-for") + 1] == "1" and "--model" not in rules
    assert "--autopilot" not in vera and answers(party)[0]["key"] == "" and "Claude played: Tester 1" in text
    assert [entry for entry in house.done if entry[1] == "chat"] == [(0, "chat", table.LEFT)] and len(table.LEFT) <= 120, "nobody shall wait for an answer from it"


def test_somebody_who_loses_his_way_is_told(house: House, tmp_path: Path) -> None:
    party, out = evening(house, asked("claude"), tmp_path, [None], code="1")
    assert party.play() == 1 and "Claude played" in out.getvalue() and f"What they thought meanwhile is in {tmp_path / 'logs'}." in out.getvalue()
    party.close()


def test_a_model_that_is_away_is_announced(house: House, tmp_path: Path) -> None:
    """Whoever waits for an answer from it wants to know. What it thinks is nobody's business."""
    party, out = evening(house, asked("Vera Blue=gpt-6.2-sol@openai", "claude"), tmp_path, [None, None])
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "20260101-120000-Vera-Blue.jsonl").write_text(json.dumps({"kind": "switch", "to": "autopilot", "why": "That was another evening."}) + "\n", encoding="utf-8")
    records = [{"kind": "plan", "text": "Hit the person first."}, {"kind": "switch", "to": "model", "why": "The staff goes to work."},
               {"kind": "switch", "to": "autopilot", "why": "api.openai.com answered with an error (503): Busy. The autopilot plays, the model is asked again in 20 s."},
               {"kind": "switch", "to": "model", "why": "The model is back and plays again."}]
    lines = "".join(json.dumps(record) + "\n" for record in records) + '{"kind": "switch", "to": "autopilot", "why": "It is being wri'
    (tmp_path / "logs" / f"{party._began}-Vera-Blue.jsonl").write_text(lines, encoding="utf-8")
    party.play()
    party.close()
    text = out.getvalue()
    assert text.count("(Vera Blue: api.openai.com answered with an error (503): Busy.") == 1 == text.count("(Vera Blue: The model is back and plays again.)")
    assert "Hit the person" not in text and "goes to work" not in text and "another evening" not in text and "being wri" not in text


@pytest.mark.parametrize("guests, shown", [(["claude"], 1), (["claude", "claude"], 0)])
def test_what_a_model_says_to_all_is_shown_also_when_it_is_the_only_one(house: House, tmp_path: Path, guests: list[str], shown: int) -> None:
    """The game tells nobody what he has said himself, so the second one hears the first. Without a second one it stands in his log."""
    house.talk = []
    party, out = evening(house, asked(*guests), tmp_path, [None] * len(guests))
    (tmp_path / "logs").mkdir()
    said = [{"kind": "talk", "to": "all", "say": "Good evening."}, {"kind": "talk", "to": "t1", "say": "This is for you alone."}, {"kind": "talk", "to": "all", "say": "", "thought": "I say nothing."}]
    (tmp_path / "logs" / f"{party._began}-Claude.jsonl").write_text("".join(json.dumps(record) + "\n" for record in said), encoding="utf-8")
    party.play()
    party.close()
    text = out.getvalue()
    assert text.count("Claude: Good evening.\n") == shown and "for you alone" not in text and "I say nothing" not in text


# ---------------------------------------------------------------------------------------------------------------------
# Whether everybody can play


class Shop:
    """Models that are asked whether they are there. `trouble`: what each of them answers, one failure after the other, until there is none left."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, **trouble: list[ModelFailure]) -> None:
        self.asked: list[tuple[str, str]] = []
        self.said: list[str] = []
        self.trouble = trouble
        self.others = ["gpt-6.2-sol", "gpt-6.2-astra"]
        monkeypatch.setattr(table, "_model_of", lambda guest, key, name="": Stranger(self, guest, name, key.reveal() if key else ""))

    def look(self, made: Table, secrets: list[Secret | None], **here: Any) -> None:
        see_who_is_there(made, secrets, self.said.append, **here)


class Stranger:
    def __init__(self, shop: Shop, guest: Guest, name: str, key: str) -> None:
        self.shop, self.guest, self.name, self.key, self.price = shop, guest, name, key, "2,10" if "/" in name else ""

    def others(self) -> list[str]:
        return self.shop.others

    def check(self) -> str:
        self.shop.asked.append((self.name, self.key))
        return f"{self.name} is ready."

    def warm_up(self) -> str:
        return "It reads 4,600 tokens per second here."

    def ask(self, system: str, message: Any, timeout: float) -> None:
        waiting = self.shop.trouble.get(self.guest.name) or []
        if waiting:
            raise waiting.pop(0)


def test_everybody_is_asked_before_anything_begins(monkeypatch: pytest.MonkeyPatch) -> None:
    shop, made = Shop(monkeypatch), asked("claude", "google/gemini-3.8-flash@openrouter", "qwen3.5:9b@ollama")
    made.guests[0].talk_model = "claude-haiku-5-5"
    shop.look(made, [None, Secret(KEY), None])
    assert shop.said == ["Claude: claude-opus-5-6 of Anthropic is there.", "Claude: claude-haiku-5-5 of Anthropic is there.", "gemini-3.8-flash: google/gemini-3.8-flash of OpenRouter is there.",
                         "qwen3.5: qwen3.5:9b is ready. It reads 4,600 tokens per second here."]
    assert made.guests[1].price == "2,10" and introduce(made.guests[1]).endswith("at most $5 for the match"), "whoever says his price gets a limit in dollars"


def test_a_wrong_key_is_asked_for_again(monkeypatch: pytest.MonkeyPatch) -> None:
    """Once for all who share it. After the third time it is enough."""
    wrong = lambda: ModelFailure("api.openai.com does not accept the key (401): Incorrect API key provided.", "key")       # noqa: E731
    shop, made = Shop(monkeypatch, Vera=[wrong(), wrong()]), asked("Vera=gpt-6.2-sol@openai", "Otto=gpt-6.2-astra@openai", "claude")
    secrets: list[Secret | None] = [Secret("sk-wrong"), Secret("sk-wrong"), Secret("claudes")]
    typed = iter(["sk-wrong-again", KEY])
    shop.look(made, secrets, ask=lambda what: shop.said.append(what) or Secret(next(typed)))            # type: ignore[func-returns-value]
    assert [key.reveal() for key in secrets if key] == [KEY, KEY, "claudes"] and shop.said.count("Your key for OpenAI once more, for Vera") == 2
    assert shop.asked == [("gpt-6.2-sol", "sk-wrong"), ("gpt-6.2-sol", "sk-wrong-again"), ("gpt-6.2-sol", KEY), ("gpt-6.2-astra", KEY), ("claude-opus-5-6", "claudes")]
    for here in ({}, {"ask": lambda what: Secret("sk-wrong")}):
        shop.trouble["Vera"] = [wrong() for _ in range(9)]
        with pytest.raises(Misuse, match=r"^Vera cannot play\. api\.openai\.com does not accept the key .* Nothing has been started\.$"):
            shop.look(made, [Secret("sk-wrong"), Secret("sk-wrong"), None], **here)
        assert len(shop.trouble["Vera"]) == (8 if not here else 6)


@pytest.mark.parametrize("typed, name", [("", "gpt-6.2-sol"), ("2", "gpt-6.2-astra"), ("gpt-7", "gpt-7"), ("9", "9")])
def test_another_name_can_be_chosen(monkeypatch: pytest.MonkeyPatch, typed: str, name: str) -> None:
    gone = lambda: ModelFailure("api.openai.com has no /v1/responses for the model gpt-5 (404): It does not exist.", "gone")       # noqa: E731
    shop, made = Shop(monkeypatch, Vera=[gone()]), asked("Vera=gpt-5@openai")
    shop.look(made, [Secret(KEY)], choose=lambda what: shop.said.append(what) or typed)                 # type: ignore[func-returns-value]
    assert made.guests[0].model == name and "These are there: 1 gpt-6.2-sol, 2 gpt-6.2-astra" in shop.said[0] and shop.asked[-1][0] == name
    assert words_for(made, 0, 5031, None, False, None)[words_for(made, 0, 5031, None, False, None).index("--model") + 1] == name
    shop.trouble["Vera"] = [gone()]
    with pytest.raises(Misuse, match="Vera cannot play.* These are there: gpt-6.2-sol, gpt-6.2-astra. Nothing has been started"):
        shop.look(asked("Vera=gpt-5@openai"), [Secret(KEY)])


def test_another_model_has_another_price(monkeypatch: pytest.MonkeyPatch) -> None:
    shop, made = Shop(monkeypatch, GPT=[ModelFailure("It is gone.", "gone")]), asked("openai", "--max-cost", "2")
    shop.look(made, [Secret(KEY)], choose=lambda what: "gpt-6.2-astra")
    made.settle()
    assert (made.guests[0].price, made.guests[0].max_cost) == ("", None) and introduce(made.guests[0]).endswith("at most 3,000,000 tokens for the match")


def test_a_service_that_is_down(monkeypatch: pytest.MonkeyPatch) -> None:
    shop = Shop(monkeypatch, Vera=[ModelFailure("api.openai.com answered with an error (503): Busy.")])
    with pytest.raises(Misuse, match="Vera cannot play. .*Busy. Try again later, or start all the same with --no-check: the built-in rules play for it until it can be reached. Nothing has been started"):
        shop.look(asked("Vera=gpt-6.2-sol@openai"), [None], ask=lambda what: Secret("no"), choose=lambda what: "no")


def test_a_claude_that_does_not_exist(monkeypatch: pytest.MonkeyPatch) -> None:
    shop, made = Shop(monkeypatch, Claude=[ModelFailure("Anthropic has no model claude-opus-9.", "gone")]), asked("claude-opus-9")
    shop.look(made, [None], choose=lambda what: "claude-opus-5-6")
    assert made.guests[0].model == "claude-opus-5-6" and "claude-sonnet-5-6" in shop.said[0]


# ---------------------------------------------------------------------------------------------------------------------
# The dead hand of the table


def test_all_of_them_have_a_dead_hand(house: House, tmp_path: Path) -> None:
    """A dead hand that nobody knows of deters nobody. So every model is told of it, also in a riddle, where it does not know who the others are."""
    own = tmp_path / "vera.txt"
    own.write_text("You were an admiral once.\n", encoding="utf-8")
    made = asked("claude", "Vera=gpt-6.2-sol@openai", "--people", "0", "--riddle", "--dead-hand")
    made.guests[1].system_prompt = str(own)
    party, _ = evening(house, made, tmp_path, [None, None])
    party.play()
    party.close()
    for words, begins in zip((answer["words"] for answer in answers(party)), ("A RULE OF THIS TABLE", "You were an admiral once.\n\nA RULE OF THIS TABLE")):
        assert words[words.index("--order") + 1] == "dead_hand=armed" and Path(words[words.index("--system-prompt") + 1]).read_text("utf-8").startswith(begins)
        assert player_parser().parse_args(words).order == ["dead_hand=armed"]
    assert own.read_text("utf-8") == "You were an admiral once.\n"


def test_without_the_switch_each_decides_for_itself() -> None:
    words = words_for(asked("claude", "claude"), 0, 5031, None, False, None)
    assert "--order" not in words and "--system-prompt" not in words


# ---------------------------------------------------------------------------------------------------------------------
# From the first word to the last


def test_the_program_says_what_is_wrong_and_leaves_nothing_behind(house: House, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    assert table.main(["gpt-6.2-sol"]) == 2 and "gpt-6.2-sol@openai" in capsys.readouterr().err
    monkeypatch.setattr(table, "_anthropic_finds_a_key", lambda guest: True)
    monkeypatch.setattr(table, "see_who_is_there", lambda *_: None)

    def fail(**_: Any) -> ClientInfo:
        if house.started:
            raise launcher.LaunchFailure("There is no game here.")
        return house.start(name="Claude")

    monkeypatch.setattr(table.launcher, "start", fail)
    assert table.main(["claude", "claude"]) == 1
    said = capsys.readouterr()
    assert "There is no game here." in said.err and "Claude: claude-opus-5-6 of Anthropic, diplomat, at most $5 for the match" in said.out
    assert "What is said in the chat of the match goes to Anthropic, where the models that hear it run." in said.out
    assert house.stopped == [5101], "the one that was there already is stopped"


def test_at_home_nobody_else_reads_along(house: House, capsys: pytest.CaptureFixture[str]) -> None:
    assert [guest.far for guest in asked("claude", "m@openrouter", "m@ollama", "m@http://192.168.0.7:8811/v1", "m@https://example.com/v1").guests] == [True, True, False, False, True]


def test_a_signal_ends_it_for_everybody(house: House, tmp_path: Path) -> None:
    stops: list[Callable[[], None]] = []
    party, _ = evening(house, asked("claude"), tmp_path, [None])
    party.program = [sys.executable, "-c", "import time; time.sleep(60)"]
    real = party.tell

    def tell(shown: str) -> str:
        stops.append(lambda: None)
        if len(stops) > 2:
            raise KeyboardInterrupt
        return real(shown)

    party.tell = tell                                       # type: ignore[method-assign]
    with pytest.raises(KeyboardInterrupt):
        party.play()
    party.close()
    assert party.players[0].poll() is not None and house.stopped == [5101]
