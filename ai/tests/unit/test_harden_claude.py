"""Claude as the player's mind, against a stand-in for Anthropic's service on this computer: waiting, breaking off, declining, and what each of them costs.

Nothing here leaves the computer, and no key is needed. Every client is given the address of the stand-in and a key that is none.
"""

from __future__ import annotations

import contextlib
import functools
import hashlib
import inspect
import json
import threading
import time
from dataclasses import dataclass, field
from email.utils import formatdate
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Iterator, Literal

import pytest

pytest.importorskip("anthropic", reason="comes with the part [anthropic] of this package")

from defcon_ai.player import claude
from defcon_ai.player.brain import Player, Settings
from defcon_ai.player.budget import Budget, Prices
from defcon_ai.player.claude import Claude
from defcon_ai.player.journal import Journal
from defcon_ai.player.keys import Secret
from defcon_ai.player.model import Message, ModelFailure, Reply, ToolCall, ToolResult
from defcon_ai.tooling import Outcome, Tool

from .small_game import SmallGame, seat

MODEL = "claude-opus-5-6"
SPARE = "claude-opus-4-8"               # Who answers when MODEL declines
BETA = "server-side-fallback-2026-07-01"
WAIT = Tool("wait", "Ends your turn.", {"type": "object", "properties": {"seconds": {"type": "number"}}, "required": [], "additionalProperties": False}, lambda: Outcome(""))
HELLO = Message(text="SITUATION: DEFCON 5.")
LATE = 2.0                              # Seconds that a busy computer may lose in between


def with_more_time_if_needed(test: Callable[..., None]) -> Callable[..., None]:
    """For tests in which the time runs out. They get it as `short`, half a second. A busy computer may not even get the question out in it: then once more with more."""
    @functools.wraps(test)
    def patiently(**given: Any) -> None:
        for short in (0.5, 2.0):
            with contextlib.suppress(AssertionError):
                return test(short=short, **given)
        return test(short=6.0, **given)

    signature = inspect.signature(test)
    patiently.__signature__ = signature.replace(parameters=[one for name, one in signature.parameters.items() if name != "short"])      # type: ignore[attr-defined]
    return patiently


# ---------------------------------------------------------------------------------------------------------------------
# The stand-in


def text(words: str) -> dict[str, Any]:
    return {"type": "text", "text": words}


def call(id: str = "toolu_1", name: str = "wait", **arguments: Any) -> dict[str, Any]:
    return {"type": "tool_use", "id": id, "name": name, "input": arguments}


def thought(words: str = "I think.") -> dict[str, Any]:
    return {"type": "thinking", "thinking": words, "signature": "to be signed"}


def handed_over(declined: str = MODEL, to: str = SPARE) -> dict[str, Any]:
    return {"type": "fallback", "from": {"model": declined}, "to": {"model": to}, "trigger": {"type": "refusal", "category": "cyber"}}


def used(plain: int = 1000, output: int = 100, read: int = 0, written: int = 0) -> dict[str, int]:
    return {"input_tokens": plain, "output_tokens": output, "cache_read_input_tokens": read, "cache_creation_input_tokens": written}


def attempt(model: str | None, usage: dict[str, int], last: bool = False) -> dict[str, Any]:
    return {"type": "fallback_message" if last else "message", "model": model, **usage}


@dataclass
class Answer:
    """What the service says to one request, and how."""

    content: list[dict[str, Any]] = field(default_factory=lambda: [text("Yes.")])
    stop: str | None = "end_turn"
    usage: dict[str, int] = field(default_factory=used)
    attempts: list[dict[str, Any]] | None = None
    model: str = MODEL
    after: float = 0.0                  # Seconds until anything is sent at all
    between: float = 0.0                # Seconds between two events of a stream
    events: int | None = None           # After so many events of the stream something goes wrong:
    then: Literal["cut", "error", "silence", "pings"] = "cut"
    streams: bool = True                # False: sends the whole message at once, whatever was asked for


@dataclass
class Refusal:
    """An answer that is none."""

    status: int
    type: str
    headers: dict[str, str] = field(default_factory=dict)
    message: str = "No."
    code: str | None = None

    def body(self) -> dict[str, Any]:
        return {"type": "error", "error": {"type": self.type, "message": self.message, **({"details": {"error_code": self.code}} if self.code else {})}}


@dataclass
class Page:
    """What somebody answers who stands between us and the service."""

    body: str
    kind: str


OVERLOADED = Refusal(529, "overloaded_error", message="Overloaded")


