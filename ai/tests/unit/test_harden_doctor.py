"""`defcon doctor` on computers with something unusual: strangers at the ports of model servers, a proxy, clients that do not start, short paths, Wine, another version of the game."""

from __future__ import annotations

import contextlib
import json
import os
import socket
import threading
import urllib.request
from pathlib import Path
from typing import Any, Iterator

import pytest

from defcon_ai import doctor, launcher
from defcon_ai.client import PROTOCOL
from defcon_ai.doctor import Finding
from defcon_ai.errors import ApiError, NotReachable
from defcon_ai.launcher import LaunchFailure


@pytest.fixture
def computer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A computer with both game clients in one folder, which lies in the current one, and nothing else. Whoever starts a client fails the test."""
    folder = tmp_path.resolve() / "DEFCON"
    (folder / "data").mkdir(parents=True)
    for name in (launcher.PROGRAM, launcher.GAME):
        (folder / name).write_text("#!/bin/sh\n", encoding="utf-8")
        (folder / name).chmod(0o755)
    for name in [*(name for name in os.environ if name.startswith("DEFCON")), *(variable for _, variable in doctor.KEYS)]:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DEFCON_AI_HOME", str(folder.parent / "home"))
    monkeypatch.setenv("PATH", str(folder.parent / "bin"))
    monkeypatch.setenv("DEFCON_HEADLESS", str(folder / launcher.PROGRAM))
    monkeypatch.chdir(folder.parent)
    monkeypatch.setattr(launcher, "_source_trees", lambda: [])
    monkeypatch.setattr(launcher, "own_addresses", lambda: [])
    monkeypatch.setattr(launcher, "running", lambda: [])
    monkeypatch.setattr(launcher, "whose", lambda *_: None)
    monkeypatch.setattr(launcher, "start", lambda **_: pytest.fail("A game client was started."))
    monkeypatch.setattr(doctor, "LOCAL_SERVERS", ())
    return folder


@contextlib.contextmanager
def somebody(*answers: bytes) -> Iterator[tuple[str, list[bytes]]]:
    """A program that gives these answers one after the other, the last one again and again, whatever is said to it. Its address, and what it has heard."""
    heard: list[bytes] = []
    with socket.create_server(("127.0.0.1", 0)) as listener:

        def serve() -> None:
            while True:
                try:
                    there, _ = listener.accept()
                except OSError:
                    return
                with there, contextlib.suppress(OSError):
                    heard.append(there.recv(65536))
                    there.sendall(answers[min(len(heard), len(answers)) - 1])

        threading.Thread(target=serve, daemon=True).start()
        try:
            yield f"http://127.0.0.1:{listener.getsockname()[1]}/v1", heard
        finally:
            with contextlib.suppress(OSError):
                listener.shutdown(socket.SHUT_RDWR)         # Wakes the thread


def page(body: Any, status: str = "200 OK", more: str = "") -> bytes:
    text = body if isinstance(body, str) else json.dumps(body)
    return f"HTTP/1.1 {status}\r\n{more}Content-Length: {len(text.encode())}\r\n\r\n{text}".encode()


# ---------------------------------------------------------------------------------------------------------------------
# Who is at the usual ports of model servers


@pytest.mark.parametrize("answer", [b"SSH-2.0-OpenSSH_9.9\r\n", bytes.fromhex("00000c040000000000000300000064000400100000"), b"", page({"data": [{"id": "x"}]})[:-6], page({"data": 5}), page([1, 2]), page("7"),
                                    page({"status": "fine"}), page("<html>My blog</html>"), page("\udce4".encode("utf-8", "surrogateescape").decode("latin-1")), page("no", "404 Not Found"), page("no", "401 Unauthorized")],
                         ids=["ssh", "gRPC", "silence", "breaks off", "another JSON", "a list", "a number", "another API", "a page", "a strange letter", "nothing here", "locked"])
def test_a_stranger_at_a_usual_port_is_no_model_server_and_does_no_harm(computer: Path, monkeypatch: pytest.MonkeyPatch, answer: bytes) -> None:
    with somebody(answer) as (url, _):
        monkeypatch.setattr(doctor, "LOCAL_SERVERS", (("hearth", url), ("vLLM", url)))
        assert doctor.models_at(url) is None and not doctor.is_healthy(url)
        assert [finding.what for finding in doctor.model_servers()] == ["No model server answers on this computer (hearth, Ollama, LM Studio, llama.cpp, vLLM)."]


@pytest.mark.parametrize("entries", [[], None], ids=["empty", "null"])
def test_a_server_without_a_model_is_one_all_the_same(computer: Path, monkeypatch: pytest.MonkeyPatch, entries: Any) -> None:
    """Ollama says null as long as nobody has pulled one."""
    with somebody(page({"object": "list", "data": entries})) as (url, _):
        monkeypatch.setattr(doctor, "LOCAL_SERVERS", (("Ollama", url),))
        assert [finding.what for finding in doctor.model_servers()] == [f"Ollama answers at {url}, but it has no model yet."]


def test_a_proxy_is_not_asked_for_the_servers_of_this_computer(computer: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """It would look for them on its own computer, and the doctor says of itself that it asks nobody else."""
    with somebody(page({"data": []})) as (proxy, asked), somebody(page({"data": [{"id": "qwen3.5:4b"}]})) as (url, _):
        for name in ("http_proxy", "HTTP_PROXY", "all_proxy", "ALL_PROXY"):
            monkeypatch.setenv(name, proxy.removesuffix("/v1"))
        for name in ("no_proxy", "NO_PROXY"):
            monkeypatch.delenv(name, raising=False)
        monkeypatch.setattr(urllib.request, "_opener", None)            # Python looks at the environment only once
        assert doctor.models_at(url) == ["qwen3.5:4b"] and asked == []


def test_nobody_leads_the_doctor_to_another_computer(computer: Path) -> None:
    with somebody(page({"data": [{"id": "from elsewhere"}]})) as (elsewhere, asked), somebody(page("", "302 Found", f"Location: {elsewhere}/models\r\n")) as (url, _):
        assert doctor.models_at(url) is None and asked == []


def test_a_model_that_can_play_is_recommended() -> None:
    """Many have one beside it that only turns texts into numbers, and lists come in no order."""
    server = Finding("ok", "Ollama answers", data={"server": "Ollama", "base_url": "http://localhost:11434/v1", "models": ["nomic-embed-text:latest", "bge-m3", "whisper-large", "qwen3.5:4b", "llava:7b"]})
    assert any(line.endswith("--model qwen3.5:4b") for line in doctor.suggestions([Finding("ok", "The headless game client: x"), server]))
    server.data["models"] = ["mxbai-embed-large"]
    assert any(line.endswith("--model mxbai-embed-large") for line in doctor.suggestions([Finding("ok", "The headless game client: x"), server])), "better than nothing, and he sees what it is"


# ---------------------------------------------------------------------------------------------------------------------
# The game


def test_nothing_is_recommended_that_was_just_seen_to_fail(computer: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def start(**_: Any) -> None:
        raise LaunchFailure("The client ended at once with code 1. It said: nothing")

    monkeypatch.setattr(launcher, "start", start)
    findings = doctor.game_clients()
    assert [finding.mark for finding in findings] == ["ok", "ok", "ok", "bad", "bad"] and doctor.suggestions(findings) == []
    assert doctor.suggestions(doctor.game_clients(start=False)) != [], "what was not tried may well work"


@pytest.mark.parametrize("failing, command", [("The headless client does not start: it ended", "client start --eyes"), ("The game itself starts, but does not answer: it hangs", "client start")])
def test_one_client_that_works_is_enough(failing: str, command: str) -> None:
    found = [Finding("ok", "The headless game client: /games/defcon-headless"), Finding("ok", "The game itself, which can draw pictures for models that see: /games/defcon")]
    lines = doctor.suggestions([*found, Finding("bad", failing)])
    assert lines[1].endswith(command)


def test_a_client_of_another_version_is_called_that(computer: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Somebody has unpacked a new game and kept the old folder `ai`. The firewall has nothing to do with it."""
    def start(**_: Any) -> None:
        raise LaunchFailure("The client does not answer after 40 seconds. It said: nothing") from ApiError("The game speaks version 2 of the agent API, this program version 1. Update the older one.", "protocol_mismatch")

    monkeypatch.setattr(launcher, "start", start)
    tried = doctor.game_clients()[-2:]
    for finding in tried:
        assert finding.mark == "bad" and "speaks version 2" in finding.what and "does not start" not in finding.what
        assert finding.advice == f'This package speaks version {PROTOCOL} of the agent API. Take the folder "ai" from the same package as the game.'


