"""A real game client for the tests in this folder. They are skipped where none can be started.

The client is the headless one (`defcon-headless`, found as `defcon client start` finds it: DEFCON_HEADLESS, the PATH, the
current folder, a build in the source tree). It gets a home of its own, so that it does not show up among the clients of
whoever runs the tests, and it is stopped at the end. DEFCON_TEST_PORT says at which port its API is (default: 5400, or any free one).
"""

from __future__ import annotations

import os
from typing import Iterator

import pytest

from defcon_ai import launcher
from defcon_ai.client import GameClient
from defcon_ai.errors import DefconError
from defcon_ai.models import Status


FIRST_PORT = 5400               # Where the clients of these tests listen if it is free, else anywhere. Never the usual port 5030: whoever forgets to
                                # name his own client talks to the one there, and would leave or stop a match of these tests


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    here = os.path.dirname(__file__)
    for item in items:
        if str(item.fspath).startswith(here):
            item.add_marker(pytest.mark.live)


@pytest.fixture(scope="session")
def client_info(tmp_path_factory: pytest.TempPathFactory) -> Iterator[launcher.ClientInfo]:
    """One headless client for the whole run."""
    before = os.environ.get("DEFCON_AI_HOME")
    os.environ["DEFCON_AI_HOME"] = str(tmp_path_factory.mktemp("defcon-ai-home"))
    try:
        try:
            info = launcher.start(name="Tester", port=int(os.environ.get("DEFCON_TEST_PORT") or 0) or launcher.free_port(FIRST_PORT), eyes=False)
        except DefconError as error:
            pytest.skip(f"no game client can be started here: {error.message}")
        try:
            yield info
        finally:
            launcher.stop(info)
    finally:
        if before is None:
            os.environ.pop("DEFCON_AI_HOME", None)
        else:
            os.environ["DEFCON_AI_HOME"] = before


def _to_idle(client: GameClient) -> None:
    if client.status().phase != "idle":
        client.leave()
        client.wait_for_phase("idle", timeout=20.0)


@pytest.fixture
def game(client_info: launcher.ClientInfo) -> Iterator[GameClient]:
    """A connection to the client, which is in no match before the test and in none after it."""
    with GameClient(port=client_info.port, name="tests") as client:
        _to_idle(client)
        try:
            yield client
        finally:
            try:
                _to_idle(client)
            except DefconError:
                pass


def start_match(client: GameClient, computer_players: int = 1, territory: str = "europe", speed: int = 20, options: dict[str, object] | None = None,
                timeout: float = 30.0) -> Status:
    """Hosts a match against computer players, takes a seat and waits until it runs."""
    from defcon_ai import session

    session.host(client, "Test match", None, computer_players, dict(options or {}))
    session.enter_lobby(client, "Tester", [territory], None, True)
    status = client.wait_for_phase("playing", timeout=timeout)
    client.set_speed(speed)
    return status


@pytest.fixture
def match(game: GameClient) -> GameClient:
    """A match against one computer player that has just begun, at speed 20. We hold Europe."""
    start_match(game)
    return game


@pytest.fixture(scope="module")
def shared_match(client_info: launcher.ClientInfo) -> Iterator[GameClient]:
    """One match for all tests of a module that only look: against one computer player, at the speed of real time, we hold Europe.

    Hosting a match takes several seconds, so tests that change nothing should share this one. Whoever gives orders takes `match`.
    """
    with GameClient(port=client_info.port, name="tests") as client:
        _to_idle(client)
        start_match(client, speed=1)
        try:
            yield client
        finally:
            try:
                _to_idle(client)
            except DefconError:
                pass
