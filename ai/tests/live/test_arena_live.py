"""Tiny tournaments on real game clients: the arena starts them, plays, writes everything down, and leaves nothing behind.

Everything here runs the command itself, `python -m defcon_ai.arena`, as somebody at a terminal would. Two short matches take about 40 seconds."""

from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

import defcon_ai
from defcon_ai import launcher
from defcon_ai.errors import DefconError
from defcon_testkit import slow

FIRST_PORT = int(os.environ.get("DEFCON_TEST_ARENA_PORT", "5280"))


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A home of our own, so that every client in it is one that the arena started."""
    try:
        launcher.find_program()
    except DefconError as error:
        pytest.skip(f"no game client can be started here: {error.message}")
    monkeypatch.setenv("DEFCON_AI_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("PYTHONPATH", str(Path(defcon_ai.__file__).resolve().parent.parent))
    return tmp_path


def _start(home: Path, *words: str) -> subprocess.Popen[str]:
    return subprocess.Popen([sys.executable, "-m", "defcon_ai.arena", *words, "--first-port", str(FIRST_PORT)], cwd=home, text=True, encoding="utf-8",
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)


def _results(file: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in file.read_text(encoding="utf-8").splitlines()]


def _nobody_answers() -> bool:
    for port in range(FIRST_PORT, FIRST_PORT + 8):
        with socket.socket() as probe:
            probe.settimeout(0.5)
            if probe.connect_ex(("127.0.0.1", port)) == 0:
                return False
    return True


def test_two_matches_at_once(home: Path) -> None:
    """The rules and the reflexes on the same deal, until just after DEFCON 4: long enough to build."""
    out = home / "results.jsonl"
    arena = _start(home, "play", "--matches", "2", "--at-once", "2", "--apart", "--pilot", "autopilot:fierceness=1", "--pilot", "reflexes", "--ai", "1", "--territory", "africa",
                   "--game-limit", "400", "--record", "--out", str(out))
    text, _ = arena.communicate(timeout=120)
    assert arena.returncode == 0, text
    assert "2 matches: 2 game limit" in text

    results = {result["pilots"][0]["name"]: result for result in _results(out)}
    rules, reflexes = results["autopilot:fierceness=1"], results["reflexes"]
    assert rules["ended"] == reflexes["ended"] == "game limit" and not rules["trouble"] and not reflexes["trouble"]
    assert rules["deal"] == reflexes["deal"] and rules["seed"] == reflexes["seed"] == sum((rules["deal"] + team) % 256 for team in (0, 1))
    assert [team["territory"] for team in rules["teams"]] == [team["territory"] for team in reflexes["teams"]]      # The same deal
    assert rules["teams"][0]["territory"] == "africa" and rules["teams"][0]["pilot"] == "autopilot:fierceness=1"
    assert rules["pilots"][0]["placed"] == {"silo": 6, "radar": 7, "airbase": 4, "battleship": 12, "carrier": 12, "sub": 12}
    assert reflexes["pilots"][0]["placed"] == {}                    # They only step in when DEFCON 3 is near
    assert rules["pilots"][0]["settings"] == {"fierceness": 1.0}

    folder = home / "results"
    assert (folder / "code" / rules["pilots"][0]["code"] / "defcon_ai" / "autopilot.py").is_file()
    assert "Placed 6 silo" in (folder / "0001-autopilot_fierceness_1.log").read_text(encoding="utf-8")
    assert (folder / "0001-autopilot_fierceness_1.api.jsonl.gz").stat().st_size > 1000
    assert launcher.running() == [] and _nobody_answers()


def test_two_pilots_in_one_match_one_of_them_a_program_of_its_own(home: Path) -> None:
    out = home / "results.jsonl"
    program = home / "watch.py"
    program.write_text("import sys\nfrom defcon_ai.client import GameClient\n"
                       "with GameClient.from_environment(sys.argv[1]) as game:\n    print('I hold', game.status().phase, sys.argv[2])\n")
    arena = _start(home, "play", "--matches", "1", "--pilot", "idle", "--pilot", f"other=run:{sys.executable} {program} {{api}} {{territory}}", "--ai", "0",
                   "--territory", "russia", "--territory", "europe", "--game-limit", "200", "--out", str(out))
    text, _ = arena.communicate(timeout=120)
    assert arena.returncode == 0, text
    [result] = _results(out)
    assert [(team["pilot"], team["territory"]) for team in result["teams"]] == [("idle", "russia"), ("other", "europe")]
    assert (home / "results" / "0001-other.log").read_text(encoding="utf-8").strip() == "I hold playing europe"
    assert len(result["trouble"]) == 1 and "The pilot other ended at" in result["trouble"][0] and "code 0" in result["trouble"][0]


@pytest.mark.skipif(os.name == "nt", reason="there is no such signal on Windows")
@pytest.mark.parametrize("name", ["SIGTERM", "SIGKILL"])          # By their names: Windows does not have the second one, and would stop at this line
def test_nothing_is_left_when_the_arena_is_stopped(home: Path, name: str) -> None:
    """Politely, and in a way that leaves it no time to tidy up: then its janitor does."""
    out = home / "results.jsonl"
    arena = _start(home, "play", "--matches", "2", "--at-once", "2", "--ai", "1", "--out", str(out))
    until = time.monotonic() + 60
    while len(launcher.running()) < 2 and time.monotonic() < until:
        time.sleep(0.3)
    assert len(launcher.running()) == 2
    arena.send_signal(getattr(signal, name))
    text, _ = arena.communicate(timeout=60)
    until = time.monotonic() + 20
    while (launcher.running() or not _nobody_answers()) and time.monotonic() < until:
        time.sleep(0.3)
    assert launcher.running() == [] and _nobody_answers(), text
    if name == "SIGTERM":
        assert arena.returncode == 130 and "defcon-arena resume" in text
        assert not out.exists()
        assert len(json.loads((home / "results" / "plan.json").read_text(encoding="utf-8"))["matches"]) == 2


@slow
def test_a_whole_match(home: Path) -> None:
    """The rules against one computer player to the very end, six minutes."""
    out = home / "results.jsonl"
    arena = _start(home, "play", "--matches", "1", "--ai", "1", "--territory", "north_america", "--out", str(out))
    text, _ = arena.communicate(timeout=1500)
    assert arena.returncode == 0, text
    [result] = _results(out)
    pilot = result["pilots"][0]
    assert result["ended"] == "finished" and result["winner"] in (0, 1) and not result["trouble"] and pilot["exit"] == 0
    assert result["defcon1"] == pytest.approx(1800, abs=30) and result["victory_timer"] is not None
    assert pilot["stock"]["silo"] == 120 and pilot["stock"]["sub"] == 120
    fired = pilot["fired"]
    assert fired["silo"] + pilot["wrecked"]["silo"] + pilot["left"]["silo"] == 120
    assert sum(pilot["came_down"].values()) + pilot["shot_down"] + pilot["in_the_air"] == sum(fired.values())
    ours, other = result["teams"]
    assert ours["score"] == pytest.approx(2 * ours["killed"] - ours["lost"], abs=2)         # The usual scoring
    assert ours["killed"] == pytest.approx(other["lost"], abs=2)                            # Nobody else can have done it