class Service:
    """As strict as the real one, as far as its documentation says how strict that is: a call of a tool wants its result in the next message, a thought is only valid behind the
    words that it was thought about, no message is empty, and `fallbacks` needs its header. The answers come in the order of `script`, the last one again and again."""

    def __init__(self, *script: Answer | Refusal | Page) -> None:
        self.script = list(script) or [Answer()]
        self.requests: list[dict[str, Any]] = []
        self.complaints: list[str] = []         # What it had to refuse because of how it was asked
        self.hung_up: list[float] = []          # Seconds from a request until its asker was gone, where the answer had not been complete
        self._closing = threading.Event()
        service = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_: Any) -> None:
                pass

            def do_POST(self) -> None:  # noqa: N802
                body = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)))
                began = time.monotonic()
                service.requests.append(body)
                act = service.script[min(len(service.requests), len(service.script)) - 1]
                complaint = service.complaint(body, self.headers.get("anthropic-beta") or "")
                if complaint:
                    service.complaints.append(complaint)
                    act = Refusal(400, "invalid_request_error", message=complaint)
                try:
                    if isinstance(act, Refusal):
                        self.whole(act.status, json.dumps(act.body()), act.headers)
                    elif isinstance(act, Page):
                        self.whole(200, act.body, {"content-type": act.kind})
                    else:
                        service.play(self, act, body)
                except OSError:                     # Whoever asked is gone
                    service.hung_up.append(time.monotonic() - began)
                    self.close_connection = True

            def whole(self, status: int, body: str, headers: dict[str, str] | None = None) -> None:
                data = body.encode()
                self.send_response(status)
                for name, value in {"content-type": "application/json", "content-length": str(len(data)), **(headers or {})}.items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(data)

            def event(self, name: str, data: dict[str, Any]) -> None:
                part = f"event: {name}\ndata: {json.dumps({'type': name, **data})}\n\n".encode()
                self.wfile.write(b"%x\r\n%s\r\n" % (len(part), part))
                self.wfile.flush()

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self._server.block_on_close = False
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        threading.Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()

    def close(self) -> None:
        self._closing.set()
        self._server.shutdown()
        self._server.server_close()

    @staticmethod
    def _digest(body: dict[str, Any], messages: list[dict[str, Any]]) -> str:
        def plain(value: Any) -> Any:
            if isinstance(value, dict):
                return {key: plain(entry) for key, entry in value.items() if key != "cache_control"}
            return [plain(entry) for entry in value] if isinstance(value, list) else value

        return "sig_" + hashlib.sha256(json.dumps(plain([body.get("system"), body.get("tools"), messages]), sort_keys=True).encode()).hexdigest()

    def complaint(self, body: dict[str, Any], betas: str) -> str | None:
        if "fallbacks" in body and BETA not in betas:
            return "fallbacks: Extra inputs are not permitted"
        owed: list[str] = []
        for index, message in enumerate(body["messages"]):
            content = message["content"]
            if not content:
                return f"messages.{index}: all messages must have non-empty content except for the optional final assistant message"
            if message["role"] == "assistant":
                owed = [block["id"] for block in content if block["type"] == "tool_use"]
            else:
                results = [block["tool_use_id"] for block in content if block["type"] == "tool_result"]
                if set(results) != set(owed):
                    return f"messages.{index}: `tool_use` ids were found without `tool_result` blocks immediately after: {', '.join(set(owed) ^ set(results))}."
                owed = []
            for place, block in enumerate(content):
                if block["type"] == "thinking" and block["signature"] != self._digest(body, body["messages"][:index]):
                    return f"messages.{index}.content.{place}: Invalid `signature` in `thinking` block. The block is bound to a different conversation."
        return None

    def play(self, handler: Any, act: Answer, body: dict[str, Any]) -> None:
        content = [block | {"signature": self._digest(body, body["messages"])} if block["type"] == "thinking" else block for block in act.content]
        usage: dict[str, Any] = dict(act.usage)
        if act.attempts is not None:
            usage["iterations"] = act.attempts
        message = {"id": f"msg_{len(self.requests)}", "type": "message", "role": "assistant", "model": act.model, "content": content, "stop_reason": act.stop, "stop_sequence": None, "usage": usage}
        self._closing.wait(act.after)
        if not body.get("stream") or not act.streams:
            if act.events is None:
                return handler.whole(200, json.dumps(message))
            return self.keep_waiting(handler, act) if act.then in ("silence", "pings") else handler.connection.close()
        handler.send_response(200)
        handler.send_header("content-type", "text/event-stream; charset=utf-8")
        handler.send_header("transfer-encoding", "chunked")
        handler.end_headers()
        for number, (name, data) in enumerate(self.pieces(message)):
            if number == act.events:
                if act.then == "error":
                    handler.event("error", OVERLOADED.body())
                elif act.then != "cut":
                    self.keep_waiting(handler, act)
                handler.close_connection = True
                return None
            handler.event(name, data)
            self._closing.wait(act.between)
        handler.wfile.write(b"0\r\n\r\n")
        return None

    def keep_waiting(self, handler: Any, act: Answer) -> None:
        """Until the asker has had enough. Without a sign of life, or with nothing but pings, which the SDK keeps to itself."""
        while not self._closing.wait(0.05):
            if act.then == "pings":
                handler.event("ping", {})
            else:
                handler.connection.settimeout(0.01)
                try:
                    if not handler.connection.recv(1):
                        raise ConnectionResetError
                except TimeoutError:
                    pass

    @staticmethod
    def pieces(message: dict[str, Any]) -> Iterator[tuple[str, dict[str, Any]]]:
        """The events of the real service for this message, with every text in two parts."""
        yield "message_start", {"message": {**message, "content": [], "stop_reason": None, "usage": {**{key: value for key, value in message["usage"].items() if key != "iterations"}, "output_tokens": 1}}}
        for index, block in enumerate(message["content"]):
            parts: list[dict[str, Any]] = []
            begun = block
            if block["type"] in ("text", "thinking"):
                words, kind = block[block["type"]], block["type"]
                begun = {**block, kind: "", **({"signature": ""} if kind == "thinking" else {})}
                parts = [{"type": f"{kind}_delta", kind: part} for part in (words[:4], words[4:])]
                parts += [{"type": "signature_delta", "signature": block["signature"]}] if kind == "thinking" else []
            elif block["type"] == "tool_use":
                begun, words = {**block, "input": {}}, json.dumps(block["input"])
                parts = [{"type": "input_json_delta", "partial_json": part} for part in (words[:5], words[5:])]
            yield "content_block_start", {"index": index, "content_block": begun}
            for part in parts:
                yield "content_block_delta", {"index": index, "delta": part}
            yield "content_block_stop", {"index": index}
        yield "message_delta", {"delta": {"stop_reason": message["stop_reason"], "stop_sequence": None}, "usage": {key: value for key, value in message["usage"].items() if key in ("output_tokens", "iterations")}}
        yield "message_stop", {}


