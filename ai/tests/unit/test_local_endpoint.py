"""Models on a computer at home: what their servers say about themselves, and what they do wrong. Every misbehaviour here was seen on the real thing."""

from __future__ import annotations

import json
from typing import Any

import pytest
from .local_endpoint import Endpoint, call, refuse, say

from defcon_ai.models import Picture
from defcon_ai.player.chat_completions import ChatCompletions, read_arguments
from defcon_ai.player.keys import Secret
from defcon_ai.player.model import Message, ModelFailure, ToolResult
from defcon_ai.player.server import look
from defcon_ai.tooling import Outcome, Tool

WAIT = Tool("wait", "Ends your turn.", {"type": "object", "properties": {"seconds": {"type": "number"}}, "required": [], "additionalProperties": False}, lambda **_: Outcome("ok"))
STRIKE = Tool("strike", "Fires.", {"type": "object", "properties": {"targets": {"type": "array", "items": {"type": "string"}}}, "required": ["targets"], "additionalProperties": False}, lambda **_: Outcome("ok"))
PICTURE = Picture(format="png", width=1456, height=728, data="iVBORw0KGgo=")


def model_at(server: Endpoint, **options: Any) -> ChatCompletions:
    model = ChatCompletions(server.model, server.url, **{"effort": "none", **options})
    model.check()
    return model


# ---------------------------------------------------------------------------------------------------------------------
# What a server tells


@pytest.mark.parametrize("kind, name", [("llama.cpp", "llama.cpp"), ("ollama", "Ollama"), ("hearth", "hearth")])
def test_the_window_comes_from_the_server(kind: str, name: str) -> None:
    with Endpoint(kind=kind, window=131072, parameters=9.0e9) as server:
        model = model_at(server)
        assert (model.server.kind, model.window, model.server.sees) == (name, 131072, True)
        assert model.server.billions == pytest.approx(9.0)


def test_hearth_that_tells_only_its_status() -> None:
    """We have never seen hearth's answers. If they are not those of llama.cpp's server, its status may still have the number."""
    with Endpoint(kind="hearth", tells=False) as server:
        assert model_at(server).window is None
    asked = {"/v1/models": {"data": [{"id": "local"}]}, "/hearth/status": {"state": "ready", "plan": {"model": "qwen3.5-9b", "context": 262144}}}
    found = look(lambda path, body=None: asked.get(path), "local")
    assert (found.kind, found.window) == ("hearth", 262144)


def test_a_server_that_has_only_its_models() -> None:
    found = look(lambda path, body=None: {"data": [{"id": "some-4b-model"}, {"id": "other"}]} if path == "/v1/models" else None, "some-4b-model")
    assert (found.kind, found.window, found.sees, found.billions) == ("", None, None, 4.0)


def test_lm_studio_and_vllm() -> None:
    studio = {"/v1/models": {"data": [{"id": "qwen/qwen3.5-4b"}]}, "/api/v0/models": {"data": [
        {"id": "qwen/qwen3.5-4b", "type": "vlm", "state": "loaded", "max_context_length": 262144, "loaded_context_length": 4096}]}}
    found = look(lambda path, body=None: studio.get(path), "qwen/qwen3.5-4b")
    assert (found.kind, found.window, found.longest, found.sees, found.billions) == ("LM Studio", 4096, 262144, True, 4.0)
    found = look(lambda path, body=None: {"data": [{"id": "Qwen/Qwen3.5-27B", "max_model_len": 32768}]} if path == "/v1/models" else None, "Qwen/Qwen3.5-27B")
    assert (found.kind, found.window, found.billions) == ("vLLM", 32768, 27.0)


def test_a_model_without_a_projector_gets_no_pictures() -> None:
    with Endpoint(lambda body, number: say("Fine."), sees=False) as server:
        model = model_at(server)
        assert model.sees is False
        model.begin("You play.", [])
        model.send(Message([], "Look.", [PICTURE]), 5)
        assert isinstance(server.requests[0]["messages"][-1]["content"], str)


