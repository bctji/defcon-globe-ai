"""Events that the game pushes: each comes once, in order and without a gap, whatever happens to the connection.

What happens in these tests is what happened in the recorded match, more than a thousand events. The server lets it happen piece by piece.
"""

from __future__ import annotations

import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from typing import Any, Callable

import pytest

from defcon_ai import client as client_module
from defcon_ai.board import NUCLEAR, nuclear_hit
from defcon_ai.client import GameClient
from defcon_ai.errors import ConnectionLost, DefconError, NotReachable
from defcon_ai.models import Event
from defcon_testkit import defect
from defcon_testkit.server import TapeServer, Trouble
from defcon_testkit.tape import tape

Serve = Callable[..., TapeServer]
Connect = Callable[..., GameClient]


@pytest.fixture
def story() -> list[dict[str, Any]]:
    """Everything that happened in the recorded match."""
    return tape("match").events


def take(client: GameClient, count: int, timeout: float = 5.0) -> list[int]:
    """Numbers of the next events, as many as come."""
    found = []
    while len(found) < count:
        event = client.next_event(timeout)
        if event is None:
            break
        found.append(event.seq)
    return found


def numbers(events: list[dict[str, Any]]) -> list[int]:
    return [event["seq"] for event in events]


def test_what_was_before_is_not_pushed(server: Serve, connect: Connect) -> None:
    game = server()
    client = connect(game)
    client.subscribe()
    happened = game.happen(3)
    first = client.next_event(5.0)
    assert first is not None and first.raw == happened[0]
    assert take(client, 2) == numbers(happened[1:])
    assert client.next_event(0.05) is None


def test_the_first_look_for_events_subscribes(server: Serve, connect: Connect) -> None:
    game = server()
    client = connect(game)
    assert client.next_event(0.01) is None
    assert game.asked("subscribe") == [{"on": True}]
    client.subscribe()
    assert len(game.asked("subscribe")) == 1, "once is enough"


def test_a_whole_match_over_a_connection_that_breaks_again_and_again(server: Serve, connect: Connect, story: list[dict[str, Any]]) -> None:
    """Some of it happens while the client listens, some while it is away and has to be fetched."""
    game = server(events=story)
    client = connect(game, reconnect_for=10.0)
    client.subscribe()
    dice = random.Random(3)
    told: list[int] = []
    left = len(story)
    while left:
        away = dice.random() < 0.25
        if away:
            game.refuse()
            game.cut()
        portion = game.happen(dice.choice((1, 3, 20, 150)))
        left -= len(portion)
        if away:
            game.open()
        told += take(client, len(portion))
        assert told == numbers(story[:len(told)]) and len(told) == len(story) - left, f"after event {told[-1] if told else 0}"
    assert client.next_event(0.05) is None
    assert len(game.greeted) > 3, "it did break"


def test_what_is_pushed_while_the_past_is_fetched_comes_once(server: Serve, connect: Connect, story: list[dict[str, Any]]) -> None:
    """The answer to `events` and the pushed events overlap: the client has both, and has to tell them apart by their numbers."""
    game = server(events=story)
    game.happen(10)
    client = connect(game)
    client.subscribe()
    more = [5]

    def while_asked(params: dict[str, Any]) -> dict[str, Any]:
        if more:
            game.happen(more.pop())                     # Pushed before the answer is sent, and part of the answer too
        return game._events(params)

    game.answers["events"] = while_asked
    game.cut()                                          # So that it has to catch up
    assert take(client, 5) == [11, 12, 13, 14, 15]
    game.happen(1)
    assert take(client, 1) == [16]


@defect("client.py:334-338", "between the end of `_catching_up` and the delivery of what was missed, an event that is pushed goes first, and everything that was missed is dropped as old")
def test_an_event_that_comes_at_the_worst_moment_costs_nothing(server: Serve, connect: Connect, story: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch) -> None:
    """The thread that reads the connection is faster than the one that has fetched the past and is about to hand it over."""
    game = server(events=story)
    game.happen(10)
    client = connect(game)
    client.subscribe()

    def slowly(events: list[Event], **options: Any) -> list[Event]:
        """Takes the place of `sorted` in the module, just before the events are handed over."""
        if len(events) == 3:
            client._take_event(Event.read(story[13]))   # What the reading thread does with an event that arrives now
        return sorted(events, **options)

    monkeypatch.setattr(client_module, "sorted", slowly, raising=False)
    game.refuse()
    game.cut()
    game.happen(3)
    game.open()
    assert take(client, 4, timeout=1.0) == [11, 12, 13, 14]


# ---------------------------------------------------------------------------------------------------------------------
# A game client that was started anew


def renumbered(events: list[dict[str, Any]], shift: int) -> list[dict[str, Any]]:
    return [{**event, "seq": event["seq"] - shift} for event in events]


@pytest.mark.parametrize("already", [3, 40], ids=["fewer than before", "more than before"])
def test_a_new_game_client_counts_from_the_beginning(server: Serve, connect: Connect, story: list[dict[str, Any]], already: int) -> None:
    """The new one has events of its own, with numbers that the client has seen before. None of them may get lost."""
    game = server(events=story)
    game.happen(20)
    client = connect(game)
    client.subscribe()
    anew = renumbered(story[100:200], story[99]["seq"])
    game.refuse()
    game.restart(anew)
    game.happen(already)
    game.open()
    assert take(client, already) == numbers(anew[:already])
    game.happen(2)
    assert take(client, 2) == numbers(anew[already:already + 2])