@pytest.fixture(autouse=True)
def alone(monkeypatch: pytest.MonkeyPatch) -> None:
    """Whatever this computer knows of the real service is out of reach."""
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://127.0.0.1:9")


@pytest.fixture
def talk() -> Iterator[Callable[..., tuple[Claude, Service]]]:
    """`talk(Answer(), Refusal(...))`: a conversation that has just begun, and the service that will answer it in this way."""
    running: list[Service] = []

    def start(*script: Answer | Refusal, **options: Any) -> tuple[Claude, Service]:
        running.append(Service(*script))
        mind = Claude(options.pop("name", MODEL), Secret("no-key-at-all"), base_url=running[-1].url, **options)
        mind.begin("You play DEFCON.", [WAIT])
        return mind, running[-1]

    yield start
    for service in running:
        service.close()


def fails(mind: Claude, message: Message = HELLO, timeout: float = 20.0) -> ModelFailure:
    with pytest.raises(ModelFailure) as failed:
        mind.send(message, timeout)
    return failed.value


def answer_or_failure(mind: Claude) -> Reply | ModelFailure:
    try:
        return mind.send(HELLO, 20.0)
    except ModelFailure as failure:
        return failure


def told(failure: Reply | ModelFailure, what: str) -> Any:
    """What a failure says besides its text, or None."""
    return getattr(failure, what, None)


def results(reply: Reply) -> Message:
    return Message([ToolResult(one, "Done.") for one in reply.calls], "What is new.")


# ---------------------------------------------------------------------------------------------------------------------
# An answer


def test_an_answer_is_put_together_from_its_pieces(talk: Any) -> None:
    mind, service = talk(Answer([thought("The Atlantic is open."), text("I wait."), call(seconds=60)], "tool_use", used(20, 300, read=5000, written=400)))
    reply = mind.send(HELLO, 20.0)
    assert (reply.text, reply.thoughts, reply.stop, reply.served_by) == ("I wait.", "The Atlantic is open.", "tools", MODEL)
    assert reply.calls == [ToolCall("toolu_1", "wait", {"seconds": 60})]
    assert (reply.usage.input, reply.usage.output, reply.usage.cached, reply.usage.stored) == (5420, 300, 5000, 400)
    assert mind.context() == 5720
    body = service.requests[0]
    assert body["stream"] is True, "an answer that breaks off is paid for, and only a stream tells how far it went"
    assert body["thinking"] == {"type": "adaptive", "display": "summarized"} and body["output_config"] == {"effort": "medium"} and body["fallbacks"] == "default"


