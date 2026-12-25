"""The link to servers that speak chat completions once more: who may have the key, answers that are none, words of refusal that differ from server to server, and what a
server does while the model thinks. Everything here answers from this computer."""

from __future__ import annotations

import contextlib
import http.client
import socketserver
import threading
from typing import Any

import pytest

from defcon_ai.models import Picture
from defcon_ai.player.chat_completions import LEFT_OUT, ChatCompletions
from defcon_ai.player.keys import Secret
from defcon_ai.player.model import Message, ModelFailure, ToolResult
from defcon_ai.tooling import Outcome, Tool
from defcon_testkit import defect

from .local_endpoint import Endpoint, call, refuse, say

KEY = "sk-not-a-real-key-0123456789"
WAIT = Tool("wait", "Ends your turn.", {"type": "object", "properties": {}, "required": [], "additionalProperties": False}, lambda **_: Outcome("ok"))
STRIKE = Tool("strike", "Fires.", {"type": "object", "properties": {"targets": {"type": "array", "items": {"type": "string"}}}, "required": ["targets"],
                                   "additionalProperties": False}, lambda **_: Outcome("ok"))
PICTURE = Picture(format="png", width=1456, height=728, data="iVBORw0KGgo=")
REPORT = Message(text="SITUATION: DEFCON 5.")


def mind_at(server: Any, **options: Any) -> ChatCompletions:
    """A conversation that has just begun, with a server that nobody has asked about itself yet."""
    mind = ChatCompletions("local", server.url, **{"effort": "none", **options})
    mind.begin("You play DEFCON.", [WAIT, STRIKE])
    return mind


def fails(mind: ChatCompletions, timeout: float = 10.0) -> ModelFailure:
    with pytest.raises(ModelFailure) as failed:
        mind.send(REPORT, timeout)
    return failed.value


class Line:
    """Somebody at the other end who says exactly these bytes, whatever he is asked, and hangs up: one answer for each call, the last one again and again. One that is a
    list comes in pieces, with a short rest after each."""

    def __init__(self, *answers: bytes | list[bytes]) -> None:
        self.closing = threading.Event()
        calls = iter([*answers[:-1], *[answers[-1]] * 99])
        line = self

        class Handler(socketserver.StreamRequestHandler):
            def handle(self) -> None:
                length = 0
                while words := self.rfile.readline().split():
                    length = int(words[1]) if words[0].lower() == b"content-length:" else length
                self.rfile.read(length)
                answer = next(calls)
                with contextlib.suppress(OSError):              # Whoever asked is gone
                    for part in answer if isinstance(answer, list) else [answer]:
                        self.wfile.write(part)
                        line.closing.wait(0.05 if isinstance(answer, list) else 0.0)

        self._server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}/v1"

    def __enter__(self) -> "Line":
        threading.Thread(target=self._server.serve_forever, args=(0.02,), daemon=True).start()
        return self

    def __exit__(self, *_: object) -> None:
        self.closing.set()
        self._server.shutdown()
        self._server.server_close()


HEAD = b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
YES = b'{"choices": [{"message": {"content": "Yes."}, "finish_reason": "stop"}]}'


# ---------------------------------------------------------------------------------------------------------------------
# Whose computer it is


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "[::1]", "192.168.1.20", "10.0.0.5", "100.64.0.7", "100.101.102.103", "100.127.255.254", "attic", "attic.local",
                                  "attic.tail0000.ts.net"])
def test_a_computer_of_our_own_may_have_the_key_as_it_is(host: str) -> None:
    """Also one that is reached through Tailscale, which has the addresses from 100.64 to 100.127. As one at home it is asked what it can do, and has no limit in tokens."""
    assert ChatCompletions("local", f"http://{host}:8811/v1", Secret(KEY)).at_home


