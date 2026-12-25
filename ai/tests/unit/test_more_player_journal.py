"""The record of a match once more: where its files lie, what is left of a damaged one, a disk that is full, and keys that are short or begin like another."""

from __future__ import annotations

import io
import os
from pathlib import Path
from typing import Any

import pytest

from defcon_ai.player import journal as journals
from defcon_ai.player import keys
from defcon_ai.player import main as program
from defcon_ai.player.journal import Journal, read, tell
from defcon_ai.player.keys import Secret, redact
from defcon_testkit import defect


def kept(folder: Path | None, title: str = "test", *texts: str, **options: Any) -> Journal:
    """A finished record that has these notes in it."""
    journal = Journal(folder, title, **options)
    for text in texts:
        journal.write("note", 10.0, 5, text=text)
    journal.close()
    return journal


# ---------------------------------------------------------------------------------------------------------------------
# Files


def test_the_first_match_makes_all_the_folders_that_it_needs(tmp_path: Path) -> None:
    """On a new computer there is nothing yet of ~/.local/state/defcon-ai/matches."""
    journal = kept(tmp_path / "state" / "defcon-ai" / "matches", "test", "one")
    assert journal.transcript_path is not None and [record["text"] for record in read(journal.transcript_path)] == ["one"]


def test_the_logbook_of_a_match_lies_beside_its_transcript(tmp_path: Path) -> None:
    """A match is told from both of them afterwards. So every match needs its own, and the name of the one leads to the other."""
    one, two = kept(tmp_path, "One"), kept(tmp_path, "Two")
    first, second = one.beside("logbook.jsonl"), two.beside("logbook.jsonl")
    assert one.transcript_path is not None and first is not None and second is not None and first != second
    assert first.parent == tmp_path and first.name.startswith(one.transcript_path.stem) and first.name.endswith("logbook.jsonl")
    assert kept(None).beside("logbook.jsonl") is None, "whoever wants no files gets none"


def test_a_damaged_line_does_not_end_the_story(tmp_path: Path) -> None:
    journal = kept(tmp_path, "test", "one", "two", "three")
    assert journal.transcript_path is not None
    one, two, three = journal.transcript_path.read_text("utf-8").splitlines()
    journal.transcript_path.write_text("\n".join([one, two[:20], "", three]) + "\n", encoding="utf-8")
    out = io.StringIO()
    assert tell(journal.transcript_path, out) == 2
    assert out.getvalue().splitlines() == ["[00:00:10 D5] NOTE one", "[00:00:10 D5] NOTE three"]


@defect("player/journal.py:156-161", "only what is no JSON is skipped. Where a match was cut off in the middle of a letter (one that takes several bytes), its story "
                                     "ends in a traceback, and `--provider replay` does not begin at all", raises=UnicodeDecodeError)
def test_a_match_that_was_cut_off_in_the_middle_of_a_letter_can_be_told(tmp_path: Path) -> None:
    journal = kept(tmp_path, "test", "one", "K\u00f6ln is hit")
    assert journal.transcript_path is not None
    whole = journal.transcript_path.read_bytes()
    journal.transcript_path.write_bytes(whole[:whole.index("\u00f6".encode()) + 1])
    assert [record["text"] for record in read(journal.transcript_path)] == ["one"]


@pytest.mark.skipif(not os.path.exists("/dev/full"), reason="only Linux has a disk that is always full")
@defect("player/journal.py:114-146", "what cannot be written ends the match with a traceback. Then `close` fails as well, so that `main` does not get to leave the "
                                    "match and to stop the game client", raises=OSError, at=("journal.write(", "journal.close("))
def test_a_full_disk_does_not_end_the_match(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """After two hours, and for a host it is everybody's match. The story can still be told on the terminal."""
    monkeypatch.setattr(journals.time, "strftime", lambda pattern: "20261225-120000")
    (tmp_path / "20261225-120000-test.jsonl").symlink_to("/dev/full")
    echo = io.StringIO()
    journal = Journal(tmp_path, "test", echo=echo)
    try:
        journal.write("note", text="DEFCON 1 has begun.")
    finally:
        journal.close()
    assert "DEFCON 1 has begun." in echo.getvalue()


# ---------------------------------------------------------------------------------------------------------------------
# Keys


@pytest.mark.parametrize("token", ["s3cret", "tok-en-0", "not-a-password"])
def test_short_keys_are_taken_out_as_well(tmp_path: Path, token: str) -> None:
    """A token that somebody has made up himself, for his own game client or the model on his computer, is no longer than that."""
    echo = io.StringIO()
    journal = kept(tmp_path, "test", f"401: {token} is wrong", secrets=[Secret(token)], echo=echo)
    assert journal.log_path is not None and journal.transcript_path is not None
    for text in (journal.log_path.read_text("utf-8"), journal.transcript_path.read_text("utf-8"), echo.getvalue()):
        assert token not in text and "401: [key] is wrong" in text


@defect("player/keys.py:111-113", "keys are taken out in the order in which they stand in the environment. Where one is the beginning of another, only that beginning "
                                "becomes [key], and the rest of the longer one is written down")
def test_a_key_that_begins_like_another_is_taken_out_whole() -> None:
    assert redact("401: tester:not-a-password is wrong", [Secret("tester"), Secret("tester:not-a-password")]) == "401: [key] is wrong"


@defect("player/keys.py:95", "whoever ends the question for the key with Ctrl+D instead of a key gets a traceback", raises=EOFError, at="--ask-key")
def test_whoever_types_no_key_hears_that_there_is_none(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    def ended(prompt: str) -> str:
        raise EOFError

    monkeypatch.setattr(keys.getpass, "getpass", ended)
    monkeypatch.setattr(keys.sys, "stdin", type("Terminal", (), {"isatty": lambda self: True})())
    monkeypatch.setattr(program, "_heed_signals", lambda: None)
    assert program.main(["--provider", "openai", "--base-url", "http://127.0.0.1:9/v1", "--model", "local", "--ask-key"]) in (1, 2)
    assert capsys.readouterr().err.startswith("defcon-player: ")
