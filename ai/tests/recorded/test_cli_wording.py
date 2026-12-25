"""What the command line tells a person names its own commands the way they have to be typed on that person's computer.

On Windows, in the folder of the game, the bare word `defcon` starts the game. `launcher.as_typed` knew how to say it rightly, and nobody
called it: eleven texts of the command line, the first error a newcomer meets among them, still said "defcon client start"."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Callable

import pytest

from defcon_ai import cli, launcher
from defcon_ai.cli import main as command
from defcon_testkit.server import TapeServer


@pytest.fixture
def windows(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """As in the folder of the game on Windows, after install.bat."""
    monkeypatch.setattr(launcher, "typed", lambda command="defcon": f"ai\\{command}")
    for name in ("DEFCON_API", "DEFCON_API_TOKEN", "DEFCON_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DEFCON_AI_HOME", str(tmp_path / "home"))


def test_an_answer_names_a_command_as_it_is_typed_here(windows: None, capsys: pytest.CaptureFixture[str]) -> None:
    cli.Printer(False, "never").result({"can_see": True}, "The client runs. It can take pictures (defcon look).")
    assert capsys.readouterr().out == "The client runs. It can take pictures (ai\\defcon look).\n"


def test_what_a_program_reads_is_left_as_it_is(windows: None, capsys: pytest.CaptureFixture[str]) -> None:
    cli.Printer(True, "never").result({"hint": "defcon look"}, "It can take pictures (defcon look).")
    assert json.loads(capsys.readouterr().out) == {"hint": "defcon look"}


def test_the_first_error_of_a_newcomer_can_be_followed(windows: None, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    """Nothing runs yet, and the advice is to start a client. Typed as it stood, it started the game."""
    monkeypatch.setattr(launcher, "running", lambda: [])
    assert command(["status", "--api", "127.0.0.1:1"]) == 3
    said = capsys.readouterr().err
    assert "ai\\defcon client start" in said, said
    assert " defcon client start" not in said, said


def test_no_client_and_how_to_start_one(windows: None, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(launcher, "started_here", lambda: [])
    assert command(["client"]) == 0
    assert capsys.readouterr().out == "No client is running that was started here. Start one with: ai\\defcon client start\n"


@pytest.fixture
def one_client(server: Callable[..., TapeServer], monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> launcher.ClientInfo:
    """A game client that this package started, in the lobby of the recorded match."""
    for name in ("DEFCON_API", "DEFCON_API_TOKEN", "DEFCON_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DEFCON_AI_HOME", str(tmp_path / "home"))
    game = server("match", "lobby")
    info = launcher.ClientInfo(pid=4711, port=int(game.address.rpartition(":")[2]), name="Somebody", command=["defcon-headless"], log="client.log", started=0.0)
    monkeypatch.setattr(launcher, "started_here", lambda: [info])
    return info


def test_the_list_of_clients_says_who_plays_in_each(one_client: launcher.ClientInfo, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    """Two clients and two programs: which is whose was only to be had from `defcon doctor`."""
    monkeypatch.setattr(launcher, "sitter", lambda port: launcher.Sitter(pid=4242, born=1, program="defcon autopilot") if port == one_client.port else None)
    assert command(["client"]) == 0
    header, row = capsys.readouterr().out.splitlines()[:2]
    assert header.split() == ["port", "process", "phase", "match", "played", "by", "log"]
    assert row.startswith(str(one_client.port)) and re.search(r"defcon autopilot \(process 4242\)\s+client\.log$", row), row


def test_a_client_that_nobody_plays_in_says_so(one_client: launcher.ClientInfo, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(launcher, "sitter", lambda port: None)
    assert command(["client"]) == 0
    row = capsys.readouterr().out.splitlines()[1]
    assert re.search(r"\bnobody\s+client\.log$", row), row              # In its own column: the name of a folder may hold the word too


def test_programs_get_the_player_of_a_client_as_data(one_client: launcher.ClientInfo, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(launcher, "sitter", lambda port: launcher.Sitter(pid=4242, born=1, program="defcon-player"))
    assert command(["client", "--json"]) == 0
    listed: Any = json.loads(capsys.readouterr().out)
    assert listed["clients"][0]["played_by"] == {"pid": 4242, "born": 1, "program": "defcon-player"}
