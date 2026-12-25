"""`defcon doctor` looks at a computer and says what works. Here it looks at computers that the tests make up."""

from __future__ import annotations

import http.server
import json
import threading
from pathlib import Path
from typing import Iterator

import pytest

from defcon_ai import doctor, launcher
from defcon_ai.doctor import Finding
from defcon_ai.player import services


@pytest.fixture
def model_server() -> Iterator[str]:
    """Something that answers /v1/models the way Ollama and LM Studio do."""

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 - the name is given
            body = json.dumps({"object": "list", "data": [{"id": "qwen3.5:4b", "object": "model"}, {"id": "llava:7b"}]}).encode() if self.path == "/v1/models" else b"{}"
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_: object) -> None:
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/v1"
    finally:
        server.shutdown()
        server.server_close()


def test_models_of_a_server_are_listed(model_server: str) -> None:
    assert doctor.models_at(model_server) == ["qwen3.5:4b", "llava:7b"]


def test_no_server_is_not_an_error() -> None:
    assert doctor.models_at("http://127.0.0.1:9/v1", timeout=0.3) is None


def test_a_server_that_is_found_leads_to_a_command(model_server: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(doctor, "LOCAL_SERVERS", (("Ollama", model_server),))
    for _, variable in doctor.KEYS:
        monkeypatch.delenv(variable, raising=False)
    found = doctor.model_servers()
    assert [finding.mark for finding in found] == ["ok"]
    assert "qwen3.5:4b" in found[0].what
    lines = doctor.suggestions([Finding("ok", "The headless game client: defcon-headless"), *found])
    assert any(f"--base-url {model_server} --model qwen3.5:4b" in line for line in lines)


def test_keys_are_named_and_never_shown(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(doctor, "LOCAL_SERVERS", ())
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-api03-not-a-real-key-0123456789")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    text = doctor.report(doctor.model_servers())
    assert "ANTHROPIC_API_KEY" in text
    assert "sk-ant" not in text and "0123456789" not in text


def test_whoever_is_there_is_invited_to_one_table() -> None:
    client, key, sdk = Finding("ok", "The headless game client: x"), Finding("ok", "A key for Anthropic is in the environment (ANTHROPIC_API_KEY)"), Finding("ok", "Anthropic SDK 2.1: defcon-player can ask Claude")
    server = Finding("ok", "Ollama answers", data={"server": "Ollama", "base_url": "http://127.0.0.1:11434/v1", "models": ["qwen3.5:9b", "other"]})
    command = doctor.launcher.typed("defcon-table")
    assert f"    {command} claude qwen3.5:9b@http://127.0.0.1:11434/v1" in doctor.suggestions([client, key, sdk, server])
    assert f"    {command} claude" in doctor.suggestions([client, key, sdk]) and not any(command in line for line in doctor.suggestions([client, key])), "without the SDK there is no Claude"


def test_every_service_that_we_know_by_name_is_looked_for() -> None:
    assert {service.key for service in services.SERVICES.values() if service.key} | {"ANTHROPIC_API_KEY"} == {variable for _, variable in doctor.KEYS}


def test_without_a_game_client_nothing_is_suggested() -> None:
    assert doctor.suggestions([Finding("bad", "No headless game client: I cannot find defcon-headless."), Finding("ok", "MCP SDK 2.4.1: defcon-mcp can run")]) == []


def test_what_does_not_work_is_counted() -> None:
    text = doctor.report([Finding("ok", "Python 3.13"), Finding("bad", "No headless game client", "Set DEFCON_HEADLESS."), Finding("note", "No model server answers")])
    assert " !!  No headless game client" in text and "      Set DEFCON_HEADLESS." in text
    assert "1 thing will not work as it is" in text


def test_the_entry_for_mcp_clients_has_full_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    program, game = tmp_path / "defcon-headless", tmp_path / "defcon"
    (tmp_path / "data").mkdir()
    monkeypatch.setattr(launcher, "find_program", lambda explicit=None: [str(program)])
    monkeypatch.setattr(launcher, "find_game", lambda explicit=None: [str(game)])
    monkeypatch.delenv("DEFCON_DATA", raising=False)
    entry = doctor.mcp_config()["mcpServers"]["defcon"]
    assert Path(entry["command"]).is_absolute()
    # No DEFCON_HEADLESS beside the game: that variable means "never pictures" to the launcher, and Claude Desktop got none
    assert entry["env"] == {"DEFCON_DATA": str(tmp_path), "DEFCON_GAME": str(game)}


def test_without_a_game_that_draws_the_entry_names_the_client_without_pictures(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    program = tmp_path / "defcon-headless"
    (tmp_path / "data").mkdir()
    monkeypatch.setattr(launcher, "find_program", lambda explicit=None: [str(program)])
    monkeypatch.setattr(launcher, "find_game", lambda explicit=None: None)
    monkeypatch.delenv("DEFCON_DATA", raising=False)
    assert doctor.mcp_config()["mcpServers"]["defcon"]["env"] == {"DEFCON_HEADLESS": str(program), "DEFCON_DATA": str(tmp_path)}


def test_no_advice_names_a_package_on_an_index() -> None:
    """There is no project of our name on PyPI. Whoever registered it would have his code installed by everybody who follows such advice."""
    for extra in ("mcp", "anthropic", "all"):
        advice = doctor.how_to_install(extra)
        assert "defcon-ai[" not in advice and ("pip install" in advice or "install.bat" in advice)


def test_a_client_through_wine_is_named_without_wine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Claude Desktop starts the server in a folder of its own, from where the launcher finds no game. The path of the program is enough: it knows that this one takes Wine."""
    (tmp_path / "data").mkdir()
    monkeypatch.setattr(launcher, "find_program", lambda explicit=None: ["/usr/bin/wine", str(tmp_path / "defcon-headless.exe")])
    monkeypatch.setattr(launcher, "find_game", lambda explicit=None: None)
    monkeypatch.delenv("DEFCON_DATA", raising=False)
    assert doctor.mcp_config()["mcpServers"]["defcon"]["env"] == {"DEFCON_HEADLESS": str(tmp_path / "defcon-headless.exe"), "DEFCON_DATA": str(tmp_path)}


def test_a_server_that_is_up_but_lists_no_models_is_still_found(monkeypatch: pytest.MonkeyPatch) -> None:
    """hearth loads its model at the first request. Until then /health is all that it may answer."""

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 - the name is given
            body = b'{"status":"ok"}' if self.path == "/health" else b"not found"
            self.send_response(200 if self.path == "/health" else 404)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_: object) -> None:
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}/v1"
        monkeypatch.setattr(doctor, "LOCAL_SERVERS", (("hearth", url),))
        for _, variable in doctor.KEYS:
            monkeypatch.delenv(variable, raising=False)
        found = doctor.model_servers()
        assert found[0].mark == "ok" and found[0].data["models"] == ["local"]
        assert f"--base-url {url} --model local" in "\n".join(doctor.suggestions([Finding("ok", "The headless game client: x"), *found]))
    finally:
        server.shutdown()
        server.server_close()
