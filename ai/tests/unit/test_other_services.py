"""Models of other companies, with the user's own key: a conversation with tools, pictures and thoughts that goes on for more than one turn, questions with a form, and what is said when a
key or a name is wrong. The services are stand-ins (strict_services.py) that refuse what the real ones are said to refuse."""

from __future__ import annotations

import json
from typing import Any

import pytest

from defcon_ai.player import services
from defcon_ai.player.brain import MODEL_TOOLS
from defcon_ai.player.budget import Prices
from defcon_ai.player.chat_completions import ChatCompletions
from defcon_ai.player.keys import Secret
from defcon_ai.player.model import Message, ModelFailure, ToolResult
from defcon_ai.player.orders import Field, Question, read
from defcon_ai.player.responses import answer_of
from defcon_ai.tooling import description
from defcon_ai.toolbox import Toolbox

from .local_endpoint import Endpoint, call, obey, refuse, say
from .strict_services import Cloud, DeepSeek, Google, Mistral, OpenAI, OpenRouter
from .test_local_endpoint import PICTURE, STRIKE, WAIT
from .test_talking_player import table

ALL = (OpenAI, Google, DeepSeek, OpenRouter, Mistral)
QUESTION = Question([Field("say", "what you say", limit=200), Field("to", "to whom", ("all", "t1")), Field("first", "whom to hit first", ("t1", "t2"), many=2, optional=True)])
KEY = "sk-of-the-user-0123456789"


@pytest.mark.parametrize("kind", ALL)
def test_a_conversation_goes_on_for_more_than_one_turn(kind: type[Cloud]) -> None:
    """The first answer comes from every client. The second request has the first answer in it, and there most services find something missing."""
    with kind(lambda body, number: say("I look, and I wait.", call("wait"), call("strike", targets=["c1"]))) as service:
        model = service.client()
        assert "is ready" in str(model.check())
        model.begin("You play.", [WAIT, STRIKE])
        reply = model.send(Message(text="Report."), 5)
        for _ in range(4):
            assert reply.text == "I look, and I wait." and [wish.name for wish in reply.calls] == ["wait", "strike"] and reply.calls[1].arguments == {"targets": ["c1"]}
            reply = model.send(Message([ToolResult(wish, "ok") for wish in reply.calls], "This is new.", [PICTURE]), 5)
    assert service.answers.count(400) == (1 if kind is Mistral else 0) and not model.cut and model.sees, "only Mistral has to say first what it wants"
    assert "iVBORw0KGgo=" in json.dumps(service.requests[-1])


@pytest.mark.parametrize("kind", ALL)
def test_a_question_with_a_form(kind: type[Cloud]) -> None:
    with kind(lambda body, number: say('{"say": "Good evening.", "to": "all"}') if number else obey(body)) as service:
        model = service.client()
        for question in (QUESTION, Question(QUESTION.fields[:2])):
            model.ask("You talk.", Message(text="Say hello."), 5)
            reply = model.ask("You talk.", Message(text=question.words()), 5, question.schema(), 400)
            assert read(reply.text, question)[0]["say"] == "Good evening."
        assert not any("max_tokens" in body or "max_completion_tokens" in body or "max_output_tokens" in body for body in service.requests), "its thoughts count, and we do not see how many there are"
        assert len(model.remarks) == service.answers.count(400) == (1 if kind is DeepSeek else 0), "whoever knows no forms says so once"


def test_what_openai_gets() -> None:
    with OpenAI(lambda body, number: say("Yes.", thoughts="hm") if number else say("", call("wait"))) as service:
        model = service.client(effort="high")
        model.begin("You play.", [WAIT])
        first = model.send(Message(text="Report."), 5)
        model.send(Message([ToolResult(first.calls[0], "ok")]), 5)
        model.ask("You talk.", Message(text="?"), 5, Question(QUESTION.fields[:2]).schema())
    one, two, three = service.requests
    assert one["instructions"] == "You play." and one["input"] == [{"role": "user", "content": [{"type": "input_text", "text": "Report."}]}] and one["reasoning"] == {"effort": "high"}
    assert [item["type"] for item in two["input"][1:]] == ["reasoning", "function_call", "function_call_output"] and two["input"][1]["encrypted_content"] == "sealed 0"
    assert three["text"]["format"]["strict"] and "tools" not in three
    assert (first.usage.output, first.usage.cached > 0, first.usage.estimated, first.served_by) == (900, True, False, "gpt-6.2-sol-2026-11-19")


