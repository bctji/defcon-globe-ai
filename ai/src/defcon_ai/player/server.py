"""What the server of a model tells about itself: how long a conversation may get, whether the model sees, how large it is.

An OpenAI-style address says little, but each of the servers that people run at home has more to tell: llama.cpp's server, Ollama, LM Studio, vLLM,
and hearth, which stands on llama.cpp. Whoever plays should not have to know which one is running, or repeat its settings on the command line. So
all of them are asked, answers are taken as they come, and what nobody says stays None.

The window matters most. A server that was started with a small one refuses the first report, or (older versions of Ollama) cuts off its beginning
without a word, and the player looks as if the model had nothing to say.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Callable

Ask = Callable[..., Any]            # ask(path, body=None): the JSON answer, or None if the server has nothing there


@dataclass
class Server:
    kind: str = ""                  # "llama.cpp", "hearth", "Ollama", "LM Studio", "vLLM", or "" if it did not say
    window: int | None = None       # Tokens that a conversation may have, the answer included
    longest: int | None = None      # What the model could do if the server let it
    sees: bool | None = None
    billions: float | None = None   # Parameters
    asleep: bool = False            # The model has to be loaded first, which takes a while

    def about(self) -> str:
        """For people: "llama.cpp, 4.2 billion parameters, a window of 16,384 tokens, sees pictures"."""
        parts = [self.kind, f"{self.billions:.1f} billion parameters" if self.billions else "", f"a window of {self.window:,} tokens" if self.window else "",
                 "sees pictures" if self.sees else "sees no pictures" if self.sees is False else ""]
        return ", ".join(filter(None, parts))

    def remedy(self, tokens: int) -> str:
        """How to get a larger window, for the server at hand."""
        wanted = tokens if not self.longest else min(tokens, self.longest)
        ways = {
            "llama.cpp": f"start llama-server with -c {wanted}",
            "hearth": f'set "context": {wanted} in hearth.json, or leave it on "auto", and close programs that need the graphics card',
            "Ollama": f"quit Ollama, set the environment variable OLLAMA_CONTEXT_LENGTH={wanted} (Windows: setx OLLAMA_CONTEXT_LENGTH {wanted}) and start it again",
            "LM Studio": f"load the model again with a context length of {wanted}",
            "vLLM": f"start it with --max-model-len {wanted}",
        }
        if self.kind in ways:
            return f"To give it more room, {ways[self.kind]}."
        return f"To give it more room, start the server with a context length of {wanted} (llama-server -c {wanted}, for Ollama the environment variable OLLAMA_CONTEXT_LENGTH={wanted})."


def look(ask: Ask, model: str, listed: Any = None) -> Server:
    """Asks a server at home about itself. `ask` never raises. `listed`: its answer to /v1/models, if that was asked already."""
    listed = listed if listed is not None else ask("/v1/models")
    entries = [entry for entry in (_part(listed, "data") or []) if isinstance(entry, dict)]
    entry = next((entry for entry in entries if entry.get("id") == model), entries[0] if len(entries) == 1 else {})
    meta = _part(entry, "meta") or {}
    found = Server(window=_number(meta, "n_ctx") or _number(entry, "max_model_len", "context_length", "context_window", "n_ctx"),
                   longest=_number(meta, "n_ctx_train"), billions=_billions(meta.get("n_params")))
    inputs = _part(entry, "architecture", "input_modalities")
    if isinstance(inputs, list):
        found.sees = "image" in inputs
    if _number(entry, "max_model_len"):
        found.kind = "vLLM"
    if str(entry.get("owned_by")) == "llamacpp":
        found.kind = "llama.cpp"

    if not found.kind and _ollama(ask, model, found):
        return _named(found, model)
    if not found.kind and _lm_studio(ask, model, found):
        return _named(found, model)
    if found.kind != "vLLM":
        status = ask("/hearth/status")
        if isinstance(status, dict):
            found.kind = "hearth"
            found.window = found.window or _anywhere(status, ("context", "n_ctx", "context_length", "context_window", "ctx"))
        props = ask("/props")
        if isinstance(props, dict):
            found.kind = found.kind or "llama.cpp"
            found.window = _number(_part(props, "default_generation_settings") or {}, "n_ctx") or found.window
            sees = _part(props, "modalities", "vision")
            found.sees = bool(sees) if sees is not None else found.sees
            found.asleep = bool(props.get("is_sleeping"))
    return _named(found, model)


def _ollama(ask: Ask, model: str, found: Server) -> bool:
    version = ask("/api/version")
    if not isinstance(version, dict) or "version" not in version:
        return False
    found.kind = "Ollama"
    shown = ask("/api/show", {"model": model})
    if isinstance(shown, dict):
        info = _part(shown, "model_info") or {}
        found.billions = _billions(info.get("general.parameter_count")) or _named_size(str(_part(shown, "details", "parameter_size") or ""))
        found.longest = next((int(value) for key, value in info.items() if key.endswith(".context_length") and isinstance(value, int)), None)
        able = shown.get("capabilities")
        found.sees = "vision" in able if isinstance(able, list) else None
        found.window = _number(shown, "serving_context_length")
        set_here = re.search(r"^num_ctx\s+(\d+)", str(shown.get("parameters") or ""), re.MULTILINE)
        found.window = int(set_here[1]) if set_here else found.window
    running = [entry for entry in (_part(ask("/api/ps"), "models") or []) if isinstance(entry, dict) and model in (entry.get("name"), entry.get("model"), str(entry.get("name")).removesuffix(":latest"))]
    found.asleep = not running
    if running:                                         # What runs now counts more than what the settings say
        found.window = _number(running[0], "context_length") or found.window
    return True


def _lm_studio(ask: Ask, model: str, found: Server) -> bool:
    listed = ask("/api/v0/models")
    entries = [entry for entry in (_part(listed, "data") or []) if isinstance(entry, dict)]
    if not any(entry.get("type") in ("llm", "vlm") or "max_context_length" in entry for entry in entries):      # Some servers answer every path with their list
        return False
    found.kind = "LM Studio"
    entry = next((entry for entry in entries if entry.get("id") == model), None)
    if entry:
        found.window, found.longest = _number(entry, "loaded_context_length"), _number(entry, "max_context_length")
        found.sees = entry.get("type") == "vlm" if entry.get("type") else None
        found.asleep = entry.get("state") == "not-loaded"
    return True


def _named(found: Server, model: str) -> Server:
    found.billions = found.billions or _named_size(model)
    return found


def _named_size(text: str) -> float | None:
    """The size that is in a name: "qwen3.5:4b", "Qwen3.5-9B-Q5_K_M", "4.2B"."""
    match = re.search(r"(?<![\w.])(\d+(?:\.\d+)?)\s?b(?![a-z0-9])", text.lower().replace("_", "-"))
    return float(match[1]) if match else None


def _billions(count: Any) -> float | None:
    return count / 1e9 if isinstance(count, (int, float)) and count > 1e6 else None


def _part(value: Any, *names: str) -> Any:
    for name in names:
        value = value.get(name) if isinstance(value, dict) else None
    return value


def _number(value: Any, *names: str) -> int | None:
    """The first of the fields that holds a number that can be a window."""
    for name in names:
        number = value.get(name) if isinstance(value, dict) else None
        if isinstance(number, int) and not isinstance(number, bool) and number >= 256:
            return number
    return None


def _anywhere(value: Any, names: tuple[str, ...], depth: int = 4) -> int | None:
    """The same, however deep it is in an answer whose form we do not know."""
    if not isinstance(value, dict) or not depth:
        return None
    return _number(value, *names) or next((found for found in (_anywhere(part, names, depth - 1) for part in value.values()) if found), None)
