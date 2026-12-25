"""Claude with a sign-in instead of a key, somebody else who answers in the service's place, and a program that is told to end while Claude thinks.

The service is a small stand-in on this computer. The sign-in is a file as `ant auth login` leaves it, with tokens that are none.
"""

from __future__ import annotations

import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Iterator

import pytest

pytest.importorskip("anthropic", reason="comes with the part [anthropic] of this package")

from defcon_ai.player import claude
from defcon_ai.player.claude import Claude
from defcon_ai.player.keys import Secret
from defcon_ai.player.model import Message, ModelFailure

HELLO = Message(text="SITUATION: DEFCON 5.")
MODEL = {"type": "model", "id": claude.DEFAULT_MODEL, "display_name": "Claude Opus 5.6", "created_at": "2026-01-01T00:00:00Z"}
YES = {"id": "msg_1", "type": "message", "role": "assistant", "model": claude.DEFAULT_MODEL, "content": [{"type": "text", "text": "Yes."}], "stop_reason": "end_turn",
       "usage": {"input_tokens": 1000, "output_tokens": 100}}


def error(type: str, message: str = "No.") -> dict[str, Any]:
    return {"type": "error", "error": {"type": type, "message": message}}


class Service:
    """Answers as the test says: status and body for each request, the last one again and again. A body can also be something to do."""

    def __init__(self) -> None:
        self.script: list[tuple[int, Any]] = [(200, YES)]
        self.asked: list[tuple[str, str]] = []          # Path, and with whose token
        self.bodies: list[dict[str, Any]] = []
        self.kind = "application/json"
        self.waits, self.gone = threading.Event(), threading.Event()            # Somebody waits for an answer that does not come. He has hung up
        service = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                service.bodies.append(json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"{}"))
                service.asked.append((self.path.partition("?")[0], self.headers.get("authorization", self.headers.get("x-api-key", ""))))
                status, body = service.script[min(len(service.asked), len(service.script)) - 1]
                if callable(body):
                    body = body()
                if body is None:
                    self.wait_for_the_end()
                    return
                self.send_response(status)
                self.send_header("content-type", service.kind)
                self.end_headers()
                self.wfile.write(body.encode() if isinstance(body, str) else json.dumps(body).encode())

            do_GET = do_POST

            def wait_for_the_end(self) -> None:
                self.send_response(200)
                self.send_header("content-type", "text/event-stream")
                self.end_headers()
                self.wfile.write(b'event: ping\ndata: {"type": "ping"}\n\n')
                service.waits.set()
                try:
                    for _ in range(200):
                        self.wfile.write(b'event: ping\ndata: {"type": "ping"}\n\n')
                        time.sleep(0.05)
                except OSError:
                    service.gone.set()

            def log_message(self, *_: object) -> None: ...

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        threading.Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


@pytest.fixture
def service(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Service]:
    """Whatever this computer knows of the real service is out of reach."""
    for name in [name for name in os.environ if name.startswith("ANTHROPIC_") or name.lower().endswith("_proxy")]:
        monkeypatch.delenv(name)
    for name in ("HOME", "USERPROFILE", "APPDATA"):
        monkeypatch.setenv(name, str(tmp_path))
    running = Service()
    monkeypatch.setenv("ANTHROPIC_BASE_URL", running.url)
    monkeypatch.setenv("ANTHROPIC_CONFIG_DIR", str(tmp_path))
    yield running
    running.close()


@pytest.fixture
def signed_in(tmp_path: Path) -> Callable[..., None]:
    """Leaves a token that is good for so many seconds, and another one to renew it with."""
    def leave(token: str, left: float = 3600.0) -> None:
        for name, value in {"configs": {"version": "1.0", "authentication": {"type": "user_oauth", "client_id": "nobody"}},
                            "credentials": {"version": "1.0", "type": "oauth_token", "access_token": token, "refresh_token": "for-renewing", "expires_at": int(time.time() + left)}}.items():
            (tmp_path / name).mkdir(exist_ok=True)
            file = tmp_path / name / "default.json"
            file.write_text(json.dumps(value), encoding="utf-8")
            file.chmod(0o600)

    return leave


