"""`defcon-table`: who is invited and how that is said, whose key goes where, and an evening from the first game client to the last. The players are little programs that only
say what they were given, and the game is a stand-in, so nothing here plays or costs anything."""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path
from typing import Any, Callable

import pytest

from defcon_ai import launcher
from defcon_ai.errors import DefconError
from defcon_ai.launcher import ClientInfo
from defcon_ai.models import Event, Status
from defcon_ai.player import keys, table
from defcon_ai.player.keys import Secret
from defcon_ai.player.main import Misuse
from defcon_ai.player.main import build_parser as player_parser
from defcon_ai.player.table import CHARACTERS, EXAMPLE, Evening, Guest, Table, build_parser, environment_for, gather_keys, introduce, table_of, words_for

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
    ("claude", "", "", "anthropic"), ("claude-sonnet-5-6", "claude-sonnet-5-6", "", "anthropic"), ("gpt-5@openai", "gpt-5", "", "openai"), ("Vera=gpt-5@openai", "gpt-5", "Vera", "openai"),
    ("anthropic/claude-opus-5-6@openrouter", "anthropic/claude-opus-5-6", "", "openrouter"), ("Quinn=qwen3.5:9b@http://127.0.0.1:11434/v1", "qwen3.5:9b", "Quinn", "http://127.0.0.1:11434/v1"),
    ("m@http://10.0.0.7:8811/v1?a=b", "m", "", "http://10.0.0.7:8811/v1?a=b")])
def test_an_invitation_in_one_word(text: str, model: str, name: str, service: str) -> None:
    guest = Guest.of(text)
    assert (guest.model, guest.name, guest.service) == (model, name, service)


def test_everybody_gets_a_name_and_a_character() -> None:
    made = asked("claude", "claude", "Vera=gpt-5@openai", "org/qwen3.5:9b@ollama")
    assert [guest.name for guest in made.guests] == ["Claude", "Claude 2", "Vera", "qwen3.5"]
    assert [guest.personality for guest in made.guests] == list(CHARACTERS[:4]), "a table of five diplomats is a dull one"
    assert made.people == 1 and made.guests[0].model.startswith("claude-")