@pytest.mark.parametrize("host", ["api.openai.com", "8.8.8.8", "100.63.255.255", "100.128.0.1", "localhost.example.com", "example.ts.net.com"])
def test_strangers_get_the_key_only_through_a_line_that_nobody_can_read(host: str) -> None:
    with pytest.raises(ValueError, match="must not travel to .* without encryption") as refused:
        ChatCompletions("gpt", f"http://{host}/v1", Secret(KEY))
    assert KEY not in str(refused.value)
    assert not ChatCompletions("gpt", f"https://{host}/v1", Secret(KEY)).at_home and not ChatCompletions("gpt", f"http://{host}/v1").at_home


def test_the_key_does_not_follow_to_another_program_on_the_same_computer() -> None:
    """Several people may share it. It is the port that makes the address."""
    with Endpoint() as other, Endpoint() as server:
        server.moved = 302, f"http://127.0.0.1:{other.port}"
        with pytest.raises(ModelFailure, match=f"sends us on to http://127.0.0.1:{other.port}"):
            mind_at(server, key=Secret(KEY)).check()
        assert server.keys == [f"Bearer {KEY}"] and other.keys == []


def test_a_server_may_send_us_on_to_another_path_of_its_own() -> None:
    """Behind a gateway the models are often somewhere else than they were. It is the same address, so there is nothing to fear for the key."""
    with Line(b"HTTP/1.1 302 Found\r\nLocation: /elsewhere/models\r\nContent-Length: 0\r\n\r\n", HEAD + b'\r\n{"data": [{"id": "local"}]}') as server:
        assert str(mind_at(server, key=Secret(KEY)).check()).startswith("local at 127.0.0.1 is ready")


def test_a_slash_at_the_end_of_an_address_does_no_harm() -> None:
    """As it stands in a browser's address bar. Without a word about it, nothing would be found there."""
    with Endpoint(lambda body, number: say("Yes.")) as server:
        mind = ChatCompletions("local", server.url + "/", effort="none")
        assert "local at 127.0.0.1 is ready (llama.cpp" in str(mind.check()) and mind.window == server.window
        mind.begin("You play DEFCON.", [WAIT])
        assert mind.send(REPORT, 10.0).text == "Yes."


# ---------------------------------------------------------------------------------------------------------------------
# What a server is and holds


def test_whoever_wants_no_pictures_gets_none() -> None:
    """`--eyes off`, although the server says that its model sees. A picture costs more than a thousand tokens."""
    with Endpoint(lambda body, number: say("Yes."), sees=True) as server:
        mind = mind_at(server, sees=False)
        mind.check()
        mind.send(Message([], "Look.", [PICTURE]), 10.0)
        assert not mind.sees and server.requests[0]["messages"][-1]["content"] == f"Look.\n{LEFT_OUT}"


def test_what_a_server_holds_shows_when_the_model_is_loaded() -> None:
    """Before that a server knows only its settings. What the loaded model has counts, because whatever does not fit into it is refused or cut off."""
    with Endpoint(lambda body, number: say("silo50 radar50 fleet50"), kind="ollama", window=32768) as server:
        told = server.look_up

        def look_up(path: str, body: dict[str, Any] | None) -> tuple[int, Any]:
            code, value = told(path, body)
            return code, {"models": [{**entry, "context_length": 4096} for entry in value["models"]]} if path == "/api/ps" else value

        server.look_up = look_up                                                # type: ignore[method-assign]
        mind = mind_at(server)
        mind.check()
        assert mind.window == 32768
        mind.warm_up()
        assert mind.window == 4096


# ---------------------------------------------------------------------------------------------------------------------
# What is sent


def test_the_model_hears_which_of_its_orders_failed() -> None:
    two = call("strike", id="a", targets=["c25"]), call("strike", id="b", targets=["c99"])
    with Endpoint(lambda body, number: say("", *two) if number == 0 else say("Yes.")) as server:
        mind = mind_at(server)
        good, bad = mind.send(REPORT, 10.0).calls
        mind.send(Message([ToolResult(good, "20 missiles for c25."), ToolResult(bad, "There is no c99.", failed=True)]), 10.0)
        assert server.requests[1]["messages"][-2:] == [{"role": "tool", "tool_call_id": "a", "content": "20 missiles for c25."},
                                                       {"role": "tool", "tool_call_id": "b", "content": "ERROR: There is no c99."}]


