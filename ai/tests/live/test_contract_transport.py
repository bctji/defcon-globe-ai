"""Lines, ids, limits and tokens: how the agent API is spoken, below what `GameClient` shows of it."""

from __future__ import annotations

import json
import socket
import time
from typing import Any, Iterator

import pytest

from defcon_ai import client as client_module
from defcon_ai import launcher
from defcon_ai.client import PROTOCOL, GameClient
from defcon_ai.errors import ApiError

from .conftest import FIRST_PORT
from .contract import HELLO, drift, nothing_drifted

LONGEST_LINE = 1024 * 1024
CONNECTIONS = 16


class Wire:
    """One connection without any manners."""

    def __init__(self, port: int, timeout: float = 5.0) -> None:
        self.socket = socket.create_connection(("127.0.0.1", port), timeout=timeout)
        self.stream = self.socket.makefile("rb")

    def send(self, data: bytes) -> None:
        self.socket.sendall(data)

    def line(self) -> Any:
        """The next line as JSON, None if the connection was closed."""
        try:
            line = self.stream.readline()
        except ConnectionError:
            return None
        return json.loads(line) if line else None

    def ask(self, text: str | bytes) -> Any:
        self.send((text.encode("utf-8") if isinstance(text, str) else text) + b"\n")
        return self.line()

    def close(self) -> None:
        self.stream.close()
        self.socket.close()

    def __enter__(self) -> "Wire":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


@pytest.fixture
def wire(client_info: launcher.ClientInfo) -> Iterator[Wire]:
    with Wire(client_info.port) as connection:
        yield connection


def code(answer: Any) -> str:
    return str(((answer or {}).get("error") or {}).get("code"))


def test_hello_says_who_answers(wire: Wire) -> None:
    result = wire.ask('{"id": 1, "method": "hello", "params": {"client": "tests"}}')["result"]
    nothing_drifted(drift(HELLO, result, "hello"))
    assert result["protocol"] == PROTOCOL, "The protocol has another number, so GameClient refuses to talk to this engine"
    assert result["game"] == "Defcon"


def test_nobody_has_to_say_hello_where_there_is_no_token(wire: Wire) -> None:
    assert wire.ask('{"id": 1, "method": "status"}')["result"]["phase"] == "idle"


@pytest.mark.parametrize("id", ["7", "-7", "1.5", "9007199254740993", '"abc"', '"\u00e4\u00f6"', "null", "true", "[1,2]", '{"a":1}'])
def test_an_answer_has_the_id_of_its_request_whatever_it_is(wire: Wire, id: str) -> None:
    answer = wire.ask(f'{{"id": {id}, "method": "hello"}}')
    assert answer["id"] == json.loads(id) and "result" in answer


def test_a_request_without_id_is_answered_with_null(wire: Wire) -> None:
    answer = wire.ask('{"method": "hello"}')
    assert "result" in answer and answer["id"] is None


@pytest.mark.parametrize("line", ["hello", '{"id": 1,', '{"id": 1, "method": "hello"} x', "[1, 2]", "5", "null", "{}", '{"id": 1, "id": 2, "method": "hello"}',
                                  '{"id": 1, "method": 5}', '{"id": 1, "method": "status", "params": [1]}', '{"id": 1, "method": "wait", "params": {"seconds": NaN}}',
                                  '{"id": 1, "method": "\\ud800"}', '\ufeff{"id": 1, "method": "hello"}'])
def test_what_is_no_request_is_a_bad_request_and_the_connection_goes_on(wire: Wire, line: str) -> None:
    assert code(wire.ask(line)) == "bad_request"
    assert "result" in wire.ask('{"id": 2, "method": "hello"}')


def test_lines_may_end_in_crlf_and_empty_ones_are_skipped(wire: Wire) -> None:
    wire.send(b'\r\n\n  \n{"id": 3, "method": "hello"}\r\n')
    assert wire.line()["id"] == 3


def test_members_that_are_not_known_are_ignored_but_parameters_are_not(wire: Wire) -> None:
    """The package counts on it: a game that does not know a parameter yet (such as `since` of `wait`) says bad_params."""
    assert "result" in wire.ask('{"id": 1, "method": "hello", "jsonrpc": "2.0"}')
    assert code(wire.ask('{"id": 2, "method": "status", "params": {"since": 1}}')) == "bad_params"


def test_a_line_can_be_as_long_as_the_package_believes(wire: Wire) -> None:
    assert client_module.MAX_REQUEST == LONGEST_LINE
    head, tail = b'{"id": 1, "method": "hello", "params": {"client": "', b'"}}'
    assert "result" in wire.ask(head + b"x" * (LONGEST_LINE - len(head) - len(tail)) + tail)
    assert code(wire.ask(head + b"x" * (LONGEST_LINE + 1 - len(head) - len(tail)) + tail)) == "bad_request"
    assert "result" in wire.ask('{"id": 2, "method": "hello"}'), "the connection survives a line that is too long"


