"""`defcon doctor` once more, on computers that the tests make up: what is missing or wrong on each, and whether the commands that it recommends work there."""

from __future__ import annotations

import contextlib
import importlib.metadata
import os
import re
import shlex
import socket
import subprocess
import sys
import threading
import urllib.request
from http.client import HTTPException
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Iterator

import pytest
from .local_endpoint import Endpoint

from defcon_ai import cli, doctor, launcher, session
from defcon_ai.doctor import Finding
from defcon_ai.doctrine import Doctrine
from defcon_ai.launcher import LaunchFailure
from defcon_ai.player.main import build_parser as player_parser
from defcon_testkit import TESTS, defect


def install_sdks(monkeypatch: pytest.MonkeyPatch, **versions: str | None) -> None:
    """What pip says about the packages of others. None: that one is not there."""

    def version(package: str) -> str:
        found = versions.get(package)
        if found is None:
            raise importlib.metadata.PackageNotFoundError(package)
        return found

    monkeypatch.setattr(importlib.metadata, "version", version)


@pytest.fixture
def computer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A computer with both game clients and both SDKs, but no key and no model of its own. Returns the folder of the game, which lies in the current one.
    What the real computer has is out of sight, and whoever starts a client fails the test."""
    folder = tmp_path.resolve() / "DEFCON"
    (folder / "data").mkdir(parents=True)
    for name in (launcher.PROGRAM, launcher.GAME):
        (folder / name).write_text("#!/bin/sh\n", encoding="utf-8")
        (folder / name).chmod(0o755)
    for name in [*(name for name in os.environ if name.startswith("DEFCON")), *(variable for _, variable in doctor.KEYS)]:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DEFCON_AI_HOME", str(folder.parent / "home"))
    monkeypatch.setenv("DEFCON_HEADLESS", str(folder / launcher.PROGRAM))
    monkeypatch.setenv("PATH", str(folder.parent / "bin"))
    monkeypatch.setenv("no_proxy", "*")
    monkeypatch.chdir(folder.parent)
    monkeypatch.setattr(launcher, "_source_trees", lambda: [])
    monkeypatch.setattr(launcher, "own_addresses", lambda: [("192.168.1.20", "local network"), ("100.64.0.7", "Tailscale")])
    monkeypatch.setattr(launcher, "start", lambda **_: pytest.fail("A game client was started."))
    monkeypatch.setattr(doctor, "sys", SimpleNamespace(version_info=(3, 13, 1), executable=sys.executable))
    monkeypatch.setattr(doctor, "LOCAL_SERVERS", ())
    install_sdks(monkeypatch, mcp="2.4.1", anthropic="2.25.0")
    return folder


@pytest.fixture
def through_wine(computer: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The same with the package for Windows, on a computer with Wine. The current folder is that of the game."""
    if os.name == "nt":
        pytest.skip("On Windows the programs run by themselves")
    (computer / launcher.PROGRAM).rename(computer / "defcon-headless.exe")
    (computer / launcher.GAME).rename(computer / "Defcon.exe")
    wine = computer.parent / "bin" / "wine"
    wine.parent.mkdir()
    wine.write_text("#!/bin/sh\n", encoding="utf-8")
    wine.chmod(0o755)
    monkeypatch.delenv("DEFCON_HEADLESS")
    monkeypatch.chdir(computer)
    return computer


@contextlib.contextmanager
def somebody_at_a_port(answer: bytes) -> Iterator[str]:
    """A program that says this to everybody who connects, whatever he wants. Gives its address the way model servers are looked for."""
    with socket.create_server(("127.0.0.1", 0)) as listener:

        def serve() -> None:
            while True:
                try:
                    there, _ = listener.accept()
                except OSError:
                    return
                with there:
                    there.recv(65536)
                    there.sendall(answer)

        threading.Thread(target=serve, daemon=True).start()
        try:
            yield f"http://127.0.0.1:{listener.getsockname()[1]}/v1"
        finally:
            with contextlib.suppress(OSError):
                listener.shutdown(socket.SHUT_RDWR)     # Wakes the thread


