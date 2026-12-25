"""The services of other companies, as strict as their documentation and the complaints of their users say they were in December 2026. Each refuses what the real one refuses, in
words like its own. What the "model" says comes from a script, as in local_endpoint.py. None of this has been compared with a real service: there was no key."""

from __future__ import annotations

import json
from typing import Any

from defcon_ai.player.chat_completions import ChatCompletions

from .local_endpoint import Endpoint, refuse


class Cloud(Endpoint):
    """A service on the internet."""

    model = "m"
    key = ""                                    # The one that it accepts. "": it does not look

    def __init__(self, script: Any, **options: Any) -> None:
        super().__init__(script, **{"kind": "cloud", "window": 1_000_000, "model": self.model, **options})

    def client(self, **options: Any) -> ChatCompletions:
        """Whoever asks it, as if it were not on this computer."""
        model = ChatCompletions(self.model, self.url, **options)
        model.at_home, model._unknown = False, {"chat_template_kwargs"}
        return model

    def wrong_key(self) -> tuple[int, Any] | None:
        return (401, {"error": {"message": "Incorrect API key provided.", "code": "invalid_api_key"}}) if self.key and self.keys[-1] != f"Bearer {self.key}" else None

    def look_up(self, path: str, body: dict[str, Any] | None) -> tuple[int, Any]:
        return self.wrong_key() or super().look_up(path, body)

    def complete(self, body: dict[str, Any]) -> tuple[int, Any]:
        no = self.wrong_key() or self.rule(body)
        if no:
            self.requests.append(body)
            return no
        code, answer = super().complete(body)
        return code, self.dress(answer) if code == 200 else answer

    def rule(self, body: dict[str, Any]) -> tuple[int, Any] | None:
        """A refusal, if there is anything wrong with the request."""
        raise NotImplementedError

    def dress(self, answer: dict[str, Any]) -> dict[str, Any]:
        """What this service adds to an answer."""
        return answer


def _said_by_the_model(body: dict[str, Any]) -> list[dict[str, Any]]:
    return [message for message in body["messages"] if message["role"] == "assistant"]


class Google(Cloud):
    """Every step of a turn in which Gemini 3 or 4 has called a tool has to come back with its signature at the first call. Errors come in a list."""

    model = "gemini-3.8-flash"

    def look_up(self, path: str, body: dict[str, Any] | None) -> tuple[int, Any]:
        no = self.wrong_key()
        if no or path != "/v1/models":
            return no or (404, [{"error": {"code": 404, "message": "Not found."}}])
        return 200, {"object": "list", "data": [{"id": f"models/{name}", "object": "model", "owned_by": "google"} for name in ("embedding-3", "gemini-3.6-flash", self.model)]}

    def wrong_key(self) -> tuple[int, Any] | None:
        return (400, [{"error": {"code": 400, "message": "API key not valid. Please pass a valid API key.", "status": "INVALID_ARGUMENT"}}]) if self.key and self.keys[-1] != f"Bearer {self.key}" else None

    def rule(self, body: dict[str, Any]) -> tuple[int, Any] | None:
        for message in _said_by_the_model(body):
            calls = message.get("tool_calls") or []
            if calls and (calls[0].get("extra_content") or {}).get("google", {}).get("thought_signature") != f"signature of {calls[0]['id']}":
                return 400, [{"error": {"code": 400, "message": "Function call is missing a thought_signature in functionCall parts. This is required for tools to work correctly.",
                                        "status": "INVALID_ARGUMENT"}}]
        return None

    def dress(self, answer: dict[str, Any]) -> dict[str, Any]:
        for number, call in enumerate(answer["choices"][0]["message"].get("tool_calls") or []):
            call["id"] = f"function-call-{answer['id']}-{number}"
            if not number:
                call["extra_content"] = {"google": {"thought_signature": f"signature of {call['id']}"}}
        return answer


class DeepSeek(Cloud):
    """With tools in the request, all that the model has thought must come back. It holds a model to JSON, but to no schema."""

    model = "deepseek-v4-pro"

    def rule(self, body: dict[str, Any]) -> tuple[int, Any] | None:
        if body.get("tools") and any(not str(message.get("reasoning_content")).startswith("Thought ") for message in _said_by_the_model(body)):
            return refuse(400, "The `reasoning_content` in the thinking mode must be passed back to the API.", type="invalid_request_error")
        if body.get("response_format", {}).get("type") == "json_schema":
            return refuse(400, "This response_format type is unavailable now", type="invalid_request_error")
        return None

    def dress(self, answer: dict[str, Any]) -> dict[str, Any]:
        answer["choices"][0]["message"]["reasoning_content"] = f"Thought {answer['id']}"
        return answer