def test_a_conversation_only_grows(talk: Any) -> None:
    """Whatever is in an answer goes back as it came: the service checks every thought against the words before it."""
    mind, service = talk(Answer([thought(), text("One."), call("a", seconds=60), call("b")], "tool_use"), Answer([thought(""), text("Two.")]), Answer([text("Three.")]))
    first = mind.send(HELLO, 20.0)
    assert mind.send(results(first), 20.0).text == "Two."
    assert mind.send(HELLO, 20.0).text == "Three."
    assert service.complaints == []
    earlier, later = service.requests[1]["messages"], service.requests[2]["messages"]
    assert later[:len(earlier)] == earlier and [message["role"] for message in later] == ["user", "assistant", "user", "assistant", "user"]


@pytest.mark.parametrize("effort, room", [("low", 16000), ("medium", 16000), ("high", 32000), ("xhigh", 64000), ("max", 64000)])
def test_more_thinking_gets_more_room(talk: Any, effort: str, room: int) -> None:
    """The thinking counts, and an answer that is cut off is a lost turn."""
    mind, service = talk(effort=effort)
    mind.send(HELLO, 20.0)
    assert service.requests[0]["max_tokens"] == room and service.requests[0]["output_config"] == {"effort": effort}


def test_a_gateway_that_does_not_stream(talk: Any) -> None:
    """It sends the whole message at once, whatever it was asked for."""
    mind, service = talk(Answer([text("I wait."), call(seconds=60)], "tool_use", streams=False), Answer(streams=False))
    first = mind.send(HELLO, 20.0)
    assert (first.text, first.calls) == ("I wait.", [ToolCall("toolu_1", "wait", {"seconds": 60})])
    assert mind.send(results(first), 20.0).text == "Yes." and service.complaints == []


def test_an_empty_answer_does_not_spoil_the_conversation(talk: Any) -> None:
    """Now and then Claude has nothing to say. An empty message must not go back: the service refuses the next request because of it."""
    mind, service = talk(Answer([]), Answer([text("Now.")]))
    assert mind.send(HELLO, 20.0).stop == "end"
    assert mind.send(HELLO, 20.0).text == "Now." and service.complaints == []


# ---------------------------------------------------------------------------------------------------------------------
# C1: waiting is not done here


@pytest.mark.parametrize("status, type", [(429, "rate_limit_error"), (529, "overloaded_error"), (503, "api_error")])
def test_nobody_sleeps_until_the_service_wants_to_be_asked_again(talk: Any, status: int, type: str) -> None:
    """`retry-after: 6`. The SDK would sleep for as long, 45 seconds and more in real matches, and nobody plays meanwhile."""
    mind, service = talk(Refusal(status, type, {"retry-after": "6"}), Answer())
    began = time.monotonic()
    failure = fails(mind)
    assert time.monotonic() - began < LATE and failure.kind == "away" and len(service.requests) == 1
    assert told(failure, "retry_after") == 6.0


def test_the_service_is_not_asked_before_its_time(talk: Any) -> None:
    """Whoever asks earlier gets the same answer from us, without a request. That would only prolong it."""
    mind, service = talk(Refusal(429, "rate_limit_error", {"retry-after-ms": "400"}), Answer())
    fails(mind)
    again = fails(mind)
    assert again.kind == "away" and 0 < told(again, "retry_after") < 0.401 and len(service.requests) == 1       # A hair above 0.4 where the clock has not moved between the two
    time.sleep(0.45)
    assert mind.send(HELLO, 20.0).text == "Yes." and len(service.requests) == 2


@pytest.mark.parametrize("headers, seconds", [({}, None), ({"retry-after": "12"}, 12.0), ({"retry-after": "1.5"}, 1.5), ({"retry-after-ms": "2500", "retry-after": "3"}, 2.5), ({"retry-after": "soon"}, None),
                                              ({"retry-after": "0"}, None), ({"retry-after": "-5"}, None), ({"retry-after": "nan"}, None), ({"retry-after": "Mon, 01 Jan 2001 00:00:00 GMT"}, None)])
def test_when_the_service_wants_to_be_asked_again(talk: Any, headers: dict[str, str], seconds: float | None) -> None:
    mind, _ = talk(Refusal(429, "rate_limit_error", headers))
    assert told(fails(mind), "retry_after") == seconds


def test_a_time_of_day_is_understood_too(talk: Any) -> None:
    mind, _ = talk(Refusal(429, "rate_limit_error", {"retry-after": formatdate(time.time() + 100, usegmt=True)}))
    assert told(fails(mind), "retry_after") == pytest.approx(100, abs=5)


