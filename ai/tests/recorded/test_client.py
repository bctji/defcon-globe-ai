"""`GameClient` over a real connection to a server that speaks from a recording, and that breaks, stalls and talks nonsense when it is told to.

What the module promises, one test for each: requests of several threads do not get mixed up, a broken connection comes back, what only
looks is repeated and what changes something never is, and nobody waits longer than he asked for.
"""

from __future__ import annotations

import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

import pytest

from defcon_ai import client as client_module
from defcon_ai.client import MAX_BATCH, PROTOCOL, GameClient
from defcon_ai.errors import ApiError, ConnectionLost, DefconError, NotReachable, RequestTimeout
from defcon_testkit import not_through_wine
from defcon_testkit.server import TapeServer, Trouble

Serve = Callable[..., TapeServer]
Connect = Callable[..., GameClient]

ORDER = {"id": 1, "state": "launch"}


def order(client: GameClient) -> None:
    client.set_state(1, "launch")


@pytest.fixture
def game(server: Serve) -> TapeServer:
    """A server that accepts one order, besides everything that is on the tape."""
    game = server()
    game.answers["set_state"] = lambda params: {"result": {}}
    return game


# ---------------------------------------------------------------------------------------------------------------------
# Getting there


def test_the_first_request_connects_and_says_hello(game: TapeServer, connect: Connect) -> None:
    client = connect(game, name="a test")
    assert not client.connected
    assert client.status().phase == "playing"
    assert client.connected
    assert [method for _, method, _ in game.seen] == ["hello", "status"]
    assert game.greeted == ["a test"]
    assert client.server is not None and client.server.protocol == PROTOCOL


def test_nobody_there(connect: Connect, game: TapeServer) -> None:
    game.refuse()
    began = time.monotonic()
    with pytest.raises(NotReachable, match=rf"No DEFCON client answers at 127\.0\.0\.1:{game.port}.*defcon client start"):
        connect(game, reconnect_for=60.0).status()
    assert time.monotonic() - began < 30.0, "a client that was never there is not waited for"


def test_a_client_that_wants_a_token(server: Serve, connect: Connect) -> None:
    game = server(token="sesame")
    with pytest.raises(ApiError) as refused:
        connect(game).connect()
    assert refused.value.code == "unauthorised"
    assert connect(game, token="sesame").connect().protocol == PROTOCOL


def test_a_game_that_speaks_another_version(game: TapeServer, connect: Connect) -> None:
    game.answers["hello"] = lambda params: {"result": {"protocol": PROTOCOL + 1, "game": "Defcon", "version": "9"}}
    with pytest.raises(ApiError, match="Update the older one") as refused:
        connect(game, reconnect_for=60.0).connect()
    assert refused.value.code == "protocol_mismatch"
    assert len(game.asked("hello")) == 1, "trying again would not help"


