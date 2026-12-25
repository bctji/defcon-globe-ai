"""`defcon replays` on a match that was really recorded: it is in the list, it plays the same, and a damaged copy of it does not pass for a whole one.

What the engine says by itself about recordings is held by test_contract_archive.py, and what is made of each of its words by tests/unit/test_replays.py."""

from __future__ import annotations

import json
import struct
from pathlib import Path
from typing import Any

import pytest

from defcon_ai import launcher
from defcon_ai.cli import main
from defcon_ai.client import GameClient
from defcon_ai.tape import HEAD, Recording

from .conftest import match_port, start_match

Capture = pytest.CaptureFixture[str]


@pytest.fixture(scope="module")
def recording(client_info: launcher.ClientInfo, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Five minutes of a match at speed 20, recorded by a client of its own, as `defcon client start --record DIR` starts one."""
    folder = tmp_path_factory.mktemp("replays")
    info = launcher.start(name="Archivist", port=launcher.free_port(client_info.port + 1), eyes=False, record=folder, extra=match_port(1))
    try:
        with GameClient(port=info.port, name="tests") as client:
            start_match(client)
            client.wait(seconds=300.0, timeout_real=90.0)
            client.leave()
            client.wait_for_phase("idle")
    finally:
        launcher.stop(info)
    [file] = folder.glob("*.dcrec")
    return file


def answer(capsys: Capture, *words: str) -> tuple[int, dict[str, Any]]:
    """The exit code of a command and what it has printed for programs."""
    capsys.readouterr()
    code = main(["--json", *words])
    printed = capsys.readouterr()
    return code, json.loads(printed.out or printed.err)


def test_the_match_is_in_the_list(recording: Path, capsys: Capture) -> None:
    code, listed = answer(capsys, "replays", "list", "--folder", str(recording.parent))
    [match] = listed["replays"]
    assert code == 0 and listed["unreadable"] == [] and match["file"] == str(recording)
    assert match["finished"] is False and match["winner"] is None and match["game_time"] >= 280
    assert [(team["name"], team["computer"]) for team in match["teams"]] == [("Tester", False), ("Player 1", True)]


def test_it_plays_the_same(recording: Path, capsys: Capture) -> None:
    ticks = Recording.read(recording).ticks
    code, verdict = answer(capsys, "replays", "verify", str(recording))
    assert (code, verdict.get("verdict"), verdict.get("tick"), verdict.get("ticks")) == (0, "same", ticks, ticks), verdict
    assert ticks > 150 and verdict["game"].startswith(f"SAME: {ticks} ticks")


@pytest.mark.parametrize("blocks", [1.0, 0.5, 0.0])
def test_a_copy_that_was_cut_off_is_damaged(blocks: float, recording: Path, tmp_path: Path, capsys: Capture) -> None:
    """Behind the first of its blocks the game plays what there is and says SAME. In that block, or behind the head, there is nothing, and it says that the match ended before
    it began."""
    data = recording.read_bytes()
    first = 8 + struct.unpack_from("<I", data, HEAD + 4)[0]
    assert HEAD + first < len(data), "the recording has one block only"
    cut = tmp_path / "cut.dcrec"
    cut.write_bytes(data[:HEAD + int(first * blocks)])
    code, verdict = answer(capsys, "replays", "verify", str(cut))
    assert code == 1 and verdict["verdict"] in ("damaged", "stopped") and verdict["tick"] < verdict["ticks"] and (verdict["tick"] > 0) == (blocks == 1), verdict


def test_the_reason_why_the_game_refuses_a_file(recording: Path, tmp_path: Path, capsys: Capture) -> None:
    """Word for word, without what the game grumbles about before it."""
    data = bytearray(recording.read_bytes())
    at = data.index(b"\x06Format\x01") + 8
    data[at:at + 4] = struct.pack("<i", 2)
    newer = tmp_path / "newer.dcrec"
    newer.write_bytes(data)
    code, refusal = answer(capsys, "replays", "verify", str(newer))
    assert code == 2 and refusal["error"]["message"] == "The game cannot play newer.dcrec again: This match was recorded by a newer version of the game."
