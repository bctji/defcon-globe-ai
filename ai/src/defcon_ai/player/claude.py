"""Claude as the player's mind, through Anthropic's own SDK, which comes with the part [anthropic] of this package (`doctor.how_to_install` says how to get it).

The conversation is only ever appended to, with everything Claude answered returned as it came, thinking included: the system prompt and
the tools stay as they were at the start, and nothing in between is edited or dropped. That keeps the prompt cache warm, and the newer
models insist on it. To shorten a conversation the player starts a new one (`begin`), which may go on with the last exchanges of the one before
(`begin_again`), without the thoughts in them: the service accepts a thought only in the conversation in which it was thought.

A commander (commander.py) has no conversation. He is asked one question at a time (`ask`), and the service itself holds his answer to a form.

Nobody plays while `send` or `ask` waits, so they never sleep and never take longer than they were given. The SDK would do both: after an error it sleeps for as
long as the service says, and then asks again with the full time. So that is switched off, and when to ask again is for the player to decide (a
`ModelFailure` tells what the service said). Answers are streamed although nobody reads along: that is how we know that Claude is still there, how
long answers get through at all, and what one has cost that broke off.
"""

from __future__ import annotations

import copy
import functools
import json
import math
import re
import textwrap
import threading
import time
from email.utils import mktime_tz, parsedate_tz
from typing import Any, Callable, Collection, Mapping, Sequence

import anthropic                                                        # type: ignore[import-not-found, unused-ignore]
from anthropic.types.beta import BetaMessage                            # type: ignore[import-not-found, unused-ignore]

from .. import doctrine
from ..models import Picture
from ..tooling import Tool
from .budget import Usage, estimate_tokens
from .keys import Secret
from .model import Message, ModelFailure, Reply, Stop, ToolCall, newest
from .orders import find_object
from .services import CLAUDE

DEFAULT_MODEL = CLAUDE
EFFORTS = ("low", "medium", "high", "xhigh", "max")
MAX_OUTPUT = 16000                  # Thinking included. Answers are short, but a turn that is cut off is a lost turn
MORE_OUTPUT = {"high": 32000, "xhigh": 64000, "max": 64000}     # The same for those who are asked to think harder. What ends an answer in practice is the time
FALLBACK_BETA = "server-side-fallback-2026-07-01"
SILENCE = 90.0                      # Real seconds without a sign of life until a connection counts as dead. In a long pause the service sends one every 30
CONNECT = 10.0                      # Real seconds to get a connection
WRITES = 100.0                      # Tokens per second that Claude writes at most, thoughts included. For a guess at what an answer had cost that broke off