@pytest.mark.parametrize("hiccup", [OVERLOADED, Refusal(500, "api_error"), Refusal(504, "timeout_error"), Answer(events=0, then="cut")], ids=["overloaded", "error", "timeout", "cut"])
def test_a_hiccup_is_not_worth_a_pause(talk: Any, hiccup: Answer | Refusal) -> None:
    """Asked again at once and only once, as nothing had come in yet: the turn is not lost, and nobody has slept."""
    mind, service = talk(hiccup, Answer())
    assert mind.send(HELLO, 20.0).text == "Yes." and len(service.requests) == 2
    mind, service = talk(hiccup)
    failure = fails(mind)
    assert failure.kind == "away" and told(failure, "retry_after") is None and len(service.requests) == 2


@pytest.mark.parametrize("refusal", [Refusal(429, "rate_limit_error", {"retry-after": "86400"}, "You have reached your specified usage limits.", "enforced_spend_limit_reached"),
                                     Refusal(402, "billing_error", message="Your credit balance is too low.")], ids=["limit", "credit"])
def test_without_money_there_is_nothing_to_wait_for(talk: Any, refusal: Refusal) -> None:
    mind, service = talk(refusal)
    failure = fails(mind)
    assert failure.kind == "gone" and refusal.message in failure.message and len(service.requests) == 1


# ---------------------------------------------------------------------------------------------------------------------
# C2: time


@pytest.mark.parametrize("then", ["pings", "silence"])
@pytest.mark.parametrize("events", [0, 4], ids=["nothing", "half an answer"])
@with_more_time_if_needed
def test_an_answer_gets_the_time_that_it_was_given_and_no_more(talk: Any, then: Any, events: int, short: float) -> None:
    """Not twice as much, not for a service that says nothing but `ping`, and not for one that says nothing at all."""
    mind, service = talk(Answer([text("I was going to say")], events=events, then=then))
    began = time.monotonic()
    failure = fails(mind, timeout=short)
    took = time.monotonic() - began
    assert 0.9 * short < took < 1.9 * short + LATE and failure.kind == "away" and told(failure, "slow") is True
    assert len(service.requests) == 1, "it is not asked again: the time is over"


@with_more_time_if_needed
def test_the_service_hears_that_nobody_listens_any_more(talk: Any, short: float) -> None:
    """What it has not written yet costs nothing."""
    mind, service = talk(Answer([text("word " * 200)] * 200, between=0.05))
    fails(mind, timeout=short)
    give_up = time.monotonic() + 5.0
    while not service.hung_up and time.monotonic() < give_up:
        time.sleep(0.02)
    assert service.hung_up and service.hung_up[0] < short + 1.5


@with_more_time_if_needed
def test_a_long_answer_is_fine_as_long_as_it_goes_on(talk: Any, monkeypatch: pytest.MonkeyPatch, short: float) -> None:
    monkeypatch.setattr(claude, "SILENCE", short, raising=False)
    mind, _ = talk(Answer([text("One."), text("Two."), text("Three.")], between=short / 10))
    began = time.monotonic()
    assert told(answer_or_failure(mind), "text") == "One.\nTwo.\nThree."
    assert time.monotonic() - began > 1.2 * short


@with_more_time_if_needed
def test_a_dead_connection_is_noticed_before_the_time_is_over(talk: Any, monkeypatch: pytest.MonkeyPatch, short: float) -> None:
    monkeypatch.setattr(claude, "SILENCE", short, raising=False)
    mind, service = talk(Answer(events=3, then="silence"))
    began = time.monotonic()
    failure = fails(mind, timeout=20.0)
    assert time.monotonic() - began < short + LATE and failure.kind == "away" and not told(failure, "slow") and len(service.requests) == 1


@pytest.mark.parametrize("then", ["pings", "silence", "cut", "error"])
@with_more_time_if_needed
def test_an_answer_that_breaks_off_is_paid_for(talk: Any, then: Any, short: float) -> None:
    """What was read is known from the first event on. How much was written nobody says any more, so it is a guess, and never less than what had arrived."""
    mind, service = talk(Answer([text("word " * 300), text("The rest.")], usage=used(200, 900, read=30_000, written=800), events=4, then=then), Answer())
    failure = fails(mind, timeout=short)
    usage = told(failure, "usage")
    assert failure.kind == "away" and len(service.requests) == 1 and usage is not None
    assert (usage.input, usage.cached, usage.stored, usage.estimated) == (31_000, 30_000, 800, True)
    assert 400 < usage.output <= 16_000
    assert mind.send(HELLO, 20.0).text == "Yes." and service.complaints == [], "and the conversation is as it was before"
    assert len(service.requests[-1]["messages"]) == 1


def test_the_beginning_of_an_answer_says_whose_it_is(talk: Any) -> None:
    """The model that the conversation was handed over to costs something else, also when it does not get to the end."""
    mind, _ = talk(Answer([text("word " * 300)], usage=used(50_000, 900), model=SPARE, events=3, then="cut"))
    usage = told(fails(mind), "usage")
    prices = Prices.of(MODEL)
    assert prices is not None and prices.cost(usage) == pytest.approx((50_000 * 5 + usage.output * 25) / 1e6)