def test_warming_up_loads_and_measures() -> None:
    with Endpoint(lambda body, number: say("silo50 radar50 fleet50 silo51"), reads=4600, writes=85) as server:
        model = model_at(server)
        assert "reads 4,600 and writes 85 tokens per second" in model.warm_up()
        assert max(request["max_tokens"] for request in server.requests) <= 24
    with Endpoint(lambda body, number: say("silo50 radar50 fleet50 silo51"), kind="ollama") as server:       # Says nothing about its speed, so it is measured
        model = model_at(server)
        model.warm_up()
        assert model.reads > 0 and model.writes > 0


# ---------------------------------------------------------------------------------------------------------------------
# Thinking


def test_no_thinking_is_said_in_both_ways() -> None:
    """hearth documents the switch in the chat template, Ollama knows the other one, llama.cpp's server both."""
    with Endpoint(lambda body, number: say("Fine.")) as server:
        model = model_at(server)
        model.begin("You play.", [WAIT])
        model.send(Message([], "Report."), 5)
        assert server.requests[0]["reasoning_effort"] == "none"
        assert server.requests[0]["chat_template_kwargs"] == {"enable_thinking": False}


def test_a_server_that_does_not_know_the_switch_is_not_asked_again() -> None:
    def script(body: dict[str, Any], number: int) -> Any:
        return refuse(400, "Unrecognized request argument supplied: chat_template_kwargs") if "chat_template_kwargs" in body else say("Fine.")

    with Endpoint(script, kind="other") as server:
        model = model_at(server)
        model.begin("You play.", [])
        assert model.send(Message([], "Report."), 5).text == "Fine."
        model.send(Message([], "Report."), 5)
        assert server.answers == [400, 200, 200]


def test_strangers_are_not_sent_what_only_servers_at_home_know() -> None:
    body = ChatCompletions("gpt", "https://api.openai.com/v1", effort="none")._request([], [], None, None)
    assert body["reasoning_effort"] == "none" and "chat_template_kwargs" not in body and "max_tokens" not in body


@pytest.mark.parametrize("content", ["<think>\nParis is large.\n</think>\n\nI fire.", "Paris is large.\n</think>\nI fire."])
def test_thoughts_in_the_answer_do_not_stay_in_the_conversation(content: str) -> None:
    with Endpoint(lambda body, number: say(content)) as server:
        model = model_at(server)
        model.begin("You play.", [WAIT])
        reply = model.send(Message([], "Report."), 5)
        assert (reply.text, reply.thoughts) == ("I fire.", "Paris is large.")
        model.send(Message([], "Report."), 5)
        assert server.requests[1]["messages"][2]["content"].strip() == "I fire."


# ---------------------------------------------------------------------------------------------------------------------
# Tool calls


@pytest.mark.parametrize("kind", ["llama.cpp", "ollama"])
@pytest.mark.parametrize("raw", ['{"targets": ["c25"', "", "targets=c25", "[1, 2]", "null"])
def test_broken_arguments_do_not_poison_the_conversation(kind: str, raw: str) -> None:
    """Both servers refuse a conversation that has such a call in its history, again and again, for the rest of the match."""
    with Endpoint(lambda body, number: say("", call("strike", raw=raw)) if number == 0 else say("I wait.", call("wait")), kind=kind) as server:
        model = model_at(server)
        model.begin("You play.", [WAIT, STRIKE])
        reply = model.send(Message([], "Report."), 5)
        assert [entry.name for entry in reply.calls] == ["strike"]
        reply = model.send(Message([ToolResult(reply.calls[0], "targets is missing.", True)], ""), 5)
        assert [entry.name for entry in reply.calls] == ["wait"]
        assert server.answers == [200, 200]


