"""A server of a local model that is none: it speaks OpenAI's chat completions the way llama.cpp's server, hearth and Ollama do, and misbehaves the way they do.

What it says to a request that is too long, to a picture without a projector and to broken arguments in the history was copied from the real
programs (llama-server of December 2026 and Ollama 0.40.26, with Qwen 3.5 4B). What the "model" says comes from a script:

    def script(body, number):                       # the request, and how many there were before it
        return say("I wait.", call("wait"))

    with Endpoint(script, window=16384) as server:
        ChatCompletions("local", server.url)
"""

from __future__ import annotations

import json
import random
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable

PICTURE = 1058                      # Tokens that Qwen 3.5 needs for a map of 1456 by 728


def call(name: str, raw: Any = None, id: str | None = "call_x", **arguments: Any) -> dict[str, Any]:
    """A tool call. `raw`: what stands in place of proper arguments."""
    entry: dict[str, Any] = {"type": "function", "function": {"name": name, "arguments": raw if raw is not None else json.dumps(arguments)}}
    return entry | {"id": id} if id else entry


def say(text: str = "", *calls: dict[str, Any], finish: str | None = None, thoughts: str = "") -> dict[str, Any]:
    message: dict[str, Any] = {"role": "assistant", "content": text}
    if calls:
        message["tool_calls"] = list(calls)
    if thoughts:
        message["reasoning_content"] = thoughts
    return {"message": message, "finish_reason": finish or ("tool_calls" if calls else "stop")}


def refuse(code: int, message: str, **more: Any) -> tuple[int, dict[str, Any]]:
    return code, {"error": {"code": code, "message": message, **more}}


def obey(body: dict[str, Any], number: int = 0, seed: int = 1) -> dict[str, Any]:
    """The perfect small model: any answer that the schema of the request allows. Without a schema, a few words."""
    dice = random.Random(seed * 1000 + number)
    if "response_format" not in body:
        return say("Yes.")

    def value(schema: dict[str, Any]) -> Any:
        if "enum" in schema:
            return dice.choice(schema["enum"])
        if schema["type"] == "array":
            choices = schema["items"]["enum"]
            return dice.sample(choices, min(len(choices), dice.randint(0, schema.get("maxItems", 3))))
        if schema["type"] == "object":
            return {name: value(part) for name, part in schema["properties"].items()}
        return f"Line {number}."[:schema.get("maxLength", 99)]

    return say(json.dumps(value(body["response_format"]["json_schema"]["schema"])))


