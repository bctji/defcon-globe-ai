"""Where models are to be had: short names for services that speak OpenAI's chat completions, and the environment variable that each of them wants its key in.

Any other address will do as well. A key is only ever taken from the variable that belongs to the address, so that a key for one service is never sent to another.
"""

from __future__ import annotations

import urllib.parse
from dataclasses import dataclass


CLAUDE = "claude-opus-5-6"              # Which Claude it is, if nobody says more
CLAUDES = (CLAUDE, "claude-sonnet-5-6", "claude-haiku-5-5", "claude-fable-5-2")         # And which there are, in December 2026


@dataclass(frozen=True)
class Service:
    url: str
    key: str = ""                       # The variable. "" for a server on this computer, which wants none
    model: str = ""                     # Which one it is if nobody says more: one that sees, thinks and uses tools
    called: str = ""                    # Its name at a table
    maker: str = ""                     # Who reads what it is told


# The models are those of December 2026. Names are gone after a year or so, and then `defcon-table` shows what there is instead
SERVICES: dict[str, Service] = {
    "openai": Service("https://api.openai.com/v1", "OPENAI_API_KEY", "gpt-6.2-sol", "GPT", "OpenAI"),
    "openrouter": Service("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY", maker="OpenRouter"),        # One key for the models of nearly everybody
    "google": Service("https://generativelanguage.googleapis.com/v1beta/openai", "GEMINI_API_KEY", "gemini-3.8-flash", "Gemini", "Google"),
    "xai": Service("https://api.x.ai/v1", "XAI_API_KEY", "grok-4.7", "Grok", "xAI"),
    "mistral": Service("https://api.mistral.ai/v1", "MISTRAL_API_KEY", "mistral-large-latest", "Mistral", "Mistral"),
    "deepseek": Service("https://api.deepseek.com/v1", "DEEPSEEK_API_KEY", "deepseek-flash", "DeepSeek", "DeepSeek"),
    "groq": Service("https://api.groq.com/openai/v1", "GROQ_API_KEY", maker="Groq"),
    "ollama": Service("http://127.0.0.1:11434/v1", maker="Ollama"),
    "lmstudio": Service("http://127.0.0.1:1234/v1", maker="LM Studio"),
    "llamacpp": Service("http://127.0.0.1:8080/v1", maker="llama.cpp"),
}


# Dollars per million tokens for input, output and cached input, from the companies' own pages in December 2026, where a price depends on the day or the hour the higher one. For other models
# a limit is one in tokens, unless --price says more
PRICES: dict[str, str] = {"gpt-6.2-sol": "2,10,0.1", "gemini-3.8-flash": "1.5,7.5,0.15", "grok-4.7": "2,6,0.5", "mistral-large-latest": "0.7,2.1,0.07", "deepseek-flash": "0.3,1.2,0.006"}


def known(name: str) -> Service | None:
    """The service with this short name, however it is written."""
    return SERVICES.get(name.strip().lower().replace(".", "").replace("-", ""))


def address_of(name: str) -> str:
    """The address behind a short name. Whatever is none is an address already."""
    service = known(name)
    return service.url if service else name


def variable_of(address: str) -> str:
    """The variable that holds the key for this address, if it is one that we know. "" if not."""
    host = (urllib.parse.urlsplit(address).hostname or "").lower()
    for service in SERVICES.values():
        there = urllib.parse.urlsplit(service.url).hostname or ""
        if service.key and (host == there or host.endswith("." + there)):
            return service.key
    return ""
