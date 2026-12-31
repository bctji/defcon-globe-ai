"""The world of a rehearsal: seven services at their real addresses, behind real encryption, and none of them is real. Behind each stands a stand-in from the tests that is as strict as the
documentation of the real one (`tests/unit/strict_services.py`, `tests/unit/test_harden_claude.py`). What the "models" say comes from `think`."""

from __future__ import annotations

import http.client
import json
import ssl
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

AI = Path(__file__).resolve().parents[2] / "ai"
sys.path[:0] = [str(AI / "src"), str(AI / "tests")]

from unit import test_harden_claude as anthropic  # noqa: E402
from unit.local_endpoint import call, say  # noqa: E402
from unit.strict_services import Cloud, DeepSeek, Google, Mistral, OpenAI, OpenRouter  # noqa: E402

NAMES = ("api.anthropic.com", "api.openai.com", "generativelanguage.googleapis.com", "api.x.ai", "api.deepseek.com", "api.mistral.ai", "openrouter.ai")
KEYS = {name: f"sk-the-right-key-for-{name.replace('.', '-')}-0123456789" for name in NAMES}
trouble: dict[str, str] = {}                    # A service that is "down", or whose account has "no money"
seen: list[tuple[str, str]] = []                # Every request: which service, and with which key


def think(name: str, body: dict[str, Any]) -> tuple[str, list[tuple[str, dict[str, Any]]]]:
    """It says hello and goodbye, answers Anna when she asks for an alliance, and has its staff answer an attack."""
    said = body.get("messages") or body["input"]
    content = said[-1].get("content") or said[-1].get("output") or ""
    text = content if isinstance(content, str) else " ".join(str(part.get("text") or "") for part in content if isinstance(part, dict))
    if body.get("tools"):
        wait: tuple[str, dict[str, Any]] = ("wait", {"seconds": 60})
        return "", [wait] if "ORDERS IN FORCE\\nNuclear weapons: when" in json.dumps(said) else [("command", {"release": "when_attacked"}), wait]
    if "Are you there?" in text:
        return "Yes.", []
    line = {"thought": "Everybody wants something.", "to": "all", "say": "", "deal": "none", "remember": "", "tell": ""}
    if "Say hello" in text:
        line["say"] = f"Good evening. I am {name}, a language model, and I like my cities where they are."
    elif "MATCH IS OVER" in text:
        line["say"] = "Good game, everybody."
    elif "an alliance?" in text.partition("WHAT IS NEW NOW")[2]:
        line |= {"to": "t1", "say": "Tempting. Show me your submarines first.", "remember": "Anna wants an alliance."}
    return json.dumps(line), []


class Grok(Cloud):
    model = "grok-4.7"

    def rule(self, body: dict[str, Any]) -> tuple[int, Any] | None:
        return None


class Claude(anthropic.Service):
    def play(self, handler: Any, act: Any, body: dict[str, Any]) -> None:
        text, wishes = think("Claude", body)
        content = [anthropic.thought(), *([anthropic.text(text)] if text else []),
                   *(anthropic.call(f"toolu_{len(self.requests)}_{place}", tool, **arguments) for place, (tool, arguments) in enumerate(wishes))]
        super().play(handler, anthropic.Answer(content, "tool_use" if wishes else "end_turn", model=body["model"]), body)


def _cloud(kind: type[Cloud], name: str, model: str = "") -> Cloud:
    def script(body: dict[str, Any], number: int) -> Any:
        text, wishes = think(name, body)
        return say(text, *(call(tool, **arguments) for tool, arguments in wishes))

    service = kind(script, **({"model": model} if model else {}))
    service.__enter__()
    return service


claude = Claude()
SITES: dict[str, tuple[Cloud, str]] = {
    "api.openai.com": (_cloud(OpenAI, "GPT"), "/v1"), "generativelanguage.googleapis.com": (_cloud(Google, "Gemini"), "/v1beta/openai"), "api.x.ai": (_cloud(Grok, "Grok"), "/v1"),
    "api.deepseek.com": (_cloud(DeepSeek, "DeepSeek", "deepseek-flash"), "/v1"), "api.mistral.ai": (_cloud(Mistral, "Mistral", "mistral-large-latest"), "/v1"),
    "openrouter.ai": (_cloud(OpenRouter, "Gemini"), "/api/v1")}