def test_a_game_that_has_forgotten_the_oldest_events_is_still_the_same(server: Serve, connect: Connect, story: list[dict[str, Any]]) -> None:
    game = server(events=story)
    game.happen(20)
    client = connect(game)
    client.subscribe()
    game.refuse()
    game.cut()
    game.happen(30)
    del game._past[:25]                                 # The game keeps only the latest ones
    game.open()
    assert take(client, 25) == numbers(story[25:50]), "what is left is told once, and nothing is told again"


@defect("client.py:346", "the comparison leaves out what the event says. In the lobby all events have the time 0, so the first events of a new game client pass for the old ones")
def test_a_new_lobby_is_not_taken_for_the_old_one(server: Serve, connect: Connect, story: list[dict[str, Any]]) -> None:
    game = server(events=story)
    game.happen(3)
    assert game.happened()[-1]["event"] == "chat"
    client = connect(game)
    client.subscribe()
    game.refuse()
    game.restart([{**story[0]}, {**story[1]}, {**story[2], "data": {**story[2]["data"], "text": "Somebody else has joined the game"}}])
    game.happen(3)
    game.open()
    assert take(client, 3, timeout=0.5) == [1, 2, 3]


# ---------------------------------------------------------------------------------------------------------------------
# Listening


def test_nothing_is_pushed_after_the_subscription_has_ended(server: Serve, connect: Connect) -> None:
    game = server()
    client = connect(game)
    client.subscribe()
    game.happen(1)
    assert len(take(client, 1)) == 1
    client.subscribe(False)
    game.happen(5)
    assert client.status().phase == "playing"
    assert not client._events


def test_whoever_only_listens_is_connected_again(server: Serve, connect: Connect) -> None:
    """No request is made that would connect again."""
    game = server()
    client = connect(game)
    client.subscribe()
    game.cut()
    happened = game.happen(2)
    assert take(client, 2) == numbers(happened)


def test_several_can_listen(server: Serve, connect: Connect, story: list[dict[str, Any]]) -> None:
    """Every event goes to one of the threads."""
    game = server(events=story[:300])
    client = connect(game)
    client.subscribe()
    game.happen(300)

    def listen() -> list[int]:
        found = []
        while (event := client.next_event(0.3)) is not None:
            found.append(event.seq)
        return found

    with ThreadPoolExecutor(4) as pool:
        heard = [done.result(timeout=20.0) for done in [pool.submit(listen) for _ in range(4)]]
    assert sorted(number for part in heard for number in part) == numbers(story[:300])
    assert all(part == sorted(part) for part in heard)


def test_the_stream_ends_when_the_client_is_closed(server: Serve, connect: Connect) -> None:
    game = server()
    client = connect(game)
    client.subscribe()
    game.happen(2)
    heard: list[int] = []

    def listen() -> None:
        for event in client.iter_events():
            heard.append(event.seq)

    listener = threading.Thread(target=listen)
    listener.start()
    give_up = time.monotonic() + 5.0
    while len(heard) < 2 and time.monotonic() < give_up:
        time.sleep(0.005)
    client.close()
    listener.join(timeout=5.0)
    assert not listener.is_alive()
    assert len(heard) == 2


def test_the_stream_fails_when_the_game_is_gone_for_good(server: Serve, connect: Connect) -> None:
    game = server()
    client = connect(game, reconnect_for=0.3)
    client.subscribe()
    game.refuse()
    game.cut()
    with pytest.raises(NotReachable):
        next(client.iter_events())


@defect("client.py:364-370", "without a timeout nobody is told that the game is gone for good, and the caller waits for ever", raises=TimeoutError)
def test_waiting_without_an_end_ends_when_the_game_is_gone_for_good(server: Serve, connect: Connect) -> None:
    game = server()
    client = connect(game, reconnect_for=0.2)
    client.subscribe()
    game.refuse()
    game.cut()
    with ThreadPoolExecutor(1) as pool:
        waiting = pool.submit(client.next_event)
        try:
            with pytest.raises(DefconError):
                waiting.result(timeout=1.5)
        finally:
            client.close()                              # Which is what ends it


@defect("client.py:298-307", "what `subscribe` asks for is not repeated on a new connection, although it only looks", raises=ConnectionLost)
@pytest.mark.parametrize("method", ["events", "subscribe"])
def test_subscribing_survives_a_break(server: Serve, connect: Connect, method: str) -> None:
    game = server()
    client = connect(game)
    game.trouble(method, Trouble.DROP)
    client.subscribe()
    happened = game.happen(1)
    assert take(client, 1) == numbers(happened)


def test_past_events_can_be_read_in_portions(server: Serve, connect: Connect, story: list[dict[str, Any]]) -> None:
    game = server(events=story)
    game.happen(250)
    client = connect(game)
    first, last = client.events(0, 100)
    assert [event.seq for event in first] == numbers(story[:100]) and last == 100
    rest, last = client.events(last, 500)
    assert [event.seq for event in rest] == numbers(story[100:250]) and last == 250
    assert client.events(last, 500) == ([], 250)


@pytest.mark.parametrize("name", ["match", "russia", "tools"])
def test_nuclear_weapons_kill_much_more_than_wrecks(name: str) -> None:
    """Of 650 recorded hits on cities three were by something else. The line between them has to stay clear of both."""
    shares = {}
    for event in tape(name).events:
        people = event["data"]["deaths"] + event["data"]["left"] if event["event"] == "city_hit" else 0
        if people >= 5e5:                       # Smaller numbers are rounded too much
            shares[event["seq"]] = event["data"]["deaths"] / people
            assert nuclear_hit(Event.read(event)) == (shares[event["seq"]] > NUCLEAR)
    wrecks = [share for share in shares.values() if share < NUCLEAR]
    assert len(wrecks) == 1 and wrecks[0] < 0.8 * NUCLEAR and min(share for share in shares.values() if share > NUCLEAR) > 1.6 * NUCLEAR
