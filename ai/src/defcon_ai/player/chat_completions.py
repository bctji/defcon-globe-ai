"""Any model behind an OpenAI-style endpoint: llama.cpp, hearth, Ollama, LM Studio, vLLM, OpenAI, Google, xAI, OpenRouter and the like.

Plain HTTP with the standard library, so that a local model needs no package at all. This module is for the models of other makers:
Claude goes through Anthropic's own SDK, see claude.py.

Endpoints differ in small things, and this module adapts once instead of failing: a model that turns out not to accept pictures gets
text from then on, a server that wants `max_completion_tokens` gets that name, and one that does not know how to hold a model to a schema is
not asked to again. Where a refusal does not say what it is about, everything that not every server knows is left out, one thing after the other,
until the request goes through. A server at home is asked about itself first (server.py). OpenAI's own models are asked in OpenAI's newer interface (responses.py).

Models that think want their thoughts back with the next request, each service under another name, and refuse a conversation in which they are missing. So what comes with an answer
from outside this house goes back with it (CARRIED).

What small models and their servers do wrong is put right here, so that nobody else has to know about it:

- Arguments that are not JSON would stay in the conversation, and llama.cpp's server refuses every conversation that has them in it, for the
  rest of the match. So the history only gets what can be read.
- Tool calls and thoughts can arrive as plain text, when the server does not know the format of the model.
- A conversation that does not fit is refused by some servers and cut at its beginning by others, without a word.
"""

from __future__ import annotations

import copy
import difflib
import ipaddress
import json
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Collection, Sequence

from ..eyes import visual_tokens
from ..models import Picture
from ..tooling import Tool
from . import responses
from .budget import Usage, estimate_tokens
from .keys import Secret
from .model import Message, ModelFailure, Reply, Stop, ToolCall, newest
from .orders import find_object
from .server import Server, look

DEFAULT_URL = "https://api.openai.com/v1"
LEFT_OUT = "(A picture was left out here: this model cannot see.)"
ANSWER_ROOM = 2000                  # Tokens for one answer of a model on a server at home. Without a limit one that repeats itself goes on until the window is full
THINKING_ROOM = 8000                # The same for one that thinks first

# What refusals are about, in the words of llama.cpp, Ollama, hearth, LM Studio, vLLM and OpenAI
_TOO_LONG = re.compile(r"context.{0,3}(size|length|window)|context_length|maximum context|(prompt|input|request).{0,20}(is too long|is longer|too large)|overflows?\b", re.IGNORECASE)
_ABOUT_PICTURES = re.compile(r"image|mmproj|multimodal|multi-modal|vision|picture", re.IGNORECASE)
_ABOUT_THE_REQUEST = re.compile(r"argument|template|parse|json|grammar|schema|tool", re.IGNORECASE)
# What not every server knows, in the order in which it is left out when nobody says what is wrong
EXTRAS = ("response_format", "chat_template_kwargs", "reasoning_effort", "pictures")
# Where the services put the thoughts that they want back: DeepSeek, OpenRouter, Google (also with each call of a tool), and OpenAI (responses.py)
CARRIED = ("reasoning_content", "reasoning_details", "extra_content", "items")
_NO_LIST = re.compile(r"missing scopes|model\.read", re.IGNORECASE)          # A key that may ask models, but not which ones there are
_WRONG_KEY = re.compile(r"api key not valid|invalid api key|incorrect api key", re.IGNORECASE)          # Google says 400 to that
_NO_MONEY = re.compile(r"insufficient.{0,3}(quota|credit|balance|fund)", re.IGNORECASE)
_NO_TALKER = re.compile(r"embed|tts|whisper|dall-e|image|audio|realtime|transcri|moderation|search|sora|veo|lyria|aqa|rerank|ocr|guard|-live|robotics|computer-use|instruct|babbage|davinci|codex",
                        re.IGNORECASE)          # Models that cannot play, by their names


def is_private(host: str) -> bool:
    """This computer, or an address that only exists in a private network (a home network, Tailscale, WireGuard)."""
    host = host.strip("[]").lower()
    if host in ("localhost", "host.docker.internal") or host.endswith((".local", ".lan", ".internal", ".ts.net", ".localhost")):
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return "." not in host                  # A bare name is a computer nearby
    return address.is_private or address.is_loopback or address.is_link_local or address in ipaddress.ip_network("100.64.0.0/10")