@pytest.mark.parametrize("page, kind", [("<html>Please sign in.</html>", "text/html"), ("<html>Please sign in.</html>", "application/json"), ("", "application/json"), ("[]", "application/json"),
                                        ('{"type": "message"}', "application/json"), ("", "text/event-stream"), ("data: 1\n\n", "text/event-stream"), ("event: message_stop\ndata: {}\n\n", "text/event-stream")])
def test_the_page_of_a_proxy_is_no_answer(talk: Any, page: str, kind: str) -> None:
    """Whoever stands between us and the service may answer in its place, with anything. The match goes on without the model for a while."""
    mind, service = talk(Page(page, kind))
    failure = fails(mind)
    assert failure.kind == "away" and "could not be read" in failure.message and told(failure, "usage") is None


def test_what_never_began_costs_nothing(talk: Any) -> None:
    mind, _ = talk(Answer(events=0, then="silence"))
    assert told(fails(mind, timeout=0.3), "usage") is None
    mind = Claude(MODEL, Secret("no-key-at-all"), base_url="http://127.0.0.1:9")            # Nobody is there
    mind.begin("You play DEFCON.", [WAIT])
    failure = fails(mind)
    assert failure.kind == "away" and told(failure, "usage") is None


# ---------------------------------------------------------------------------------------------------------------------
# C3: a model that declines, and the one that answers in its place


def test_every_attempt_is_counted_at_the_price_of_its_model(talk: Any) -> None:
    declined, served = used(100, 700, read=12_000, written=900), used(13_000, 200)
    mind, _ = talk(Answer([handed_over(), text("I can."), call()], "tool_use", served, [attempt(MODEL, declined), attempt(SPARE, served, last=True)], SPARE))
    reply = mind.send(HELLO, 20.0)
    assert (reply.usage.input, reply.usage.output, reply.usage.cached, reply.usage.stored) == (26_000, 900, 12_000, 900)
    assert reply.served_by == SPARE and mind.context() == 13_200, "the conversation has only grown by the attempt that is in it"
    budget = Budget(max_cost=5.0, prices=Prices.of(MODEL))
    budget.add(reply.usage)
    by_hand = (100 * 4 + 900 * 5 + 12_000 * 0.20 + 700 * 20 + 13_000 * 5 + 200 * 25) / 1e6
    assert budget.cost == pytest.approx(by_hand)


def test_a_conversation_that_stays_with_the_other_model_costs_what_that_one_costs(talk: Any) -> None:
    """For an hour the service goes to it directly, and says so only in the list of attempts."""
    served = used(1000, 200)
    mind, _ = talk(Answer([text("Still me.")], "end_turn", served, [attempt(SPARE, served, last=True)], SPARE))
    budget = Budget(prices=Prices.of(MODEL))
    budget.add(mind.send(HELLO, 20.0).usage)
    assert budget.cost == pytest.approx((1000 * 5 + 200 * 25) / 1e6)


@pytest.mark.parametrize("name", [None, MODEL])
def test_attempts_of_the_model_that_was_asked_have_the_price_that_was_given(talk: Any, name: str | None) -> None:
    """`--price` is for the model that the user has chosen. The service may leave its name out."""
    mind, _ = talk(Answer(usage=used(1000, 100), attempts=[attempt(name, used(1000, 100))]))
    usage = mind.send(HELLO, 20.0).usage
    assert (usage.input, usage.output) == (1000, 100) and Prices(1.0, 2.0, 0.1).cost(usage) == pytest.approx((1000 * 1 + 100 * 2) / 1e6)


def test_when_everybody_declines_all_of_them_are_counted(talk: Any) -> None:
    declined = used(5000, 40)
    mind, _ = talk(Answer([], "refusal", declined, [attempt(MODEL, declined), attempt(SPARE, declined)], SPARE))
    reply = mind.send(HELLO, 20.0)
    assert reply.stop == "refusal" and (reply.usage.input, reply.usage.output) == (10_000, 80)


def test_what_a_model_had_begun_before_it_declined(talk: Any) -> None:
    """In a stream the beginning stays in the answer. Its calls must not run, and its thoughts must not go back: only its words are part of what the other model went on with."""
    half = [thought("First."), text("I strike"), call("lost", "strike", targets=["c1"]), handed_over(), text(" nobody."), call("kept", seconds=60)]
    mind, service = talk(Answer(half, "tool_use", model=SPARE), Answer())
    reply = mind.send(HELLO, 20.0)
    assert [one.id for one in reply.calls] == ["kept"] and "I strike" in reply.text and "nobody." in reply.text
    mind.send(results(reply), 20.0)
    assert service.complaints == []
    assert [block["type"] for block in service.requests[1]["messages"][1]["content"]] == ["text", "fallback", "text", "tool_use"]