@pytest.mark.parametrize("words, says", [
    ([], "Nobody has been invited"), (["gpt-5"], "gpt-5@openai"), (["@openai"], "Which model"), (["claude"] * 6, "6 seats, and these are 7"), (["claude", "--people", "0"], "Somebody has to play"),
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
    made = asked("claude", "gpt-5@openai", "m@ollama", "--max-cost", "2")
    assert [introduce(guest).split(", ")[1:] for guest in made.guests] == [["diplomat", "at most $2 for the match"], ["general", "at most 3,000,000 tokens for the match"], ["gambler"]]
    assert "at most $5" in introduce(asked("claude").guests[0])


def test_whoever_only_starts_it_is_asked(capsys: pytest.CaptureFixture[str]) -> None:
    said = iter(["claude Vera=gpt-5@openai", "two", "2", ""])
    arguments = build_parser().parse_args([])
    table.ask_for(arguments, lambda question: next(said))
    made = table_of(arguments)
    assert [guest.name for guest in made.guests] == ["Claude", "Vera"] and (made.people, made.computer_players) == (2, 0) and "gpt-5@openai" in capsys.readouterr().out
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

    made = asked("claude", "claude", "gpt-5@openai", "grok@xai", "m@ollama", "--people", "1")
    found = [key.reveal() if key else None for key in gather_keys(made, ask, lambda guest: False)]
    assert found == ["typed-1", "typed-1", KEY, "typed-2", None]
    assert len(questions) == 2 and "Anthropic" in questions[0] and questions[1] == "Key for xai, for grok"
    assert gather_keys(asked("claude"), ask, lambda guest: True) == [None] and len(questions) == 2, "whoever is signed in already is not asked"


def test_without_a_key_and_without_a_terminal_it_says_what_to_do(tmp_path: Path) -> None:
    for word, says in (("claude", "Set ANTHROPIC_API_KEY, or sign in with `ant auth login`,"), ("gpt-5@openai", "Set OPENAI_API_KEY or start")):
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
    made = asked("claude", "Vera=gpt-5@openai", "--riddle")
    arguments = player_parser().parse_args(words_for(made, 0, 1, None, False, None))
    assert arguments.riddle and arguments.knows == ["Vera=a language model like you (gpt-5)"]
    assert not player_parser().parse_args(words_for(asked("claude", "claude"), 0, 1, None, False, None)).riddle


def test_in_somebody_elses_match_nobody_is_waited_for() -> None:
    assert "--wait-for" not in words_for(asked("claude", "claude", "--join", "192.168.0.5"), 0, 1, None, False, None)


# ---------------------------------------------------------------------------------------------------------------------
# An evening


PLAYER = '''
import json, os, sys
key = sys.stdin.readline().strip()
name = sys.argv[sys.argv.index("--name") + 1]
print("words for the terminal")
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
        phase = house.phases[min(house.looks // 2, len(house.phases) - 1)]
        house.looks += 1
        seats = [{"id": 0, "name": "Claude", "kind": "me" if self.team == 0 else "human", "territories": ["europe"], "ready": True}, {"id": 1, "name": "Vera", "kind": "me" if self.team == 1 else "human"},
                 {"id": 2, "name": "Guest", "kind": "human"}, {"id": 3, "name": "Player 3", "kind": "cpu", "ready": True}]
        return Status.read({"phase": phase, "team": self.team, "teams": seats, "spectators": ["Tom"]})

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


def evening(made: Table, folder: Path, secrets: list[Secret | None], code: str = "0", **options: Any) -> tuple[Evening, io.StringIO]:
    script, out = folder / "player.py", io.StringIO()
    script.write_text(PLAYER.replace("CODE", code), encoding="utf-8")
    result = Evening(made, secrets, out=out, **options)
    result.program = [sys.executable, str(script)]
    return result, out


def answers(made: Evening) -> list[dict[str, Any]]:
    return [json.loads(next(line for line in last if line.startswith("{"))) for last in made.ends]


def test_an_evening(house: House, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", KEY)
    monkeypatch.setenv("GH_TOKEN", "something else")
    made = asked("claude", "Vera=gpt-5@openai", "--ai", "1", "--game-name", "Test", "--option", "Speed=2")
    party, out = evening(made, tmp_path, [Secret("claudes-own-key-123"), Secret(KEY)])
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
    party, out = evening(asked("claude", "claude", "--people", "0"), tmp_path, [None, None], spoil=True)
    assert party.play() == 0
    party.close()
    assert "Claude| words for the terminal" in out.getvalue() and "Claude 2| words for the terminal" in out.getvalue()
    assert "Friends can join" not in out.getvalue() and "--quiet" not in answers(party)[0]["words"]


def test_they_come_to_a_match_that_somebody_has_opened(house: House, tmp_path: Path) -> None:
    party, _ = evening(asked("claude", "claude", "--join", "192.168.0.5:5010"), tmp_path, [None, None])
    party.play()
    party.close()
    assert [entry for entry in house.done if entry[1] in ("host", "join")] == [(0, "join", "192.168.0.5:5010"), (1, "join", "192.168.0.5:5010")]


def test_one_who_cannot_play_does_not_keep_the_others_waiting(house: House, tmp_path: Path) -> None:
    house.phases = ["lobby"]
    party, _ = evening(asked("claude"), tmp_path, [None], code="2")
    party.program = [sys.executable, "-c", "import sys, time; print('There is no such model.', flush=True); sys.exit(2)"]
    made = asked("claude", "claude")
    other, _ = evening(made, tmp_path, [None, None])
    other.program = [sys.executable, "-c", "import sys, time; bad = '--wait-for' in sys.argv; print('There is no such model.' if bad else 'Waiting', flush=True); bad and sys.exit(2); time.sleep(60)"]
    with pytest.raises(DefconError, match="Claude cannot play. There is no such model."):
        other.play()
    other.close()
    assert all(player.poll() is not None for player in other.players) and house.stopped == [5101, 5102]


def test_somebody_who_loses_his_way_is_told(house: House, tmp_path: Path) -> None:
    house.phases = ["playing"]
    party, out = evening(asked("claude"), tmp_path, [None], code="1")
    assert party.play() == 1 and "Claude played" in out.getvalue()
    party.close()


def test_the_program_says_what_is_wrong_and_leaves_nothing_behind(house: House, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    assert table.main(["gpt-5"]) == 2 and "gpt-5@openai" in capsys.readouterr().err
    monkeypatch.setattr(table, "_anthropic_finds_a_key", lambda guest: True)

    def fail(**_: Any) -> ClientInfo:
        if house.started:
            raise launcher.LaunchFailure("There is no game here.")
        return house.start(name="Claude")

    monkeypatch.setattr(table.launcher, "start", fail)
    assert table.main(["claude", "claude"]) == 1
    said = capsys.readouterr()
    assert "There is no game here." in said.err and "Claude: claude-opus-5-6 of anthropic, diplomat, at most $5 for the match" in said.out
    assert "What is said in the chat of the match goes to Anthropic, where the models that hear it run." in said.out
    assert house.stopped == [5101], "the one that was there already is stopped"


def test_at_home_nobody_else_reads_along(house: House, capsys: pytest.CaptureFixture[str]) -> None:
    assert [guest.far for guest in asked("claude", "m@openrouter", "m@ollama", "m@http://192.168.0.7:8811/v1", "m@https://example.com/v1").guests] == [True, True, False, False, True]


def test_a_signal_ends_it_for_everybody(house: House, tmp_path: Path) -> None:
    stops: list[Callable[[], None]] = []
    party, _ = evening(asked("claude"), tmp_path, [None])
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
