"""OpenAI's newer interface, `/v1/responses`, for a client that speaks chat completions (chat_completions.py).

From GPT-5.4 on, OpenAI's models use tools and think at the same time only there. A request is translated on its way out and the answer on its way back, so that nothing else has to know
of it. Nothing is stored at the service (`store` is off): the thoughts of the model travel with the conversation, encrypted, and go back as they came. A call of a tool whose thoughts
are missing is refused. That is why the whole answer stays in the conversation, as `items` of the model's message.
"""

from __future__ import annotations

from typing import Any, Iterator, Mapping, Sequence

THOUGHTS = "reasoning.encrypted_content"


def request_of(body: Mapping[str, Any], thoughts: bool = True) -> dict[str, Any]:
    """A request for chat completions as `/v1/responses` wants it. `thoughts`: ask for them in a form that can go back. Models that do not think refuse that."""
    messages = list(body["messages"])
    asked: dict[str, Any] = {"model": body["model"], "store": False, "input": [item for entry in messages if entry["role"] != "system" for item in _items(entry)]}
    told = "\n\n".join(str(entry["content"]) for entry in messages if entry["role"] == "system")
    if told:
        asked["instructions"] = told
    if thoughts:
        asked["include"] = [THOUGHTS]
    if body.get("tools"):                               # Strict is the usual case here, and our tools have parameters that may be left out
        asked |= {"tools": [{"type": "function", **tool["function"], "strict": False} for tool in body["tools"]], "tool_choice": body.get("tool_choice", "auto")}
    if body.get("reasoning_effort"):
        asked["reasoning"] = {"effort": body["reasoning_effort"]}
    if body.get("response_format"):
        asked["text"] = {"format": {"type": "json_schema", **body["response_format"]["json_schema"]}}
    room = body.get("max_completion_tokens") or body.get("max_tokens")
    if room:
        asked["max_output_tokens"] = max(16, room)      # It takes no less
    known = ("messages", "tools", "tool_choice", "reasoning_effort", "response_format", "max_tokens", "max_completion_tokens", "chat_template_kwargs")
    return asked | {name: value for name, value in body.items() if name not in asked and name not in known}


def _items(entry: Mapping[str, Any]) -> Iterator[dict[str, Any]]:
    """What a message of the conversation is there: a tool's answer and every call of a tool stand for themselves."""
    content = entry.get("content")
    if entry["role"] == "tool":
        yield {"type": "function_call_output", "call_id": entry["tool_call_id"], "output": content}
    elif entry["role"] == "user":
        parts: list[dict[str, Any]] = [{"type": "text", "text": content}] if isinstance(content, str) else content or []
        yield {"role": "user", "content": [{"type": "input_text", "text": part["text"]} if part["type"] == "text" else {"type": "input_image", "image_url": part["image_url"]["url"]} for part in parts]}
    elif entry.get("items"):
        yield from entry["items"]
    else:                                               # From a conversation that began with chat completions
        if content:
            yield {"role": "assistant", "content": content}
        for call in entry.get("tool_calls") or []:
            yield {"type": "function_call", "call_id": call["id"], "name": call["function"]["name"], "arguments": call["function"]["arguments"]}


def answer_of(answer: Any) -> dict[str, Any]:
    """An answer of `/v1/responses` as chat completions would have given it."""
    answer = answer if isinstance(answer, dict) else {}
    items = [item for item in answer.get("output") or [] if isinstance(item, dict)]
    said = [item for item in items if item.get("type") == "message"]
    calls = [{"id": item.get("call_id"), "type": "function", "function": {"name": item.get("name"), "arguments": item.get("arguments")}} for item in items if item.get("type") == "function_call"]
    if not calls:                                       # What it says on the way to its answer is not the answer
        said = [item for item in said if item.get("phase") == "final_answer"] or said
    parts = [part for item in said for part in item.get("content") or [] if isinstance(part, dict)]
    declined = [str(part.get("refusal") or "") for part in parts if part.get("type") == "refusal"]
    why = (answer.get("incomplete_details") or {}).get("reason")
    message: dict[str, Any] = {"role": "assistant", "content": "".join([*(str(part.get("text") or "") for part in parts if part.get("type") == "output_text"), *declined]), "items": _to_keep(items)}
    thoughts = "\n".join(str(part.get("text") or "") for item in items if item.get("type") == "reasoning" for part in item.get("summary") or [] if isinstance(part, dict))
    if thoughts:
        message["reasoning"] = thoughts
    if calls:
        message["tool_calls"] = calls
    finish = "length" if why == "max_output_tokens" else "content_filter" if why or declined else "tool_calls" if calls else "stop"
    return {"model": answer.get("model"), "choices": [{"message": message, "finish_reason": finish}], **_usage(answer.get("usage"))}


def _to_keep(items: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """What goes back with the next request: everything, as it came. Thoughts that came without their text cannot, because nothing is stored, and then what followed them must
    not bear the name under which it belongs to them."""
    lost = any(item.get("type") == "reasoning" and not item.get("encrypted_content") for item in items)
    if not lost:
        return list(items)
    return [{name: value for name, value in item.items() if name != "id"} for item in items if item.get("type") != "reasoning"]


def _usage(told: Any) -> dict[str, Any]:
    if not isinstance(told, dict) or told.get("input_tokens") is None:
        return {}
    cached = (told.get("input_tokens_details") or {}).get("cached_tokens") or 0
    thought = (told.get("output_tokens_details") or {}).get("reasoning_tokens") or 0
    return {"usage": {"prompt_tokens": told["input_tokens"], "completion_tokens": told.get("output_tokens") or 0, "prompt_tokens_details": {"cached_tokens": cached},
                      "completion_tokens_details": {"reasoning_tokens": thought}}}