def test_a_client_that_really_does_not_answer_is_a_matter_for_the_firewall(computer: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def start(**_: Any) -> None:
        raise LaunchFailure("The client does not answer after 40 seconds. It said: nothing") from NotReachable("Nobody is there.")

    monkeypatch.setattr(launcher, "start", start)
    assert "firewall" in doctor.game_clients()[-1].advice


@pytest.mark.parametrize("written", ["~/DEFCON", "DEFCON", "./DEFCON/"])
def test_the_folder_of_the_game_may_be_written_short(computer: Path, monkeypatch: pytest.MonkeyPatch, written: str) -> None:
    """The launcher reads it so. And Claude Desktop starts the server in another folder, so it gets the full path."""
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(computer.parent))
    monkeypatch.setenv("DEFCON_DATA", written)
    found = next(finding for finding in doctor.game_clients(start=False) if " data" in finding.what)
    assert found.mark == "ok" and found.data["folder"] == str(computer)
    assert doctor.mcp_config()["mcpServers"]["defcon"]["env"]["DEFCON_DATA"] == str(computer)


@pytest.mark.skipif(os.name == "nt", reason="there the programs run by themselves")
@pytest.mark.parametrize("draws, together", [(True, True), (False, True), (False, False)], ids=["with the game", "the client alone", "the data elsewhere"])
def test_the_entry_for_another_program_leads_to_the_same_client_through_wine(computer: Path, monkeypatch: pytest.MonkeyPatch, draws: bool, together: bool) -> None:
    """Whoever reads the entry starts the server in a folder from which nothing is found by itself."""
    (computer / launcher.PROGRAM).rename(computer / "defcon-headless.exe")
    (computer / launcher.GAME).rename(computer / "Defcon.exe")
    if not draws:
        (computer / "Defcon.exe").unlink()
    wine = computer.parent / "bin" / "wine"
    wine.parent.mkdir()
    wine.write_text("#!/bin/sh\n", encoding="utf-8")
    wine.chmod(0o755)
    monkeypatch.setenv("DEFCON_HEADLESS", str(computer / "defcon-headless.exe"))
    if not together:
        (computer / "data").rename(computer.parent / "data")
        monkeypatch.setenv("DEFCON_DATA", str(computer.parent))
    program, game, environment = launcher.find_program(), launcher.find_game(), doctor.mcp_config()["mcpServers"]["defcon"]["env"]
    assert program == [str(wine), str(computer / "defcon-headless.exe")] and (game is not None) == draws
    monkeypatch.delenv("DEFCON_HEADLESS")
    (elsewhere := computer.parent / "elsewhere").mkdir()
    monkeypatch.chdir(elsewhere)
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    assert launcher.find_program() == program and launcher.find_game() == game