def mind(key: str | None = None) -> Claude:
    made = Claude(key=Secret(key) if key else None)
    made.begin("You play DEFCON.", [])
    return made


# ---------------------------------------------------------------------------------------------------------------------
# A sign-in


@pytest.mark.parametrize("ask, answer", [(lambda one: one.send(HELLO, 20.0).text, YES), (lambda one: one.check(), MODEL)], ids=["in the match", "before it"])
def test_a_sign_in_that_somebody_else_has_renewed_goes_on_with_the_new_token(service: Service, signed_in: Any, ask: Callable[[Claude], Any], answer: Any) -> None:
    """Two players of the same person, or `ant` in the next window. The one who renews makes the token of the other worthless."""
    signed_in("the-first-token")
    service.script = [(401, lambda: (signed_in("the-second-token"), error("authentication_error"))[1]), (200, answer)]
    assert ask(mind()) in ("Yes.", "Claude Opus 5.6 is ready.")
    assert [token for _, token in service.asked] == ["Bearer the-first-token", "Bearer the-second-token"]


def test_a_sign_in_that_is_really_over_is_tried_twice_and_no_more(service: Service, signed_in: Any) -> None:
    signed_in("a-token")
    service.script = [(401, error("authentication_error", "This token is not good."))]
    with pytest.raises(ModelFailure, match="does not accept the key: This token is not good") as failed:
        mind().send(HELLO, 20.0)
    assert failed.value.kind == "key" and len(service.asked) == 2


def test_a_key_does_not_change_so_it_is_tried_once(service: Service) -> None:
    service.script = [(401, error("authentication_error"))]
    with pytest.raises(ModelFailure) as failed:
        mind("no-key-at-all").send(HELLO, 20.0)
    assert failed.value.kind == "key" and len(service.asked) == 1


@pytest.mark.parametrize("status, kind, said", [(503, "away", "could not renew your sign-in just now (503)"), (429, "away", "could not renew your sign-in just now (429)"),
                                                (400, "key", "does not renew your sign-in any more (400). Sign in again with `ant auth login`"), (401, "key", "any more (401)")])
def test_a_sign_in_that_cannot_be_renewed(service: Service, signed_in: Any, status: int, kind: str, said: str) -> None:
    """A match can last longer than a token. A service that is busy will do it in a minute; one that refuses will not, and the person has to know."""
    signed_in("too-old", left=-10.0)
    service.script = [(status, error("overloaded_error" if kind == "away" else "invalid_grant"))]
    with pytest.raises(ModelFailure) as failed:
        mind().send(HELLO, 20.0)
    assert failed.value.kind == kind and said in failed.value.message