# ---------------------------------------------------------------------------------------------------------------------
# C5: why an answer ended


@pytest.mark.parametrize("reason, stop", [("end_turn", "end"), ("stop_sequence", "end"), ("max_tokens", "length"), ("refusal", "refusal"), ("model_context_window_exceeded", "length"),
                                          ("schema_enforcement_failed", "length"), ("server_timeout", "length"), ("something_new", "length")])
def test_an_answer_that_is_not_complete_leaves_no_trace(talk: Any, reason: str, stop: str) -> None:
    """Whatever ended it: its calls do not run, and the next request is a good one. A reason that we have never heard of is no reason to trust it."""
    mind, service = talk(Answer([text("I will"), *([] if stop == "end" else [call(seconds=60)])], reason), Answer())
    reply = mind.send(HELLO, 20.0)
    assert (reply.stop, reply.calls) == (stop, []) and reply.usage.output == 100
    assert mind.send(HELLO, 20.0).text == "Yes." and service.complaints == []
    assert len(service.requests[1]["messages"]) == (3 if stop == "end" else 1)


def test_a_call_only_counts_when_the_model_stopped_for_it(talk: Any) -> None:
    mind, service = talk(Answer([text("Done."), call(seconds=60)], "end_turn"), Answer())
    assert mind.send(HELLO, 20.0).calls == []
    assert mind.send(HELLO, 20.0).text == "Yes." and service.complaints == []


def test_a_reason_that_we_do_not_know_is_written_down(talk: Any) -> None:
    mind, _ = talk(Answer(stop="something_new"))
    mind.send(HELLO, 20.0)
    assert len(mind.remarks) == 1 and "something_new" in mind.remarks[0]


# ---------------------------------------------------------------------------------------------------------------------
# Everything else that can go wrong


@pytest.mark.parametrize("refusal, kind", [(Refusal(401, "authentication_error"), "key"), (Refusal(403, "permission_error"), "key"), (Refusal(404, "not_found_error"), "gone"),
                                           (Refusal(400, "invalid_request_error"), "rejected"), (Refusal(413, "request_too_large"), "rejected"), (Refusal(409, "conflict_error"), "away")])
def test_what_to_do_about_a_refusal(talk: Any, refusal: Refusal, kind: str) -> None:
    mind, _ = talk(refusal)
    failure = fails(mind)
    assert failure.kind == kind and "No." in failure.message and "no-key-at-all" not in failure.message


def test_a_service_that_does_not_know_the_fallback_option(talk: Any) -> None:
    mind, service = talk(Refusal(400, "invalid_request_error", message="fallbacks: Extra inputs are not permitted"), Answer())
    assert mind.send(HELLO, 20.0).text == "Yes."
    assert "fallbacks" not in service.requests[1] and not mind.fallback and "fallback option" in mind.remarks[0]


@pytest.mark.parametrize("name", ["claude-opus-4-8", "claude-haiku-4-5"])
def test_models_without_a_fallback(talk: Any, name: str) -> None:
    mind, service = talk(Answer(model=name), name=name)
    assert mind.send(HELLO, 20.0).served_by == name
    assert "fallbacks" not in service.requests[0] and ("thinking" in service.requests[0]) == (name != "claude-haiku-4-5")


# ---------------------------------------------------------------------------------------------------------------------
# What the player makes of it


def after_a_turn(mind: Claude, seconds: float, still: bool = False) -> Player:
    """A player whose model has had one turn, with so much time. `still`: the match stands still while it thinks."""
    settings = Settings(turn_timeout=seconds, think_speed=0 if still else None, eyes_every=0)
    player = Player(seat(SmallGame()), mind, Budget(max_cost=5.0, prices=Prices.of(MODEL)), Journal(None, "test"), settings)
    player.tools = {tool.name: tool for tool in player._make_tools()}
    player._take_turn()
    return player


def test_the_player_asks_again_when_the_service_wants_it(talk: Any) -> None:
    mind, _ = talk(Refusal(429, "rate_limit_error", {"retry-after": "45"}))
    player = after_a_turn(mind, 20.0)
    assert player.away_until is not None and player.away_until - time.monotonic() == pytest.approx(45, abs=LATE)


@pytest.mark.parametrize("still", [False, True], ids=["the match goes on", "the match waits"])
@with_more_time_if_needed
def test_the_budget_hears_of_answers_that_broke_off(talk: Any, still: bool, short: float) -> None:
    """If the match waits for it, the model gets more time and is asked again at once. The first answer has been paid for all the same."""
    mind, service = talk(Answer(usage=used(50_000, 900), events=3, then="silence"), Answer(usage=used(2_000, 10)))
    player = after_a_turn(mind, short, still)
    assert len(service.requests) == (2 if still else 1)
    assert player.budget.spent.input == (52_000 if still else 50_000)


