"""The `defcon` command without a game: the clients on this computer, a disk that is full, a match that somebody has paused, and what is asked at the terminal."""

from __future__ import annotations

import contextlib
import errno
import getpass
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Iterator

import pytest

from defcon_ai import cli, doctor, launcher, session, toolbox
from defcon_ai.doctor import Finding
from defcon_ai.doctrine import Doctrine
from defcon_ai.errors import ApiError
from defcon_ai.launcher import ClientInfo, InUse
from defcon_ai.models import Spot, Status
from defcon_testkit import defect
from defcon_testkit.world import Clock

from .small_game import SmallGame

# ---------------------------------------------------------------------------------------------------------------------
# Game clients on this computer


class Clients:
    """Those that run here, at ports 5030 and 5031. In the first one another program plays."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.ports = [5030, 5031]
        monkeypatch.setattr(launcher, "running", lambda: [ClientInfo(1, port, "", [], "", 0.0) for port in self.ports])
        monkeypatch.setattr(launcher, "stop", self.stop)

    def stop(self, info: ClientInfo, timeout: float = 5.0, force: bool = False) -> None:
        if info.port == 5030 and not force:
            raise InUse("defcon-mcp plays in it.")
        self.ports.remove(info.port)


@pytest.fixture
def clients(monkeypatch: pytest.MonkeyPatch) -> Clients:
    return Clients(monkeypatch)


@pytest.mark.parametrize("words, code, left, said", [
    ([], 1, [5030, 5031], "There are 2 clients. Say which with --port, or use --all."),
    (["--all"], 0, [5030], "Stopped 5031.\nLeft alone: 5030. defcon-mcp plays in it. To stop it all the same: defcon client stop --port 5030"),
    (["--port", "5030"], 0, [5031], "Stopped 5030."),
], ids=["nothing", "all", "one"])
def test_only_what_was_meant_is_stopped(clients: Clients, capsys: pytest.CaptureFixture[str], words: list[str], code: int, left: list[int], said: str) -> None:
    """A client takes its match with it, and that of its host for everybody."""
    assert cli.main(["client", "stop", *words]) == code and clients.ports == left
    printed = capsys.readouterr()
    assert (printed.out + printed.err).strip() == said


@defect("cli.py:590-605", "when no client has the port that was named, the answer is that none runs at all, and the exit code says that all is well. The client that was meant "
                          "runs on")
def test_a_port_that_no_client_has_is_not_stopped(clients: Clients, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["client", "stop", "--port", "5032"]) == 1
    assert "No client is running" not in "".join(capsys.readouterr())


@pytest.mark.parametrize("words, starts, mark, code", [([], True, "ok", 0), (["--no-start"], False, "bad", 1)], ids=["usual", "no start"])
def test_the_doctor_starts_a_client_only_if_it_may(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], words: list[str], starts: bool, mark: Any,
                                                   code: int) -> None:
    asked: list[bool] = []

    def examine(start: bool = True) -> list[Finding]:
        asked.append(start)
        return [Finding(mark, "The headless game client.")]

    monkeypatch.setattr(doctor, "examine", examine)
    assert cli.main(["doctor", *words]) == code and asked == [starts]
    assert "The headless game client." in capsys.readouterr().out


# ---------------------------------------------------------------------------------------------------------------------
# Orders in a file


def test_orders_that_cannot_be_written_to_the_end_leave_the_earlier_ones_in_force(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The disk is full in the middle of it. An autopilot that looks into the file then, or at the moment in which it is being written, must not find half of them."""
    file = tmp_path / "orders.json"
    stamp = cli._save_orders(Doctrine(release="hold"), file)

    def half(self: Path, text: str, *_: Any, **__: Any) -> int:
        with self.open("w", encoding="utf-8") as out:
            out.write(text[:len(text) // 2])
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(Path, "write_text", half)
    with contextlib.suppress(OSError):
        cli._save_orders(Doctrine(release="at_once"), file)
    assert cli._orders_if_changed(file, stamp - 1) == (stamp, Doctrine(release="hold"))


# ---------------------------------------------------------------------------------------------------------------------
# A match that stands still


class Paused(SmallGame):
    """Somebody has stopped the match half a minute before DEFCON 3, and two silos are not placed yet. The game takes no orders until it goes on."""

    def __init__(self) -> None:
        super().__init__(defcon=4, time=690.0)
        self.speed, self.soon, self.units_left = 0.0, 30.0, {"silo": 2}

    def suggest_placement(self, type: str, count: int = 1, near: tuple[float, float] | None = None) -> list[Spot]:
        return [Spot(lon=5.0 * number, lat=45.0) for number in range(count)]

    def place(self, type: str, lon: float, lat: float) -> None:
        if not self.speed:
            raise ApiError("The game is paused.", "not_possible")
        self.units_left[type] -= 1
        self.units.append({"id": 100 + len(self.units), "type": type, "lon": lon, "lat": lat, "state": "defend", "nukes": 20, "queue": 0, "life": 25})


@defect("cli.py:478", "the reflexes are asked in a match that stands still, too, as neither the seat nor the autopilot is. Every order is refused then: somebody reads that what "
                      "was left has been placed, followed by five refusals, and the reflexes, which count them, never place anything again")
def test_nothing_is_ordered_at_a_shell_while_the_match_stands_still(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    monkeypatch.setenv("DEFCON_AI_HOME", str(tmp_path))
    game = Paused()

    def meanwhile() -> Iterator[None]:
        game.speed = 5.0
        yield
        game.phase = "finished"
        yield

    story = meanwhile()
    monkeypatch.setattr(cli, "time", SimpleNamespace(sleep=lambda _: next(story)))
    monkeypatch.setattr(toolbox, "time", Clock())   # It waits until the game shows what was ordered
    commands = cli.Commands(cli.build_parser().parse_args(["autopilot"]), cli.Printer(False, "never"))
    commands._client = game                         # type: ignore[assignment]
    assert commands.autopilot() == 0 and game.units_left == {"silo": 0}
    assert "Refused" not in capsys.readouterr().out


# ---------------------------------------------------------------------------------------------------------------------
# Asked at the terminal


@defect("cli.py:175-176", "the password is asked for once more after the match was opened, only to say in the invitation that there is one. Whoever gives up at this second "
                          "question has an open match, and nothing of --name, --territory and --ready was done")
def test_a_password_is_asked_for_once(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    asked: list[str] = []

    def ask(prompt: str) -> str:
        asked.append(prompt)
        return "sesame"

    def host(client: Any, name: str | None, password: str | None, *_: Any) -> tuple[Status, int]:
        assert password == "sesame"
        return client.status(), 5010

    monkeypatch.setattr(getpass, "getpass", ask)
    monkeypatch.setattr(session, "host", host)
    monkeypatch.setattr(session, "time", Clock())
    game = SmallGame()
    game.phase = "lobby"
    commands = cli.Commands(cli.build_parser().parse_args(["host", "--ask-password"]), cli.Printer(False, "never"))
    commands._client = game                         # type: ignore[assignment]
    assert commands.host() == 0 and "with the password" in capsys.readouterr().out
    assert asked == ["Password of the match: "]
