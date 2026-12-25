"""Your own key: taken from the environment or typed in blind, used for the model's requests, and never written anywhere.

There is no option that takes a key, on purpose: a command line can be read by every program on the computer and stays in the history of
the shell.
"""

from __future__ import annotations

import getpass
import os
import re
import sys
from typing import Iterable, Iterator, NoReturn

# How keys begin that the providers give out. After the longer beginnings anything may follow. The short ones need one long word behind them: "hf_mistral-7b-instruct" is a name
_BEGINNING = re.compile(r"""(?:^|[\s"'=:,(/]) (?:sk-(?:ant|proj|or|svcacct|admin|None|lm)-|github_pat_|nvapi-|tgp_v1_|bedrock-api-key-|AIza|AQ\.|ya29\.|eyJ) [\w-]{12}
                          | (?:^|[\s"'=:,(]) (?:sk[-_]|xai-|gsk_|gh[opsur]_|hf_|pplx-|csk-|r8_|fw_|vck_|cpk_|sess-|dapi|ABSK|A[KS]IA) [A-Za-z0-9+/]{12,} (?![\w.-])""", re.VERBOSE)
_UUID = re.compile(r"\b[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}\b")
_BASE64 = re.compile(r"[A-Za-z0-9+/]{20,}={1,2}")
_DIGEST = re.compile(r"(?:\bsha256[:-]|[\w.-]+/[\w.-]+[:@])[0-9a-f]{40,64}\b")          # Which version of a model it is: "owner/model:02e5...", "sha256-6a07..."
_WORD = re.compile(r"[A-Z][a-z]{3,}|[a-z]{4,}|[A-Z]{5,}")
_NO_WORD = re.compile(r"^[^aeiouy]*$|[bcdfghjklmnpqrstvwxz]{5}")
_CODE = re.compile(r"\d+x\d+b|(?-i:[AE]?\d+B|[ae]?\d+b)|i?q\d(?:k?x?[msl])?|[vr]\d+|(?:b?fp?|int)(?:4|8|16)|20\d{6}|2[3-9](?:0[1-9]|1[0-2])|gguf|gptq|awq|dpo|sft|moe|gpt|oss|llm|lm|it", re.IGNORECASE)


class Secret:
    """A key that does not show itself: not when printed, not in an error message, not in a file."""

    __slots__ = ("_value",)

    def __init__(self, value: str) -> None:
        self._value = value.strip()

    def reveal(self) -> str:
        return self._value

    def __bool__(self) -> bool:
        return bool(self._value)

    def __repr__(self) -> str:
        return "Secret(***)"

    __str__ = __repr__

    def __reduce__(self) -> NoReturn:
        raise TypeError("A key is not written to a file.")


def looks_like_a_key(text: str) -> bool:
    """Whether this is a key, and not the name of a model, a player or a variable, however long that is.

    A key begins as its provider has them begin, or it has a long stretch of letters and digits that says nothing. Names of models can be as long, but they are made of
    words and of codes such as 30B, A3B or Q4_K_M. And what a variable for keys holds is a key, whatever it looks like.
    """
    text = text.strip()
    if _BEGINNING.search(text) or _UUID.fullmatch(text) or _BASE64.fullmatch(text):
        return True
    if len(text) >= 12 and any(text == value.strip() for name, value in os.environ.items() if name.upper().endswith(("KEY", "TOKEN", "SECRET", "PASSWORD"))):
        return True
    return any(_says_nothing(stretch) for stretch in _stretches(_DIGEST.sub(" ", _UUID.sub(" ", text))))


def _stretches(text: str) -> Iterator[str]:
    """The letters and digits between the punctuation. A key can have a hyphen now and then, names have one every few letters."""
    for part in re.split(r"[^A-Za-z0-9+_-]+", text):
        together = re.sub("[_-]", "", part)
        yield from [together] if len(part) - len(together) <= len(part) / 8 or part.startswith("sk-") else re.split("[_-]", part)


def _says_nothing(stretch: str) -> bool:
    """Whether it is long, and more than 30% of it are left when the words and the codes are taken out."""
    if stretch.isupper():
        stretch = stretch.lower()
    if len(stretch) < 20 or stretch.isdigit() or stretch.isalpha() and stretch[1:].islower():
        return False
    if re.fullmatch("[0-9a-f]{32,}", stretch):
        return True
    without_words = _WORD.sub(lambda word: word[0] if _NO_WORD.search(word[0].lower()) else " ", stretch)
    return len(_CODE.sub(" ", without_words).replace(" ", "")) > 0.3 * len(stretch)


def from_environment(names: Iterable[str]) -> tuple[Secret | None, str | None]:
    """The first of the variables that is set, and its name."""
    for name in names:
        value = os.environ.get(name, "").strip()
        if value:
            return Secret(value), name
    return None, None


def ask(what: str) -> Secret:
    """Asks at the terminal. What is typed is not shown and not kept anywhere but in this process."""
    if not sys.stdin or not sys.stdin.isatty():
        raise ValueError("--ask-key needs a terminal to ask at. Without one, put the key into an environment variable.")
    try:
        key = Secret(getpass.getpass(f"{what} (it is not shown and not stored): "))
    except EOFError:                            # Ctrl+D
        key = Secret("")
    if not key:
        raise ValueError("No key was typed.")
    return key


def from_input() -> Secret:
    """The first line of what is piped into this program: for another program that starts this one, and has asked for the key itself."""
    key = Secret(sys.stdin.readline() if sys.stdin else "")
    if not key:
        raise ValueError("--key-stdin found no key in the first line of the input.")
    return key


def redact(text: str, secrets: Iterable[Secret | None]) -> str:
    """Takes keys out of a text that is about to be shown or written, in case a server or a library has repeated one. The longest first: one can be the beginning of another."""
    for value in sorted((secret.reveal() for secret in secrets if secret), key=len, reverse=True):
        if len(value) >= 6:
            text = text.replace(value, "[key]")
    return text