def test_a_model_that_thinks_first_has_room_for_it() -> None:
    """Its thoughts count. With the room of one that answers at once it would be cut off in the middle of them, turn after turn."""
    with Endpoint(lambda body, number: say("Yes."), window=131072) as server:
        for effort in ("none", "high"):
            mind_at(server, effort=effort).send(REPORT, 10.0)
        assert [request["max_tokens"] for request in server.requests] == [2000, 8000]


def test_some_models_have_another_name_for_the_limit_of_an_answer() -> None:
    no = refuse(400, "Unsupported parameter: 'max_tokens' is not supported with this model. Use 'max_completion_tokens' instead.")

    def script(body: dict[str, Any], number: int) -> Any:
        return no if "max_tokens" in body else say("Yes.")

    with Endpoint(script) as server:
        mind = mind_at(server)
        assert [mind.send(REPORT, 10.0).text for _ in range(2)] == ["Yes.", "Yes."]
        assert server.answers == [400, 200, 200] and server.requests[-1]["max_completion_tokens"] == 2000


def test_a_model_that_does_not_take_effort_is_asked_without_it() -> None:
    """Once and for all, and whoever has asked for it reads that it does nothing."""
    def script(body: dict[str, Any], number: int) -> Any:
        return refuse(400, "Unsupported parameter: 'reasoning_effort' is not supported with this model.") if "reasoning_effort" in body and number < 5 else say("Yes.")

    with Endpoint(script) as server:
        mind = mind_at(server, effort="high")
        assert [mind.send(REPORT, 10.0).text for _ in range(2)] == ["Yes.", "Yes."]
        assert server.answers == [400, 200, 200]
        assert len(mind.remarks) == 1 and "does not take --effort high" in mind.remarks[0]


# ---------------------------------------------------------------------------------------------------------------------
# What comes back


def test_one_garbled_answer_is_no_reason_to_give_up() -> None:
    """A gateway that is just being started again puts a page in the place of the answer. A minute later the model could play on."""
    with Line(HEAD + b"\r\n<html>One moment, please.</html>", HEAD + b"\r\n" + YES) as server:
        mind = mind_at(server)
        failure = fails(mind)
        assert failure.kind == "away" and "not JSON" in failure.message
        assert mind.send(REPORT, 10.0).text == "Yes."


@pytest.mark.parametrize("code, kind, window", [(400, "window", 8192), (413, "window", 8192), (422, "window", 8192), (500, "window", 8192), (429, "away", None)])
def test_servers_have_many_ways_to_say_that_a_conversation_is_too_long(code: int, kind: str, window: int | None) -> None:
    """Only a shorter one helps then. The number of the error differs from server to server, and too many requests are something else, whatever is said about them."""
    with Endpoint(lambda body, number: refuse(code, "Request too large: it has 9,000 tokens, and the context window holds 8,192.")) as server:
        failure = fails(mind_at(server))
        assert (failure.kind, failure.window) == (kind, window)


def test_a_thought_that_never_came_to_an_end_is_no_answer() -> None:
    """The server does not know the format of its model, and the model has not finished. What it was thinking about is not what it says, nor what it reads the next time."""
    with Endpoint(lambda body, number: say("<think>\nMoscow has 31 million people, so") if number == 0 else say("Yes.")) as server:
        mind = mind_at(server)
        reply = mind.send(REPORT, 10.0)
        assert (reply.text, reply.thoughts) == ("", "Moscow has 31 million people, so")
        mind.send(REPORT, 10.0)
        assert "Moscow" not in str(server.requests[1]["messages"])


def test_half_an_order_is_not_carried_out() -> None:
    """It was cut off in the list of its targets. Read as far as it goes it is a good order, but not the one that was meant."""
    with Endpoint(lambda body, number: say("", call("strike", raw='{"targets": ["c25", "c2'), finish="length") if number == 0 else say("Yes.")) as server:
        mind = mind_at(server)
        reply = mind.send(REPORT, 10.0)
        assert (reply.stop, reply.calls) == ("length", [])
        mind.send(REPORT, 10.0)
        assert [message["role"] for message in server.requests[1]["messages"]] == ["system", "user"], "and the conversation is as it was before"