class OpenRouter(Cloud):
    """Passes everything on to others, and wants the thoughts of a call back as they came. Says what everything costs."""

    model = "google/gemini-3.8-flash"

    def look_up(self, path: str, body: dict[str, Any] | None) -> tuple[int, Any]:
        entry = {"id": self.model, "created": 3, "pricing": {"prompt": "0.00000075", "completion": "0.00000375", "image": "0", "input_cache_read": "0.000000075"}, "context_length": 1048576}
        free, routed = {"id": "small/model:free", "created": 2, "pricing": {"prompt": "0", "completion": "0"}}, {"id": "openrouter/auto", "created": 1, "pricing": {"prompt": "-1", "completion": "-1"}}
        return self.wrong_key() or ((200, {"data": [entry, free, routed]}) if path == "/v1/models" else (404, {"error": {"code": 404, "message": "Not found"}}))

    def rule(self, body: dict[str, Any]) -> tuple[int, Any] | None:
        if any(message.get("tool_calls") and message.get("reasoning_details") != [{"type": "reasoning.encrypted", "data": f"of {message['tool_calls'][0]['id']}"}] for message in _said_by_the_model(body)):
            return refuse(400, "Gemini models require OpenRouter reasoning details to be preserved in each request.")
        return None

    def dress(self, answer: dict[str, Any]) -> dict[str, Any]:
        message = answer["choices"][0]["message"]
        for number, call in enumerate(message.get("tool_calls") or []):
            call["id"] = f"tool_{answer['id']}_{number}"
        if message.get("tool_calls"):
            message["reasoning_details"] = [{"type": "reasoning.encrypted", "data": f"of {message['tool_calls'][0]['id']}"}]
        return answer


class Mistral(Cloud):
    """When a tool has answered it is the model's turn, and nobody else's. Models that think answer in parts."""

    model = "mistral-medium-latest"

    def rule(self, body: dict[str, Any]) -> tuple[int, Any] | None:
        roles = [message["role"] for message in body["messages"]]
        if ("tool", "user") in zip(roles, roles[1:]):
            return 400, {"object": "error", "message": "Unexpected role 'user' after role 'tool'", "type": "invalid_request_message_order", "code": "3230"}
        return None

    def dress(self, answer: dict[str, Any]) -> dict[str, Any]:
        message = answer["choices"][0]["message"]
        message["content"] = [{"type": "thinking", "thinking": [{"type": "text", "text": "Let me see."}]}, {"type": "text", "text": message["content"] or ""}]
        return answer


