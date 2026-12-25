"""Addresses as people write them."""

from __future__ import annotations

import pytest

from defcon_ai.client import DEFAULT_PORT, parse_address


@pytest.mark.parametrize("text, expected", [
    ("127.0.0.1:5040", ("127.0.0.1", 5040)), ("127.0.0.1", ("127.0.0.1", DEFAULT_PORT)), ("guest-laptop", ("guest-laptop", DEFAULT_PORT)), ("guest-laptop:5011", ("guest-laptop", 5011)),
    ("  100.64.0.7  ", ("100.64.0.7", DEFAULT_PORT)), ("[::1]:5040", ("::1", 5040)), ("[::1]", ("::1", DEFAULT_PORT)), ("fd7a:115c:a1e0::1", ("fd7a:115c:a1e0::1", DEFAULT_PORT)), ("::1", ("::1", DEFAULT_PORT)),
    ("localhost:", ("localhost", DEFAULT_PORT)), ("a:1", ("a", 1)), ("a:65535", ("a", 65535))])
def test_addresses(text: str, expected: tuple[str, int]) -> None:
    assert parse_address(text) == expected


def test_another_usual_port() -> None:
    assert parse_address("guest-laptop", 5010) == ("guest-laptop", 5010) and parse_address("guest-laptop:7", 5010) == ("guest-laptop", 7)


@pytest.mark.parametrize("text", ["", "   ", ":5040", "[]:5040"])
def test_no_host(text: str) -> None:
    with pytest.raises(ValueError, match="is not an address. Use HOST or HOST:PORT."):
        parse_address(text)


@pytest.mark.parametrize("text", ["a:0", "a:65536", "a:http", "a:-1", "a:5.5", "[::1]5040x", "a:99999999999"])
def test_no_port(text: str) -> None:
    with pytest.raises(ValueError, match="is not a port number."):
        parse_address(text)
