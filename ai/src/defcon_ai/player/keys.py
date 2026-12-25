"""Your own key: taken from the environment or typed in blind, used for the model's requests, and never written anywhere.

There is no option that takes a key, on purpose: a command line can be read by every program on the computer and stays in the history of
the shell.
"""

from __future__ import annotations

import getpass
import os
import re
import sys
from typing import Iterable, NoReturn

_LOOKS_LIKE_A_KEY = re.compile(r"^(sk-|sk_|xai-|gsk_|AIza|ghp_|hf_|pplx-)[\w-]{12,}$|^[A-Za-z0-9_-]{40,}$")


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
    return bool(_LOOKS_LIKE_A_KEY.match(text.strip()))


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
    key = Secret(getpass.getpass(f"{what} (it is not shown and not stored): "))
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
    """Takes keys out of a text that is about to be shown or written, in case a server or a library has repeated one."""
    for secret in secrets:
        if secret and len(secret.reveal()) >= 6:
            text = text.replace(secret.reveal(), "[key]")
    return text