# ---------------------------------------------------------------------------------------------------------------------
# What is wrong today


@defect("player/chat_completions.py:323-348", "the thoughts of a model count in the length of the conversation, although they do not stay in it. When an answer had "
                                              "more of them than the next message has words, the next request looks shorter than it should be: the log says that the "
                                              "server has dropped the beginning, and a new conversation is begun. Where the window is not known, a much too small one "
                                              "is set, and from then on every turn begins a new conversation")
def test_a_model_that_thinks_for_long_has_not_lost_the_beginning_of_the_conversation() -> None:
    """`--effort high` at home, and every model of a service that counts hidden thoughts among the tokens of an answer."""
    with Endpoint(lambda body, number: say("", call("wait"), thoughts="Moscow has 31 million people. " * 100), window=131072) as server:
        mind = mind_at(server, effort="high")
        reply = mind.send(REPORT, 10.0)
        mind.send(Message([ToolResult(reply.calls[0], "Time has passed.")], "DEFCON 4."), 10.0)
        assert len(server.requests[1]["messages"]) == 5 and server.requests[1]["messages"][:2] == server.requests[0]["messages"], "everything was sent, and read"
        assert not mind.cut and mind.remarks == []


@defect("player/chat_completions.py:138", "what the web library calls an HTTPException is not caught: a line that breaks in the middle of an answer ends the program "
                                          "with a traceback, in the middle of the match", raises=http.client.HTTPException)
def test_a_line_that_breaks_in_the_middle_of_an_answer_can_come_back() -> None:
    """The server was stopped, or has crashed. The autopilot could play until it is there again."""
    with Line(HEAD + b"Content-Length: 5000\r\n\r\n" + YES[:30], HEAD + b"\r\n" + YES) as server:
        mind = mind_at(server)
        assert fails(mind).kind == "away" and mind.send(REPORT, 10.0).text == "Yes."


@defect("player/chat_completions.py:138", "the same before the match: a typing error in the port, or a port where something else listens, ends in a traceback instead "
                                          "of a sentence", raises=http.client.HTTPException)
@pytest.mark.parametrize("port", ["typing error", "somebody else"])
def test_an_address_where_no_such_server_is(port: str) -> None:
    with Line(b"220 mail.example.com ready\r\n") as server, contextlib.suppress(ModelFailure, ValueError):
        ChatCompletions("local", server.url if port == "somebody else" else "http://127.0.0.1:8811v1").check()


@defect("player/chat_completions.py:129-130", "the time is that between two signs of life. Some services send an empty line now and then while the model thinks, and "
                                              "then an answer may take as long as it likes, whatever --turn-timeout says", raises=pytest.fail.Exception)
def test_empty_lines_do_not_buy_an_answer_more_time() -> None:
    with Line([HEAD + b"\r\n", *[b"\n"] * 20, YES]) as server:
        assert fails(mind_at(server), timeout=0.2).slow


@defect("player/chat_completions.py:315-317", "every refusal that does not speak of the form of the request counts as `does not take pictures`, also an empty account "
                                              "(402): the log says something wrong, and the model gets no more pictures when there is money again")
def test_an_empty_account_does_not_make_a_model_blind() -> None:
    with Endpoint(lambda body, number: refuse(402, "Your account has insufficient credits. Add more credits and retry the request.")) as server:
        mind = mind_at(server)
        with pytest.raises(ModelFailure, match="insufficient credits"):
            mind.send(Message([], "Look.", [PICTURE]), 10.0)
        assert mind.sees and mind.remarks == []


@defect("player/chat_completions.py:229-232", "with a picture the text is never empty, so that `The picture:` is never said. Beside the picture that a model has asked "
                                              "for (`look`) it reads `Nothing new.`")
