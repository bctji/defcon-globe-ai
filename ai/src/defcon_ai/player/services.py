"""Where models are to be had: short names for services that speak OpenAI's chat completions, and the environment variable that each of them wants its key in.

Any other address will do as well. A key is only ever taken from the variable that belongs to the address, so that a key for one service is never sent to another.
"""

from __future__ import annotations

import urllib.parse
from dataclasses import dataclass


CLAUDE = "claude-opus-5-6"              # Which Claude it is, if nobody says more


@dataclass(frozen=True)
class Service:
    url: str
    key: str = ""                       # The variable. "" for a server on this computer, which wants none


SERVICES: dict[str, Service] = {
    "openai": Service("https://api.openai.com/v1", "OPENAI_API_KEY"),
    "openrouter": Service("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),        # One key for the models of nearly everybody
    "google": Service("https://generativelanguage.googleapis.com/v1beta/openai", "GEMINI_API_KEY"),
    "xai": Service("https://api.x.ai/v1", "XAI_API_KEY"),
    "mistral": Service("https://api.mistral.ai/v1", "MISTRAL_API_KEY"),
    "deepseek": Service("https://api.deepseek.com/v1", "DEEPSEEK_API_KEY"),
    "groq": Service("https://api.groq.com/openai/v1", "GROQ_API_KEY"),
    "ollama": Service("http://127.0.0.1:11434/v1"),
    "lmstudio": Service("http://127.0.0.1:1234/v1"),
    "llamacpp": Service("http://127.0.0.1:8080/v1"),
}


def address_of(name: str) -> str:
    """The address behind a short name. Whatever is none is an address already."""
    known = SERVICES.get(name.strip().lower().replace(".", "").replace("-", ""))
    return known.url if known else name


def variable_of(address: str) -> str:
    """The variable that holds the key for this address, if it is one that we know. "" if not."""
    host = (urllib.parse.urlsplit(address).hostname or "").lower()
    for service in SERVICES.values():
        known = urllib.parse.urlsplit(service.url).hostname or ""
        if service.key and (host == known or host.endswith("." + known)):
            return service.key
    return ""
