"""The war archive of the headless client: `--record` keeps matches, `--verify FILE` plays one again and compares. There is nothing about it in the agent API."""

from __future__ import annotations

import os
import re
import struct
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

import pytest

from .conftest import FIRST_PORT, start_match
from defcon_ai import launcher
from defcon_ai.client import GameClient

HEADER = 4096


@dataclass
class Verdict:
    code: int
    out: str
    err: str


def verify(file: Path) -> Verdict:
    """Runs the headless client with --verify, as a command line for it would."""
    program = launcher.find_program()
    data = os.environ.get("DEFCON_DATA") or launcher.data_near(program[-1])
    paths = [str(file), *([data] if data else [])]
    if launcher._needs_wine(Path(program[-1])):
        paths = [launcher.windows_path(path, program[0]) for path in paths]
    command = [*program, "--verify", paths[0], *(["--data", paths[1]] if data else [])]
    done = subprocess.run(command, capture_output=True, timeout=120.0, env=launcher.wine_environment(), check=False)
    return Verdict(done.returncode, done.stdout.decode("utf-8", "replace"), done.stderr.decode("utf-8", "replace"))


def read_header(file: Path) -> dict[str, object]:
    """What a recording says about itself, without any help of the game: names and values in front of the match itself."""
    data = file.read_bytes()
    assert data[:8] == b"DEFCONRC", f"a recording begins with DEFCONRC, not with {data[:8]!r}"
    size, length = struct.unpack("<II", data[8:16])
    assert size == HEADER
    at, end = 16, 16 + length
    assert data[at:at + 1] == b"<"
    at += 2 + data[at + 1]                                  # The name of the whole, "Replay"
    count, at = data[at], at + 1
    found: dict[str, object] = {}
    for _ in range(count):
        name, at = data[at + 1:at + 1 + data[at]].decode("ascii"), at + 1 + data[at]
        kind, at = data[at], at + 1
        if kind == 1:
            found[name], at = struct.unpack("<i", data[at:at + 4])[0], at + 4
        elif kind == 4:
            found[name], at = data[at + 1:at + 1 + data[at]].decode("latin-1"), at + 1 + data[at]
        elif kind == 5:
            found[name], at = bool(data[at]), at + 1
        else:
            pytest.fail(f"the header has a value of the unknown kind {kind} for {name}")
    assert at <= end
    return found


class Recording(NamedTuple):
    file: Path
    ticks_while_it_ran: int             # What the header said shortly before the client left the match


@pytest.fixture(scope="module")
def recording(client_info: launcher.ClientInfo, tmp_path_factory: pytest.TempPathFactory) -> Recording:
    """A match of a few seconds, recorded by a client of its own. DEFCON_REPLAYS says where to: otherwise it would be the folder of the game."""
    folder = tmp_path_factory.mktemp("replays")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("DEFCON_REPLAYS", str(folder))
        info = launcher.start(name="Archivist", port=launcher.free_port(FIRST_PORT), eyes=False, extra=["--record"])
        try:
            with GameClient(port=info.port, name="tests") as client:
                start_match(client)
                for spot in client.suggest_placement("silo", 3):
                    client.place("silo", spot.lon, spot.lat)
                client.wait(seconds=120.0)
                early = [int(str(read_header(file)["Ticks"])) for file in folder.glob("*.dcrec")]
                client.leave()
                client.wait_for_phase("idle")
        finally:
            launcher.stop(info)
    give_up = time.monotonic() + 5.0
    while not (found := list(folder.glob("*.dcrec"))):
        assert time.monotonic() < give_up, "the client was started with --record, but it has written no recording"
        time.sleep(0.1)
    assert len(found) == len(early) == 1
    return Recording(found[0], early[0])


def test_the_name_and_the_header_of_a_recording(recording: Recording) -> None:
    assert re.fullmatch(r"\d{4}-\d\d-\d\d_\d{6}\.dcrec", recording.file.name), f"recordings are called by the time at which the match began, not {recording.file.name}"
    header = read_header(recording.file)
    assert header["Teams"] == 2 and header["Team0Name"] == "Tester" and header["Team1AI"] is True and header["Finished"] is False
    assert isinstance(header["Ticks"], int) and header["Ticks"] > 60 and isinstance(header["GameTime"], int) and header["GameTime"] >= 100


def test_a_match_of_the_headless_client_verifies(recording: Recording) -> None:
    verdict = verify(recording.file)
    same = re.search(r"SAME: (\d+) ticks, (\d+) hashes", verdict.out)
    assert verdict.code == 0 and same, f"exit code {verdict.code}, it said: {verdict.out[-300:]} {verdict.err[-300:]}"
    assert int(same[1]) == read_header(recording.file)["Ticks"]


def test_a_recording_is_complete_only_when_the_client_has_left(recording: Recording) -> None:
    """The file is there from the first moment, but it is written anew only every 30 seconds of real time. Whoever ends the client with a signal instead of `leave` or
    `quit` loses the rest, and --verify calls such a file SAME."""
    assert recording.ticks_while_it_ran < 60 < int(str(read_header(recording.file)["Ticks"]))


def test_a_damaged_recording_can_pass_with_fewer_ticks(recording: Recording, tmp_path: Path) -> None:
    """So whoever runs --verify compares the number of ticks with the header, and does not only look at the exit code."""
    data = bytearray(recording.file.read_bytes())
    first = HEADER + 8 + struct.unpack("<I", data[HEADER + 4:HEADER + 8])[0]
    assert first < len(data), "the recording has one block only"
    cut = tmp_path / "cut.dcrec"
    cut.write_bytes(data[:first])
    verdict = verify(cut)
    same = re.search(r"SAME: (\d+) ticks", verdict.out)
    if verdict.code == 0:
        assert same and int(same[1]) < int(str(read_header(recording.file)["Ticks"]))
    else:
        assert verdict.code == 1


def test_what_is_no_recording(tmp_path: Path) -> None:
    file = tmp_path / "nothing.dcrec"
    file.write_bytes(b"this is no recording")
    verdict = verify(file)
    assert verdict.code == 2 and "not a recorded match" in verdict.err
    assert verify(tmp_path / "missing.dcrec").code == 2


def test_the_agent_api_does_not_know_the_archive(game: GameClient) -> None:
    """If this fails, the engine can tell about its recordings now, and the package should ask it instead of looking at files."""
    methods = {entry["method"] for entry in game.request("help")["methods"]}
    assert not [name for name in methods if any(word in name for word in ("record", "replay", "archive"))]