def test_a_picture_that_was_asked_for_is_something_new() -> None:
    with Endpoint(lambda body, number: say("", call("look")) if number == 0 else say("Yes.")) as server:
        mind = mind_at(server)
        reply = mind.send(REPORT, 10.0)
        mind.send(Message([ToolResult(reply.calls[0], "The flat map, zoom 3.", pictures=[PICTURE])]), 10.0)
        words, picture = server.requests[1]["messages"][-1]["content"]
        assert picture["type"] == "image_url" and "Nothing new" not in words["text"]


@defect("player/chat_completions.py:365-368", "without tags around each of them only the first of several calls is read. The others are neither carried out nor kept "
                                              "as text, and the model hears nothing of it")
@pytest.mark.parametrize("words", ['{"name": "strike", "parameters": {"targets": ["c25"]}}\n{"name": "wait", "parameters": {}}',
                                   '[TOOL_CALLS][{"name": "strike", "arguments": {"targets": ["c25"]}}, {"name": "wait", "arguments": {}}]'],
                         ids=["one after the other", "a list"])
def test_all_calls_that_arrive_as_text_are_carried_out(words: str) -> None:
    """Llama and Mistral write them like this. And several at once are what the model is asked for: `wait` wants to be called "together with your orders"."""
    with Endpoint(lambda body, number: say(words)) as server:
        assert [entry.name for entry in mind_at(server).send(REPORT, 10.0).calls] == ["strike", "wait"]


@defect("player/chat_completions.py:377", "`rstrip` takes a set of letters, not a word: before a call that was written as text the last word loses every j, s, o and n "
                                          "at its end, in the log and in the conversation")
@pytest.mark.parametrize("words, between", [("I hit Boston", "\n"), ("We fire on all silos", " ```json\n")])
def test_words_before_a_call_keep_their_last_letters(words: str, between: str) -> None:
    with Endpoint(lambda body, number: say(words + between + '{"name": "strike", "arguments": {"targets": ["c25"]}}')) as server:
        reply = mind_at(server).send(REPORT, 10.0)
        assert [entry.name for entry in reply.calls] == ["strike"] and reply.text == words


# ---------------------------------------------------------------------------------------------------------------------
# What OpenRouter says, which is in the README's table: as we remember its documentation, not tried


@defect("player/chat_completions.py:153-154", "404 always means that the model does not exist. OpenRouter also says it when a model cannot see, and the first report "
                                              "has a picture with it: then the autopilot plays the whole match, although a model that refuses a picture is to get text "
                                              "from then on", raises=ModelFailure)
def test_a_picture_that_nobody_can_look_at_is_left_out_there_too() -> None:
    def script(body: dict[str, Any], number: int) -> Any:
        return refuse(404, "No endpoints found that support image input") if any(isinstance(message["content"], list) for message in body["messages"]) else say("Yes.")

    with Endpoint(script) as server:
        mind = mind_at(server)
        assert mind.send(Message([], "Look.", [PICTURE]), 10.0).text == "Yes." and not mind.sees


@defect("player/chat_completions.py:149-150", "403 always means a wrong key. OpenRouter also says it when a report was found offensive, which can happen to one that "
                                              "is about missiles on cities: then the autopilot plays the rest of the match, and the log says that the key is not "
                                              "accepted")
def test_one_report_that_was_found_offensive_does_not_take_the_key_away() -> None:
    with Endpoint(lambda body, number: refuse(403, "Your chosen model requires moderation and your input was flagged")) as server:
        assert fails(mind_at(server)).kind in ("rejected", "away")


@defect("player/chat_completions.py:282", "every reason to stop that is not known counts as a good end, also `error`, OpenRouter's word for an answer that broke off: "
                                          "half an order is carried out, here on city 2 instead of city 26")
def test_an_order_that_broke_off_is_not_carried_out() -> None:
    with Endpoint(lambda body, number: say("", call("strike", raw='{"targets": ["c25", "c2'), finish="error")) as server, contextlib.suppress(ModelFailure):
        assert mind_at(server).send(REPORT, 10.0).calls == []