class Endpoint:
    """`kind`: "llama.cpp", "hearth" (llama.cpp's answers, and /hearth/status), "ollama", or "old ollama", which cuts what does not fit and says nothing."""

    def __init__(self, script: Callable[[dict[str, Any], int], Any] = obey, kind: str = "llama.cpp", window: int = 16384, sees: bool = True, model: str = "local",
                 parameters: float = 9.0e9, tells: bool = True, port: int = 0, knows_schema: bool = True, reads: float = 4600.0, writes: float = 85.0) -> None:
        self.script, self.kind, self.window, self.sees, self.model, self.parameters, self.tells = script, kind, window, sees, model, parameters, tells
        self.knows_schema, self.reads, self.writes = knows_schema, reads, writes
        self.requests: list[dict[str, Any]] = []        # Bodies of the chat completions, in their order
        self.answers: list[int] = []                    # Status codes of the answers
        self.asked: list[str] = []                      # Everything else that was asked for
        self.keys: list[str | None] = []                # What came as Authorization with each request
        self.moved: tuple[int, str] | None = None       # A code and an address, or the beginning of a path here: the server sends everybody on to there
        self._lock = threading.Lock()
        endpoint = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_: Any) -> None:
                pass

            def answer(self, code: int, value: Any) -> None:
                data = json.dumps(value).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                try:
                    self.wfile.write(data)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def sent_on(self) -> bool:
                endpoint.keys.append(self.headers.get("Authorization"))
                if endpoint.moved is None or self.path.startswith(endpoint.moved[1]):       # Or it has arrived already
                    return False
                code, where = endpoint.moved
                self.send_response(code)
                self.send_header("Location", where + self.path)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return True

            def do_GET(self) -> None:  # noqa: N802
                if not self.sent_on():
                    self.answer(*endpoint.look_up(self.path, None))

            def do_POST(self) -> None:  # noqa: N802
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                if self.sent_on():
                    return
                if self.path == "/v1/chat/completions":
                    code, value = endpoint.complete(body)
                    endpoint.answers.append(code)
                    self.answer(code, value)
                else:
                    self.answer(*endpoint.look_up(self.path, body))

        self._server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.port = self._server.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}/v1"

    def __enter__(self) -> "Endpoint":
        threading.Thread(target=self._server.serve_forever, args=(0.02,), daemon=True).start()
        return self

    def __exit__(self, *_: object) -> None:
        self._server.shutdown()
        self._server.server_close()

    # -----------------------------------------------------------------------------------------------------------------

    def look_up(self, path: str, body: dict[str, Any] | None) -> tuple[int, Any]:
        self.asked.append(path)
        ollama = "ollama" in self.kind
        if path == "/v1/models":
            entry: dict[str, Any] = {"id": self.model, "object": "model"}
            if self.kind == "llama.cpp" or self.kind == "hearth" and self.tells:
                entry |= {"owned_by": "llamacpp", "architecture": {"input_modalities": ["text", *(["image"] if self.sees else [])]},
                          "meta": {"n_ctx": self.window, "n_ctx_train": 262144, "n_params": int(self.parameters)}}
            elif ollama:
                entry["owned_by"] = "library"
            return 200, {"object": "list", "data": [entry]}
        if path == "/props" and self.kind == "llama.cpp":
            return 200, {"default_generation_settings": {"n_ctx": self.window}, "modalities": {"vision": self.sees}, "total_slots": 1, "is_sleeping": False}
        if path == "/hearth/status" and self.kind == "hearth":
            return 200, {"state": "ready", "plan": {"context": self.window} if self.tells else {}}
        if ollama and path == "/api/version":
            return 200, {"version": "0.40.26"}
        if ollama and path == "/api/show":
            return 200, {"details": {"parameter_size": f"{self.parameters / 1e9:.1f}B"}, "capabilities": ["completion", *(["vision"] if self.sees else []), "tools", "thinking"],
                         "model_info": {"general.parameter_count": int(self.parameters), "qwen35.context_length": 262144}, **({"serving_context_length": self.window} if self.tells else {})}
        if ollama and path == "/api/ps":
            return 200, {"models": [{"name": self.model, "model": self.model, **({"context_length": self.window} if self.tells else {})}] if self.requests else []}
        return 404, {"error": {"code": 404, "message": "File Not Found", "type": "not_found_error"}}

    def complete(self, body: dict[str, Any]) -> tuple[int, Any]:
        with self._lock:
            self.requests.append(body)
            number = len(self.requests) - 1
        ollama = "ollama" in self.kind
        texts, pictures = [json.dumps(body.get("tools") or [])], 0
        for message in body["messages"]:
            content = message.get("content") or ""
            texts += [content] if isinstance(content, str) else [part["text"] for part in content if part["type"] == "text"]
            pictures += 0 if isinstance(content, str) else sum(part["type"] == "image_url" for part in content)
            for entry in message.get("tool_calls") or []:
                texts.append(entry["function"]["arguments"])
                try:
                    good = isinstance(json.loads(entry["function"]["arguments"]), dict)
                except (ValueError, TypeError):
                    good = False
                if not good:
                    return refuse(400, "invalid tool call arguments") if ollama else \
                        refuse(500, "Failed to parse tool call arguments as JSON: [json.exception.parse_error.101] parse error at line 1, column 14: syntax error while parsing object",
                               type="server_error")
        if pictures and not self.sees:
            return refuse(400, "Multimodal data provided, but model does not support multimodal requests.") if ollama else \
                refuse(500, "image input is not supported - hint: if this is unexpected, you may need to provide the mmproj", type="server_error")
        if "response_format" in body and not self.knows_schema:
            return refuse(400, "'response_format.type' must be 'text'")
        tokens = sum(map(len, texts)) // 4 + pictures * PICTURE
        if tokens >= self.window:
            if self.kind == "old ollama":
                tokens = self.window // 2
            elif ollama:
                return refuse(400, "the prompt is longer than the context length currently available to the model; shorten the prompt, adjust the context length in settings, "
                                   "or use a model with a longer context length")
            elif self.kind == "hearth":
                return refuse(400, "context length exceeded")
            else:
                return refuse(400, f"request ({tokens} tokens) exceeds the available context size ({self.window} tokens), try increasing it", type="exceed_context_size_error",
                              n_prompt_tokens=tokens, n_ctx=self.window)
        said = self.script(body, number)
        if isinstance(said, tuple):
            return said
        written = max(1, len(json.dumps(said["message"])) // 4)
        if body.get("max_tokens") and written > body["max_tokens"]:
            written = body["max_tokens"]
        usage = {"prompt_tokens": tokens, "completion_tokens": written, "total_tokens": tokens + written, "prompt_tokens_details": {"cached_tokens": 0}}
        answer = {"id": f"x{number}", "object": "chat.completion", "created": int(time.time()), "model": self.model, "choices": [{"index": 0, **said}], "usage": usage}
        if self.kind == "llama.cpp":
            answer["timings"] = {"prompt_n": tokens, "prompt_per_second": self.reads, "predicted_n": written, "predicted_per_second": self.writes}
        return 200, answer