@pytest.mark.parametrize("raw, wanted", [
    ({"targets": ["c25"]}, {"targets": ["c25"]}), ('{"targets": ["c25"]}', {"targets": ["c25"]}), (json.dumps('{"targets": ["c25"]}'), {"targets": ["c25"]}),
    ('[{"targets": ["c25"]}]', {"targets": ["c25"]}), ('{"arguments": {"targets": ["c25"]}}', {"targets": ["c25"]}), ("", {}), (None, {}), ("null", {}),
    ("{'targets': ['c25'],}", {"targets": ["c25"]}), ('{"targets": ["c25"', {"targets": ["c25"]}),
])
def test_arguments_that_leave_no_doubt(raw: Any, wanted: dict[str, Any]) -> None:
    assert read_arguments(raw) == (wanted, None)


@pytest.mark.parametrize("raw", ["seconds=60", "[1, 2]", "7"])
def test_arguments_that_make_no_sense(raw: str) -> None:
    assert read_arguments(raw)[1]


@pytest.mark.parametrize("text", [
    'I fire.\n<tool_call>\n<function=strike>\n<parameter=targets>\n["c25", "c26"]\n</parameter>\n</function>\n</tool_call>',
    'I fire.\n<tool_call>\n{"name": "strike", "arguments": {"targets": ["c25", "c26"]}}\n</tool_call>',
    'I fire.\n```json\n{"name": "strike", "parameters": {"targets": ["c25", "c26"]}}\n```',
])
def test_calls_that_arrive_as_text(text: str) -> None:
    """A server that does not know the format of its model passes the calls on as text."""
    with Endpoint(lambda body, number: say(text)) as server:
        model = model_at(server)
        model.begin("You play.", [WAIT, STRIKE])
        reply = model.send(Message([], "Report."), 5)
        assert [(entry.name, entry.arguments) for entry in reply.calls] == [("strike", {"targets": ["c25", "c26"]})]
        assert (reply.text, reply.stop) == ("I fire.", "tools")


def test_plain_words_are_no_call() -> None:
    with Endpoint(lambda body, number: say('My plan: {"name": "nobody"} and strike later.')) as server:
        model = model_at(server)
        model.begin("You play.", [WAIT, STRIKE])
        assert model.send(Message([], "Report."), 5).calls == []


def test_calls_without_an_id_get_one_of_their_own() -> None:
    with Endpoint(lambda body, number: say("", call("wait", id=None), call("wait", id=None))) as server:
        model = model_at(server)
        model.begin("You play.", [WAIT])
        ids = [entry.id for _ in range(2) for entry in model.send(Message([], "Report."), 5).calls]
        assert len(set(ids)) == 4


# ---------------------------------------------------------------------------------------------------------------------
# Refusals


@pytest.mark.parametrize("kind", ["llama.cpp", "ollama"])
def test_pictures_are_given_up_once_and_for_all(kind: str) -> None:
    """llama.cpp's server says 500 to a picture without a projector. That used to look as if the server was down."""
    with Endpoint(lambda body, number: say("Fine."), kind=kind, sees=False) as server:
        model = ChatCompletions(server.model, server.url)           # Not checked before, so it has to find out
        model.begin("You play.", [])
        assert model.send(Message([], "Look.", [PICTURE]), 5).text == "Fine."
        assert model.sees is False and server.answers[-1] == 200
        assert "does not take pictures" in model.remarks[0]


@pytest.mark.parametrize("kind, told", [("llama.cpp", 8192), ("ollama", 8192), ("hearth", 8192)])
def test_a_conversation_that_is_too_long(kind: str, told: int) -> None:
    with Endpoint(kind=kind, window=8192) as server:
        model = model_at(server)
        model.begin("You play. " * 5000, [])
        with pytest.raises(ModelFailure) as caught:
            model.send(Message([], "Report."), 5)
        assert (caught.value.kind, caught.value.window) == ("window", told)


