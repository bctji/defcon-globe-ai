"""Events: their names, their numbers, waiting for them, and having them pushed. What each kind carries is held against contract.py wherever one is provoked."""

from __future__ import annotations

import re
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Iterator

import pytest

from .conftest import FIRST_PORT, start_match
from defcon_ai import launcher, mcp_server, session
from defcon_ai.client import GameClient
from defcon_ai.models import EVENT_NAMES
from defcon_ai.player import brain

from . import contract
from .contract import WAITED, drift, drift_of_events, eventually, guest_info, newest, nothing_drifted, raw_events, refusal, to_idle  # noqa: F401 - fixtures

MOST_IN_WAIT = 200
MOST_KEPT = 2000


@pytest.fixture(scope="module")
def running(client_info: launcher.ClientInfo) -> Iterator[GameClient]:
    """A match at the speed of real time. Tests may give orders in it, but none may count on what another one did."""
    with GameClient(port=client_info.port, name="tests") as client:
        to_idle(client)
        start_match(client, speed=1)
        eventually(lambda: client.status().speed == 1, "the match runs at speed 1")
        try:
            yield client
        finally:
            to_idle(client)


def make_events(client: GameClient, count: int) -> None:
    """Every new name of a player is a chat event for everybody, also for himself."""
    since = newest(client)
    for number in range(count):
        client.set_name(f"Name {since + number}")
    eventually(lambda: newest(client) >= since + count, f"{count} new names were announced", timeout=5.0 + count / 10)


# ---------------------------------------------------------------------------------------------------------------------
# Names


def test_the_engine_knows_the_events_that_the_package_knows(running: GameClient) -> None:
    message = refusal(running, "wait", until=["peace"]).message
    told = re.findall(r"\w+", message.partition("There are:")[2])
    assert told, f"the refusal does not list the events any more: {message}"
    assert set(told) == set(EVENT_NAMES), f"in the engine only: {set(told) - set(EVENT_NAMES)}, in models.EVENT_NAMES only: {set(EVENT_NAMES) - set(told)}"
    assert set(told) == contract.EVENT_DATA.keys() | set(contract.NEVER_SEEN)


@pytest.mark.parametrize("name", EVENT_NAMES)
def test_wait_accepts_every_name(running: GameClient, name: str) -> None:
    assert running.wait(until=[name], timeout_real=0.0).reason in ("timeout", "event")


@pytest.mark.parametrize("names", [mcp_server.URGENT, brain.URGENT, EVENT_NAMES])
def test_wait_accepts_the_lists_that_the_package_uses(running: GameClient, names: tuple[str, ...]) -> None:
    assert set(names) <= set(EVENT_NAMES)
    assert running.wait(seconds=0.1, until=names, timeout_real=1.0, since=newest(running)).reason in ("time", "event")


# ---------------------------------------------------------------------------------------------------------------------
# Waiting


def test_what_ends_a_wait(running: GameClient) -> None:
    since = newest(running)
    began = running.status().time
    waited = running.wait(seconds=1.0, until=["launch"])
    nothing_drifted(drift(WAITED, waited.raw, "wait"))
    assert waited.reason == "time" and waited.time >= began + 1.0
    assert running.wait(until=["launch"], timeout_real=0.3).reason == "timeout"
    with ThreadPoolExecutor(1) as other:
        waiting = other.submit(running.wait, until=["chat"], timeout_real=10.0)
        time.sleep(0.3)
        running.set_name("Waker")
        waited = waiting.result()
    assert waited.reason == "event" and waited.events[-1].event == "chat" and waited.last == waited.events[-1].seq > since


def test_since_counts_what_came_before(running: GameClient) -> None:
    """Nothing is missed between two calls. `last` of one answer is `since` of the next."""
    since = newest(running)
    make_events(running, 2)
    waited = running.wait(until=["chat"], timeout_real=5.0, since=since)
    assert waited.reason == "event" and [event.seq for event in waited.events] == [since + 1, since + 2] and waited.last == since + 2
    assert running.wait(until=["chat"], timeout_real=0.2, since=waited.last).reason == "timeout"
    assert running.wait(until=["chat"], timeout_real=0.2).events == [], "without `since` only what happens from now on counts"
    assert running.wait(until=["chat"], timeout_real=0.2, since=waited.last + 1000).reason == "timeout", "a number from another engine is no error"


def test_all_events_come_back_not_only_the_ones_waited_for(running: GameClient) -> None:
    since = newest(running)
    make_events(running, 1)
    waited = running.wait(until=["launch"], timeout_real=0.3, since=since)
    assert waited.reason == "timeout" and [event.event for event in waited.events] == ["chat"]


def test_wait_returns_the_latest_200_events_and_no_more(running: GameClient) -> None:
    """Whoever has to see all of them asks `events`, as board.py does."""
    since = newest(running)
    make_events(running, MOST_IN_WAIT + 5)
    waited = running.wait(until=["chat"], timeout_real=1.0, since=since)
    assert len(waited.events) == MOST_IN_WAIT and waited.events[-1].seq == waited.last >= since + MOST_IN_WAIT + 5


def test_a_wait_holds_up_its_own_connection_but_not_the_client(running: GameClient) -> None:
    with ThreadPoolExecutor(1) as other:
        waiting = other.submit(running.wait, timeout_real=1.5)
        time.sleep(0.2)
        began = time.monotonic()
        running.status()
        assert time.monotonic() - began < 0.5
        assert waiting.result().reason == "timeout"


