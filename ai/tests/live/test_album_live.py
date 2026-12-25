"""The photographer in a real match, and a print from its recording. Needs the game itself, which can draw, and takes about three minutes.

DEFCON_TEST_MATCH_PORT says at which port the match is (default: what the game takes)."""

from __future__ import annotations

import os
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Iterator

import pytest

from defcon_ai import album as command
from defcon_ai import cinema, darkroom, launcher, session
from defcon_ai.board import Board
from defcon_ai.cinema import Take
from defcon_ai.client import GameClient
from defcon_ai.darkroom import Scene
from defcon_ai.errors import DefconError
from defcon_ai.eyes import image_size
from defcon_ai.photographer import Brake, Photographer
from defcon_ai.storybook import Album
from defcon_ai.tape import Recording, Tape

WORDS = "Good morning. This is a test of the album, and this sentence is long enough to be sent in more than one piece, which the reader has to put together again."


@pytest.fixture(scope="module")
def match(tmp_path_factory: pytest.TempPathFactory) -> Iterator[SimpleNamespace]:
    """The first thirteen minutes of a match, up to DEFCON 3, as an album."""
    before = os.environ.get("DEFCON_AI_HOME")
    os.environ["DEFCON_AI_HOME"] = str(tmp_path_factory.mktemp("home"))
    began, info = time.time(), None
    port = os.environ.get("DEFCON_TEST_MATCH_PORT")
    try:
        try:
            info = launcher.start("Europe", data=str(cinema.studio(sky="1983.09.26.00.15")), extra=["--port", port] if port else [], eyes=True)
        except DefconError as error:
            pytest.skip(f"no game that can draw can be started here: {error.message}")
        album = Album(tmp_path_factory.mktemp("album"), "A test", sky="1983.09.26.00.15")
        with GameClient(port=info.port, name="tests") as client:
            if not client.status().can_see:
                pytest.skip("this game cannot draw here")
            session.host(client, "album test", None, 1, {"SlowestSpeed": 0}, 2)
            session.enter_lobby(client, "Europe", ["europe"], None, True)
            client.wait_for_phase("playing", timeout=60.0)
            client.set_speed(20)
            board = Board(client)
            photographer, play = Photographer(board, album, Brake(client, 20)), command._pilot(board, 0.5, shared=True)
            said = None
            while board.refresh().phase == "playing" and board.time < 780:
                play()
                photographer.step()
                if said is None and board.time > 400:
                    client.chat(WORDS)
                    said = client.status().time
                time.sleep(0.2)
            photographer.finish()
            client.leave()
            kept = command.keep_recording(album, ["Europe", "Player 1"], began, patience=15.0)
        yield SimpleNamespace(album=album, said=said, kept=kept)
    finally:
        if info:
            launcher.stop(info)
        if before is None:
            os.environ.pop("DEFCON_AI_HOME", None)
        else:
            os.environ["DEFCON_AI_HOME"] = before


def test_the_photographer_of_a_real_match(match: SimpleNamespace) -> None:
    album: Album = match.album
    kinds = [moment.kind for moment in album.moments]
    assert kinds[:2] == ["opening", "deployment"] and kinds.count("defcon") == 2 and kinds[-1] == "end"
    for shot in album.shots():
        size = image_size((album.folder / shot.file).read_bytes())
        assert size == (shot.width, shot.height) and min(size) > 700, shot.file
    assert "Everything" not in album.moments[1].caption and "6 silos" in album.moments[1].caption
    assert any(entry.get("earth", {}).get("lights_start") for entry in album.curve), "the engine tells how many cities are lit"
    assert len(album.rhythm) >= 6 and "A test" in (album.folder / "album.html").read_text(encoding="utf-8")


def test_the_recording_of_a_real_match(match: SimpleNamespace) -> None:
    """The game records by itself. What its tape says is what happened: the land, the chat, and the time on the clock."""
    assert match.kept
    recording = Recording.read(match.album.folder / "match.dcrec")
    tape = Tape.read(recording)
    assert tape.lands == {0: ["europe"]} and [team.name for team in recording.teams] == ["Europe", "Player 1"] and [team.computer for team in recording.teams] == [False, True]
    assert [said.text for said in tape.chat] == [WORDS]
    clock = cinema.Clock.of(recording, tape)
    assert clock.time(tape.chat[0].tick) == pytest.approx(match.said, abs=12.0), "the match goes on at twenty times the speed while the message is on its way"


def test_a_print_of_a_real_recording(match: SimpleNamespace, tmp_path: Path) -> None:
    """The film camera needs a window. Where none can be opened there are no prints, and the album says why."""
    if not match.kept:
        pytest.skip("there is no recording to print from")
    os.environ["DEFCON_AI_HOME"] = str(tmp_path / "home")
    try:
        file = match.album.folder / "match.dcrec"
        recording = Recording.read(file)
        tick = cinema.Clock.of(recording, Tape.read(recording)).tick(330.0)
        takes = [Take("planet", f"tick {tick}", lon=10.0, lat=40.0, camera={"distance": far, "speed": darkroom.STILL}) for far in (3.1, 14.0)]
        scene = Scene("peace", "Peace", "Nobody has fired a shot.", tick, takes, 10.0, 40.0, 330.0)
        [printed] = darkroom.develop(file, [scene], tmp_path, tmp_path / "work", (640, 360))
        assert image_size(printed.file.read_bytes()) == (640, 360) and printed.file.name == "00-05-30-film-peace.png"
        assert printed.take.camera["distance"] == 3.1, "The earth from nearby has more to show than from far away. Which of its sides is the better one is a matter of the lands that are drawn"
    finally:
        os.environ.pop("DEFCON_AI_HOME", None)