def _origin(address: str) -> tuple[str, str, int | None]:
    parts = urllib.parse.urlsplit(address)
    return parts.scheme, (parts.hostname or "").lower(), parts.port or {"http": 80, "https": 443}.get(parts.scheme)


class _StayHere(urllib.request.HTTPRedirectHandler):
    """Follows a redirect only within the address that the user gave. Python sends the key along to wherever a server points, and a key for one
    service must never get to another."""

    http_error_308 = urllib.request.HTTPRedirectHandler.http_error_302          # Python 3.10 does not know this code yet, and would take it for an error

    def redirect_request(self, req: urllib.request.Request, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> urllib.request.Request | None:
        if _origin(newurl) != _origin(req.full_url):
            scheme, host, port = _origin(newurl)
            raise ModelFailure(f"{_origin(req.full_url)[1]} sends us on to {scheme}://{host}:{port}. We do not follow, because the key is not meant for that address. "
                               "If it is the right one, give it with --base-url.", "gone")
        if code == 308 and req.get_method() == "GET":
            code = 307                          # The same for a GET, and known to Python 3.10
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class ChatCompletions:
    provider = "openai"

    def __init__(self, name: str, base_url: str = DEFAULT_URL, key: Secret | None = None, sees: bool = True, max_output: int | None = None,
                 effort: str | None = None, sampling: dict[str, Any] | None = None) -> None:
        """`effort`: "none" switches thinking off, on whatever server it is. `sampling`: temperature and the like, instead of what the server has set."""
        self.name = name
        self.base_url = base_url.rstrip("/")
        parts = urllib.parse.urlsplit(self.base_url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError(f"{base_url} is not an address of an endpoint. It looks like https://api.openai.com/v1 or http://localhost:11434/v1.")
        if key and parts.scheme == "http" and not is_private(parts.hostname):
            raise ValueError(f"A key must not travel to {parts.hostname} without encryption. Use https, or leave the key out if the endpoint needs none.")
        self.host = parts.hostname
        self.at_home = is_private(parts.hostname)
        self._key = key
        # A proxy is for the world outside: it knows nothing of a server at home
        self._opener = urllib.request.build_opener(_StayHere(), *([urllib.request.ProxyHandler({})] if self.at_home else []))
        self.sees = sees
        self.max_output = max_output
        self.sampling = dict(sampling or {})
        self.server = Server()                  # What it says about itself, once `check` has asked
        self.reads, self.writes = 0.0, 0.0      # Tokens per second, as measured last. 0: not known yet
        self.price = ""                         # Dollars per million tokens as `Prices.parse` reads them, if the list of models says it
        self._listed: list[dict[str, Any]] = []         # The models that the service says it has, once `check` has asked
        self.cut = False                        # The server has dropped the beginning of the conversation. Whoever sees this begins a new one
        self.remarks: list[str] = []            # What changed by itself, for the log
        self._max_name = "max_tokens"
        self.effort = effort                    # None: the model thinks as it likes
        self._newer = self.host == "api.openai.com"             # Asked at /responses. Others say so when they want that
        self._sealed = True                     # Its thoughts come in a form that can go back
        self._bridge = False                    # After a tool has answered it wants to hear the model, and not the user
        self._known: set[str] = set()           # Of EXTRAS, what this server has accepted
        self._unknown: set[str] = set() if self.at_home else {"chat_template_kwargs"}       # And what it does not get. Strangers may refuse the switch in the template
        self._messages: list[dict[str, Any]] = []
        self._tools: list[dict[str, Any]] = []
        self._context = 0
        self._count = 0                         # Tool calls so far, for those that come without an id

    def beside(self, name: str | None = None, effort: str | None = None) -> "ChatCompletions":
        """Another one at the same server with the same key, for a part of the player that talks while this one plays. It has a conversation of its own, and may be another model."""
        other = copy.copy(self)
        other.name, other.effort = name or self.name, effort or self.effort
        other._known, other._unknown, other.sampling = set(self._known), set(self._unknown), dict(self.sampling)
        other.remarks, other.cut = [], False
        other._messages, other._tools, other._context = [], [], 0
        return other

    # -----------------------------------------------------------------------------------------------------------------
    # The line to the server

    def _call(self, path: str, body: dict[str, Any] | None, timeout: float) -> Any:
        return self._fetch(self.base_url + path, body, timeout)

    def _fetch(self, address: str, body: dict[str, Any] | None, timeout: float) -> Any:
        headers = {"Accept": "application/json", "User-Agent": "defcon-ai"}
        if self._key:
            headers["Authorization"] = f"Bearer {self._key.reveal()}"
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(address, data=data, headers=headers, method="POST" if body is not None else "GET")
        try:
            with self._opener.open(request, timeout=timeout) as response:
                raw = response.read()
            answer = json.loads(raw.decode("utf-8"))
            if isinstance(answer, dict) and answer.get("error") and not answer.get("choices"):          # Some say 200 and mean no
                told = answer["error"].get("code") if isinstance(answer["error"], dict) else None
                raise self._refusal(told if isinstance(told, int) and told >= 400 else 500, raw, urllib.parse.urlsplit(address).path)
            return answer
        except urllib.error.HTTPError as error:
            failure = self._refusal(error.code, error.read(), urllib.parse.urlsplit(address).path)
            wanted = error.headers.get("Retry-After") if error.headers else None
            failure.retry_after = float(wanted) if wanted and wanted.isdigit() else None
            raise failure from None
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError) as error:
            reason = getattr(error, "reason", error)
            if isinstance(reason, TimeoutError):
                raise ModelFailure(f"{self.host} has not answered within {timeout:.0f} seconds.", "away", slow=True) from None
            raise ModelFailure(f"{self.host} cannot be reached: {reason}", "away") from None
        except ValueError:
            raise ModelFailure(f"{self.host} answered with something that is not JSON.", "away") from None

    def _refusal(self, code: int, body: bytes, path: str) -> ModelFailure:
        """What an error answer means for the match. The code alone does not tell: llama.cpp's server says 500 to many a request that is only wrong."""
        said = _error_text(body)
        if code in (401, 403) or code == 400 and _WRONG_KEY.search(said):
            return ModelFailure(f"{self.host} does not accept the key ({code}): {said}", "key")
        if code == 402 or code in (400, 429) and _NO_MONEY.search(body.decode("utf-8", "replace")):
            return ModelFailure(f"There is no money left for this key at {self.host} ({code}): {said}", "key")
        if code in (400, 413, 422, 500) and _TOO_LONG.search(said):
            return ModelFailure(f"{self.host} refused the request because it is too long ({code}): {said}", "window", _told_window(body, said) or self.server.window)
        if code == 404:
            return ModelFailure(f"{self.host} has no {path} for the model {self.name} (404): {said}", "gone")
        about_us = code == 500 and (_ABOUT_PICTURES.search(said) or _ABOUT_THE_REQUEST.search(said))
        failure = ModelFailure(f"{self.host} answered with an error ({code}): {said}",
                               "rejected" if about_us else "away" if code in (408, 409, 425, 429) or code >= 500 else "rejected")
        failure.puzzling = code in (400, 415, 422, 500, 501)        # It may be about something in the request that we could leave out
        return failure

    def _ask_server(self, path: str, body: dict[str, Any] | None = None) -> Any:
        """Something that is not part of OpenAI's interface. None if the server has nothing there."""
        try:
            return self._fetch(self.base_url.removesuffix("/v1") + path, body, 10.0)
        except ModelFailure:
            return None

    def check(self) -> str | None:
        """Asks which models there are, and a server at home about itself too. Costs nothing and loads no model."""
        listed = None
        try:
            listed = self._call("/models", None, 15.0)
        except ModelFailure as failure:
            if failure.kind == "key" and not _NO_LIST.search(failure.message) or "--base-url" in failure.message:        # The wrong address: better to hear that before the match
                raise
        if self.at_home:
            self.server = look(self._ask_server, self.name, listed)
            self.sees = self.sees and self.server.sees is not False
        self._listed = [{**entry, "id": str(entry.get("id")).removeprefix("models/")} for entry in (listed.get("data") if isinstance(listed, dict) else None) or []
                        if isinstance(entry, dict)]                         # Google puts "models/" in front, and takes the names without it
        self.price = next((_price(entry.get("pricing")) for entry in self._listed if entry["id"] == self.name), "")
        names = [entry["id"] for entry in self._listed]
        about = f" ({self.server.about()})" if self.server.about() else ""
        if not names:
            return f"{self.host}{about} does not say which models it has. The match will show whether {self.name} works."
        if self.name not in [short for name in names for short in (name, name.removesuffix(":latest"))] and self.server.kind not in ("llama.cpp", "hearth"):
            # llama.cpp and hearth have one model, whatever it is called
            others = self.others()
            return f"{self.host}{about} does not list a model {self.name}. It has: {', '.join(others[:12])}{' and more' if len(others) > 12 else ''}."
        return f"{self.name} at {self.host} is ready{about}."

    def others(self) -> list[str]:
        """What the service has besides this one, if it has said so: the same with another number first, then what is only written a little differently, then the newest."""
        if self.server.kind in ("llama.cpp", "hearth"):
            return []

        def version(name: str) -> list[float]:
            return [float(number) for number in re.findall(r"\d+(?:\.\d+)?", name)[:2]]

        talkers = [entry for entry in self._listed if not _NO_TALKER.search(entry["id"])] or self._listed
        newest = [entry["id"] for entry in sorted(talkers, key=lambda entry: (float(entry.get("created") or 0), version(entry["id"])), reverse=True)]       # Google tells no dates
        kin = sorted((name for name in newest if re.sub(r"[\d.]+", "", name) == re.sub(r"[\d.]+", "", self.name)), key=version, reverse=True)
        return [name for name in dict.fromkeys([*kin, *difflib.get_close_matches(self.name, newest, 3, 0.75), *newest]) if name != self.name]

    def warm_up(self, timeout: float = 900.0) -> str:
        """Has the server load the model, and measures how fast it reads and writes. Returns a sentence about it for the user."""

        def once(words: str, most: int) -> tuple[Usage, float]:
            began = time.monotonic()
            _, usage, _ = self._exchange([{"role": "user", "content": words}], [], timeout, most=most)
            return usage, time.monotonic() - began

        _, loading = once("Say yes.", 1)
        words = f"({time.time():.0f}) Go on with this list: " + " ".join(f"{word}{number}" for number in range(50) for word in ("silo", "radar", "fleet"))
        usage, took = once(words, 1)                    # The time in front keeps it out of the cache
        if not self.reads and usage.input:              # Not every server says it itself
            self.reads = usage.input / max(0.001, took)
        usage, took = once(words, 24)
        if not self.writes and usage.output > 1:
            self.writes = usage.output / max(0.001, took - (usage.input - usage.cached) / max(1.0, self.reads))
        if self.at_home and (self.server.asleep or not self.server.window):
            self.server = look(self._ask_server, self.name)     # Some only say how long a conversation may be once the model is there
        slow = f" Loading it took {loading:.0f} s." if loading > 5 else ""
        return f"{self.name} reads {self.reads:,.0f} and writes {self.writes:,.{0 if self.writes >= 10 else 1}f} tokens per second here.{slow}"

    @property
    def window(self) -> int | None:
        """How many tokens a conversation may have, as far as we know."""
        return self.server.window

    def begin(self, system: str, tools: Sequence[Tool]) -> None:
        self._messages = [{"role": "system", "content": system}]
        self._tools = [{"type": "function", "function": {"name": tool.name, "description": tool.description, "parameters": tool.schema}} for tool in tools]
        self._context = 0
        self.cut = False

    def begin_again(self, system: str, tools: Sequence[Tool], head: str, answers: int, most: int, owed: Collection[str]) -> tuple[int, int]:
        """A new conversation that goes on with the end of the one before: the premise, then `head`, which stands for everything that is left out, then the last `answers` answers of the
        model and what followed them, word for word but without pictures, as far as they fit into `most` tokens. `owed`: the calls whose results come with the next message.
        Returns how many answers were kept and their tokens. (0, 0): nothing was done, because none fits, and only `begin` helps."""
        kept, length = newest(self._messages, answers, most, lambda entry: _characters([_without_pictures(entry)]) // 3)
        if not kept or {call["id"] for call in kept[-1].get("tool_calls") or []} != set(owed):
            return 0, 0
        self.begin(system, tools)
        self._messages += [{"role": "user", "content": head}, *map(_without_pictures, kept)]
        return sum(entry["role"] == "assistant" for entry in kept), length

    def context(self) -> int:
        return self._context

    # -----------------------------------------------------------------------------------------------------------------
    # Talking

    def _new_messages(self, message: Message) -> list[dict[str, Any]]:
        """Tool answers must be plain text here, so pictures follow them in a message of the user."""
        new: list[dict[str, Any]] = [{"role": "tool", "tool_call_id": result.call.id, "content": ("ERROR: " if result.failed else "") + result.text}
                                     for result in message.results]
        pictures: list[Picture] = [picture for result in message.results for picture in result.pictures] + list(message.pictures)
        text = message.text or ("" if message.results and not pictures else "Nothing new.")
        if pictures and self.sees:
            shown = [{"type": "image_url", "image_url": {"url": f"data:{picture.media_type};base64,{picture.data}"}} for picture in pictures]
            new.append({"role": "user", "content": [{"type": "text", "text": text or "The picture:"}, *shown]})
        elif pictures:
            new.append({"role": "user", "content": "\n".join(filter(None, [text, LEFT_OUT]))})
        elif text:
            new.append({"role": "user", "content": text})
        return new

    def _request(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]], schema: dict[str, Any] | None, most: int | None,
                 without: Collection[str] = ()) -> dict[str, Any]:
        body: dict[str, Any] = {"model": self.name, "messages": messages}
        if tools:
            body |= {"tools": tools, "tool_choice": "auto"}
        room = (most or self.max_output or (ANSWER_ROOM if self.effort == "none" else THINKING_ROOM)) if self.at_home else self.max_output       # Thoughts count, and only a model at home
                                                                                                    # goes on for ever
        if room:
            body[self._max_name] = min(room, max(256, self.server.window // 2)) if self.server.window else room
        if self.effort:                                 # The second one is what hearth documents. llama.cpp's server knows both, Ollama the first
            body |= {"reasoning_effort": self.effort, "chat_template_kwargs": {"enable_thinking": self.effort != "none"}}
        if schema:
            form = schema if self.at_home else bones(schema)
            body["response_format"] = {"type": "json_schema", "json_schema": {"name": "answer", "strict": self.at_home or len(form["required"]) == len(form["properties"]), "schema": form}}
        left_out = self._unknown | set(without)
        if "pictures" in left_out:
            body["messages"] = [_without_pictures(entry) for entry in body["messages"]]
        if self._bridge:
            body["messages"] = _bridged(body["messages"])
        return {name: value for name, value in body.items() if name not in left_out} | self.sampling

    def _exchange(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]], timeout: float, schema: dict[str, Any] | None = None,
                  most: int | None = None) -> tuple[Reply, Usage, dict[str, Any]]:
        """One request and its answer, and the answer once more in the form in which it goes back into the conversation. What the server refuses to
        know is left out."""
        started, reason = time.monotonic(), ""
        tried: list[str] = []                           # What was left out just to see whether that helps
        while True:
            body = self._request(messages, tools, schema, most, tried)
            used = {name for name in EXTRAS if name in body or name == "pictures" and any(isinstance(entry["content"], list) for entry in body["messages"])}
            try:
                answer = responses.answer_of(self._call("/responses", responses.request_of(body, self._sealed), timeout)) if self._newer else self._call("/chat/completions", body, timeout)
                break
            except ModelFailure as failure:
                if failure.kind == "rejected" and self._adapt(failure.message):
                    continue
                left = [name for name in EXTRAS if name in used - self._known]
                if not failure.puzzling or not left:
                    raise
                tried.append(left[0])
                reason = failure.message[:160]
        self._known |= used
        if tried:                                       # What was left out last made the difference. The rest may come back
            self._give_up(tried[-1], reason)
        seconds = time.monotonic() - started
        answer = answer if isinstance(answer, dict) else {}
        choice = (answer.get("choices") or [{}])[0]
        said = choice.get("message") or {}
        content = said.get("content")
        text = content if isinstance(content, str) else ""
        thoughts = said.get("reasoning_content") or said.get("reasoning") or ""
        thoughts = thoughts if isinstance(thoughts, str) else ""
        if isinstance(content, list):                   # Mistral's models that think
            text = "".join(str(part.get("text") or "") for part in content if isinstance(part, dict) and part.get("type") == "text")
            thoughts = "\n".join(_said_in(part.get("thinking")) for part in content if isinstance(part, dict) and part.get("type") == "thinking")
        if "</think>" in text:                          # The server did not know that these are thoughts
            inside, _, text = text.partition("</think>")
            thoughts = "\n".join(filter(None, [thoughts, inside.replace("<think>", "")]))
        elif text.lstrip().startswith("<think>"):       # And they never came to an end
            thoughts, text = text.replace("<think>", ""), ""
        calls = [self._call_of(entry) for entry in said.get("tool_calls") or [] if isinstance(entry, dict)]
        if tools and not calls:
            text, calls = self._calls_in(text, {tool["function"]["name"] for tool in tools})
        finish = choice.get("finish_reason")
        stop: Stop = "length" if finish == "length" else "refusal" if finish == "content_filter" else "tools" if calls else "end"
        if stop in ("refusal", "length"):
            calls = []
        kept: dict[str, Any] = {"role": "assistant", "content": text}
        carried: dict[str, Any] = {}
        if not self.at_home:                            # A server at home would show the model its old thoughts again
            kept |= {name: said[name] for name in CARRIED if said.get(name)}
            carried = {str(entry.get("id")): entry["extra_content"] for entry in said.get("tool_calls") or [] if isinstance(entry, dict) and entry.get("extra_content")}
        if calls:
            kept["tool_calls"] = [{"id": call.id, "type": "function", "function": {"name": call.name, "arguments": valid_arguments(call)},
                                   **({"extra_content": carried[call.id]} if call.id in carried else {})} for call in calls]
        usage = self._usage(answer.get("usage"), messages, tools, text, calls)
        timings = answer.get("timings")
        if isinstance(timings, dict):                   # llama.cpp's server says how fast it was
            if int(timings.get("prompt_n") or 0) >= 100:
                self.reads = float(timings.get("prompt_per_second") or 0.0)
            if int(timings.get("predicted_n") or 0) >= 8:
                self.writes = float(timings.get("predicted_per_second") or 0.0)
        return Reply(text.strip(), thoughts.strip(), calls, stop, usage, str(answer.get("model") or ""), seconds), usage, kept

    def _adapt(self, said: str) -> bool:
        """Leaves out what a refusal is about, if it says so. False if it does not, or if that is left out already."""
        lower = said.lower()
        if self._max_name == "max_tokens" and "max_completion_tokens" in lower:
            self._max_name = "max_completion_tokens"
            return True
        if not self._newer and re.search(r"v1/responses|responses api", lower):         # OpenAI's models at somebody else's
            self._newer = True
            return True
        if self._newer and self._sealed and "encrypted content" in lower:
            self._sealed = False
            return True
        if not self._bridge and re.search(r"role '?\"?user'?\"? after role '?\"?tool", lower):
            self._bridge = True
            return True
        about = "chat_template_kwargs" if "chat_template_kwargs" in lower else "reasoning_effort" if "reasoning" in lower or "effort" in lower else \
            "response_format" if re.search(r"response_format|json_schema|text\.format", lower) else "pictures" if _ABOUT_PICTURES.search(said) else ""
        if not about or about in self._unknown or about in ("chat_template_kwargs", "reasoning_effort") and not self.effort or about == "pictures" and not self.sees:
            return False
        self._give_up(about, said[:160])
        return True

    def _give_up(self, extra: str, reason: str) -> None:
        """This server does not know something. It does not get it again, and the log says so where it makes a difference."""
        self._unknown.add(extra)
        if extra == "pictures":
            self.sees = False
            self.remarks.append(f"{self.name} does not take pictures ({reason}). It gets the map as text from now on.")
            self._messages = [_without_pictures(entry) for entry in self._messages]
        elif extra == "response_format":
            self.remarks.append(f"{self.host} cannot hold the model to a form ({reason}). From now on the model is only asked for it.")
        elif {"chat_template_kwargs", "reasoning_effort"} <= self._unknown:
            self.remarks.append(f"{self.name} does not take --effort {self.effort} ({reason}). It thinks as it likes.")

    def send(self, message: Message, timeout: float) -> Reply:
        messages = [*self._messages, *self._new_messages(message)]
        reply, usage, kept = self._exchange(messages, self._tools, timeout)
        if not usage.estimated and self.at_home:
            self._look_for_cuts(usage, messages)
        if reply.stop in ("end", "tools"):
            self._messages = [*messages, kept]
            self._context = usage.total - min(usage.output, len(reply.thoughts) // 3)       # Thoughts do not stay, or are not read again
        return reply

    def ask(self, system: str, message: Message, timeout: float, schema: dict[str, Any] | None = None, most: int | None = None) -> Reply:
        """One question without a conversation before or after it. With a `schema`, a server that can do that holds the model to it."""
        reply, _, _ = self._exchange([{"role": "system", "content": system}, *self._new_messages(message)], [], timeout, schema, most)
        return reply

    def _look_for_cuts(self, usage: Usage, messages: list[dict[str, Any]]) -> None:
        """Whether the server has read all of it. Some versions of Ollama drop what does not fit from the beginning, and tell nobody: first the
        descriptions of the tools go, or the first report with the names of the cities."""
        written = _characters(messages) + len(json.dumps(self._tools))
        if usage.input >= self._context - 50 and usage.input >= written / 9:       # Our texts have three to six characters per token
            return
        self.server.window = self.server.window or max(usage.input, self._context)
        if len(messages) <= 2:
            raise ModelFailure(f"{self.host} has read only {usage.input:,} tokens of a request that is much longer: it cuts off what does not fit.", "window", self.server.window)
        self.cut = True
        self.remarks.append(f"{self.host} has dropped the beginning of the conversation, because it holds only about {self.server.window:,} tokens. {self.server.remedy(32768)}")

    # -----------------------------------------------------------------------------------------------------------------
    # Reading what came back

    def _call_of(self, entry: dict[str, Any]) -> ToolCall:
        function = entry.get("function") or {}
        arguments, broken = read_arguments(function.get("arguments"))
        self._count += 1
        return ToolCall(str(entry.get("id") or f"call_{self._count}"), str(function.get("name") or "").removeprefix("functions."), arguments, broken)

    def _calls_in(self, text: str, names: set[str]) -> tuple[str, list[ToolCall]]:
        """Tool calls that arrived as text, because the server does not know how this model writes them. Returns the text without them, too."""
        found: list[tuple[str, Any]] = []
        for name, inside in re.findall(r"<function=([\w.-]+)>(.*?)(?:</function>|</tool_call>|$)", text, flags=re.DOTALL):         # Qwen 3.5 and Qwen Coder
            found.append((name, {key: _value_in_text(value) for key, value in re.findall(r"<parameter=([\w.-]+)>\s?(.*?)\s?</parameter>", inside, flags=re.DOTALL)}))
        if not found:                                                               # Whoever learned it from Hermes, and models that just write JSON
            blocks = re.findall(r"<tool_call>(.*?)(?:</tool_call>|$)", text, flags=re.DOTALL) or [text]
            for call in filter(None, map(find_object, blocks)):
                if isinstance(call.get("name"), str) and ("arguments" in call or "parameters" in call):
                    found.append((call["name"], read_arguments(call.get("arguments", call.get("parameters")))[0]))
        calls = []
        for name, arguments in found:
            if name in names:
                self._count += 1
                calls.append(ToolCall(f"call_{self._count}", name, arguments))
        if not calls:
            return text, []
        rest = re.sub(r"<tool_call>.*?(</tool_call>|$)|<function=.*?(</function>|$)", "", text, flags=re.DOTALL)
        return rest[:rest.find("{")].rstrip("` \njson") if rest == text and "{" in rest else rest.strip(), calls

    def _usage(self, told: Any, messages: list[dict[str, Any]], tools: list[dict[str, Any]], text: str, calls: list[ToolCall]) -> Usage:
        if isinstance(told, dict) and told.get("prompt_tokens") is not None:
            details = told.get("prompt_tokens_details") or {}
            cached = int(details.get("cached_tokens") or told.get("cache_read_input_tokens") or 0)
            read, written = int(told["prompt_tokens"]), int(told.get("completion_tokens") or 0)
            return Usage(read, max(written, int(told.get("total_tokens") or 0) - read), cached)     # xAI and Google count the thoughts only in the total, and they have to be paid for
        pictures = sum(1 for entry in messages if isinstance(entry["content"], list) for part in entry["content"] if part["type"] == "image_url")
        read = (_characters(messages) + (len(json.dumps(tools)) if tools else 0)) // 3 + pictures * visual_tokens(1280, 800)
        written = estimate_tokens(text) + sum(estimate_tokens(json.dumps(call.arguments)) + 10 for call in calls)
        return Usage(read, written, estimated=True)


def bones(schema: dict[str, Any]) -> dict[str, Any]:
    """Which keys there are in an answer, and of what kind. OpenAI refuses limits of length, and every service prepares each schema that it has not seen before, which takes time. So what
    changes from one question to the next, the names to choose from, stays in the words of the question."""
    kept: dict[str, Any] = {name: schema[name] for name in ("type", "required", "additionalProperties") if name in schema}
    if "properties" in schema:
        kept["properties"] = {name: bones(part) for name, part in schema["properties"].items()}
    if "items" in schema:
        kept["items"] = bones(schema["items"])
    return kept


def _bridged(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The same conversation, with a word of the model between the answer of a tool and what the user says then."""
    result: list[dict[str, Any]] = []
    for entry in messages:
        if entry["role"] == "user" and result and result[-1]["role"] == "tool":
            result.append({"role": "assistant", "content": "I see."})
        result.append(entry)
    return result


def _said_in(value: Any) -> str:
    """Text that may come in parts."""
    return value if isinstance(value, str) else "".join(str(part.get("text") or "") for part in value or [] if isinstance(part, dict)) if isinstance(value, list) else ""


def _price(told: Any) -> str:
    """What OpenRouter says about a price, dollars per token as text, the way `Prices.parse` reads it. "" if it says nothing, or if the model is free."""
    if not isinstance(told, dict):
        return ""
    try:
        prices = [float(told[name]) * 1e6 for name in ("prompt", "completion", "input_cache_read") if told.get(name) not in (None, "")]
    except (TypeError, ValueError):
        return ""
    return ",".join(f"{price:g}" for price in prices) if len(prices) >= 2 and min(prices[:2]) > 0 else ""


def _without_pictures(entry: dict[str, Any]) -> dict[str, Any]:
    """A message as it goes to a model that cannot see."""
    if not isinstance(entry["content"], list):
        return entry
    return {**entry, "content": "\n".join([*(part["text"] for part in entry["content"] if part["type"] == "text"), LEFT_OUT])}


def _characters(messages: list[dict[str, Any]]) -> int:
    """How much text a conversation has, without its pictures."""
    said = sum(len(entry["content"]) if isinstance(entry["content"], str) else sum(len(part.get("text", "")) for part in entry["content"]) for entry in messages)
    return said + sum(len(call["function"]["arguments"]) for entry in messages for call in entry.get("tool_calls") or [])


def read_arguments(raw: Any) -> tuple[Any, str | None]:
    """The arguments of a tool call, and why they could not be read. Forgives what leaves no doubt: nothing at all, JSON that was packed twice, a
    list around the one object, a wrapper."""
    value = raw
    for _ in range(3):
        if not isinstance(value, str):
            break
        if not value.strip():
            return {}, None
        try:
            value = json.loads(value)
        except ValueError:
            mended = find_object(value)
            if mended is None:
                return raw, "The arguments were not valid JSON."
            value = mended
    if value is None:
        return {}, None
    if isinstance(value, list) and len(value) == 1 and isinstance(value[0], dict):
        value = value[0]
    if isinstance(value, dict) and len(value) == 1:
        wrapper, inner = next(iter(value.items()))
        value = inner if wrapper in ("arguments", "parameters", "args", "input") and isinstance(inner, dict) else value
    return value, None if isinstance(value, dict) else "The arguments were not a JSON object."


def valid_arguments(call: ToolCall) -> str:
    """The arguments for the conversation. Servers read them again with every request, and llama.cpp's refuses all of it if they are not an object."""
    return json.dumps(call.arguments) if isinstance(call.arguments, dict) else "{}"


def _value_in_text(text: str) -> Any:
    """A value in Qwen's own form of a tool call: text as it is, everything else as JSON."""
    try:
        value = json.loads(text)
    except ValueError:
        return text
    return text if isinstance(value, str) else value


def _told_window(body: bytes, said: str) -> int | None:
    """The size of the window in a refusal: llama.cpp's server gives it as a number, others in the sentence."""
    try:
        error = json.loads(body.decode("utf-8", "replace")).get("error")
        if isinstance(error, dict) and isinstance(error.get("n_ctx"), int):
            return int(error["n_ctx"])
    except (ValueError, AttributeError):
        pass
    match = re.search(r"context (?:size|length|window)[^\d]{0,30}(\d[\d,]{2,})", said, re.IGNORECASE)
    return int(match[1].replace(",", "")) if match else None


def _error_text(body: bytes) -> str:
    """The sentence in an error answer, without the rest."""
    text = body.decode("utf-8", "replace").strip()
    try:
        parsed = json.loads(text)
        parsed = parsed[0] if isinstance(parsed, list) and parsed else parsed           # Google packs them in a list
        found = parsed.get("error") or parsed.get("message") if isinstance(parsed, dict) else None
        if isinstance(found, dict):
            text = str(found.get("message") or found)
        elif isinstance(found, str):
            text = found
    except ValueError:
        pass
    return " ".join(text.split())[:300] or "no explanation"