# Models that think by themselves and take `effort`, and models for which the service can pass a request that the model declines on to
# another one. Anything else gets a plain request.
_ADAPTIVE = ("claude-fable-5", "claude-mythos-5", "claude-opus-5", "claude-opus-4-8", "claude-opus-4-7", "claude-opus-4-6", "claude-sonnet-5", "claude-sonnet-4-6", "claude-haiku-5")
_NO_XHIGH = ("claude-opus-4-6", "claude-sonnet-4-6")
_FALLBACK = ("claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-6", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-6", "claude-sonnet-5-5")

# Why an answer ended. Whatever is not here, or not known yet, is an answer that is not complete
_STOPS: dict[str, Stop] = {"end_turn": "end", "stop_sequence": "end", "pause_turn": "end", "tool_use": "tools", "refusal": "refusal", "max_tokens": "length",
                           "model_context_window_exceeded": "length", "schema_enforcement_failed": "length"}

# The status that belongs to an error. One that comes in the middle of a stream has only its name
_STATUS = {"invalid_request_error": 400, "authentication_error": 401, "billing_error": 402, "permission_error": 403, "not_found_error": 404, "request_too_large": 413, "rate_limit_error": 429}


class _Incoming(threading.Thread):
    """An answer while it comes in, read on a thread of its own: the SDK looks at the clock only when it has something to tell, which a `ping` is not."""

    def __init__(self, ask: Callable[[], Any]) -> None:
        """`ask` returns the SDK's stream, for use with `with`."""
        super().__init__(name="defcon-claude", daemon=True)
        self._ask = ask
        self._stream: Any = None
        self.answer: Any = None                 # The complete message
        self._error: Exception | None = None
        self._unwanted = False
        self._over = threading.Event()
        self.start()

    def run(self) -> None:
        try:
            with self._ask() as self._stream:
                self.answer = self._read()
        except Exception as error:  # noqa: BLE001 - whoever waits for the answer gets it from `wait`
            self._error = error
        self._over.set()

    def _read(self) -> Any:
        response = self._stream.response
        if "json" in response.headers.get("content-type", ""):      # A gateway that does not stream sends the whole message at once
            response.read()
            message = response.json()
            answer: Any = BetaMessage.construct(**message) if isinstance(message, dict) else None
        else:
            for _ in self._stream:
                if self._unwanted:
                    break
            answer = self.begun
        if not getattr(answer, "stop_reason", None):                # It comes with the last words
            raise EOFError
        if not isinstance(answer.stop_reason, str) or not _legible(answer.content):
            raise ValueError
        return answer

    @property
    def connected(self) -> bool:
        """Whether the service has begun to answer. What goes wrong from then on is not a mistake in the question."""
        return self._stream is not None

    @property
    def begun(self) -> Any:
        """The message as far as it has come. None if nothing has."""
        try:
            begun = self._stream.current_message_snapshot
        except (AttributeError, AssertionError):        # No connection yet, or no message
            return None
        return begun if isinstance(getattr(begun, "content", None), list) else None         # Or something that only calls itself one

    def wait(self, until: float) -> Exception | None:
        """Waits for the complete message, which is `answer` then. Returns what went wrong on the way to it: an EOFError if it broke off, a TimeoutError if it is not complete
        by then. It is not raised, because what comes out of here as an exception is something else: a signal, which `main` turns into one, or Ctrl+C. Then the program
        shall end, and not ask again."""
        try:
            while not self._over.wait(max(0.0, min(0.5, until - time.monotonic()))):       # In slices, because on Windows not even Ctrl+C gets through to a longer wait
                if time.monotonic() >= until:
                    self._leave()
                    return TimeoutError()
        except BaseException:
            self._leave()
            raise
        return self._error

    def _leave(self) -> None:
        """Nobody waits any more. What the service has not written yet costs nothing, so it should hear of it."""
        self._unwanted = True
        try:
            self._stream.close()
        except Exception:  # noqa: BLE001 - there may be no stream yet, and its thread may be reading from it
            pass


def _one_of(name: str, families: Sequence[str]) -> bool:
    return any(name == family or name.startswith(family + "-") for family in families)


def _image(picture: Picture) -> dict[str, Any]:
    return {"type": "image", "source": {"type": "base64", "media_type": picture.media_type, "data": picture.data}}


def _content(message: Message) -> list[dict[str, Any]]:
    """A message as the service wants it: the results of calls, then the pictures, then the words."""
    content: list[dict[str, Any]] = []
    for result in message.results:
        inner: Any = [{"type": "text", "text": result.text}, *map(_image, result.pictures)] if result.pictures else result.text
        block = {"type": "tool_result", "tool_use_id": result.call.id, "content": inner}
        content.append(block | {"is_error": True} if result.failed else block)
    content += map(_image, message.pictures)
    if message.text or not content:
        content.append({"type": "text", "text": message.text or "Nothing new."})
    return content


def _carried(entry: Mapping[str, Any]) -> dict[str, Any]:
    """A message as it goes over into another conversation: the words, the calls and their results. No thoughts, because a request with a thought from another conversation is refused
    as a whole, and no pictures, which would show how the world was."""
    if entry["role"] == "assistant":
        return {"role": "assistant", "content": [block for block in entry["content"] if block.type == "tool_use" or block.type == "text" and (block.text or "").strip()]}
    content = []
    for block in entry["content"]:
        if block["type"] == "tool_result" and isinstance(block["content"], list):
            block = {**block, "content": [part for part in block["content"] if part["type"] != "image"]}
        if block["type"] != "image":
            content.append(block)
    return {"role": "user", "content": content or [{"type": "text", "text": "(A picture.)"}]}


def _length(entry: Mapping[str, Any]) -> int:
    """Tokens of such a message, as far as they can be guessed."""
    if entry["role"] == "assistant":
        return sum(estimate_tokens(block.text if block.type == "text" else f"{block.name} {block.input}") for block in entry["content"])
    return sum(estimate_tokens(block.get("text") or str(block.get("content") or "")) for block in entry["content"])


def _legible(content: Any) -> bool:
    """Whether this can be the content of an answer: blocks that say what they are, and texts that are texts. Whoever stands between us and the service may send anything. A text that is
    null is an empty one."""
    return isinstance(content, list) and all(isinstance(getattr(block, "type", None), str) and isinstance(getattr(block, "text", None) or getattr(block, "thinking", None) or "", str) for block in content)


def _texts(content: Sequence[Any]) -> list[str]:
    """What was written, text by text. Where one model declined in the middle of a text and another one went on, both parts are one text: the second model goes on behind what stands there already, in the
    middle of a word if need be."""
    texts: list[str] = []
    goes_on = False
    for block in content:
        if block.type == "text" and goes_on and texts:
            texts[-1] += block.text or ""
        elif block.type == "text":
            texts.append(block.text or "")
        goes_on = block.type == "fallback" or goes_on and block.type == "thinking"
    return texts


def _object(content: Sequence[Any]) -> str:
    """The answer to a question that wants one JSON object: the last text that is one. If there is none it is everything that was written, for whoever can make something of it."""
    texts = _texts(content)
    alone = [block.text for block in content if block.type == "text"]           # Should a second model begin anew after all, and not go on
    return next((text for text in [*reversed(texts), *reversed(alone)] if text and _is_object(text)), "\n".join(texts))


def _is_object(text: str) -> bool:
    try:
        return isinstance(json.loads(text), dict)
    except (ValueError, RecursionError):
        return False


def _fitted(text: str, schema: dict[str, Any]) -> str:
    """An answer without what is too long in it. A server at home stops a text at its limit. This service has no measure for how long a text or a list may be, and only tells Claude about it."""
    given = find_object(text)
    if given is None:                           # Whoever asked sees that too, and asks again
        return text
    answer = dict(given)
    for name, part in schema["properties"].items():
        value = given.get(name)
        if isinstance(value, list):
            answer[name] = value[:part.get("maxItems")]
        elif isinstance(value, str) and len(value) > part.get("maxLength", math.inf):
            answer[name] = value[:part["maxLength"] + 1].rpartition(" ")[0] or value[:part["maxLength"]]
    return text if answer == given else json.dumps(answer, ensure_ascii=False)


def _no_key(error: Exception) -> Exception:
    """What is left when the SDK fails before it sends anything: it found no credentials. It says so with a TypeError, of all things."""
    if isinstance(error, TypeError) and "authentication" not in str(error):
        return error                            # A mistake of ours, and it should look like one
    status = getattr(error, "status_code", None)
    if isinstance(status, int):                 # A sign-in is good for some hours only, and to renew it the SDK has to ask as well
        if status >= 500 or status in (408, 409, 429):
            return ModelFailure(f"Anthropic could not renew your sign-in just now ({status}).")
        return ModelFailure(f"Anthropic does not renew your sign-in any more ({status}). Sign in again with `ant auth login`, or set ANTHROPIC_API_KEY.", "key")
    return ModelFailure("There is no key for Anthropic. Set ANTHROPIC_API_KEY, or sign in with `ant auth login`, or let defcon-player ask for it with --ask-key.", "key")


def _first_cause(error: BaseException) -> str:
    """Why something failed, in the words of whoever noticed it first: "Name or service not known" says more than "APIConnectionError"."""
    while error.__cause__ or error.__context__:
        error = error.__cause__ or error.__context__            # type: ignore[assignment]
    return _in_short(str(error)) or type(error).__name__


def _in_short(text: str) -> str:
    """What somebody has said, in a line or two. The error of a gateway can be a whole page of HTML."""
    return textwrap.shorten(re.sub(r"(?is)<(script|style)\b.*?</\1>|<[^<>]*>", " ", text), 400, placeholder=" ...")


def _retry_after(headers: Mapping[str, str]) -> float | None:
    """The seconds after which the service wants to be asked again: a number, or a time of day. None if it does not say."""
    for name, unit in (("retry-after-ms", 0.001), ("retry-after", 1.0)):
        try:
            seconds = float(headers.get(name, "")) * unit
        except ValueError:
            continue
        return seconds if 0 < seconds < math.inf else None
    moment = parsedate_tz(headers.get("retry-after", ""))
    seconds = mktime_tz(moment) - time.time() if moment else 0.0
    return seconds if seconds > 0 else None


def _kept(content: Sequence[Any]) -> list[Any]:
    """An answer as it goes back into the conversation: as it came, with one exception that the service asks for. Where a model declined in the middle of an answer
    and another one went on, there is a `fallback` block between them, and of what comes before it only the words remain. Its calls were never meant to run."""
    last = max((index for index, block in enumerate(content) if block.type == "fallback"), default=-1)
    return [block for index, block in enumerate(content) if index > last or block.type in ("text", "fallback")]


def _tokens(counted: Any) -> Usage:
    """What the service has counted for one attempt. It counts what came from the cache and what went into it apart from the rest of the input."""
    told = (getattr(counted, name, None) for name in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
    plain, output, cached, stored = (count if isinstance(count, int) else 0 for count in told)
    return Usage(plain + cached + stored, output, cached, stored)


class Claude:
    provider = "anthropic"
    sees = True

    def __init__(self, name: str = DEFAULT_MODEL, key: Secret | None = None, effort: str = "medium", base_url: str | None = None,
                 fallback: bool = True) -> None:
        """Without a `key` the SDK looks for credentials itself: ANTHROPIC_API_KEY, ANTHROPIC_AUTH_TOKEN, or the profile of `ant auth login`."""
        self.name = name
        self._take(effort, fallback)
        self.holds = True                       # The service holds an answer to a form, as far as we know
        self._key, self._base_url = key, base_url
        self._client = self._connect()
        self._system: list[dict[str, Any]] = []
        self._tools: list[dict[str, Any]] = []
        self._messages: list[dict[str, Any]] = []
        self._context = 0
        self._not_before = 0.0                  # When the service wants to be asked again, on the monotonic clock
        self._no_form_before = 0.0              # The same for a question with a form
        self._places: dict[str, dict[str, Any]] = {}        # What the form for a commander's answers has in it

    def _take(self, effort: str, fallback: bool) -> None:
        """What depends on the model."""
        name, self._may_pass_on = self.name, fallback
        self.effort = "high" if effort == "xhigh" and _one_of(name, _NO_XHIGH) else effort
        self.fallback = fallback and _one_of(name, _FALLBACK)
        self._room = MORE_OUTPUT.get(self.effort, MAX_OUTPUT) if _one_of(name, _ADAPTIVE) else MAX_OUTPUT
        self.remarks: list[str] = []            # What changed by itself, for the log
        if self.effort != effort:
            self.remarks.append(f"{name} does not know --effort {effort}, so it thinks with --effort {self.effort}.")
        elif effort != "medium" and not _one_of(name, _ADAPTIVE):
            self.remarks.append(f"{name} cannot be told how long to think, so --effort {effort} changes nothing.")

    def beside(self, name: str | None = None, effort: str | None = None) -> "Claude":
        """Another one at the same service with the same key, for a part of the player that talks while this one thinks. It has a conversation of its own, and may be another model."""
        other = copy.copy(self)
        other.name = name or self.name
        other._take(effort or self.effort, self._may_pass_on)
        other._not_before = other._no_form_before = 0.0
        other._places, other.holds = {}, True
        other.begin("", [])
        return other

    def _connect(self) -> Any:
        """The SDK's client. A new one looks for the credentials anew, and only once: it does not ask again by itself."""
        options: dict[str, Any] = {"max_retries": 0}
        if self._key:
            options["api_key"] = self._key.reveal()
        if self._base_url:
            options["base_url"] = self._base_url
        try:
            return anthropic.Anthropic(**options)
        except anthropic.AnthropicError as error:
            raise ModelFailure(f"Anthropic's SDK finds no key: {error}", "key") from None

    def _sign_in_again(self) -> bool:
        """When the service refuses us: somebody else may have renewed the same sign-in since, another player or `ant` in the next window, and then ours is not good any more and
        the new one is there already. False if we have a key and no sign-in: that one does not change."""
        if self._client.api_key or self._client.auth_token:
            return False
        self._client = self._connect()
        return True

    def _look_up(self) -> Any:
        """What the service knows of our model. None if something answers that is not the service: the page of a web filter, or the front page of a gateway."""
        try:
            info = self._client.with_options(timeout=20.0).models.retrieve(self.name)
        except ValueError:                      # It calls itself JSON, and is none
            return None
        return info if isinstance(getattr(info, "id", None), str) else None

    def check(self) -> str | None:
        try:
            try:
                info = self._look_up()
            except anthropic.AuthenticationError:
                if not self._sign_in_again():
                    raise
                info = self._look_up()
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as error:
            raise ModelFailure(f"Anthropic does not accept the key: {_in_short(error.message)}", "key") from None
        except anthropic.NotFoundError:
            raise ModelFailure(f"Anthropic has no model {self.name}.", "gone") from None
        except anthropic.APIStatusError as error:
            return f"Anthropic could not be asked about {self.name} ({error.status_code}). The match will show whether it works."
        except anthropic.APIConnectionError:
            return "Anthropic cannot be reached right now. The autopilot plays until it can."
        except (anthropic.AnthropicError, TypeError) as error:
            raise _no_key(error) from None
        if info is None:
            return f"What answers in Anthropic's place knows nothing of {self.name}. It may be the page of a proxy or a gateway. The match will show whether it works."
        return f"{getattr(info, 'display_name', None) or self.name} is ready."

    def begin(self, system: str, tools: Sequence[Tool]) -> None:
        self._system = [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]
        self._tools = [{"name": tool.name, "description": tool.description, "input_schema": tool.schema} for tool in tools]
        self._messages = []
        self._context = 0

    def begin_again(self, system: str, tools: Sequence[Tool], head: str, answers: int, most: int, owed: Collection[str]) -> tuple[int, int]:
        """A new conversation that goes on with the end of the one before: the premise, then `head`, which stands for everything that is left out, then the last `answers` answers of Claude
        and what followed them, word for word but without thoughts and pictures, as far as they fit into `most` tokens. `owed`: the calls whose results come with the next
        message. Returns how many answers were kept and their tokens. (0, 0): nothing was done, because none fits, and only `begin` helps."""
        kept, length = newest([_carried(entry) for entry in self._messages], answers, most, _length)
        calls = {block.id for block in kept[-1]["content"] if block.type == "tool_use"} if kept and kept[-1]["role"] == "assistant" else set()
        if not kept or calls != set(owed) or not all(entry["content"] for entry in kept):
            return 0, 0
        self.begin(system, tools)
        self._messages = [{"role": "user", "content": [{"type": "text", "text": head}]}, *kept]
        return sum(entry["role"] == "assistant" for entry in kept), length

    def context(self) -> int:
        return self._context

    # -----------------------------------------------------------------------------------------------------------------

    def send(self, message: Message, timeout: float) -> Reply:
        messages = [*self._messages, {"role": "user", "content": _content(message)}]
        request = {"max_tokens": self._room, "system": self._system, "tools": self._tools, "messages": messages, "cache_control": {"type": "ephemeral"}}

        started = time.monotonic()
        answer = self._exchange(request, timeout)
        seconds = time.monotonic() - started
        usage, kept = self._bill(answer), _kept(answer.content)
        stop = _STOPS.get(answer.stop_reason, "length")
        if answer.stop_reason not in _STOPS:
            self.remarks.append(f'Claude stopped for a reason that is not known here ("{answer.stop_reason}"), so its answer counts as cut off.')
        thoughts = [block.thinking for block in kept if block.type == "thinking" and block.thinking]
        calls = [ToolCall(block.id, block.name, block.input) for block in kept if block.type == "tool_use"]
        if calls and stop != "tools":           # Claude did not stop for them, so they are not complete, and must not run
            calls, stop = [], "length" if stop == "end" else stop
        if stop in ("end", "tools"):            # Anything else leaves the conversation as it was. So does an answer with nothing in it: the service takes no empty messages
            self._messages = [*messages, {"role": "assistant", "content": kept}] if kept else messages
            self._context = _tokens(answer.usage).total
        return Reply("\n".join(_texts(kept)).strip(), "\n".join(thoughts).strip(), calls, stop, usage, answer.model or "", seconds)

    def ask(self, system: str, message: Message, timeout: float, schema: dict[str, Any] | None = None, most: int | None = None) -> Reply:
        """One question without a conversation before or after it. With a `schema` the service holds Claude to a form (`_form`), and the text of the reply is one JSON object. What the form allows
        and the question does not is in it all the same, and so is everything if the service does not know forms: whoever asks reads it with care (`orders.read`).

        An answer that is not complete comes back without its text, so that nobody takes half an order for a whole one. What it has cost is in the reply. When there is no answer at all it
        fails as `send` does.

        `most`: tokens that the answer may have, if that is more than usual. It never has less: thoughts count too, nobody knows beforehand how many there will be,
        and an answer that is cut off is paid for and worth nothing."""
        # The instructions are marked for the cache: they are the same every time, and so is the form, which the service puts in front of them. That is worth something where both together are
        # long enough, 512 tokens for the newest models, and the questions less than five minutes apart. The brief never comes again, and to store it would cost a quarter more
        question: dict[str, Any] = {"max_tokens": max(self._room, most or 0), "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                                    "messages": [{"role": "user", "content": _content(message)}]}
        form: dict[str, Any] = {}
        started = time.monotonic()
        if schema and self.holds and started >= self._no_form_before:
            form = {"output_config": {"format": {"type": "json_schema", "schema": anthropic.transform_schema(self._form(schema))}}}
        try:
            answer = self._exchange(question | form, timeout)
        except ModelFailure as failure:
            if not form or not failure.puzzling:
                raise
            answer = self._exchange(question, timeout - (time.monotonic() - started))           # If this fails too, it was not about the form
            self.holds = failure.kind != "rejected"
            since = "from now on" if not self.holds else "this time" if failure.retry_after is None else f"for the next {failure.retry_after:.0f} s"
            self.remarks.append(f"{failure.message} Without a form for the answer it went through, so {since} Claude is only asked for it.")
        seconds = time.monotonic() - started
        usage, kept = self._bill(answer), _kept(answer.content)
        thoughts = [block.thinking for block in kept if block.type == "thinking" and block.thinking]
        stop = _STOPS.get(answer.stop_reason, "length") if answer.stop_reason not in ("pause_turn", "tool_use") else "length"       # He was given nothing that he could wait for
        text = ""
        if stop == "refusal":
            about = getattr(getattr(answer, "stop_details", None), "category", None)
            self.remarks.append(f"Claude declined to answer, and the service {f'says what it is about: {about}' if about else 'does not say why'}.")
        elif stop != "end":
            self.remarks.append(f'Claude\'s answer is not complete ("{answer.stop_reason}"), so nothing of it counts.')
        else:
            text = _fitted(_object(kept), schema) if schema else "\n".join(_texts(kept))
        return Reply(text.strip(), "\n".join(thoughts).strip(), [], stop, usage, answer.model or "", seconds)

    def _form(self, schema: dict[str, Any]) -> dict[str, Any]:
        """What the answer to a question is held to: the same form for every question about orders in a match.

        A form that the service has not seen has to be compiled before the answer can begin, how many it compiles is limited, and with a new one its cache starts over. The question itself has another
        one nearly every time, because the orders in it depend on the moment, and the names on who and what is still there. So this one has all the orders with their words, and whatever else has been asked for
        so far, with names as free text. Which of them the question wants, it says in words."""
        asked, orders = schema["properties"], doctrine.schema()["properties"]
        about_orders = bool(asked.keys() & orders.keys())
        first = next(iter(asked))               # The reason, which comes before the decision
        places = self._places if about_orders else {}           # Other questions, a last word or something to say in the chat, are of few kinds, and each has its own keys
        for name, part in {first: asked[first], **(orders if about_orders else {}), **asked}.items():
            place = {key: part[key] for key in ("type", "maxItems", "maxLength", *(["enum"] if about_orders and name in orders else [])) if key in part}
            if "items" in part:
                place["items"] = {"type": part["items"]["type"]}
            places.setdefault(name, place)
        if not about_orders:
            return {"type": "object", "properties": places, "required": list(schema.get("required") or [first]), "additionalProperties": False}
        return {"type": "object", "description": "The same for every question. Write only the keys that the question names.", "properties": places, "required": [first], "additionalProperties": False}

    def _exchange(self, request: dict[str, Any], timeout: float) -> Any:
        """The complete answer, or a `ModelFailure` within the time. After a mere hiccup it asks once more, at once: the player would let the autopilot play for a while."""
        early = self._not_before - time.monotonic()
        if early > 0:                           # Whoever asks before the time only prolongs it
            raise ModelFailure(f"Anthropic wants to be asked again in {early:.0f} s and not before.", retry_after=early)
        began, again, renewed = time.monotonic(), False, False
        while True:
            incoming = _Incoming(functools.partial(self._open, request))
            error = incoming.wait(began + timeout)
            if error is None:
                return incoming.answer
            if self.fallback and isinstance(error, anthropic.BadRequestError) and "fallback" in str(error.message).lower():
                self.fallback = False
                self.remarks.append("The service does not know the fallback option, so it is left out from now on.")
                continue
            if isinstance(error, anthropic.AuthenticationError) and not renewed and self._sign_in_again():
                renewed = True
                continue
            failure = self._failure(error, incoming, request["max_tokens"], timeout, time.monotonic() - began)
            hiccup = isinstance(failure, ModelFailure) and failure.kind == "away" and failure.retry_after is None and failure.usage is None and not failure.puzzling
            if again or not hiccup or isinstance(error, (TimeoutError, anthropic.APITimeoutError)):
                raise failure from None
            again = True

    def _open(self, request: dict[str, Any]) -> Any:
        """Asks. `request` is what this one has of its own, the rest is the same for all of them. Returns the SDK's stream, for use with `with`."""
        request = {"model": self.name, **request}
        if _one_of(self.name, _ADAPTIVE):
            request["thinking"] = {"type": "adaptive", "display": "summarized"}
            request["output_config"] = {"effort": self.effort, **request.get("output_config", {})}
        client = self._client.with_options(timeout=anthropic.Timeout(SILENCE, connect=CONNECT))
        if self.fallback:
            return client.beta.messages.stream(**request, betas=[FALLBACK_BETA], fallbacks="default")
        return client.messages.stream(**request)

    def _whose(self, model: Any) -> str:
        """The name of a model for the bill: "" for the one that was asked, also with a date behind its name."""
        return "" if not model or _one_of(str(model), (self.name,)) else str(model)

    def _bill(self, answer: Any) -> Usage:
        """Everything that has to be paid for an answer. When Claude declines, the service passes the request on, and then it tells what each model used. An attempt
        that was declined before a word was written may be free. It is counted all the same: a budget should not be too hopeful."""
        told = getattr(answer.usage, "iterations", None)
        return Usage.of([(self._whose(getattr(entry, "model", None)), _tokens(entry)) for entry in told] if told else [(self._whose(answer.model), _tokens(answer.usage))])

    def _beginning(self, begun: Any, most: int, seconds: float) -> Usage | None:
        """What has to be paid for an answer that broke off. What Claude has read stands at its beginning. What it has written would have stood at its end, and most of
        that are thoughts that we are not shown, so it is reckoned from the time that it took."""
        if begun is None:
            return None
        usage = _tokens(begun.usage)
        seen = sum(estimate_tokens(str(getattr(block, str(getattr(block, "type", "")), None) or getattr(block, "input", None) or "")) for block in begun.content)
        usage.output = min(most, max(usage.output, seen, round(seconds * WRITES)))
        usage.estimated = True
        return Usage.of([(self._whose(begun.model), usage)])

    def _failure(self, error: Exception, incoming: _Incoming, most: int, timeout: float, seconds: float) -> Exception:
        """What to say and to do about an error. `incoming`: the answer, as far as it had come. `most`: tokens that it could have had."""
        begun = incoming.begun
        usage = self._beginning(begun, most, seconds)
        if isinstance(error, anthropic.APIStatusError):
            return self._refused(error, usage)
        if isinstance(error, TimeoutError):
            return ModelFailure(f"Claude's answer was not complete after {timeout:.0f} s." if begun else f"Anthropic has not answered within {timeout:.0f} s.", usage=usage, slow=True)
        if isinstance(error, anthropic.APITimeoutError):
            return ModelFailure("Anthropic has fallen silent." if begun else "Anthropic does not answer.", usage=usage)
        broke = isinstance(error, anthropic.APIConnectionError) or type(error).__module__.startswith("httpx")      # The first versions of the SDK pass on what the library below them says
        if (broke or isinstance(error, EOFError)) and begun:
            return ModelFailure("The connection broke in the middle of Claude's answer.", usage=usage)
        if broke:
            return ModelFailure(f"Anthropic cannot be reached: {_first_cause(error)}")
        if not incoming.connected and (isinstance(error, TypeError) or isinstance(error, anthropic.AnthropicError) and not isinstance(error, anthropic.APIError)):
            return _no_key(error)
        return ModelFailure(f"Anthropic's answer could not be read: {type(error).__name__}.", usage=usage)      # It is not what the SDK expects, but the page of a proxy, for example

    def _refused(self, error: anthropic.APIStatusError, usage: Usage | None) -> ModelFailure:
        """The same for an error that the service has reported itself."""
        about = error.body.get("error") if isinstance(error.body, dict) else None
        about = about if isinstance(about, dict) else {}
        said = _in_short(str(about.get("message") or error.message))
        status = error.status_code if error.status_code >= 400 else _STATUS.get(str(about.get("type")), 500)
        if status in (401, 403):
            return ModelFailure(f"Anthropic does not accept the key: {said}", "key")
        if status == 404:
            return ModelFailure(f"Anthropic has no model {self.name}: {said}", "gone")
        if status == 402 or "enforced_spend_limit_reached" in str(about.get("details")):
            return ModelFailure(f"There is no money left for Anthropic, or a limit is reached: {said}", "gone")
        if status < 500 and status not in (408, 409, 429):
            failure = ModelFailure(f"Anthropic refused the request: {said}" if status == 400 else f"Anthropic answered with an error ({status}): {said}", "rejected")
            failure.puzzling = status in (400, 422)
            return failure
        wait = _retry_after(error.response.headers)
        failure = ModelFailure(f"Anthropic says there were too many requests: {said}" if status == 429 else f"Anthropic answered with an error ({status}): {said}",
                           retry_after=wait, usage=usage)
        failure.puzzling = "schema_compilation" in str(about.get("details"))        # A form is work for the service, with a limit of its own. Without one the question goes through
        if wait is not None and failure.puzzling:
            self._no_form_before = time.monotonic() + wait
        elif wait is not None:
            self._not_before = time.monotonic() + wait
        return failure