# ---------------------------------------------------------------------------------------------------------------------
# Pushed events


def collect(client: GameClient, seconds: float) -> list[tuple[int, str]]:
    found, end = [], time.monotonic() + seconds
    while time.monotonic() < end:
        event = client.next_event(timeout=0.1)
        if event:
            found.append((event.seq, event.event))
    return found


def test_events_are_pushed_once_and_in_order(client_info: launcher.ClientInfo, running: GameClient) -> None:
    with GameClient(port=client_info.port, name="listener") as listener:
        listener.subscribe()
        assert collect(listener, 0.3) == [], "nothing of what was before"
        since = newest(running)
        make_events(running, 3)
        assert collect(listener, 1.0) == [(since + number, "chat") for number in (1, 2, 3)]
        nothing_drifted(drift_of_events(raw_events(running, since)))
        listener.subscribe(False)
        make_events(running, 1)
        assert collect(listener, 0.5) == [] or not listener._subscribed          # next_event subscribes again by itself


def test_nothing_is_missed_when_the_connection_breaks(client_info: launcher.ClientInfo, running: GameClient) -> None:
    with GameClient(port=client_info.port, name="listener") as listener:
        listener.subscribe()
        since = newest(running)
        assert listener._link is not None
        listener._link.close("cut by the test")
        make_events(running, 4)
        assert collect(listener, 2.0) == [(since + number, "chat") for number in (1, 2, 3, 4)]


def test_the_numbers_go_on_in_the_next_match(guest_info: launcher.ClientInfo) -> None:  # noqa: F811
    """One count for the life of the client. board.py and `subscribe` rely on it."""
    with GameClient(port=guest_info.port, name="guest") as guest:
        to_idle(guest)
        since = newest(guest)
        for name in ("First", "Second"):
            guest.host_game(name)
            guest.wait_for_phase("lobby")
            guest.leave()
            guest.wait_for_phase("idle")
        events = raw_events(guest, since)
        assert [event["seq"] for event in events] == list(range(since + 1, since + 1 + len(events)))
        assert [event["data"]["phase"] for event in events if event["event"] == "phase"] == ["connecting", "lobby", "idle"] * 2


def test_a_client_that_was_started_anew_counts_from_one(client_info: launcher.ClientInfo) -> None:
    """`GameClient` notices it and starts again from the beginning."""
    info = launcher.start(name="Again", port=launcher.free_port(FIRST_PORT), eyes=False)
    try:
        listener = GameClient(port=info.port, name="listener", reconnect_for=20.0)
        with listener, GameClient(port=info.port, name="orders") as other:
            listener.subscribe()
            for name in ("Before", "And once more"):        # The first events of all game clients are alike, word for word. Only one that has had more than the new one is known to be another
                other.host_game(name)
                other.wait_for_phase("lobby")
                other.leave()
                other.wait_for_phase("idle")
            before = collect(listener, 1.0)
            assert before and before[0] == (1, "phase") and before[-1][0] > 5
            launcher.stop(info)
            info = launcher.start(name="Again", port=info.port, eyes=False)
            with GameClient(port=info.port, name="orders") as fresh:
                fresh.host_game("After")
                fresh.wait_for_phase("lobby")
                assert collect(listener, 3.0)[:2] == [(1, "phase"), (2, "phase")]
    finally:
        launcher.stop(info)


# ---------------------------------------------------------------------------------------------------------------------
# Somebody who comes late


def test_who_joins_a_running_match_only_watches(running: GameClient, guest_info: launcher.ClientInfo) -> None:  # noqa: F811
    """`join_match` of the MCP server says "You joined a match that is running already" - but such a seat has no team and takes no orders."""
    connection = running.status().connection
    assert connection is not None
    with GameClient(port=guest_info.port, name="guest") as guest:
        status = session.join(guest, f"127.0.0.1:{connection.port}")
        try:
            assert (status.phase, status.team, status.spectator) == ("playing", None, True)
            state = guest.state()
            nothing_drifted(drift(contract.STATE, state.raw, "state of a spectator"))
            assert state.me is None and state.units == [] and status.speeds_allowed == []
            contract.refused_with(guest, "not_permitted", "set_speed", speed=1)
            contract.refused_with(guest, "not_permitted", "place", type="silo", lon=10, lat=50)
            contract.refused_with(guest, "not_permitted", "measure", **{"from": {"lon": 0, "lat": 0}, "to": {"lon": 1, "lat": 1}})
            eventually(lambda: "Guest" in running.status().spectators, "the others see who watches, a moment later also by his name")

            # He sees everything, from the first minute on
            contract.place_some(running, silos=1, radars=0, airbases=0, ships=())
            enemies = eventually(lambda: guest.state("enemies").enemies, "the spectator sees the silo that was placed")
            assert "silo" in {enemy.type for enemy in enemies}
            nothing_drifted(contract.drift_of_all(contract.ENEMY, (enemy.raw for enemy in enemies), "state.enemies"))

            since = newest(running)
            guest.chat("hello from the gallery")
            said = contract.an_event(running, since, "chat", to="spectators")["data"]
            assert said["from"] is None and said["name"] == "Guest" and said["text"] == "hello from the gallery", "a spectator has a name, but no team"
        finally:
            to_idle(guest)
