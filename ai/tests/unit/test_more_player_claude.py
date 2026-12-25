"""The link to Claude once more: the question before the match, whoever has no key, what goes back into a conversation, and the time and the money that nobody sees.
The service is a small stand-in on this computer, and no key is needed."""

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

pytest.importorskip("anthropic", reason="comes with defcon-ai[anthropic]")

from defcon_ai.models import Picture
from defcon_ai.player import claude
from defcon_ai.player import main as program
from defcon_ai.player.claude import Claude
from defcon_ai.player.keys import Secret
from defcon_ai.player.model import Message, ModelFailure, ToolResult
from defcon_ai.tooling import Outcome, Tool
from defcon_testkit import defect
from defcon_testkit.world import Clock

MODEL = claude.DEFAULT_MODEL
NOBODY = "http://127.0.0.1:9"
WAIT = Tool("wait", "Ends your turn.", {"type": "object", "properties": {}, "required": [], "additionalProperties": False}, lambda: Outcome(""))
HELLO = Message(text="SITUATION: DEFCON 5.")
YES = {"type": "text", "text": "Yes."}
Act = Callable[[Any], None]             # Answers one request, given its handler


# ---------------------------------------------------------------------------------------------------------------------
# The stand-in


def says(status: int, value: Any, kind: str = "application/json") -> Act:
    def act(handler: Any) -> None:
        handler.send_response(status)
        handler.send_header("content-type", kind)
        handler.end_headers()
        handler.wfile.write(value if isinstance(value, bytes) else json.dumps(value).encode())

    return act


def refuses(status: int, type: str) -> Act:
    return says(status, {"type": "error", "error": {"type": type, "message": "No."}})


def message(*content: dict[str, Any], stop: str | None = "end_turn") -> dict[str, Any]:
    return {"id": "msg_1", "type": "message", "role": "assistant", "model": MODEL, "content": list(content), "stop_reason": stop,
            "usage": {"input_tokens": 1000, "output_tokens": 100}}


def answers(*content: dict[str, Any], stop: str = "end_turn") -> Act:
    """All of it at once, like a gateway that does not stream."""
    return says(200, message(*content, stop=stop))


class Service:
    """Writes down what it is asked, and answers as the test says: one act for each request, the last one again and again."""

    def __init__(self, acts: tuple[Act, ...]) -> None:
        self.asked: list[SimpleNamespace] = []
        self.closing = threading.Event()
        service = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                body = self.rfile.read(int(self.headers.get("content-length") or 0))
                service.asked.append(SimpleNamespace(path=self.path, body=json.loads(body or b"{}")))
                acts[min(len(service.asked), len(acts)) - 1](self)

            do_GET = do_POST

            def log_message(self, *_: object) -> None: ...

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        threading.Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()

    def close(self) -> None:
        self.closing.set()
        self._server.shutdown()
        self._server.server_close()


