"""Keys: they show themselves nowhere, and whatever is written has been searched for them."""

from __future__ import annotations

import copy
import io
import json
import logging
import pickle
from pathlib import Path

import pytest

from defcon_ai.player import keys
from defcon_ai.player.journal import Journal
from defcon_ai.player.keys import Secret, from_environment, looks_like_a_key, redact
from defcon_testkit import defect

KEY = "sk-ant-test-0123456789abcdef"          # Not a real one


def test_a_secret_does_not_show_itself() -> None:
    secret = Secret(f"  {KEY}\n")
    assert secret.reveal() == KEY, "blanks around it are a mistake of pasting"
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.handle(logging.LogRecord("x", logging.INFO, "", 0, "%s %r", (secret, [secret]), None))
    for shown in (str(secret), repr(secret), f"{secret}", f"{secret!r}", "%s" % secret, str([secret]), str({"key": secret}), str(ValueError(secret)), stream.getvalue()):
        assert KEY not in shown and "Secret(***)" in shown


def test_a_secret_cannot_be_written_to_a_file() -> None:
    secret = Secret(KEY)
    for write in (pickle.dumps, copy.copy, copy.deepcopy, json.dumps):
        with pytest.raises(TypeError):
            write(secret)
    assert not hasattr(secret, "__dict__"), "vars() has nothing to show"


def test_an_empty_secret_is_none() -> None:
    assert not Secret("  ") and Secret("x")


def test_the_first_variable_that_is_set_counts(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("FIRST", "SECOND", "THIRD"):
        monkeypatch.delenv(name, raising=False)
    assert from_environment(["FIRST", "SECOND"]) == (None, None)
    monkeypatch.setenv("FIRST", "   ")
    monkeypatch.setenv("SECOND", KEY)
    monkeypatch.setenv("THIRD", "another")
    secret, name = from_environment(["FIRST", "SECOND", "THIRD"])
    assert name == "SECOND" and secret is not None and secret.reveal() == KEY


def test_a_key_is_asked_for_blindly(monkeypatch: pytest.MonkeyPatch) -> None:
    prompts: list[str] = []
    monkeypatch.setattr(keys.getpass, "getpass", lambda prompt: (prompts.append(prompt), KEY)[1])
    monkeypatch.setattr(keys.sys, "stdin", type("Terminal", (), {"isatty": lambda self: True})())
    assert keys.ask("Anthropic API key").reveal() == KEY
    assert "not shown and not stored" in prompts[0]
    monkeypatch.setattr(keys.getpass, "getpass", lambda prompt: " ")
    with pytest.raises(ValueError, match="No key was typed."):
        keys.ask("Anthropic API key")
    monkeypatch.setattr(keys.sys, "stdin", io.StringIO())
    with pytest.raises(ValueError, match="needs a terminal"):
        keys.ask("Anthropic API key")


@pytest.mark.parametrize("text", [KEY, "sk-proj-abcdefghijklmnop", "xai-abcdefghijkl", "gsk_abcdefghijklmnop", "AIzaSyA0123456789abc", "ghp_abcdefghijklmnop", "hf_abcdefghijklmnop", "pplx-abcdefghijkl", "a1B2" * 10, f"  {KEY}  "])
def test_what_looks_like_a_key(text: str) -> None:
    assert looks_like_a_key(text)


@pytest.mark.parametrize("text", ["", "ANTHROPIC_API_KEY", "claude-opus-5-6", "qwen3:4b", "meta-llama/llama-3.1-70b-instruct", "sk-1", "Claude", "http://localhost:11434/v1", "gpt-oss-120b"])
def test_what_does_not(text: str) -> None:
    assert not looks_like_a_key(text)


@defect("keys.py:15", "any name of 40 letters, digits and hyphens passes for a key, also those of local models. `defcon-player --model` refuses them, and there is no way round it")
@pytest.mark.parametrize("model", ["nous-hermes-2-mixtral-8x7b-dpo-awq-gptq-4bit", "deepseek-r1-distill-qwen-14b-japanese-q4_k_m", "mistral-small-24b-instruct-2501-abliterated-gguf"])
def test_long_names_of_models_are_no_keys(model: str) -> None:
    assert not looks_like_a_key(model)


# ---------------------------------------------------------------------------------------------------------------------
# What is written down


def test_keys_are_taken_out_of_a_text() -> None:
    other = Secret("another-secret-value")
    text = f"401: the key {KEY} is wrong, Bearer {KEY}, another-secret-value"
    assert redact(text, [Secret(KEY), None, other]) == "401: the key [key] is wrong, Bearer [key], [key]"
    assert redact("a short one: abc", [Secret("abc")]) == "a short one: abc", "short words would tear holes into every text"
    assert redact(text, []) == text


def test_no_key_gets_into_the_files_of_a_match(tmp_path: Path) -> None:
    """Wherever it turns up: in a text, in arguments, as the name of something, in a list."""
    echo = io.StringIO()
    journal = Journal(tmp_path, "test", [Secret(KEY)], echo)
    journal.write("did", 10.0, 3, tool="chat", arguments={"text": f"my key is {KEY}", KEY: [KEY, {"x": KEY}]}, result=f"Said {KEY}")
    journal.write("note", text=KEY)
    journal.close()
    assert journal.log_path is not None and journal.transcript_path is not None
    for text in (journal.log_path.read_text("utf-8"), journal.transcript_path.read_text("utf-8"), echo.getvalue()):
        assert KEY not in text and "[key]" in text


@defect("journal.py:91-94", "the finished JSON is searched, not the texts in it: a key that is only digits turns a number into [key] without quotes, the line is no JSON any more, and the match ends with an error", raises=ValueError)
def test_a_key_of_digits_does_not_break_the_transcript(tmp_path: Path) -> None:
    """DEFCON_API_TOKEN=123456 is a token that somebody may well choose, and every variable that ends in _TOKEN is searched for."""
    journal = Journal(tmp_path, "test", [Secret("123456")])
    journal.write("usage", 10.0, 3, line="fine", input=123456, output=5)
    journal.close()


@defect("journal.py:91-94", "JSON writes quotes and backslashes in another way, so that a key with one in it is not found")
def test_a_key_with_a_quote_in_it_is_found(tmp_path: Path) -> None:
    odd = 'pass"word\\12345'
    journal = Journal(tmp_path, "test", [Secret(odd)])
    journal.write("note", text=f"the token is {odd}")
    journal.close()
    assert journal.transcript_path is not None
    assert odd not in json.loads(journal.transcript_path.read_text("utf-8"))["text"]