def test_a_server_that_cuts_the_first_request_and_says_nothing() -> None:
    """What older versions of Ollama do with the default window: the descriptions of the tools are gone, and the model writes prose for the rest of the match."""
    with Endpoint(lambda body, number: say("What a nice report."), kind="old ollama", window=4096) as server:
        model = model_at(server)
        model.begin("You play. " * 2500, [WAIT])
        with pytest.raises(ModelFailure) as caught:
            model.send(Message([], "Report."), 5)
        assert caught.value.kind == "window"


def test_a_server_that_cuts_a_conversation_that_grew() -> None:
    with Endpoint(lambda body, number: say("Fine."), kind="old ollama", window=8192) as server:
        model = model_at(server)
        model.begin("You play. " * 1500, [WAIT])
        while not model.cut and len(server.requests) < 20:
            model.send(Message([], "News. " * 700), 5)
        assert model.cut and len(server.requests) < 10
        assert "OLLAMA_CONTEXT_LENGTH" in model.remarks[-1]
        model.begin("You play.", [WAIT])
        assert not model.cut


def test_errors_of_the_server_itself_mean_that_it_is_away() -> None:
    with Endpoint(lambda body, number: refuse(503, "Loading model")) as server:
        model = model_at(server)
        model.begin("You play.", [])
        with pytest.raises(ModelFailure) as caught:
            model.send(Message([], "Report."), 5)
        assert (caught.value.kind, caught.value.slow) == ("away", False)


def test_a_server_that_takes_too_long() -> None:
    def script(body: dict[str, Any], number: int) -> Any:
        import time
        time.sleep(1.0)
        return say("Fine.")

    with Endpoint(script) as server:
        model = model_at(server)
        model.begin("You play.", [])
        with pytest.raises(ModelFailure) as caught:
            model.send(Message([], "Report."), 0.2)
        assert (caught.value.kind, caught.value.slow) == ("away", True)


def test_a_server_that_cannot_hold_a_model_to_a_form() -> None:
    with Endpoint(lambda body, number: say('{"why": "Because."}'), knows_schema=False) as server:
        model = model_at(server)
        for _ in range(2):
            assert "Because" in model.ask("You play.", Message([], "Report."), 5, {"type": "object", "properties": {"why": {"type": "string"}}, "required": ["why"]}).text
        assert server.answers == [400, 200, 200]


@pytest.mark.parametrize("code", [400, 422, 500])
@pytest.mark.parametrize("stranger", ["response_format", "chat_template_kwargs", "reasoning_effort"])
def test_a_refusal_that_does_not_say_what_it_is_about(code: int, stranger: str) -> None:
    """Nobody has seen how hearth refuses what it does not know. So the player finds out by itself what it has to leave out, and leaves out nothing else."""
    def script(body: dict[str, Any], number: int) -> Any:
        return refuse(code, "Bad Request") if stranger in body else say('{"why": "Because."}')

    form = {"type": "object", "properties": {"why": {"type": "string"}}, "required": ["why"]}
    with Endpoint(script, kind="hearth", tells=False) as server:
        model = model_at(server)
        for _ in range(3):
            assert "Because" in model.ask("You play.", Message([], "Report."), 5, form).text
        last = server.requests[-1]
        assert stranger not in last and all(name in last for name in ("response_format", "chat_template_kwargs", "reasoning_effort") if name != stranger)
        assert server.answers[-1] == 200 and server.answers.count(code) <= 6


def test_a_server_that_is_broken_does_not_lose_anything() -> None:
    """If it helps nothing to leave things out, they were not the reason, and they are sent again."""
    with Endpoint(lambda body, number: refuse(500, "internal error") if number < 8 else say("Fine.")) as server:
        model = model_at(server)
        model.begin("You play.", [WAIT])
        for _ in range(2):
            with pytest.raises(ModelFailure) as caught:
                model.send(Message([], "Report."), 5)
            assert caught.value.kind == "away"
        while len(server.requests) < 8:
            server.requests.append({})
        assert model.send(Message([], "Report."), 5).text == "Fine."
        assert "chat_template_kwargs" in server.requests[-1] and "reasoning_effort" in server.requests[-1] and model.remarks == []