def test_an_answer_of_openai_that_is_cut_off_or_declined() -> None:
    with OpenAI(lambda body, number: say("I wou", finish="length")) as service:
        model = service.client()
        model.begin("You play.", [WAIT])
        assert model.send(Message(text="Report."), 5).stop == "length"
        model.send(Message(text="Again."), 5)
        assert len(service.requests[1]["input"]) == 1, "it stays out of the conversation"
    declined = answer_of({"output": [{"type": "message", "content": [{"type": "refusal", "refusal": "I cannot help with that."}]}]})
    assert declined["choices"][0]["finish_reason"] == "content_filter" and declined["choices"][0]["message"]["content"] == "I cannot help with that."
    phases = answer_of({"output": [{"type": "message", "phase": phase, "content": [{"type": "output_text", "text": text}]} for phase, text in (("commentary", "I think about it."), ("final_answer", "{}"))]})
    assert phases["choices"][0]["message"]["content"] == "{}"


def test_a_model_of_openai_that_does_not_think() -> None:
    """It has no thoughts that could be sealed, and says so."""
    with OpenAI(lambda body, number: refuse(400, "Encrypted content is not supported with this model.") if "include" in body else say("Yes.", call("wait"))) as service:
        model = service.client()
        model.begin("You play.", [WAIT])
        reply = model.send(Message(text="Report."), 5)
        for _ in range(2):
            reply = model.send(Message([ToolResult(reply.calls[0], "ok")]), 5)
    assert service.answers == [200, 200, 200, 200] and reply.text == "Yes." and len(service.requests) == 4


def test_whoever_is_sent_to_the_newer_interface_goes_there() -> None:
    """A model of OpenAI, but at an address that we do not know."""
    with OpenAI(lambda body, number: say("", call("wait"))) as service:
        model = service.client()
        model._newer = False
        model.begin("You play.", [WAIT])
        reply = model.send(Message(text="Report."), 5)
        model.send(Message([ToolResult(reply.calls[0], "ok")]), 5)
    assert service.answers == [400, 200, 200]
    assert ChatCompletions("m", services.address_of("openai"))._newer and not ChatCompletions("m", services.address_of("openrouter"))._newer


@pytest.mark.parametrize("kind", ALL)
def test_a_wrong_key(kind: type[Cloud]) -> None:
    with kind(obey) as service:
        service.key = KEY
        assert "is ready" in str(service.client(key=Secret(KEY)).check())
        for ask in (lambda model: model.check(), lambda model: model.ask("", Message(text="?"), 5)):
            with pytest.raises(ModelFailure, match="does not accept the key") as failure:
                ask(service.client(key=Secret("sk-wrong")))
            assert failure.value.kind == "key" and "[{" not in failure.value.message


def test_a_key_that_may_do_little(monkeypatch: pytest.MonkeyPatch) -> None:
    """At OpenAI a key can be allowed to ask models and nothing else. That is enough to play."""
    with OpenAI(obey) as service:
        monkeypatch.setattr(service, "wrong_key", lambda: refuse(403, "You have insufficient permissions for this operation. Missing scopes: api.model.read.") if not service.requests else None)
        model = service.client()
        assert "does not say which models it has" in str(model.check()) and not model.others()
        assert model.ask("", Message(text="?"), 5).text == "Yes."


@pytest.mark.parametrize("code, body", [
    (429, {"error": {"message": "You exceeded your current quota, please check your plan and billing details.", "type": "insufficient_quota", "code": "insufficient_quota"}}),
    (402, {"error": {"message": "Insufficient Balance", "code": "invalid_request_error"}}), (402, {"error": {"code": 402, "message": "This request requires more credits"}})])