for _name, (_site, _) in SITES.items():
    _site.key = KEYS[_name]


class Door(BaseHTTPRequestHandler):
    """Takes everybody to the service whose name he has called."""

    protocol_version = "HTTP/1.1"

    def log_message(self, *_: Any) -> None:
        pass

    def answer(self, status: int, value: Any, kind: str = "application/json") -> None:
        data = value if isinstance(value, bytes) else json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def go(self) -> None:
        name = (self.headers.get("Host") or "").split(":")[0]
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        key = (self.headers.get("Authorization") or "").removeprefix("Bearer ") or self.headers.get("x-api-key") or ""
        seen.append((name, key))
        if trouble.get(name) == "down":
            return self.answer(503, {"error": {"message": "The server is overloaded.", "code": 503}})
        if trouble.get(name) == "no money" and self.command == "POST":
            return self.answer(429, {"error": {"message": "You exceeded your current quota, please check your plan and billing details.", "type": "insufficient_quota", "code": "insufficient_quota"}})
        if name == "api.anthropic.com":
            if key != KEYS[name]:
                return self.answer(401, {"type": "error", "error": {"type": "authentication_error", "message": "invalid x-api-key"}})
            if self.command == "GET":
                return self.answer(200, {"type": "model", "id": self.path.rsplit("/", 1)[-1], "display_name": "Claude", "created_at": "2026-11-01T00:00:00Z"})
            port, path = claude._server.server_address[1], self.path
        else:
            site, prefix = SITES[name]
            assert self.path.startswith(prefix), f"{name} has no {self.path}"
            asked = json.loads(body).get("model") if body else site.model
            if asked != site.model:
                return self.answer(404, [{"error": {"code": 404, "message": f"models/{asked} is not found.", "status": "NOT_FOUND"}}] if "google" in name else
                                   {"error": {"message": f"The model `{asked}` does not exist or you do not have access to it.", "code": "model_not_found"}})
            port, path = site.port, "/v1" + self.path.removeprefix(prefix)
        line = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
        line.request(self.command, path, body or None, {name: value for name, value in self.headers.items() if name.lower() not in ("host", "accept-encoding", "content-length", "connection")})
        got = line.getresponse()
        return self.answer(got.status, got.read(), got.getheader("Content-Type") or "application/json")

    do_GET = do_POST = go


def open_the_door(folder: Path) -> int:
    """Makes a certificate for all seven names, which nobody believes but the programs of this rehearsal, and answers at one port. `folder`/ca.pem is what they have to believe."""

    def openssl(*words: str) -> None:
        subprocess.run(["openssl", *words], cwd=folder, check=True, capture_output=True)

    (folder / "about").write_text(f"subjectAltName={','.join(f'DNS:{name}' for name in NAMES)}\nbasicConstraints=CA:FALSE\nkeyUsage=digitalSignature,keyEncipherment\nauthorityKeyIdentifier=keyid\n")
    openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-keyout", "ca.key", "-out", "ca.pem", "-subj", "/CN=Rehearsal", "-addext", "basicConstraints=critical,CA:TRUE",
            "-addext", "keyUsage=critical,keyCertSign,cRLSign")
    openssl("req", "-newkey", "rsa:2048", "-nodes", "-keyout", "site.key", "-out", "site.csr", "-subj", "/CN=rehearsal")
    openssl("x509", "-req", "-in", "site.csr", "-CA", "ca.pem", "-CAkey", "ca.key", "-CAcreateserial", "-days", "2", "-extfile", "about", "-out", "site.pem")
    door = ThreadingHTTPServer(("127.0.0.1", 0), Door)
    door.daemon_threads = True
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(folder / "site.pem", folder / "site.key")
    door.socket = context.wrap_socket(door.socket, server_side=True)
    threading.Thread(target=door.serve_forever, daemon=True).start()
    return door.server_address[1]