def page(text: str, status: str = "200 OK") -> bytes:
    return f"HTTP/1.1 {status}\r\nContent-Length: {len(text)}\r\n\r\n{text}".encode()


# ---------------------------------------------------------------------------------------------------------------------
# What is there


def test_no_start_starts_nothing_and_a_remark_is_no_fault(computer: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A script that goes by the exit code hears that all is well where there is no model, too."""
    assert doctor.main(["--no-start"]) == 0
    said = capsys.readouterr().out
    assert " --  No model server answers on this computer" in said and "Everything that was looked at works." in said


def test_a_computer_without_a_game_client_does_not_work(computer: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setenv("DEFCON_HEADLESS", str(computer / "nothing"))
    (computer / launcher.GAME).unlink()
    assert doctor.main([]) == 1
    said = capsys.readouterr().out
    assert " !!  No headless game client: " in said and "1 thing will not work as it is" in said


@pytest.mark.parametrize("python, version, mark", [
    ((3, 13), None, "note"), ((3, 13), "1.26.0", "bad"), ((3, 13), "2.4.1", "ok"), ((3, 13), "3.0.0", "bad"), ((3, 10), "2.4.1", "note")])
def test_defcon_mcp_runs_with_version_2_of_its_sdk_only(computer: Path, monkeypatch: pytest.MonkeyPatch, python: tuple[int, int], version: str | None, mark: str) -> None:
    monkeypatch.setattr(doctor, "sys", SimpleNamespace(version_info=python))
    install_sdks(monkeypatch, mcp=version)
    found = next(finding for finding in doctor.python_and_packages() if "defcon-mcp" in finding.what)
    assert found.mark == mark
    commands = doctor.suggestions([Finding("ok", "The headless game client: defcon-headless"), found])
    assert any("doctor --mcp" in line for line in commands) == (mark == "ok")


def test_what_is_missing_is_installed_from_our_own_folder(computer: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Without the folder pip would ask the internet for a package of this name, and there is none, or somebody else's."""
    install_sdks(monkeypatch)

    def folders() -> dict[str, str]:
        """For each extra that is missing, where pip is told to take it from."""
        told = [re.search(r'pip install -e "(.+)\[(\w+)\]"', finding.advice) for finding in doctor.python_and_packages() if finding.advice]
        return {match[2]: match[1] for match in told if match}

    for extra, folder in folders().items():
        assert re.search(rf'^name = "defcon-ai"$[\s\S]*^{extra} = \[', (Path(folder) / "pyproject.toml").read_text("utf-8"), re.M)
    monkeypatch.chdir(TESTS.parent.parent)
    assert folders() == dict.fromkeys(("mcp", "anthropic"), TESTS.parent.name), "for whoever is in the folder of the game it is as short as in the README"


@pytest.mark.parametrize("named, mark", [(None, "ok"), ("DEFCON", "ok"), ("DEFCON/data", "bad"), (".", "bad")])
def test_the_folder_of_the_game_is_the_one_with_data_in_it(computer: Path, monkeypatch: pytest.MonkeyPatch, named: str | None, mark: str) -> None:
    """Without it a client finds no cities. If nobody names it, it is found from where the programs are."""
    if named:
        monkeypatch.setenv("DEFCON_DATA", str(computer.parent / named))
    found = next(finding for finding in doctor.game_clients(start=False) if " data" in finding.what)
    assert found.mark == mark and found.data == ({"folder": str(computer)} if mark == "ok" else {})


def test_with_wine_the_folder_is_that_of_the_game(through_wine: Path) -> None:
    headless, game, data = doctor.game_clients(start=False)
    assert headless.what.endswith(f"defcon-headless.exe (through {through_wine.parent / 'bin' / 'wine'})") and "Defcon.exe (through " in game.what
    assert data.mark == "ok" and data.data == {"folder": str(through_wine)}


def test_friends_are_told_the_port_of_the_match(computer: Path) -> None:
    """The one that is taken when somebody joins and names none. The API has another."""
    [found] = doctor.network()
    assert found.what == f"Friends can reach this computer at 192.168.1.20 (local network), 100.64.0.7 (Tailscale). Matches use UDP port {session.GAME_PORT}"


# ---------------------------------------------------------------------------------------------------------------------
# Models


def test_models_and_keys_are_looked_for_where_the_readme_says() -> None:
    readme, local = ((TESTS.parent / name).read_text("utf-8") for name in ("README.md", "docs/LOCAL_MODELS.md"))
    rows = re.findall(r"^\| ([^|]+) \| (`http://localhost[^|]+) \|", readme, re.M)
    told = {name: url for names, urls in rows for name, url in zip(names.split(", "), re.findall(r"`(.+?)`", urls))}
    looked = dict(doctor.LOCAL_SERVERS)
    assert f"The address is `{looked.pop('hearth')}`" in local
    assert told == looked
    assert all(f"`{variable}`" in readme for _, variable in doctor.KEYS)


@pytest.mark.parametrize("answer", [b"", page("<html>It works!</html>"), page("no such page", "404 Not Found")], ids=["silence", "a web page", "not found"])
def test_not_everybody_at_a_usual_port_is_a_model_server(computer: Path, monkeypatch: pytest.MonkeyPatch, answer: bytes) -> None:
    """8000 and 8080 are where people try out their web pages."""
    with somebody_at_a_port(answer) as url:
        monkeypatch.setattr(doctor, "LOCAL_SERVERS", (("hearth", url), ("vLLM", url)))
        [found] = doctor.model_servers()
    assert found.mark == "note" and found.what.startswith("No model server answers on this computer")


@pytest.mark.parametrize("sdk, key, plays", [("2.25.0", "a key", True), (None, "a key", False), ("2.25.0", None, False), ("2.25.0", " ", False)])
def test_claude_is_recommended_only_where_it_can_play(computer: Path, monkeypatch: pytest.MonkeyPatch, sdk: str | None, key: str | None, plays: bool) -> None:
    install_sdks(monkeypatch, anthropic=sdk)
    if key is not None:
        monkeypatch.setenv("ANTHROPIC_API_KEY", key)
    assert ("Claude plays, with your key:" in doctor.suggestions(doctor.examine(start=False))) == plays


# ---------------------------------------------------------------------------------------------------------------------
# What to do now


def test_every_command_that_is_recommended_is_understood(computer: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """By the programs themselves. Each is spelled the way that this computer needs, which the @ stands for."""
    monkeypatch.setattr(launcher, "typed", lambda command="defcon": f"@{command}")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "a key")
    with Endpoint(kind="ollama", model="qwen3.5:4b") as server:
        monkeypatch.setattr(doctor, "LOCAL_SERVERS", (("Ollama", server.url),))
        commands = [shlex.split(line) for line in doctor.suggestions(doctor.examine(start=False)) if line.startswith("    ")]
    assert {program for program, *_ in commands} == {"@defcon", "@defcon-player"} and len(commands) >= 8
    for program, *words in commands:
        understood = (cli.build_parser() if program == "@defcon" else player_parser()).parse_args(words)
        for change in getattr(understood, "changes", []):
            name, _, word = change.partition("=")
            assert getattr(Doctrine().changed({name: word}), name) == word
        for territory in getattr(understood, "territory", None) or []:
            assert session.territory_name(territory) == territory


def test_the_entry_for_mcp_clients_starts_our_server(computer: Path) -> None:
    """Where the command `defcon-mcp` is not on the PATH, as on most Windows computers. Claude Desktop starts it anywhere, and does not know what we know here."""
    entry = doctor.mcp_config()["mcpServers"]["defcon"]
    source = str(Path(doctor.__file__).resolve().parent.parent)
    started = subprocess.run([entry["command"], *entry["args"], "--help"], env={**os.environ, "PYTHONPATH": source}, capture_output=True, text=True, timeout=60)
    assert started.returncode == 0 and started.stdout.startswith("usage: defcon-mcp"), started.stderr


# ---------------------------------------------------------------------------------------------------------------------
# What is wrong today


@defect("doctor.py:187-190, 199", "a program that speaks no HTTP (ssh, gRPC), an answer that breaks off and JSON that means something else raise what is not caught here, "
        "and the doctor ends in a traceback", raises=(HTTPException, TypeError))
@pytest.mark.parametrize("answer", [b"SSH-2.0-OpenSSH_9.9\r\n", bytes.fromhex("00000c040000000000000300000064000400100000"), page('{"data": []}')[:-5], page('{"data": 5}')],
                         ids=["ssh", "gRPC", "breaks off", "another JSON"])
def test_whatever_is_at_a_usual_port_does_not_end_the_doctor(computer: Path, monkeypatch: pytest.MonkeyPatch, answer: bytes) -> None:
    with somebody_at_a_port(answer) as url:
        monkeypatch.setattr(doctor, "LOCAL_SERVERS", (("hearth", url),))
        assert [finding.mark for finding in doctor.model_servers()] == ["note"]


@defect("doctor.py:185, 196", "where the environment names a proxy the doctor asks that one for the servers of this computer, and finds none of them. It says of itself that "
        "it asks nobody else, and `defcon-player` leaves the proxy out")
def test_a_server_on_this_computer_is_not_asked_through_a_proxy(computer: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("http_proxy", "HTTP_PROXY", "all_proxy"):
        monkeypatch.setenv(name, "http://127.0.0.1:9")
    for name in ("no_proxy", "NO_PROXY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(urllib.request, "_opener", None)                    # It looks at the environment only once
    with Endpoint(kind="ollama", model="qwen3.5:4b") as server:
        assert doctor.models_at(server.url) == ["qwen3.5:4b"]


@defect("doctor.py:239-241", "a client that was found counts, also if it did not start a moment ago: the report ends with commands that the doctor has just seen fail")
def test_no_match_is_recommended_where_no_client_starts(computer: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def start(**_: Any) -> None:
        raise LaunchFailure("The client ended at once with code 1. It said: nothing")

    monkeypatch.setattr(launcher, "start", start)
    assert [line for line in doctor.suggestions(doctor.examine()) if " client start" in line or " host " in line] == []


@defect("doctor.py:114-116, 268-270", "DEFCON_DATA is taken as it is written. With ~, which the launcher understands, the data is said to be missing where everything works. "
        "A path that begins in the current folder goes into the entry for Claude Desktop, which starts the server in another one")
@pytest.mark.parametrize("written", ["~/DEFCON", "DEFCON"])
def test_the_folder_of_the_game_may_be_written_short(computer: Path, monkeypatch: pytest.MonkeyPatch, written: str) -> None:
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(computer.parent))
    monkeypatch.setenv("DEFCON_DATA", written)
    found = next(finding for finding in doctor.game_clients(start=False) if " data" in finding.what)
    assert found.mark == "ok" and Path(doctor.mcp_config()["mcpServers"]["defcon"]["env"]["DEFCON_DATA"]).expanduser() == computer


@defect("doctor.py:266-267", "a client that runs through Wine is left out of the entry, in the belief that the launcher finds it again. It does so only if it is started in the "
        "folder of the game, or this package lies in there. The path of the .exe would do: the launcher adds Wine by itself", raises=LaunchFailure)
def test_the_entry_leads_to_a_client_that_runs_through_wine(through_wine: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    program = launcher.find_program()
    environment = doctor.mcp_config()["mcpServers"]["defcon"]["env"]
    monkeypatch.chdir(through_wine.parent)
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    assert launcher.find_program() == program