@pytest.mark.skipif(os.name == "nt", reason="there the script is not looked for")
def test_the_entry_has_the_full_path_of_our_command(computer: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Somebody has a folder on his PATH that begins in the current one."""
    script = computer.parent / "tools" / "defcon-mcp"
    script.parent.mkdir()
    script.write_text("#!/bin/sh\n", encoding="utf-8")
    script.chmod(0o755)
    monkeypatch.setenv("PATH", "tools")
    assert doctor.mcp_config()["mcpServers"]["defcon"]["command"] == str(script)


def test_the_command_that_stops_a_client_is_spelled_for_this_computer(computer: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """In the folder of the game, the Command Prompt of Windows takes the bare word `defcon` for Defcon.exe and starts the game."""
    class Idle:
        def __init__(self, **_: Any) -> None:
            pass

        def __enter__(self) -> "Idle":
            return self

        def __exit__(self, *_: object) -> None:
            pass

        def status(self) -> Any:
            return type("Status", (), {"phase": "idle"})

    monkeypatch.setattr(launcher, "running", lambda: [launcher.ClientInfo(1, 5999, "", [], "", 0.0)])
    monkeypatch.setattr(doctor, "GameClient", Idle)
    monkeypatch.setattr(launcher, "typed", lambda command="defcon": f"ai\\{command}")
    assert [finding.advice for finding in doctor.running_clients()] == ["Stop it with: ai\\defcon client stop --all"]