# ---------------------------------------------------------------------------------------------------------------------
# A single question


SCHEMA = {"type": "object", "properties": {"to": {"type": "string", "enum": ["all", "t1"]}, "say": {"type": "string", "maxLength": 200}, "number": {"type": "integer", "enum": [1, 2]},
                                           "first": {"type": "array", "items": {"type": "string", "enum": ["t1", "c31"]}, "maxItems": 4}},
          "required": ["to", "say"], "additionalProperties": False}
BONES = {"type": "object", "properties": {"to": {"type": "string"}, "say": {"type": "string"}, "number": {"type": "integer"}, "first": {"type": "array", "items": {"type": "string"}}},
         "required": ["to", "say"], "additionalProperties": False}


def test_a_question_has_nothing_before_it_and_leaves_nothing_behind(talk: Any) -> None:
    mind, service = talk(Answer([thought(), text('{"to": "t1", "say": "Truce?"}')], usage=used(700, 60)), Answer())
    reply = mind.ask("You talk.", Message(text="Somebody has spoken."), 20.0, SCHEMA, 300)
    assert (reply.text, reply.thoughts, reply.stop, reply.usage.total) == ('{"to": "t1", "say": "Truce?"}', "I think.", "end", 760)
    asked = service.requests[0]
    assert asked["system"][0]["text"] == "You talk." and [message["role"] for message in asked["messages"]] == ["user"]
    assert "tools" not in asked and asked["max_tokens"] >= 4000, "the thoughts need room, too, however short the answer shall be"
    assert mind.context() == 0
    mind.send(HELLO, 20.0)
    assert len(service.requests[1]["messages"]) == 1 and service.requests[1]["system"][0]["text"] == "You play DEFCON.", "the conversation has not heard of it"
    assert not service.complaints


def test_only_the_bones_of_a_form_go_to_the_service(talk: Any) -> None:
    """Limits of length and number are refused, and every new schema has to be prepared first. The names to choose from change with every question, so they stay in its words."""
    mind, service = talk(Answer([text("{}")]))
    mind.ask("You talk.", HELLO, 20.0, SCHEMA)
    assert service.requests[0]["output_config"] == {"effort": "medium", "format": {"type": "json_schema", "schema": BONES}}
    mind.ask("You talk.", HELLO, 20.0)
    assert service.requests[1]["output_config"] == {"effort": "medium"}
    mind.send(HELLO, 20.0)
    assert service.requests[2]["output_config"] == {"effort": "medium"}, "in a conversation Claude writes as it likes"


@pytest.mark.parametrize("no", [Refusal(400, "invalid_request_error", message="output_config.format.schema: this model does not support it"),
                                Refusal(429, "rate_limit_error", code="schema_compilation_rate_limit_exceeded", message="Too many")])
def test_without_the_form_it_is_asked_all_the_same(talk: Any, no: Refusal) -> None:
    mind, service = talk(no, Answer([text('{"to": "all"}')]))
    assert mind.ask("You talk.", HELLO, 20.0, SCHEMA).text == '{"to": "all"}'
    assert "format" in service.requests[0]["output_config"] and "format" not in service.requests[1]["output_config"]
    assert "only asked for it" in mind.remarks[0]
    mind.ask("You talk.", HELLO, 20.0, SCHEMA)
    assert "format" not in service.requests[2]["output_config"] and len(mind.remarks) == 1, "it is not tried again"


def test_an_answer_that_never_got_into_its_form_is_cut_off(talk: Any) -> None:
    mind, _ = talk(Answer([text('{"to": "al')], stop="schema_enforcement_failed"))
    assert mind.ask("You talk.", HELLO, 20.0, SCHEMA).stop == "length"


def test_the_part_that_talks_has_a_line_of_its_own(talk: Any) -> None:
    mind, service = talk(Answer(), Answer([text("Hi.")]), fallback=False)
    mind.send(HELLO, 20.0)
    voice = mind.beside(effort="low")
    assert voice.context() == 0 and voice.name == mind.name and mind.effort == "medium"
    assert voice.ask("You talk.", HELLO, 20.0).text == "Hi."
    assert service.requests[1]["output_config"] == {"effort": "low"} and "fallbacks" not in service.requests[1]
    voice.remarks.append("Something.")
    assert mind.remarks == [] and mind.context() == 1100
    other = mind.beside("claude-sonnet-5-6")
    assert (other.name, other.effort, other.fallback) == ("claude-sonnet-5-6", "medium", False), "what was forbidden for one is forbidden for the other"