def test_a_key_without_money(code: int, body: Any) -> None:
    with OpenRouter(lambda _, number: (code, body)) as service, pytest.raises(ModelFailure, match="no money left") as failure:
        service.client().ask("", Message(text="?"), 5)
    assert failure.value.kind == "key", "asking again does not help"


def test_too_many_requests_are_not_the_end() -> None:
    """Google says the same about a quota for a minute."""
    with Google(lambda _, number: (429, [{"error": {"code": 429, "message": "You exceeded your current quota, please check your plan and billing details. Please retry in 35.1s.", "status": "RESOURCE_EXHAUSTED"}}])) as service:
        with pytest.raises(ModelFailure, match="retry in 35.1s") as failure:
            service.client().ask("", Message(text="?"), 5)
    assert failure.value.kind == "away"


def test_a_name_that_is_not_there() -> None:
    """Names are gone after a year or so. What there is instead is said, what looks like it first, and then the newest."""
    with OpenAI(obey) as service:
        model = service.client()
        model.name = "gpt-6.1-sol"
        assert "does not list a model gpt-6.1-sol. It has: gpt-6.2-sol, " in str(model.check())
        assert model.others() == ["gpt-6.2-sol", "gpt-6.2-astra", "gpt-5.6-terra"], "pictures, vectors and code are nothing to play with"
        model.name = "gpt-6.2-sol"
        assert model.check() and model.others() == ["gpt-6.2-astra", "gpt-5.6-terra"], "it may be listed and still not be for us"
    with Google(obey) as google:
        model = google.client()
        assert "is ready" in str(model.check()), "models/ stands in front of all names there"
        model.name = "gemini-2.5-pro"
        model.check()
        assert model.others() == ["gemini-3.8-flash", "gemini-3.6-flash"], "no dates there, so the numbers count"
        model.name = "gemini-3.7-flash"
        assert model.others()[0] == "gemini-3.8-flash"


def test_openrouter_says_what_it_costs() -> None:
    with OpenRouter(obey) as service:
        model = service.client()
        model.check()
        assert model.price == "0.75,3.75,0.075" and Prices.parse(model.price).output == 3.75
        for name in ("small/model:free", "openrouter/auto"):
            model.name = name
            model.check()
            assert model.price == "", "free, or nobody knows before"


def test_our_tools_are_short_enough_for_openai() -> None:
    assert all(len(description(getattr(Toolbox, name))) <= 1024 for name in MODEL_TOOLS)


def test_thoughts_that_do_not_stay_are_no_sign_of_a_server_that_cuts() -> None:
    """A model at home that thinks for long writes more than the next report has. Its thoughts are not read again, and nothing has been cut off."""
    with Endpoint(lambda body, number: say("I wait.", thoughts="Paris is large. " * 900)) as server:
        model = ChatCompletions(server.model, server.url, effort="high")
        model.check()
        model.begin("You play.", [])
        for number in range(3):
            model.send(Message(text=f"Report {number}."), 5)
    assert not model.cut and not model.remarks and len(server.requests[-1]["messages"]) == 6


@pytest.mark.parametrize("kind", ALL)
def test_a_whole_player(kind: type[Cloud]) -> None:
    """The full player with tools, a staff and a voice, against a service that forgives nothing."""

    def script(body: dict[str, Any], number: int) -> Any:
        if not body.get("tools"):
            return say("{}")
        return [say("I look first.", call("situation"), call("look", place="europe")), say("", call("command", release="when_attacked"), call("wait", seconds=60)), say("", call("wait"))][min(number, 2)]

    with kind(script) as service:
        made, _ = table(service, until=2400.0)              # type: ignore[arg-type]
        made.player.model = service.client()
        service.requests.clear()
        service.answers.clear()
        made.play()
    assert made.cockpit.autopilot.doctrine.release == "when_attacked" and not made.player.gone, made.log.getvalue()
    assert len(service.requests) > 4 and len([code for code in service.answers if code != 200]) == (1 if kind is Mistral else 0), made.log.getvalue()
