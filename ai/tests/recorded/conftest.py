"""What the tests against recordings share."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Callable, Iterator

import pytest

from defcon_ai import session, toolbox
from defcon_ai.board import Board
from defcon_ai.client import GameClient
from defcon_ai.toolbox import Toolbox
from defcon_testkit import leave_the_home_folder_alone, leave_the_usual_port_alone
from defcon_testkit.honest import pytest_runtest_logreport, pytest_runtest_makereport, pytest_terminal_summary  # noqa: F401 (a test for a known mistake has to fail at its claim)
from defcon_testkit.server import TapeServer
from defcon_testkit.tape import Call, Tape
from defcon_testkit.world import Clock, RecordedClient, World


@pytest.fixture(autouse=True)
def _nobody_elses_game(monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory) -> None:
    leave_the_usual_port_alone(monkeypatch)
    leave_the_home_folder_alone(monkeypatch, tmp_path_factory)


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    """The tools do not wait for real."""
    clock = Clock()
    for module in (toolbox, session):
        monkeypatch.setattr(module, "time", clock)
    return clock


@pytest.fixture
def world_at() -> Callable[..., World]:
    return World.at


@pytest.fixture
def seat(clock: Clock) -> Callable[..., SimpleNamespace]:
    """A seat at a moment of a tape: `seat("match", "defcon3_scouting")` has the world, the client, the board (read once), the reporter
    and the tools. `obliging`: every order is accepted, see `World`."""

    def sit(source: str | Tape, moment: str, obliging: bool = False, **options: Any) -> SimpleNamespace:
        world = World.at(source, moment, obliging)
        client = RecordedClient(world)
        board = Board(client)
        board.refresh()
        tools = Toolbox(board, **options)
        return SimpleNamespace(world=world, client=client, board=board, reporter=tools.reporter, tools=tools)

    return sit


@pytest.fixture
def server() -> Iterator[Callable[..., TapeServer]]:
    """Starts servers that speak from a tape, and stops them after the test."""
    running: list[TapeServer] = []

    def start(source: str | Tape = "match", moment: str | Call = "defcon3_scouting", obliging: bool = False, **options: Any) -> TapeServer:
        running.append(TapeServer(World.during(source, moment) if isinstance(moment, Call) else World.at(source, moment, obliging), **options))
        return running[-1]

    yield start
    for one in running:
        one.close()


@pytest.fixture
def connect() -> Iterator[Callable[..., GameClient]]:
    """Connects to such a server, with short patience, and lets go after the test."""
    clients: list[GameClient] = []

    def call(server: TapeServer, **options: Any) -> GameClient:
        clients.append(GameClient(port=server.port, **{"timeout": 5.0, "reconnect_for": 5.0, "name": "test", **options}))
        return clients[-1]

    yield call
    for client in clients:
        client.close()