def test_what_a_server_has_accepted_once_is_not_doubted_again() -> None:
    with Endpoint(lambda body, number: say("Fine.") if number == 0 else refuse(500, "out of memory")) as server:
        model = model_at(server)
        model.begin("You play.", [])
        model.send(Message([], "Report."), 5)
        with pytest.raises(ModelFailure):
            model.send(Message([], "Report."), 5)
        assert len(server.requests) == 2


def test_every_answer_has_a_limit_at_home() -> None:
    """Without one, a small model that repeats itself goes on until the window is full."""
    with Endpoint(lambda body, number: say("Fine."), window=2048) as server:
        model = model_at(server)
        model.begin("You play.", [])
        model.send(Message([], "Report."), 5)
        assert 0 < server.requests[0]["max_tokens"] <= 1024


# ---------------------------------------------------------------------------------------------------------------------
# The key


@pytest.mark.parametrize("code", [301, 302, 303, 307, 308])
def test_the_key_does_not_follow_to_another_address(code: int) -> None:
    """The README promises that a key for one service is never sent to another. A redirect must not get around that."""
    with Endpoint() as other, Endpoint() as server:
        server.moved = (code, f"http://localhost:{other.port}")
        model = ChatCompletions("local", server.url, Secret("sk-the-users-own-key-0123456789"))
        model.begin("You play.", [])
        for ask in (model.check, lambda: model.send(Message([], "Report."), 5)):
            with pytest.raises(ModelFailure) as caught:
                ask()
            assert caught.value.kind == "gone" and f"localhost:{other.port}" in caught.value.message and "--base-url" in caught.value.message
            assert "sk-the" not in caught.value.message
        assert other.keys == [], "the other server must not hear anything from us, least of all the key"
        assert server.keys and "sk-the" in str(server.keys[0])


@pytest.mark.parametrize("code", [301, 302, 303, 307, 308])
def test_a_server_may_send_us_on_within_itself(code: int) -> None:
    with Endpoint() as server:
        server.moved = (code, "/moved")
        look_up = server.look_up
        server.look_up = lambda path, body: look_up(path.removeprefix("/moved"), body)      # type: ignore[method-assign]
        assert "is ready" in str(ChatCompletions("local", server.url).check())


def test_a_server_at_home_is_not_asked_through_a_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    """HTTP_PROXY is for the world outside. A company's proxy knows nothing of this computer."""
    for name in ("http_proxy", "HTTP_PROXY", "all_proxy"):
        monkeypatch.setenv(name, "http://127.0.0.1:9")
    for name in ("no_proxy", "NO_PROXY"):
        monkeypatch.delenv(name, raising=False)
    with Endpoint(lambda body, number: say("Fine.")) as server:
        model = model_at(server)
        model.begin("You play.", [])
        assert model.send(Message([], "Report."), 5).text == "Fine."


# ---------------------------------------------------------------------------------------------------------------------
# Small things


def test_ollama_may_call_a_model_the_latest() -> None:
    with Endpoint(kind="ollama", model="gemma4:latest") as server:
        assert "is ready" in str(ChatCompletions("gemma4", server.url).check())
        assert "does not list a model llama9" in str(ChatCompletions("llama9", server.url).check())


@pytest.mark.parametrize("error, kind", [({"message": "Rate limit exceeded", "code": 429}, "away"), ({"message": "context length exceeded", "code": 400}, "window"), ("something broke", "away")])
def test_an_error_that_calls_itself_a_success(error: Any, kind: str) -> None:
    """It used to be taken for a turn in which the model had nothing to say."""
    with Endpoint(lambda body, number: (200, {"error": error})) as server:
        model = model_at(server)
        model.begin("You play.", [])
        with pytest.raises(ModelFailure) as caught:
            model.send(Message([], "Report."), 5)
        assert caught.value.kind == kind