class OpenAI(Cloud):
    """Tools and thinking go together only at /v1/responses. Nothing is stored there for us, so the thoughts have to come back with every call that they belong to."""

    model = "gpt-6.2-sol"

    def __init__(self, script: Any, **options: Any) -> None:
        super().__init__(script, **options)
        self.given: dict[str, dict[str, Any]] = {}              # The thoughts that it has given out, by the call that followed them

    def client(self, **options: Any) -> ChatCompletions:
        model = super().client(**options)
        model._newer = True                     # As at api.openai.com
        return model

    def rule(self, body: dict[str, Any]) -> tuple[int, Any] | None:
        return refuse(400, f"Function tools with reasoning_effort are not supported for {self.model} in /v1/chat/completions. Please use /v1/responses instead.") if body.get("tools") else None

    def look_up(self, path: str, body: dict[str, Any] | None) -> tuple[int, Any]:
        if path == "/v1/models":
            named = {"gpt-image-2": 9, "gpt-6.2-astra": 7, self.model: 8, "gpt-5.6-terra": 5, "text-embedding-3-large": 6, "gpt-6.2-sol-codex": 10}
            return self.wrong_key() or (200, {"object": "list", "data": [{"id": name, "object": "model", "created": created, "owned_by": "openai"} for name, created in named.items()]})
        if path != "/v1/responses" or body is None:
            return super().look_up(path, body)
        self.requests.append(body)
        no = self.wrong_key() or self.look_at(body)
        self.answers.append(no[0] if no else 200)
        return no or self.respond(body)

    def look_at(self, body: dict[str, Any]) -> tuple[int, Any] | None:
        if body["model"] != self.model:
            return 404, {"error": {"message": f"The model `{body['model']}` does not exist or you do not have access to it.", "code": "model_not_found"}}
        for name in set(body) - {"model", "input", "instructions", "tools", "tool_choice", "store", "include", "reasoning", "text", "max_output_tokens"}:
            return refuse(400, f"Unknown parameter: '{name}'.")
        assert body["store"] is False, "nothing of a match is to be stored there"
        for tool in body.get("tools") or []:
            assert set(tool) == {"type", "name", "description", "parameters", "strict"}
            if len(tool["description"]) > 1024:
                return refuse(400, f"Invalid 'tools[0].description': string too long. Expected a string with maximum length 1024, but got a string with length {len(tool['description'])} instead.")
            if tool["strict"]:
                return refuse(400, f"Invalid schema for function '{tool['name']}': 'required' is required to be supplied and to be an array including every key in properties.")
        form = (body.get("text") or {}).get("format")
        if form and form["strict"] and _too_loose(form["schema"]):
            return refuse(400, f"Invalid schema for response_format '{form['name']}': {_too_loose(form['schema'])}")
        asked: list[str] = []
        before: dict[str, Any] = {}
        for item in body["input"]:
            kind = item.get("type", "message")
            if kind == "function_call":
                if item["call_id"] in self.given and self.given[item["call_id"]] != before.get("thoughts") and "id" in item:
                    return refuse(400, f"Item '{item.get('id')}' of type 'function_call' was provided without its required 'reasoning' item: '{self.given[item['call_id']]['id']}'.")
                asked.append(item["call_id"])
            elif kind == "function_call_output":
                if item["call_id"] not in asked:
                    return refuse(400, f"No tool call found for function call output with call_id {item['call_id']}.")
                asked.remove(item["call_id"])
            elif kind == "reasoning":
                if not item.get("encrypted_content"):
                    return refuse(404, f"Item with id '{item['id']}' not found. Items are not persisted when `store` is set to false.")
                before["thoughts"] = item
            elif item["role"] == "user":
                assert all(part["type"] in ("input_text", "input_image") for part in item["content"])
        return refuse(400, f"No tool output found for function call {asked[0]}.") if asked else None

    def respond(self, body: dict[str, Any]) -> tuple[int, Any]:
        number = len(self.requests) - 1
        said = self.script(body, number)
        if isinstance(said, tuple):
            return said
        message = said["message"]
        thoughts = {"type": "reasoning", "id": f"rs_{number}", "summary": [], **({"encrypted_content": f"sealed {number}"} if body.get("include") == ["reasoning.encrypted_content"] else {})}
        output: list[dict[str, Any]] = [thoughts]
        if message["content"]:
            output.append({"type": "message", "id": f"msg_{number}", "role": "assistant", "status": "completed", "content": [{"type": "output_text", "text": message["content"], "annotations": []}]})
        for place, call in enumerate(message.get("tool_calls") or []):
            output.append({"type": "function_call", "id": f"fc_{number}_{place}", "call_id": f"call_{number}_{place}", "status": "completed", **call["function"]})
            self.given[f"call_{number}_{place}"] = thoughts
        size = len(json.dumps(body)) // 4
        cut = said["finish_reason"] == "length"
        return 200, {"id": f"resp_{number}", "object": "response", "model": f"{self.model}-2026-11-19", "status": "incomplete" if cut else "completed", "error": None,
                     "incomplete_details": {"reason": "max_output_tokens"} if cut else None, "output": output,
                     "usage": {"input_tokens": size, "input_tokens_details": {"cached_tokens": size // 2}, "output_tokens": 900, "output_tokens_details": {"reasoning_tokens": 850}, "total_tokens": size + 900}}


def _too_loose(schema: dict[str, Any]) -> str:
    """What is wrong with a schema that the model shall be held to strictly."""
    if schema.get("type") == "object":
        missing = set(schema["properties"]) - set(schema.get("required") or [])
        if missing or schema.get("additionalProperties") is not False:
            return f"'required' is required to be supplied and to be an array including every key in properties. Missing '{next(iter(missing), 'additionalProperties')}'."
        return next(filter(None, map(_too_loose, schema["properties"].values())), "")
    return next((f"'{name}' is not permitted." for name in schema if name not in ("type", "enum", "items", "description")), "")