@pytest.fixture(autouse=True)
def alone(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Whatever this computer knows of the real service is out of reach: keys, addresses, and a sign-in in somebody's home."""
    for name in [name for name in os.environ if name.startswith("ANTHROPIC_") or name.lower().endswith("_proxy")]:
        monkeypatch.delenv(name)
    for name in ("HOME", "USERPROFILE", "APPDATA"):
        monkeypatch.setenv(name, str(tmp_path))
    monkeypatch.setenv("ANTHROPIC_BASE_URL", NOBODY)


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    """The time by which the player waits for an answer. It passes when a test says so."""
    clock = Clock()
    monkeypatch.setattr(claude, "time", clock)
    return clock


@pytest.fixture
def serve() -> Iterator[Callable[..., Service]]:
    running: list[Service] = []

    def start(*acts: Act) -> Service:
        running.append(Service(acts))
        return running[-1]

    yield start
    for service in running:
        service.close()


def mind_at(address: str | None = None, key: str | None = "no-key-at-all") -> Claude:
    """Without an address and a key the SDK looks for them itself."""
    mind = Claude(MODEL, Secret(key) if key else None, base_url=address)
    mind.begin("You play DEFCON.", [WAIT])
    return mind


# ---------------------------------------------------------------------------------------------------------------------
# Before the match


@pytest.mark.parametrize("status, type, kind, said", [
    (401, "authentication_error", "key", "does not accept the key"), (403, "permission_error", "key", "does not accept the key"),
    (404, "not_found_error", "gone", f"has no model {MODEL}")])
def test_what_can_never_work_is_told_before_the_match(serve: Any, status: int, type: str, kind: str, said: str) -> None:
    """A wrong key, or a typing error in the name of the model. As a mere remark it scrolls by, and the autopilot plays for two hours."""
    service = serve(refuses(status, type))
    with pytest.raises(ModelFailure, match=said) as failed:
        mind_at(service.url).check()
    assert failed.value.kind == kind and service.asked[0].path == f"/v1/models/{MODEL}"


def test_what_may_work_in_a_minute_keeps_nobody_from_playing(serve: Any) -> None:
    mind = mind_at(serve(refuses(529, "overloaded_error"), says(200, {"type": "model", "id": MODEL, "display_name": "The Model"})).url)
    assert mind.check() == f"Anthropic could not be asked about {MODEL} (529). The match will show whether it works."
    assert mind.check() == "The Model is ready."
    assert mind_at(NOBODY).check() == "Anthropic cannot be reached right now. The autopilot plays until it can."


def test_whoever_has_no_key_hears_how_to_bring_one_in() -> None:
    """The first thing that a new player sees. The SDK notices it only when it is asked for something, and says so with a TypeError."""
    mind = mind_at(NOBODY, key=None)
    for ask in (mind.check, lambda: mind.send(HELLO, 20.0)):
        with pytest.raises(ModelFailure, match="no key for Anthropic. Set ANTHROPIC_API_KEY.*ant auth login.*--ask-key") as failed:
            ask()
        assert failed.value.kind == "key"


def test_a_mistake_of_ours_is_not_told_as_a_missing_key(serve: Any) -> None:
    mind = mind_at(serve(answers(YES)).url)
    mind.begin("You play DEFCON.", [Tool("odd", "Its schema is no JSON.", {"type": object()}, lambda: Outcome(""))])
    with pytest.raises(TypeError, match="JSON"):
        mind.send(HELLO, 20.0)


@defect("player/claude.py:182-193", "whatever comes back counts as the model: the page of a company's web filter, or the front page of a gateway, is told as "
                                    "`... is ready`. One that calls itself JSON ends the program with `Expecting value: line 1 column 1`",
        raises=(AssertionError, ValueError))
@pytest.mark.parametrize("kind", ["text/html", "application/json"])
def test_a_page_is_no_model_that_is_ready(serve: Any, kind: str) -> None:
    """`send` knows such pages. Before the match they matter more: whoever reads "ready" lets the match begin."""
    mind = mind_at(serve(says(200, b"<html>This site is blocked.</html>", kind)).url)
    try:
        said = str(mind.check())
    except ModelFailure as failure:
        said = failure.message
    assert "is ready" not in said


# ---------------------------------------------------------------------------------------------------------------------
# The conversation


def test_a_new_conversation_knows_nothing_of_the_old_one(serve: Any) -> None:
    """It is begun because the old one has grown too long."""
    service = serve(answers(YES))
    mind = mind_at(service.url)
    mind.send(HELLO, 20.0)
    assert mind.context() == 1100
    mind.begin("You play DEFCON.", [WAIT])
    assert mind.context() == 0
    mind.send(HELLO, 20.0)
    assert service.asked[1].body["messages"] == service.asked[0].body["messages"]


def test_the_conversation_is_read_from_the_cache(serve: Any) -> None:
    """Nearly all that a match costs is reading the same words again, and from the cache they cost a twentieth. That takes the switch, and that nothing changes which was
    there before."""
    service = serve(answers(YES))
    mind = mind_at(service.url)
    for _ in range(2):
        mind.send(HELLO, 20.0)
    first, second = (one.body for one in service.asked)
    assert first["cache_control"] == second["cache_control"] == {"type": "ephemeral"}
    assert (second["system"], second["tools"], second["messages"][:1]) == (first["system"], first["tools"], first["messages"])


def test_what_the_tools_have_said_goes_back_to_the_model(serve: Any) -> None:
    """Their answers first, each with its picture, and marked if it failed. Then the picture that goes with the report, and the report."""
    called = [{"type": "tool_use", "id": "a", "name": "look", "input": {}}, {"type": "tool_use", "id": "b", "name": "strike", "input": {"targets": ["c1"]}}]
    service = serve(answers(*called, stop="tool_use"), answers(YES))
    mind = mind_at(service.url)
    look, strike = mind.send(HELLO, 20.0).calls
    near, far = Picture(format="png", data="bmVhcg=="), Picture(format="jpeg", data="ZmFy")
    mind.send(Message([ToolResult(look, "The map.", pictures=[near]), ToolResult(strike, "There is no c1.", failed=True)], "DEFCON 1.", [far]), 20.0)
    assert service.asked[1].body["messages"][-1]["content"] == [
        {"type": "tool_result", "tool_use_id": "a", "content": [
            {"type": "text", "text": "The map."}, {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "bmVhcg=="}}]},
        {"type": "tool_result", "tool_use_id": "b", "content": "There is no c1.", "is_error": True},
        {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": "ZmFy"}},
        {"type": "text", "text": "DEFCON 1."}]


def test_an_answer_that_ran_out_of_room_in_its_first_thought_is_none(serve: Any) -> None:
    """No call in it gives away that it is not complete. Taken for a finished one it would be a turn without orders, and nobody would know why."""
    service = serve(answers({"type": "thinking", "thinking": "Moscow has", "signature": "x"}, stop="max_tokens"), answers(YES))
    mind = mind_at(service.url)
    assert mind.send(HELLO, 20.0).stop == "length"
    mind.send(HELLO, 20.0)
    assert len(service.asked[1].body["messages"]) == 1, "and the conversation is as it was before"


# ---------------------------------------------------------------------------------------------------------------------
# Time and money


def test_a_long_pause_is_no_dead_line() -> None:
    """While the model thinks, the service gives a sign of life every 30 seconds, and one of them may get lost."""
    assert claude.SILENCE >= 60.0


def test_a_hiccup_gives_an_answer_no_more_time(serve: Any, clock: Clock) -> None:
    """The match runs on meanwhile. What was promised (`--turn-timeout`) holds for both attempts together."""
    def busy(handler: Any) -> None:
        clock.now += 100.0
        refuses(529, "overloaded_error")(handler)

    def silent(handler: Any) -> None:
        clock.now += 30.0
        service.closing.wait(5.0)           # Real seconds: whoever still waits hears that the line is dead

    service = serve(busy, silent)
    with pytest.raises(ModelFailure, match="has not answered within 120 s") as failed:
        mind_at(service.url).send(HELLO, 120.0)
    assert failed.value.slow and len(service.asked) == 2


def test_thoughts_that_nobody_has_seen_are_paid_for(serve: Any, clock: Clock) -> None:
    """Most of what the model writes are thoughts, and nothing of them comes before they are finished. A minute of them is up to 6,000 tokens, which stand in no answer when
    the line breaks."""
    def breaks_off(handler: Any) -> None:
        begun = {"type": "message_start", "message": message(stop=None) | {"usage": {"input_tokens": 1000, "output_tokens": 1}}}
        says(200, f"event: message_start\ndata: {json.dumps(begun)}\n\n".encode(), "text/event-stream")(handler)
        clock.now += 60.0

    with pytest.raises(ModelFailure, match="broke in the middle") as failed:
        mind_at(serve(breaks_off).url).send(HELLO, 120.0)
    usage = failed.value.usage
    assert usage is not None and usage.estimated and usage.input == 1000 and 6000 <= usage.output <= 6100


# ---------------------------------------------------------------------------------------------------------------------
# Failures that are taken for something else


@defect("player/claude.py:315", "an error that is no JSON is told with all of its body: the page of a gateway (502) puts hundreds of lines of HTML on the terminal and "
                                "into the log, and what the player does about it stands at their end")
def test_the_page_of_a_broken_gateway_does_not_fill_the_log(serve: Any) -> None:
    page = "<html><title>502 Bad Gateway</title>" + "<p>Please try again in a few minutes.</p>\n" * 200 + "</html>"
    with pytest.raises(ModelFailure, match="502") as failed:
        mind_at(serve(says(502, page.encode(), "text/html")).url).send(HELLO, 20.0)
    assert len(failed.value.message) < 1000


@defect("player/claude.py:247-259", "a signal comes as an exception out of the wait for the answer, and there every exception is a hiccup: the request is sent again, "
                                    "the match goes on, and neither `kill` nor a closed window ends the program while the model thinks, which is most of the time", raises=pytest.fail.Exception)
def test_being_told_to_end_ends_the_wait_for_an_answer(serve: Any, clock: Clock, monkeypatch: pytest.MonkeyPatch) -> None:
    """`main` turns a signal into an exception, which comes out of whatever is just being done: here out of a look at the clock. It has to get to the end of `main`, where
    the match is left and the game client stopped."""
    told, heard = threading.Event(), threading.Event()

    def monotonic() -> float:
        if told.is_set() and not heard.is_set():
            heard.set()
            raise program.Stopped("SIGTERM")
        return Clock.monotonic(clock)

    def meanwhile(_: Any) -> None:
        told.set()
        heard.wait(5.0)

    monkeypatch.setattr(clock, "monotonic", monotonic)
    with pytest.raises(program.Stopped):
        mind_at(serve(meanwhile, answers(YES)).url).send(HELLO, 20.0)


@pytest.fixture
def sign_in(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Callable[..., None]:
    """Leaves behind what `ant auth login` does: a token that is good for so many seconds, and another one to renew it with."""
    monkeypatch.setenv("ANTHROPIC_CONFIG_DIR", str(tmp_path))

    def leave(service: Service, token: str, left: float) -> None:
        monkeypatch.setenv("ANTHROPIC_BASE_URL", service.url)
        settings = {"version": "1.0", "authentication": {"type": "user_oauth", "client_id": "nobody"}}
        tokens = {"version": "1.0", "type": "oauth_token", "access_token": token, "refresh_token": "not-a-token-either", "expires_at": int(time.time() + left)}
        for name, value in (("configs", settings), ("credentials", tokens)):
            (tmp_path / name).mkdir(exist_ok=True)
            file = tmp_path / name / "default.json"
            file.write_text(json.dumps(value), encoding="utf-8")
            file.chmod(0o600)

    return leave


def in_the_end(mind: Claude) -> str:
    """The answer that the player gets, or why he gets none: he asks again as long as a failure says `away`, and never again after `key`."""
    why = ""
    for _ in range(3):
        try:
            return mind.send(HELLO, 20.0).text
        except ModelFailure as failure:
            why = f"{failure.kind}: {failure.message}"
            if failure.kind != "away":
                break
    return why


@defect("player/claude.py:307-308", "every failure of the SDK that is no answer to the request itself counts as a missing key, also a service that is too busy to "
                                    "renew a sign-in (503). Then the autopilot plays the rest of the match, and the log says that there is no key")
def test_a_sign_in_that_cannot_be_renewed_for_a_moment_is_not_lost(serve: Any, sign_in: Any) -> None:
    """The token of `ant auth login`, the first way in that the README names, is good for a while and then renewed, also in the middle of a match."""
    sign_in(serve(refuses(503, "overloaded_error"), says(200, {"access_token": "a-newer-token", "expires_in": 3600}), answers(YES)), "not-a-token", left=-10.0)
    assert in_the_end(mind_at(key=None)) == "Yes."


@defect("player/claude.py:165", "without retries the SDK cannot do the one that it needs: when another program has renewed the same sign-in, our token is no longer "
                                "good, and the first 401 ends the match for the model, although the new token is there already")
def test_a_sign_in_that_another_program_has_renewed_is_still_ours(serve: Any, sign_in: Any) -> None:
    """Two players of the same person, or `ant` in another window."""
    def renewed_elsewhere(handler: Any) -> None:
        sign_in(service, "a-newer-token", left=3600.0)
        refuses(401, "authentication_error")(handler)

    service = serve(renewed_elsewhere, answers(YES))
    sign_in(service, "not-a-token", left=3600.0)
    assert in_the_end(mind_at(key=None)) == "Yes."
