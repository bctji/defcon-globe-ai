"""Claude as the player's mind, through Anthropic's own SDK (`pip install 'defcon-ai[anthropic]'`).

The conversation is only ever appended to, with everything Claude answered returned as it came, thinking included: the system prompt and
the tools stay as they were at the start, and nothing in between is edited or dropped. That keeps the prompt cache warm, and the newer
models insist on it. To shorten a conversation the player starts a new one (`begin`).

Nobody plays while `send` waits, so it never sleeps and never takes longer than it was given. The SDK would do both: after an error it sleeps for as
long as the service says, and then asks again with the full time. So that is switched off, and when to ask again is for the player to decide (`NoAnswer`
tells him what the service said). Answers are streamed although nobody reads along: that is how we know that Claude is still there, how long
answers get through at all, and what one has cost that broke off.

`ask` is for a single question with nothing before and nothing after it: what a commander orders (commander.py), or what to say to somebody in the chat (voice.py).
"""

from __future__ import annotations

import copy
import functools
import math
import threading
import time
from email.utils import mktime_tz, parsedate_tz
from typing import Any, Callable, Literal, Mapping, Sequence

import anthropic
from anthropic.types.beta import BetaMessage

from ..models import Picture
from ..tooling import Tool
from .budget import Usage, estimate_tokens
from .keys import Secret
from .model import Message, ModelFailure, Reply, Stop, ToolCall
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
_ADAPTIVE = ("claude-fable-5", "claude-mythos-5", "claude-opus-5", "claude-opus-4-8", "claude-opus-4-7", "claude-sonnet-5", "claude-haiku-5")
_FALLBACK = ("claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-6", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-6", "claude-sonnet-5-5")

# Why an answer ended. Whatever is not here, or not known yet, is an answer that is not complete
_STOPS: dict[str, Stop] = {"end_turn": "end", "stop_sequence": "end", "pause_turn": "end", "tool_use": "tools", "refusal": "refusal", "max_tokens": "length",
                           "model_context_window_exceeded": "length", "schema_enforcement_failed": "length"}

# The status that belongs to an error. One that comes in the middle of a stream has only its name
_STATUS = {"invalid_request_error": 400, "authentication_error": 401, "billing_error": 402, "permission_error": 403, "not_found_error": 404, "request_too_large": 413, "rate_limit_error": 429}


class NoAnswer(ModelFailure):
    """A failure with what else is known about it, for whoever decides when to ask again and keeps an eye on the money.

    retry_after  seconds after which the service wants to be asked again. None if it did not say
    usage        what the beginning of an answer has used that broke off: it is paid for like any other. None if nothing had come
    slow         Claude is there, but the time was over before the answer was complete
    """

    def __init__(self, message: str, kind: Literal["away", "rejected", "key", "gone"] = "away", retry_after: float | None = None, usage: Usage | None = None, slow: bool = False) -> None:
        super().__init__(message, kind)
        self.retry_after = retry_after
        self.usage = usage
        self.slow = slow


class _Incoming(threading.Thread):
    """An answer while it comes in, read on a thread of its own: the SDK looks at the clock only when it has something to tell, which a `ping` is not."""

    def __init__(self, ask: Callable[[], Any]) -> None:
        """`ask` returns the SDK's stream, for use with `with`."""
        super().__init__(name="defcon-claude", daemon=True)
        self._ask = ask
        self._stream: Any = None
        self._answer: Any = None
        self._error: Exception | None = None
        self._unwanted = False
        self._over = threading.Event()
        self.start()

    def run(self) -> None:
        try:
            with self._ask() as self._stream:
                self._answer = self._read()
        except Exception as error:  # noqa: BLE001 - it is raised again where somebody waits for the answer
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
        return answer

    @property
    def begun(self) -> Any:
        """The message as far as it has come. None if nothing has."""
        try:
            return self._stream.current_message_snapshot
        except (AttributeError, AssertionError):        # No connection yet, or no message
            return None

    def wait(self, until: float) -> Any:
        """The complete message. Raises what went wrong on the way to it, an EOFError if it broke off, and a TimeoutError if it is not complete by then."""
        while not self._over.wait(max(0.0, min(0.5, until - time.monotonic()))):       # In slices, because on Windows not even Ctrl+C gets through to a longer wait
            if time.monotonic() >= until:
                self._unwanted = True
                try:
                    self._stream.close()                # What the service has not written yet costs nothing, so it should hear of it
                except Exception:  # noqa: BLE001 - there may be no stream yet, and its thread may be reading from it
                    pass
                raise TimeoutError
        if self._error is not None:
            raise self._error
        return self._answer


def _one_of(name: str, families: Sequence[str]) -> bool:
    return any(name == family or name.startswith(family + "-") for family in families)


def _image(picture: Picture) -> dict[str, Any]:
    return {"type": "image", "source": {"type": "base64", "media_type": picture.media_type, "data": picture.data}}


def _no_key(error: Exception) -> Exception:
    """What is left when the SDK fails before it sends anything: it found no credentials. It says so with a TypeError, of all things."""
    if isinstance(error, TypeError) and "authentication" not in str(error):
        return error                            # A mistake of ours, and it should look like one
    return NoAnswer("There is no key for Anthropic. Set ANTHROPIC_API_KEY, or sign in with `ant auth login`, or let defcon-player ask for it with --ask-key.", "key")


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


def _form(schema: Mapping[str, Any]) -> dict[str, Any]:
    """The bones of a schema: which keys there are, and of what kind. The service refuses limits of length and number, and it has to prepare every schema that it has not seen before,
    which takes time and is not allowed often. So what changes from one question to the next, the names to choose from, stays in the words of the question."""
    kept: dict[str, Any] = {name: schema[name] for name in ("type", "required", "additionalProperties") if name in schema}
    if "properties" in schema:
        kept["properties"] = {name: _form(part) for name, part in schema["properties"].items()}
    if "items" in schema:
        kept["items"] = _form(schema["items"])
    return kept


def _tokens(counted: Any) -> Usage:
    """What the service has counted for one attempt. It counts what came from the cache and what went into it apart from the rest of the input."""
    plain, output, cached, stored = (int(getattr(counted, name, None) or 0) for name in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
    return Usage(plain + cached + stored, output, cached, stored)


class Claude:
    provider = "anthropic"
    sees = True

    def __init__(self, name: str = DEFAULT_MODEL, key: Secret | None = None, effort: str = "medium", base_url: str | None = None,
                 fallback: bool = True) -> None:
        """Without a `key` the SDK looks for credentials itself: ANTHROPIC_API_KEY, ANTHROPIC_AUTH_TOKEN, or the profile of `ant auth login`."""
        self._take(name, effort, fallback)
        self.remarks: list[str] = []            # What changed by itself, for the log
        options: dict[str, Any] = {"max_retries": 0}
        if key:
            options["api_key"] = key.reveal()
        if base_url:
            options["base_url"] = base_url
        try:
            self._client = anthropic.Anthropic(**options)
        except anthropic.AnthropicError as error:
            raise ModelFailure(f"Anthropic's SDK finds no key: {error}", "key") from None
        self._system: list[dict[str, Any]] = []
        self._tools: list[dict[str, Any]] = []
        self._messages: list[dict[str, Any]] = []
        self._context = 0
        self._forms = True                      # Whether the service holds Claude to a schema, as far as we know
        self._not_before = 0.0                  # When the service wants to be asked again, on the monotonic clock

    def _take(self, name: str, effort: str, fallback: bool) -> None:
        self.name, self.effort, self._may_pass_on = name, effort, fallback
        self.fallback = fallback and _one_of(name, _FALLBACK)
        self._room = MORE_OUTPUT.get(effort, MAX_OUTPUT) if _one_of(name, _ADAPTIVE) else MAX_OUTPUT

    def beside(self, name: str | None = None, effort: str | None = None) -> "Claude":
        """Another one at the same service with the same key, for a part of the player that talks while this one thinks. It has a conversation of its own, and may be another model."""
        other = copy.copy(self)
        other._take(name or self.name, effort or self.effort, self._may_pass_on)
        other.remarks, other._not_before = [], 0.0
        other.begin("", [])
        return other

    def check(self) -> str | None:
        try:
            info = self._client.with_options(timeout=20.0).models.retrieve(self.name)
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as error:
            raise ModelFailure(f"Anthropic does not accept the key: {error.message}", "key") from None
        except anthropic.NotFoundError:
            raise ModelFailure(f"Anthropic has no model {self.name}.", "gone") from None
        except anthropic.APIStatusError as error:
            return f"Anthropic could not be asked about {self.name} ({error.status_code}). The match will show whether it works."
        except anthropic.APIConnectionError:
            return "Anthropic cannot be reached right now. The autopilot plays until it can."
        except (anthropic.AnthropicError, TypeError) as error:
            raise _no_key(error) from None
        return f"{getattr(info, 'display_name', None) or self.name} is ready."

    def begin(self, system: str, tools: Sequence[Tool]) -> None:
        self._system = [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]
        self._tools = [{"name": tool.name, "description": tool.description, "input_schema": tool.schema} for tool in tools]
        self._messages = []
        self._context = 0

    def context(self) -> int:
        return self._context

    # -----------------------------------------------------------------------------------------------------------------

    def send(self, message: Message, timeout: float) -> Reply:
        messages = [*self._messages, self._said(message)]
        answer, seconds = self._ask({"system": self._system, "tools": self._tools, "messages": messages, "cache_control": {"type": "ephemeral"}}, timeout)
        reply, kept = self._read(answer, seconds)
        if reply.stop in ("end", "tools"):      # Anything else leaves the conversation as it was. So does an answer with nothing in it: the service takes no empty messages
            self._messages = [*messages, {"role": "assistant", "content": kept}] if kept else messages
            self._context = _tokens(answer.usage).total
        return reply

    def ask(self, system: str, message: Message, timeout: float, schema: dict[str, Any] | None = None, most: int | None = None) -> Reply:
        """One question without a conversation before or after it. With a `schema`, the service holds Claude to its keys. `most` is for models at home: Claude needs room
        for its thoughts, and its answers are as long as the question says."""
        request: dict[str, Any] = {"system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}], "messages": [self._said(message)]}
        reply, _ = self._read(*self._ask(request, timeout, schema))
        return reply

    @staticmethod
    def _said(message: Message) -> dict[str, Any]:
        """A message in the form that the service wants."""
        content: list[dict[str, Any]] = []
        for result in message.results:
            inner: Any = [{"type": "text", "text": result.text}, *map(_image, result.pictures)] if result.pictures else result.text
            block = {"type": "tool_result", "tool_use_id": result.call.id, "content": inner}
            content.append(block | {"is_error": True} if result.failed else block)
        content += map(_image, message.pictures)
        if message.text or not content:
            content.append({"type": "text", "text": message.text or "Nothing new."})
        return {"role": "user", "content": content}

    def _read(self, answer: Any, seconds: float) -> tuple[Reply, list[Any]]:
        """An answer as the player wants it, and once more as it goes back into the conversation."""
        kept = _kept(answer.content)
        stop = _STOPS.get(answer.stop_reason, "length")
        if answer.stop_reason not in _STOPS:
            self.remarks.append(f'Claude stopped for a reason that is not known here ("{answer.stop_reason}"), so its answer counts as cut off.')
        texts, thoughts, calls = [], [], []
        for block in kept:
            if block.type == "text":
                texts.append(block.text)
            elif block.type == "thinking" and block.thinking:
                thoughts.append(block.thinking)
            elif block.type == "tool_use":
                calls.append(ToolCall(block.id, block.name, block.input))
        if calls and stop != "tools":           # Claude did not stop for them, so they are not complete, and must not run
            calls, stop = [], "length" if stop == "end" else stop
        return Reply("\n".join(texts).strip(), "\n".join(thoughts).strip(), calls, stop, self._bill(answer), answer.model or "", seconds), kept

    def _ask(self, asked: dict[str, Any], timeout: float, schema: dict[str, Any] | None = None) -> tuple[Any, float]:
        """The complete answer and how long it took, or a `NoAnswer` within the time. After a mere hiccup it asks once more, at once: the player would let the autopilot play for a while."""
        early = self._not_before - time.monotonic()
        if early > 0:                           # Whoever asks before the time only prolongs it
            raise NoAnswer(f"Anthropic wants to be asked again in {early:.0f} s and not before.", retry_after=early)
        began, again = time.monotonic(), False
        while True:
            incoming = _Incoming(functools.partial(self._open, asked, schema if self._forms else None))
            try:
                return incoming.wait(began + timeout), time.monotonic() - began
            except Exception as caught:  # noqa: BLE001 - whatever it is, it is sorted below
                error = caught
            if schema and self._forms and isinstance(error, anthropic.APIStatusError) and "schema" in f"{error.message} {error.body}".lower():
                self._forms = False             # Too many different ones, or a model that is too old for them. Every question says in words, too, how to answer
                self.remarks.append("The service does not hold Claude to a form now. From now on Claude is only asked for it.")
                continue
            if self.fallback and isinstance(error, anthropic.BadRequestError) and "fallback" in str(error.message).lower():
                self.fallback = False
                self.remarks.append("The service does not know the fallback option, so it is left out from now on.")
                continue
            failure = self._failure(error, incoming.begun, timeout, time.monotonic() - began)
            hiccup = isinstance(failure, NoAnswer) and failure.kind == "away" and failure.retry_after is None and failure.usage is None
            if again or not hiccup or isinstance(error, (TimeoutError, anthropic.APITimeoutError)):
                raise failure from None
            again = True

    def _open(self, asked: dict[str, Any], schema: dict[str, Any] | None) -> Any:
        """Asks. Returns the SDK's stream, for use with `with`."""
        request: dict[str, Any] = {"model": self.name, "max_tokens": self._room, **asked}
        if _one_of(self.name, _ADAPTIVE):
            request["thinking"] = {"type": "adaptive", "display": "summarized"}
            request["output_config"] = {"effort": self.effort}
        if schema:
            request["output_config"] = {**request.get("output_config", {}), "format": {"type": "json_schema", "schema": _form(schema)}}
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

    def _beginning(self, begun: Any, seconds: float) -> Usage | None:
        """What has to be paid for an answer that broke off. What Claude has read stands at its beginning. What it has written would have stood at its end, and most of
        that are thoughts that we are not shown, so it is reckoned from the time that it took."""
        if begun is None:
            return None
        usage = _tokens(begun.usage)
        seen = sum(estimate_tokens(str(getattr(block, block.type, None) or getattr(block, "input", None) or "")) for block in begun.content)
        usage.output = min(self._room, max(usage.output, seen, round(seconds * WRITES)))
        usage.estimated = True
        return Usage.of([(self._whose(begun.model), usage)])

    def _failure(self, error: Exception, begun: Any, timeout: float, seconds: float) -> Exception:
        """What to say and to do about an error. `begun`: as much of an answer as had come."""
        usage = self._beginning(begun, seconds)
        if isinstance(error, anthropic.APIStatusError):
            return self._refused(error, usage)
        if isinstance(error, TimeoutError):
            return NoAnswer(f"Claude's answer was not complete after {timeout:.0f} s." if begun else f"Anthropic has not answered within {timeout:.0f} s.", usage=usage, slow=True)
        if isinstance(error, anthropic.APITimeoutError):
            return NoAnswer("Anthropic has fallen silent." if begun else "Anthropic does not answer.", usage=usage)
        if isinstance(error, (anthropic.APIConnectionError, EOFError)) and begun:
            return NoAnswer("The connection broke in the middle of Claude's answer.", usage=usage)
        if isinstance(error, anthropic.APIConnectionError):
            return NoAnswer(f"Anthropic cannot be reached: {type(error).__name__}.")
        if isinstance(error, TypeError) or isinstance(error, anthropic.AnthropicError) and not isinstance(error, anthropic.APIError):
            return _no_key(error)
        return NoAnswer(f"Anthropic's answer could not be read: {type(error).__name__}.", usage=usage)      # It is not what the SDK expects, but the page of a proxy, for example

    def _refused(self, error: anthropic.APIStatusError, usage: Usage | None) -> NoAnswer:
        """The same for an error that the service has reported itself."""
        about = error.body.get("error") if isinstance(error.body, dict) else None
        about = about if isinstance(about, dict) else {}
        said = about.get("message") or error.message
        status = error.status_code if error.status_code >= 400 else _STATUS.get(str(about.get("type")), 500)
        if status in (401, 403):
            return NoAnswer(f"Anthropic does not accept the key: {said}", "key")
        if status == 404:
            return NoAnswer(f"Anthropic has no model {self.name}: {said}", "gone")
        if status == 402 or "enforced_spend_limit_reached" in str(about.get("details")):
            return NoAnswer(f"There is no money left for Anthropic, or a limit is reached: {said}", "gone")
        if status < 500 and status not in (408, 409, 429):
            return NoAnswer(f"Anthropic refused the request: {said}" if status == 400 else f"Anthropic answered with an error ({status}): {said}", "rejected")
        wait = _retry_after(error.response.headers)
        if wait is not None:
            self._not_before = time.monotonic() + wait
        return NoAnswer(f"Anthropic says there were too many requests: {said}" if status == 429 else f"Anthropic answered with an error ({status}): {said}", retry_after=wait, usage=usage)
