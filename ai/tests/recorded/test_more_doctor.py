"""`defcon doctor` once more, with game clients that answer from a tape: it starts each once, asks who it is and stops it, and says who plays in those that run already."""

from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

import pytest

from defcon_ai import doctor, launcher
from defcon_ai.doctor import Finding
from defcon_ai.launcher import ClientInfo
from defcon_testkit import defect
from defcon_testkit.server import TapeServer, Trouble
from defcon_testkit.world import Clock

Serve = Callable[..., TapeServer]
Shelf = Callable[[TapeServer, TapeServer], list[str]]


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Clients and seats of these tests are nobody else's."""
    for name in [name for name in os.environ if name.startswith("DEFCON")]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("DEFCON_AI_HOME", str(tmp_path / "home"))


@pytest.fixture
def shelf(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Shelf:
    """The launcher does not start anything here, but hands out these two: the headless client, and the game itself. What it does is written down."""
    (tmp_path / "data").mkdir()

    def fill(headless: TapeServer, game: TapeServer) -> list[str]:
        done: list[str] = []
        names = {headless.port: "headless client", game.port: "game itself"}

        def start(eyes: bool, **_: Any) -> ClientInfo:
            port = (game if eyes else headless).port
            done.append(f"start the {names[port]}")
            return ClientInfo(0, port, "Doctor", [], f"{names[port]}.log", 0.0)

        monkeypatch.setattr(launcher, "find_program", lambda: [str(tmp_path / "defcon-headless")])
        monkeypatch.setattr(launcher, "find_game", lambda: [str(tmp_path / "defcon")])
        monkeypatch.setattr(launcher, "start", start)
        monkeypatch.setattr(launcher, "stop", lambda info: done.append(f"stop the {names[info.port]}"))
        return done

    return fill


def register(game: TapeServer) -> None:
    """Writes a client down as one that was started here."""
    info = ClientInfo(0, game.port, "", [], "", 0.0)
    info.file.parent.mkdir(parents=True, exist_ok=True)
    info.file.write_text(json.dumps(asdict(info)), encoding="utf-8")


# ---------------------------------------------------------------------------------------------------------------------
# Clients that the doctor starts


def test_each_client_is_started_once_and_stopped(server: Serve, shelf: Shelf) -> None:
    done = shelf(server("lobby", "idle"), server("pictures", "seeing"))
    found = [finding for finding in doctor.game_clients() if " starts " in finding.what]
    assert [(finding.mark, re.sub(r"in \d+\.\d s", "in N s", finding.what)) for finding in found] == [
        ("ok", "The headless client starts in N s and answers: Defcon 1.6, agent API version 1"),
        ("ok", "The game itself starts in N s and answers: Defcon 1.6, agent API version 1. It can take pictures")]
    assert done == ["start the headless client", "stop the headless client", "start the game itself", "stop the game itself"]


def test_a_game_that_cannot_draw_here_is_no_fault_but_told(server: Serve, shelf: Shelf) -> None:
    """On a server without a screen that is as it should be, and nobody expects the headless client to draw."""
    shelf(server("lobby", "idle"), server("lobby", "idle"))
    headless, game = (finding for finding in doctor.game_clients() if " starts " in finding.what)
    assert headless.mark == "ok" and "draw" not in headless.what
    assert game.mark == "note" and "It cannot draw on this computer, so models get the map as text." in game.what


def test_a_client_that_starts_and_hangs_up_is_stopped_as_well(server: Serve, shelf: Shelf) -> None:
    broken = server("lobby", "idle")
    broken.trouble("status", Trouble.DROP, Trouble.DROP)
    done = shelf(broken, server("pictures", "seeing"))
    found = next(finding for finding in doctor.game_clients() if "does not answer" in finding.what)
    assert found.mark == "bad" and found.what.startswith("The headless client starts, but") and "headless client.log" in found.advice
    assert "stop the headless client" in done


# ---------------------------------------------------------------------------------------------------------------------
# Clients that run already


def test_only_a_client_that_nobody_needs_is_to_be_stopped(server: Serve, monkeypatch: pytest.MonkeyPatch) -> None:
    free, taken, playing = server("lobby", "idle"), server("lobby", "idle"), server("match", "defcon3_scouting")
    for game in (free, taken, playing):
        register(game)
    assert launcher.sit(taken.port, "defcon-mcp")
    window = "The game with its window open answers on port 5030, and nobody plays in it from outside."
    monkeypatch.setattr(launcher, "whose", lambda: window)

    def told() -> dict[str, Finding]:
        return {finding.what: finding for finding in doctor.running_clients()}

    found = told()
    idle = f"A game client is running on port {free.port} (process 0): idle"
    assert set(found) == {idle, f"A game client is running on port {taken.port} (process 0): idle. defcon-mcp (process {os.getpid()}) plays in it",
                          f"A game client is running on port {playing.port} (process 0): playing", window}
    assert [finding.what for finding in found.values() if "client stop" in finding.advice] == [idle]
    monkeypatch.setattr(launcher, "DEFAULT_PORT", free.port)
    assert window not in told(), "who is in the list already is not told of twice"


# ---------------------------------------------------------------------------------------------------------------------
# What is wrong today


@defect("doctor.py:176", "the command that stops a client is not spelled by `launcher.typed`, as those at the end of the report are. In the folder of the game the Command Prompt "
        "of Windows takes `defcon` for Defcon.exe and starts the game")
def test_the_command_that_ends_a_client_can_be_typed_on_windows(server: Serve, monkeypatch: pytest.MonkeyPatch) -> None:
    register(server("lobby", "idle"))
    monkeypatch.setattr(launcher, "typed", lambda command="defcon": f"ai\\{command}")
    assert [finding.advice for finding in doctor.running_clients()] == ["Stop it with: ai\\defcon client stop --all"]


@defect("launcher.py:545-559, doctor.py:151-152", "a client of another version is taken for one that does not answer yet. After 40 seconds the doctor says that it does not "
        "start, and advises to look at the firewall. What it has to say about versions is never reached")
def test_a_game_of_another_version_is_called_that(server: Serve, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The very thing that goes wrong when somebody unpacks a new game and keeps the old folder `ai`."""
    program = tmp_path / "client.py"
    program.write_text("", encoding="utf-8")
    monkeypatch.setenv("DEFCON_HEADLESS", str(program))
    monkeypatch.setattr(launcher, "find_game", lambda: None)
    monkeypatch.setattr(launcher, "DEFAULT_PORT", 0)                    # Any that is free
    monkeypatch.setattr(launcher, "time", Clock())

    def popen(command: list[str], **_: Any) -> SimpleNamespace:
        """The program runs at once, and in this process."""
        game = server("lobby", "idle", port=int(command[command.index("--api-port") + 1]))
        game.answers["hello"] = lambda params: {"result": {"protocol": 2, "game": "Defcon", "version": "2.0", "headless": True}}
        return SimpleNamespace(pid=0, returncode=None, poll=lambda: None, kill=game.close)

    monkeypatch.setattr(subprocess, "Popen", popen)
    found = next(finding for finding in doctor.game_clients() if finding.what.startswith("The headless client"))
    assert found.mark == "bad" and "version 2" in f"{found.what} {found.advice}" and "firewall" not in found.advice