def test_whoever_has_neither_hears_of_both_ways_in(service: Service, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_CONFIG_DIR")
    with pytest.raises(ModelFailure, match="ant auth login") as failed:
        mind().send(HELLO, 20.0)
    assert failed.value.kind == "key" and "ANTHROPIC_API_KEY" in failed.value.message and service.asked == []


# ---------------------------------------------------------------------------------------------------------------------
# Somebody else answers


@pytest.mark.parametrize("body, kind", [("<html><h1>Blocked</h1></html>", "text/html"), ("<html>Blocked</html>", "application/json"), ({"status": "fine"}, "application/json"), ([1], "application/json"), ("", "application/json")],
                         ids=["a page", "a page that calls itself JSON", "another API", "a list", "nothing"])
def test_what_is_no_model_is_not_ready(service: Service, body: Any, kind: str) -> None:
    """Whoever reads "ready" lets the match begin. It can still work, if only this question is not known to a gateway, so it is a remark and no failure."""
    service.script, service.kind = [(200, body)], kind
    said = mind("no-key-at-all").check()
    assert said is not None and "is ready" not in said and "The match will show whether it works." in said


def test_the_page_of_a_gateway_is_told_in_a_line(service: Service) -> None:
    page = "<html><head><style>p { color: red }</style><title>502 Bad Gateway</title></head>" + "<p>Please try again\n in a few minutes.</p>" * 200 + "</html>"
    service.script, service.kind = [(502, page)], "text/html"
    with pytest.raises(ModelFailure) as failed:
        mind("no-key-at-all").send(HELLO, 20.0)
    message = failed.value.message
    assert "(502)" in message and "502 Bad Gateway Please try again in a few minutes." in message and "<" not in message and "color" not in message and "\n" not in message and len(message) < 500


def test_a_long_complaint_of_the_service_is_cut_and_a_short_one_is_not(service: Service) -> None:
    short = "messages.3: `tool_use` ids were found without `tool_result` blocks immediately after: toolu_01."
    for complaint in (short, "tools.0.input_schema: " + "this is not allowed, " * 100):
        service.script = [(400, error("invalid_request_error", complaint))]
        with pytest.raises(ModelFailure, match="Anthropic refused the request: ") as failed:
            mind("no-key-at-all").send(HELLO, 20.0)
        assert complaint[:60] in failed.value.message and (failed.value.message.endswith(complaint) if complaint is short else len(failed.value.message) < 500)


def test_why_nobody_can_be_reached(service: Service, monkeypatch: pytest.MonkeyPatch) -> None:
    """A wrong name, a refused connection and a certificate that is not trusted are three different things to do for the person who reads the log."""
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://127.0.0.1:9")
    with pytest.raises(ModelFailure, match="Anthropic cannot be reached: ") as failed:
        mind("no-key-at-all").send(HELLO, 20.0)
    assert failed.value.kind == "away" and "refused" in failed.value.message.lower() and "APIConnectionError" not in failed.value.message


# ---------------------------------------------------------------------------------------------------------------------
# How long it thinks


@pytest.mark.parametrize("begun, said", [(SimpleNamespace(content=[], usage=None, model=None), "The connection broke in the middle of Claude's answer."), (None, "Anthropic cannot be reached: peer closed connection")])
@pytest.mark.parametrize("library", ["httpx", "httpx2"])
def test_what_the_first_versions_of_the_sdk_say_about_a_broken_connection(library: str, begun: Any, said: str) -> None:
    """They pass on what the library below them says, once an answer has begun to come in."""
    error = type("RemoteProtocolError", (Exception,), {"__module__": library})("peer closed connection")
    failure = mind("test")._failure(error, SimpleNamespace(begun=begun, connected=True), 16_000, 60.0, 1.0)     # type: ignore[arg-type]
    assert isinstance(failure, ModelFailure) and (failure.kind, failure.message) == ("away", said)


@pytest.mark.parametrize("name, effort, sent, remark", [
    ("claude-opus-5-6", "xhigh", "xhigh", None), ("claude-opus-4-6", "max", "max", None), ("claude-sonnet-4-6", "low", "low", None), ("claude-sonnet-4-6", "xhigh", "high", "does not know --effort xhigh"),
    ("claude-haiku-4-5", "medium", None, None), ("claude-haiku-4-5", "high", None, "--effort high changes nothing")])
def test_every_model_gets_the_effort_that_it_takes_and_the_log_says_what_it_does_not(service: Service, name: str, effort: str, sent: str | None, remark: str | None) -> None:
    service.script = [(200, {**YES, "model": name})]
    made = Claude(name, Secret("no-key-at-all"), effort)
    made.begin("You play DEFCON.", [])
    assert [remark in told for told in made.remarks] == [True] if remark else made.remarks == []
    made.send(HELLO, 20.0)
    assert service.bodies[0].get("output_config", {}).get("effort") == sent and ("thinking" in service.bodies[0]) == (sent is not None)


# ---------------------------------------------------------------------------------------------------------------------
# The program is told to end


class Told(Exception):
    """What `main` makes of a signal. It is raised in whatever the main thread is just doing."""


def test_a_signal_ends_the_wait_and_asks_for_nothing_more(service: Service, monkeypatch: pytest.MonkeyPatch) -> None:
    """It has to get to the end of `main`, where the match is left and the game client stopped. And the service hears that nobody listens any more: what it has not written costs nothing."""
    service.script = [(200, None)]

    class Clock:
        @staticmethod
        def monotonic() -> float:
            if service.waits.is_set():
                raise Told
            return time.monotonic()

        time = staticmethod(time.time)

    monkeypatch.setattr(claude, "time", Clock)
    with pytest.raises(Told):
        mind("no-key-at-all").send(HELLO, 20.0)
    assert service.gone.wait(5.0) and len(service.asked) == 1