def test_nesting_ends_at_32(wire: Wire) -> None:
    assert "result" in wire.ask('{"id": ' + "[" * 31 + "]" * 31 + ', "method": "hello"}')
    assert code(wire.ask('{"id": ' + "[" * 32 + "]" * 32 + ', "method": "hello"}')) == "bad_request"


def test_answers_come_in_the_order_of_the_requests(wire: Wire) -> None:
    """Also when the first takes long. That is why GameClient waits on a connection of its own."""
    began = time.monotonic()
    wire.send(b'{"id": "slow", "method": "find_games", "params": {"seconds": 0.6}}\n{"id": "fast", "method": "status"}\n')
    assert [wire.line()["id"], wire.line()["id"]] == ["slow", "fast"]
    assert time.monotonic() - began > 0.5


def test_a_slow_request_holds_up_no_other_connection(client_info: launcher.ClientInfo, wire: Wire) -> None:
    wire.send(b'{"id": "slow", "method": "find_games", "params": {"seconds": 1}}\n')
    with Wire(client_info.port) as other:
        began = time.monotonic()
        assert "result" in other.ask('{"id": 1, "method": "status"}')
        assert time.monotonic() - began < 0.5
    assert wire.line()["id"] == "slow"


def test_many_requests_at_once(wire: Wire) -> None:
    wire.send(b"".join(b'{"id": %d, "method": "status"}\n' % number for number in range(500)))
    assert [wire.line()["id"] for _ in range(500)] == list(range(500))


def test_sixteen_connections_are_the_limit(client_info: launcher.ClientInfo) -> None:
    open_ones: list[Wire] = []
    try:
        refused = None
        while refused is None and len(open_ones) <= CONNECTIONS + 1:
            connection = Wire(client_info.port)
            open_ones.append(connection)
            answer = connection.ask('{"id": 1, "method": "hello"}')
            refused = answer if answer is None or "error" in answer else None
        assert code(refused) == "not_permitted", f"{len(open_ones)} connections, and none was refused with not_permitted: {refused}"
        assert len(open_ones) <= CONNECTIONS + 1, f"there can be {len(open_ones) - 1} connections at once now, it were {CONNECTIONS}"
    finally:
        for connection in open_ones:
            connection.close()
        give_up = time.monotonic() + 10.0           # The engine notices a moment later that they are gone. The next test needs a free place
        while time.monotonic() < give_up:
            with Wire(client_info.port) as connection:
                if "result" in (connection.ask('{"id": 1, "method": "hello"}') or {}):
                    break
            time.sleep(0.1)


def test_a_browser_gets_no_answer(client_info: launcher.ClientInfo) -> None:
    """So that no web page can give orders to a game on the same computer."""
    with Wire(client_info.port) as connection:
        connection.send(b"POST /status HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
        assert connection.line() is None


# ---------------------------------------------------------------------------------------------------------------------
# Tokens


@pytest.fixture(scope="module")
def guarded(client_info: launcher.ClientInfo) -> Iterator[tuple[launcher.ClientInfo, str]]:
    """A client that wants a token. It takes it from the environment, as the launcher and the command line do."""
    token = "tests-0123456789"
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("DEFCON_API_TOKEN", token)
        info = launcher.start(name="Guarded", port=launcher.free_port(FIRST_PORT), eyes=False)
        try:
            yield info, token
        finally:
            launcher.stop(info)


@pytest.mark.parametrize("token", [None, "wrong"])
def test_without_the_token_the_code_is_the_one_the_command_line_looks_for(guarded: tuple[launcher.ClientInfo, str], token: str | None) -> None:
    with pytest.raises(ApiError) as refused:
        GameClient(port=guarded[0].port, token=token).connect()
    assert refused.value.code == "unauthorised"


def test_nothing_works_before_the_token_and_everything_after_it(guarded: tuple[launcher.ClientInfo, str]) -> None:
    info, token = guarded
    with Wire(info.port) as connection:
        for method in ("status", "help", "quit", "no such method"):
            assert code(connection.ask(json.dumps({"id": 1, "method": method}))) == "unauthorised"
        assert "result" in connection.ask(json.dumps({"id": 2, "method": "hello", "params": {"token": token}}))
        assert "result" in connection.ask('{"id": 3, "method": "status"}')


def test_wait_uses_the_token_on_its_own_connection(guarded: tuple[launcher.ClientInfo, str]) -> None:
    info, token = guarded
    with GameClient(port=info.port, token=token) as client:
        with pytest.raises(ApiError) as refused:
            client.wait(timeout_real=0.1)
        assert refused.value.code == "not_connected", "there is no match, but the token was right"