def test_the_address_comes_from_the_environment(game: TapeServer, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEFCON_API", game.address)
    monkeypatch.setenv("DEFCON_API_TOKEN", "a token that nobody asks for")
    with GameClient.from_environment(timeout=5.0) as client:
        assert client.status().phase == "playing"
    assert game.asked("hello")[0]["token"] == "a token that nobody asks for"
    monkeypatch.setenv("DEFCON_API", "127.0.0.1:1")
    with GameClient.from_environment(game.address) as client:            # What is given counts more
        assert client.port == game.port


# ---------------------------------------------------------------------------------------------------------------------
# When it breaks


@pytest.mark.parametrize("trouble", [Trouble.DROP, Trouble.HALF, Trouble.GARBAGE, Trouble.LIST, Trouble.BINARY], ids=lambda trouble: trouble.name.lower())
def test_a_look_is_repeated_on_a_new_connection(game: TapeServer, connect: Connect, trouble: Trouble) -> None:
    client = connect(game)
    game.trouble("status", trouble)
    assert client.status().phase == "playing"
    assert len(game.asked("status")) == 2
    assert len(game.greeted) == 2


@pytest.mark.parametrize("trouble", [Trouble.DROP, Trouble.HALF, Trouble.GARBAGE], ids=lambda trouble: trouble.name.lower())
def test_an_order_is_never_repeated(game: TapeServer, connect: Connect, trouble: Trouble) -> None:
    client = connect(game)
    game.trouble("set_state", trouble)
    with pytest.raises(ConnectionLost):
        order(client)
    assert game.asked("set_state") == [ORDER], "nobody knows whether the first one was carried out"
    assert client.status().phase == "playing", "the next request connects again"


def test_a_look_is_repeated_only_once(game: TapeServer, connect: Connect) -> None:
    client = connect(game)
    game.trouble("status", Trouble.DROP, Trouble.DROP, Trouble.DROP)
    with pytest.raises(ConnectionLost):
        client.status()
    assert len(game.asked("status")) == 2


def test_an_order_after_a_break_finds_a_new_connection(game: TapeServer, connect: Connect) -> None:
    client = connect(game)
    client.status()
    game.cut()
    while client.connected:                             # Until the client has noticed
        time.sleep(0.005)
    order(client)
    assert game.asked("set_state") == [ORDER]


def test_a_game_that_comes_back_is_waited_for(game: TapeServer, connect: Connect) -> None:
    client = connect(game, reconnect_for=10.0)
    client.status()
    game.refuse()
    game.cut()
    threading.Timer(0.3, game.open).start()
    assert client.status().phase == "playing"


def test_a_game_that_stays_away_is_given_up(game: TapeServer, connect: Connect) -> None:
    client = connect(game, reconnect_for=0.5)
    client.status()
    game.refuse()
    game.cut()
    began = time.monotonic()
    with pytest.raises(NotReachable):
        client.status()
    assert 0.1 < time.monotonic() - began < 20.0


def test_an_answer_that_never_ends_is_cut_off(game: TapeServer, connect: Connect, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(client_module, "MAX_ANSWER", 1024 * 1024)
    client = connect(game)
    game.trouble("set_state", Trouble.ENDLESS)
    with pytest.raises(ConnectionLost, match="too long"):
        order(client)
    assert client.status().phase == "playing"


# ---------------------------------------------------------------------------------------------------------------------
# Answers that are odd


def test_an_answer_in_crumbs_is_put_together(game: TapeServer, connect: Connect) -> None:
    game.trouble("state", Trouble.CRUMBS)
    assert len(connect(game).state().cities) == 75


def test_answers_that_nobody_waits_for_are_ignored(game: TapeServer, connect: Connect) -> None:
    client = connect(game)
    game.trouble("status", Trouble.STRANGER, Trouble.TWICE)
    assert client.status().phase == "playing"
    assert client.status().phase == "playing"
    assert client.state().defcon == 3, "the second answer to the same question does not pass for that to the next"
    assert len(game.greeted) == 1


@pytest.mark.parametrize("trouble, code, text", [(Trouble.TEXT_ERROR, "internal", "it did not work"), (Trouble.BARE_ERROR, "internal", "")])
def test_errors_without_a_code_are_errors(game: TapeServer, connect: Connect, trouble: Trouble, code: str, text: str) -> None:
    client = connect(game)
    game.trouble("status", trouble)
    with pytest.raises(ApiError) as refused:
        client.status()
    assert refused.value.code == code
    assert text in refused.value.message
    assert client.status().phase == "playing", "a refusal does not break the connection"


def test_nonsense_never_leaves_a_connection_that_is_deaf(server: Serve, connect: Connect) -> None:
    """Three kinds of nonsense, each to a client that waits for an answer. Whatever it makes of them, it has to hear the answer that comes behind."""

    def heard_after(message: str) -> str:
        game = server()
        client = connect(game, timeout=1.0)             # Which it takes only as long as the mistake is there
        client.status()
        game.trouble("status", Trouble.LATE)
        with ThreadPoolExecutor(1) as pool:
            waiting = pool.submit(client.status)
            game.wait_until_asked("status", times=2)
            game.broadcast(message.encode() + b"\n")
            game.let_go()
            try:
                return waiting.result(timeout=5.0).phase
            except RequestTimeout:
                return "nothing"

    nonsense = ['{"id": [1], "result": {}}', '{"id": {"a": 1}, "result": {}}', '{"event": "defcon", "seq": "7", "data": {}}']
    with ThreadPoolExecutor(3) as pool:
        assert dict(zip(nonsense, pool.map(heard_after, nonsense))) == dict.fromkeys(nonsense, "playing")


def test_a_request_that_is_too_long_is_not_sent(game: TapeServer, connect: Connect) -> None:
    client = connect(game)
    with pytest.raises(ApiError, match="the game accepts"):
        client.chat("x" * client_module.MAX_REQUEST)
    assert game.asked("chat") == []
    assert client.status().phase == "playing"


def test_what_json_does_not_know_is_not_sent(game: TapeServer, connect: Connect) -> None:
    client = connect(game)
    with pytest.raises(ValueError):
        client.move(5, float("nan"), 0.0)
    assert client.status().phase == "playing"


# ---------------------------------------------------------------------------------------------------------------------
# Time


def test_silence_has_an_end(game: TapeServer, connect: Connect) -> None:
    client = connect(game, timeout=0.2)
    game.trouble("status", Trouble.SILENCE)
    with pytest.raises(RequestTimeout, match="did not answer status within 0.2 seconds"):
        client.status()
    client.timeout = 5.0
    assert client.status().phase == "playing"
    assert len(game.greeted) == 1, "a slow answer is no reason for a new connection"


def test_an_answer_that_comes_too_late_does_not_answer_the_next_question(game: TapeServer, connect: Connect) -> None:
    client = connect(game, timeout=0.2)
    game.trouble("status", Trouble.LATE)
    with pytest.raises(RequestTimeout):
        client.status()
    client.timeout = 5.0
    game.let_go()
    assert client.state().defcon == 3
    assert client.status().phase == "playing"


def test_closing_ends_a_request_that_waits(game: TapeServer, connect: Connect) -> None:
    client = connect(game, timeout=30.0)
    game.trouble("status", Trouble.SILENCE)
    with ThreadPoolExecutor(1) as pool:
        waiting = pool.submit(client.status)
        game.wait_until_asked("status")
        client.close()
        with pytest.raises(ConnectionLost):
            waiting.result(timeout=5.0)


def test_closing_ends_the_search_for_a_game_that_is_gone(game: TapeServer, connect: Connect) -> None:
    client = connect(game, reconnect_for=60.0)
    client.status()
    game.refuse()
    game.cut()
    with ThreadPoolExecutor(1) as pool:
        searching = pool.submit(client.status)
        time.sleep(0.2)
        client.close()
        with pytest.raises(DefconError):
            searching.result(timeout=5.0)


def test_a_closed_client_stays_closed(game: TapeServer, connect: Connect) -> None:
    client = connect(game)
    client.status()
    client.close()
    client.close()
    assert not client.connected
    for request in (client.status, client.connect, client.wait, lambda: order(client)):
        with pytest.raises(ConnectionLost, match="closed"):
            request()
    assert len(game.greeted) == 1


# ---------------------------------------------------------------------------------------------------------------------
# Several at once


def test_threads_get_their_own_answers(game: TapeServer, connect: Connect) -> None:
    """Twelve threads ask one client for different units, and the answers come back in the wrong order."""
    client = connect(game)
    units = [unit.id for unit in client.state("units").units]
    game.shuffle = True

    def ask(number: int) -> None:
        for step in range(25):
            id = units[(number * 7 + step) % len(units)]
            assert client.unit(id).id == id

    with ThreadPoolExecutor(12) as pool:
        for done in [pool.submit(ask, number) for number in range(12)]:
            done.result(timeout=20.0)
    assert len(game.greeted) == 1, "all of them share one connection"


@not_through_wine
def test_threads_get_their_answers_over_a_connection_that_keeps_breaking(game: TapeServer, connect: Connect) -> None:
    client = connect(game, reconnect_for=10.0)
    units = [unit.id for unit in client.state("units").units]
    over = threading.Event()

    def ask(number: int) -> int:
        """Counts what got lost. A look may break twice in a row, and then its caller hears of it."""
        lost = 0
        for step in range(20):
            id = units[(number * 5 + step) % len(units)]
            try:
                assert client.unit(id).id == id
            except ConnectionLost:
                lost += 1
        return lost

    def disturb() -> None:
        """After every ten questions, however fast this computer is."""
        while not over.is_set():
            try:
                game.wait_until_asked("unit", len(game.asked("unit")) + 10, timeout=0.2)
            except AssertionError:
                continue
            game.cut()

    breaking = threading.Thread(target=disturb)
    breaking.start()
    try:
        with ThreadPoolExecutor(6) as pool:
            results = [done.result(timeout=20.0) for done in [pool.submit(ask, number) for number in range(6)]]
    finally:
        over.set()
        breaking.join()
    assert len(game.greeted) > 5, "it did break"
    assert sum(results) < 60, "most of them are repeated"
    assert client.status().phase == "playing"


def test_waiting_holds_nobody_up(game: TapeServer, connect: Connect) -> None:
    client = connect(game)
    with ThreadPoolExecutor(1) as pool:
        waiting = pool.submit(client.wait, None, ["defcon"], 10.0)
        game.wait_until_asked("wait")
        assert client.status().phase == "playing"
        while not any(event["event"] == "defcon" for event in game.happen()):
            pass
        waited = waiting.result(timeout=5.0)
    assert waited.reason == "event"
    assert waited.events[-1].event == "defcon"
    assert waited.last == waited.events[-1].seq
    assert sorted(game.greeted) == ["test", "test (waiting)"], "it has a connection of its own"


def test_waiting_since_an_event_misses_nothing(game: TapeServer, connect: Connect) -> None:
    """What happened between two calls of `wait` comes at once with the second one."""
    client = connect(game)
    last = client.events(0, 500)[1]
    happened = game.happen(5)
    waited = client.wait(until=[happened[2]["event"]], timeout_real=5.0, since=last)
    assert [event.seq for event in waited.events] == [event["seq"] for event in happened]
    assert game.asked("wait") == [{"timeout_real": 5.0, "until": [happened[2]["event"]], "since": last}]


def test_waiting_has_an_end(game: TapeServer, connect: Connect) -> None:
    waited = connect(game).wait(seconds=1000, until=["finished"], timeout_real=0.1)
    assert waited.reason == "timeout"
    assert waited.events == []


# ---------------------------------------------------------------------------------------------------------------------
# Many orders at once


def test_a_batch_is_sent_in_portions_and_keeps_its_order(game: TapeServer, connect: Connect) -> None:
    """The game says for every order whether it is on its way. The answers are those of the real game."""
    client = connect(game)

    def answer(params: dict[str, Any]) -> dict[str, Any]:
        return {"result": {"results": [{"error": {"code": "invalid_position", "message": "That is not in your territory (europe). Try suggest_placement."}}
                                       if entry["params"]["lon"] % 7 == 0 else {"left": 5} for entry in params["orders"]]}}

    game.answers["batch"] = answer
    results = client.batch([("place", {"type": "silo", "lon": lon, "lat": 50}) for lon in range(250)])
    assert [len(part["orders"]) for part in game.asked("batch")] == [MAX_BATCH, MAX_BATCH, 50]
    assert [index for index, result in enumerate(results) if result] == list(range(0, 250, 7))
    refused = results[7]
    assert isinstance(refused, ApiError) and refused.code == "invalid_position"


def test_an_empty_batch_is_not_sent(game: TapeServer, connect: Connect) -> None:
    assert connect(game).batch([]) == []
    assert game.asked("batch") == []


@pytest.mark.parametrize("results", [[], [{}], None])
def test_orders_without_an_answer_count_as_refused(game: TapeServer, connect: Connect, results: list[Any] | None) -> None:
    game.answers["batch"] = lambda params: {"result": {"results": results}}
    answers = connect(game).batch([("ready", {}), ("ready", {})])
    known = len(results or [])
    assert answers[:known] == [None] * known
    assert all(isinstance(answer, ApiError) and "no answer" in answer.message for answer in answers[known:])
    assert len(answers) == 2


def test_a_refusal_in_a_batch_may_be_only_a_text(game: TapeServer, connect: Connect) -> None:
    game.answers["batch"] = lambda params: {"result": {"results": [{"error": "it did not work"}]}}
    assert connect(game).batch([("ready", {})]) != [None]


# ---------------------------------------------------------------------------------------------------------------------
# Waiting for a phase


def phases(*names: str, **more: Any) -> Callable[[dict[str, Any]], dict[str, Any]]:
    """Answers to `status`: one phase after the other, and the last one again and again."""
    left = list(names)

    def answer(params: dict[str, Any]) -> dict[str, Any]:
        name = left.pop(0) if len(left) > 1 else left[0]
        return {"result": {"phase": name, "team": 0 if name in ("lobby", "playing") else None, **more}}

    return answer


def test_joining_ends_in_the_lobby(game: TapeServer, connect: Connect) -> None:
    game.answers["status"] = phases("idle", "connecting", "connecting", "lobby")
    assert connect(game).wait_for_phase("lobby", timeout=5.0).phase == "lobby"


def test_joining_fails_with_the_reason_of_the_game(game: TapeServer, connect: Connect) -> None:
    game.answers["status"] = phases("connecting", "idle", error="Wrong password")
    with pytest.raises(ApiError, match="Wrong password") as failed:
        connect(game).wait_for_phase("lobby", timeout=5.0)
    assert failed.value.code == "not_connected"


def test_joining_takes_too_long(game: TapeServer, connect: Connect) -> None:
    game.answers["status"] = phases("connecting")
    with pytest.raises(RequestTimeout, match="Still in phase connecting after 0.3 seconds, waited for lobby or playing"):
        connect(game).wait_for_phase("lobby", "playing", timeout=0.3)


def test_a_seat_is_waited_for(game: TapeServer, connect: Connect) -> None:
    """The lobby opens a moment before we get a team."""
    seats = [None, None, 3]
    game.answers["status"] = lambda params: {"result": {"phase": "lobby", "team": seats.pop(0) if len(seats) > 1 else seats[0]}}
    assert connect(game).wait_for_phase("lobby", timeout=5.0).team == 3


def test_a_spectator_has_no_team(server: Serve, connect: Connect) -> None:
    status = connect(server("spectator", "watching")).wait_for_phase("playing", timeout=5.0)
    assert status.spectator and status.team is None


def test_the_kit_leaves_no_threads_behind(game: TapeServer, connect: Connect) -> None:
    before = threading.active_count()
    for _ in range(5):
        with GameClient(port=game.port, timeout=5.0) as client:
            client.status()
    give_up = time.monotonic() + 5.0
    while threading.active_count() > before and time.monotonic() < give_up:
        time.sleep(0.01)
    assert threading.active_count() <= before, [thread.name for thread in threading.enumerate()]
    with pytest.raises(OSError), socket.create_connection(("127.0.0.1", game.port), timeout=0.5):
        game.refuse()
        socket.create_connection(("127.0.0.1", game.port), timeout=0.5)


def test_nobody_else_gets_the_port_of_a_game_that_is_away_for_a_while(game: TapeServer, connect: Connect) -> None:
    """Where these tests run several times at once, the game could not come back otherwise, or that of another run would answer in its place."""
    game.refuse()
    with pytest.raises(OSError), socket.socket() as other:
        other.bind(("127.0.0.1", game.port))
    game.open()
    assert connect(game).status().phase == game.world.answer("status", {})["result"]["phase"]
