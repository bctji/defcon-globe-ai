"""Game clients that do not answer: on a busy computer that can take longer than anybody waits, and one that hangs has to be stopped more than any other."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from dataclasses import asdict
from pathlib import Path
from typing import Callable, Iterator

import pytest

from defcon_ai import cli, launcher
from defcon_ai.launcher import ClientInfo

SILENT = "import socket, sys, time\nlistener = socket.create_server(('127.0.0.1', int(sys.argv[1])))\nprint('ready', flush=True)\ntime.sleep(60)\n"


@pytest.fixture
def silent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[..., ClientInfo]]:
    """`silent()`: a client of ours that listens and never says a word. `silent(born=0)`: the file about it is from an earlier version."""
    for name in ("DEFCON_API", "DEFCON_API_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DEFCON_AI_HOME", str(tmp_path))
    monkeypatch.setattr(launcher.GameClient.__init__, "__defaults__", tuple(0.2 if value == 10.0 else value for value in launcher.GameClient.__init__.__defaults__ or ()))
    processes: list[subprocess.Popen[str]] = []

    def begin(born: int | None = None) -> ClientInfo:
        with socket.create_server(("127.0.0.1", 0)) as free:
            port = free.getsockname()[1]
        process = subprocess.Popen([sys.executable, "-c", SILENT, str(port)], stdout=subprocess.PIPE, text=True)
        processes.append(process)
        assert process.stdout is not None and process.stdout.readline() == "ready\n"
        log = tmp_path / f"{port}.log"
        log.write_text("Reading the map\n", encoding="utf-8")
        info = ClientInfo(process.pid, port, "", [], str(log), time.time(), launcher._born(process.pid) if born is None else born)
        info.file.parent.mkdir(exist_ok=True)
        info.file.write_text(json.dumps(asdict(info)), encoding="utf-8")
        return info

    yield begin
    for process in processes:
        process.kill()
        process.wait()


def test_a_client_that_hangs_is_stopped_and_that_is_said(silent: Callable[..., ClientInfo], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """"No client is running that was started here" was said while two were running, and they went on running."""
    one, other = silent(), silent()
    monkeypatch.setattr(launcher.stop, "__defaults__", (0.2, False))
    assert launcher.running() == [], "nobody can play in them now"
    assert cli.main(["client", "stop", "--all"]) == 0
    assert capsys.readouterr().out.strip() == f"Stopped {', '.join(str(port) for port in sorted((one.port, other.port), key=str))}."
    give_up = time.monotonic() + 10.0
    while (launcher._lives(one.pid, one.born) or launcher._lives(other.pid, other.born)) and time.monotonic() < give_up:
        time.sleep(0.02)
    assert launcher.started_here() == [] and not one.file.exists() and not other.file.exists()


def test_a_client_that_does_not_answer_is_in_the_list(silent: Callable[..., ClientInfo], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    info = silent()
    real = cli.GameClient
    monkeypatch.setattr(cli, "GameClient", lambda **options: real(**{**options, "timeout": 0.2}))
    assert cli.main(["client", "list"]) == 0
    line = capsys.readouterr().out.splitlines()[-1]
    assert str(info.port) in line and str(info.pid) in line and "no answer in 5 s" in line and info.log in line
    assert cli.main(["--json", "client", "list"]) == 0
    assert [(entry["port"], entry["phase"]) for entry in json.loads(capsys.readouterr().out)["clients"]] == [(info.port, None)]
    assert cli.main(["client", "log"]) == 0 and "Reading the map" in capsys.readouterr().out, "what it says is what one wants to know then"


def test_a_number_from_an_old_file_is_nobody_that_we_may_end(silent: Callable[..., ClientInfo]) -> None:
    """The number of a process is given to another one later. Without the time of its birth only an answer tells that it is ours."""
    info = ClientInfo(os.getpid(), 9, "", [], "", 0.0)              # Nobody is at this port, and the process is this one
    info.file.parent.mkdir(exist_ok=True)
    info.file.write_text(json.dumps(asdict(info)), encoding="utf-8")
    answering = silent(born=0)
    assert [known.port for known in launcher.started_here()] == [answering.port] and not info.file.exists()


def test_what_has_ended_is_forgotten(silent: Callable[..., ClientInfo], capsys: pytest.CaptureFixture[str]) -> None:
    info = silent()
    os.kill(info.pid, 9)
    while launcher._lives(info.pid, info.born):
        time.sleep(0.01)
    assert launcher.started_here() == [] and not info.file.exists()
    assert cli.main(["client", "stop", "--all"]) == 0 and "No client is running that was started here." in capsys.readouterr().out
