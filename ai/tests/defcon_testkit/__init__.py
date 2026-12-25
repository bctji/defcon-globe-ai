"""Helpers for the tests in `unit`, `recorded` and `live`.

The three folders stand on their own feet, each with its own `conftest.py`, and nothing lives directly in `tests`:

    unit        pure Python, no game and no network
    recorded    answers that a real game client gave, played back from files in `recorded/data`
    live        a real game client (`defcon-headless`, or the game itself) that is started for the tests,
                skipped where none can be found

Tests that take more than half a minute are marked `slow` and run only when DEFCON_TEST_SLOW is set.

    tape.py       the format of the recordings
    proxy.py      records any program that talks to a game client
    record.py     makes the recordings in `recorded/data`
    world.py      what the game would answer at a moment of a recording, and a `GameClient` that asks it
    server.py     the same as a TCP server, which can misbehave on purpose
    golden.py     texts that were read and found good
    honest.py     a test for a known mistake has to fail where it says how it should be, and nowhere else
"""

from __future__ import annotations

import functools
import hashlib
import itertools
import json
import os
import socket
from pathlib import Path
from typing import Any

import pytest

from defcon_ai.client import DEFAULT_PORT

from .honest import Mistake

TESTS = Path(__file__).resolve().parent.parent
DATA = TESTS / "recorded" / "data"
KNOWN = DATA / "known.json"

slow = pytest.mark.skipif(not os.environ.get("DEFCON_TEST_SLOW"), reason="slow: set DEFCON_TEST_SLOW=1 to run it")


def _through_wine() -> bool:
    """Whether this is a Python for Windows that runs through Wine."""
    if os.name != "nt":
        return False
    import ctypes

    return hasattr(ctypes.windll.ntdll, "wine_get_version")         # type: ignore[attr-defined]


not_through_wine = pytest.mark.skipif(_through_wine(), reason="many connections that break at once end the server of Wine (an assertion in server/sock.c, sock_poll_event), and with it every "
                                                              "program of the same prefix, other people's game clients too")


def defect(where: str, what: str, raises: type[BaseException] | tuple[type[BaseException], ...] = (AssertionError, pytest.fail.Exception),
           at: str | tuple[str, ...] | None = None) -> pytest.MarkDecorator:
    """Marks a test that shows a mistake which is still there: the test says how it should be, and is expected to fail. When the mistake
    is mended the test passes, pytest says so (`strict`), and the mark has to go. A failure counts only if it is the right one: at the last
    statement of the test, or at a line with `at` (or one of several) in it, and with one of the exceptions in `raises` (see honest.py)."""
    reason = Mistake(f"{where}: {what}")
    reason.at = at
    return pytest.mark.xfail(strict=True, raises=raises, reason=reason)


def knows(*names: str) -> pytest.MarkDecorator:
    """Marks a test that knows the match on a tape by heart: numbers, names and times that no other match has. No two are the same, so when somebody has recorded that tape anew the test is skipped, and
    says why, instead of failing for no reason. Better is a test that holds for every match: it looks up on the tape who fought whom, or says what it needs (`World.suppose`).

    recorded/data/known.json has the matches that are known, by a sum over the file. Who makes a new tape and brings these tests in line with it writes it down there: python -m defcon_testkit.tape --known
    """
    known = json.loads(KNOWN.read_text(encoding="utf-8")) if KNOWN.exists() else {}
    strange = [name for name in names if known.get(name) != sum_of(name)]
    return pytest.mark.skipif(bool(strange), reason=f"knows by heart the match that was on the tape {' and '.join(strange)}, and there is another one on it now")


@functools.lru_cache(maxsize=None)
def sum_of(name: str) -> str:
    """A tape in twelve letters."""
    file = DATA / f"{name}.tape.xz"
    return hashlib.sha256(file.read_bytes()).hexdigest()[:12] if file.exists() else ""


def leave_the_usual_port_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    """For the tests that need no game: nobody answers at the usual port, even if somebody plays there while they run. What takes the default
    address by mistake would otherwise end up in his match."""
    connect = socket.create_connection

    def create_connection(address: tuple[str, int], *arguments: Any, **options: Any) -> socket.socket:
        if address[1] == DEFAULT_PORT:
            raise ConnectionRefusedError("Tests that need no game keep away from the usual port.")
        return connect(address, *arguments, **options)

    monkeypatch.setattr(socket, "create_connection", create_connection)


def leave_the_home_folder_alone(monkeypatch: pytest.MonkeyPatch, factory: pytest.TempPathFactory) -> None:
    """For the same tests: what the package writes down by itself (seats, logbooks, clients) goes into a folder of this one test, and not among the files of whoever runs
    it. Nothing is made there before something is written."""
    monkeypatch.setenv("DEFCON_AI_HOME", str(factory.getbasetemp() / "homes" / str(next(_homes))))


_homes = itertools.count()
