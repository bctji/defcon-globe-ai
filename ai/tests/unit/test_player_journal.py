"""The record of a match: a log for people, a transcript for programs, and the answers of a model played once more."""

from __future__ import annotations

import base64
import io
from pathlib import Path
from typing import Any

import pytest

from defcon_ai.models import Picture
from defcon_ai.player.journal import SHORT, Journal, Replay, read, story, tell
from defcon_ai.player.model import Message, ModelFailure
from defcon_testkit import defect

PNG = base64.b64encode(b"\x89PNG not really").decode()

RECORDS: list[tuple[dict[str, Any], list[str]]] = [
    ({"kind": "start", "name": "Claude", "model": "claude-opus-5-6", "provider": "anthropic", "personality": "sporting", "budget": "$0.00 of $5.00"},
     ['[--:--:--] START Claude is played by claude-opus-5-6 (anthropic), personality "sporting", budget: $0.00 of $5.00']),
    ({"kind": "system", "text": "x" * 9700, "tools": ["look", "wait"]}, ["[--:--:--] PROMPT 9700 characters of instructions, tools: look, wait"]),
    ({"kind": "saw", "time": 1957, "defcon": 1, "turn": 7, "text": "SITUATION\nSCORE", "pictures": [{"width": 1456, "height": 728, "tokens": 1352}]},
     ["[00:32:37 D1] SAW (turn 7) [picture 1456x728, about 1352 tokens] SITUATION", "    SCORE"]),
    ({"kind": "reply", "time": 60, "defcon": 5, "thoughts": "Hm.", "text": "I place silos.", "stop": "tools"}, ["[00:01:00 D5] THINKS Hm.", "[00:01:00 D5] SAYS I place silos."]),
    ({"kind": "reply", "time": 60, "defcon": 5, "text": "", "stop": "refusal"}, ["[00:01:00 D5] STOPPED the model declined to answer"]),
    ({"kind": "reply", "time": 60, "defcon": 5, "text": "And then", "stop": "length"}, ["[00:01:00 D5] SAYS And then", "[00:01:00 D5] STOPPED the model ran out of room for its answer"]),
    ({"kind": "reply", "time": 60, "defcon": 5, "text": "", "stop": "tools"}, []),
    ({"kind": "did", "time": 60, "defcon": 5, "tool": "place", "arguments": {"what": "silo", "near": "K\u00f6ln"}, "result": "Placed 1 silo.\nStill to place: 5."},
     ['[00:01:00 D5] DOES place(what="silo", near="K\u00f6ln")', "[00:01:00 D5]   -> Placed 1 silo.", "    Still to place: 5."]),
    ({"kind": "did", "time": 60, "defcon": 5, "tool": "place", "arguments": "{broken", "result": "No.", "failed": True}, ["[00:01:00 D5] DOES place({broken)", "[00:01:00 D5]   !! No."]),
    ({"kind": "plan", "time": 0, "defcon": 5, "text": "Wait."}, ["[00:00:00 D5] PLAN Wait."]),
    ({"kind": "by_itself", "time": 60, "defcon": 3, "who": "autopilot", "text": "f1 sails"}, ["[00:01:00 D3] AUTOPILOT f1 sails"]),
    ({"kind": "usage", "time": 60, "defcon": 3, "line": "turn: 5 in", "seconds": 12.4}, ["[00:01:00 D3] USAGE turn: 5 in | the model took 12 s"]),
    ({"kind": "switch", "time": 60, "defcon": 3, "to": "autopilot", "why": "No key."}, ["[00:01:00 D3] AUTOPILOT No key."]),
    ({"kind": "switch", "time": 60, "defcon": 3, "to": "model", "why": "It is back."}, ["[00:01:00 D3] MODEL It is back."]),
    ({"kind": "end", "time": 5826, "defcon": 1, "text": "Over.\nScores: 1"}, ["[01:37:06 D1] END Over.", "    Scores: 1"]),
    ({"kind": "something_new", "text": "Hello"}, ["[--:--:--] SOMETHING_NEW Hello"]),
]


@pytest.mark.parametrize("record, lines", RECORDS, ids=[f"{index} {record['kind']}" for index, (record, _) in enumerate(RECORDS)])
def test_the_story_of_one_record(record: dict[str, Any], lines: list[str]) -> None:
    assert story(record) == lines


@pytest.mark.parametrize("record", [{}, {"kind": None}, {"kind": "saw"}, {"kind": "did"}, {"kind": "reply"}, {"kind": "usage"}, {"kind": "start"}, {"kind": "end", "text": None}, {"kind": "plan", "text": ""}], ids=str)
def test_records_that_lack_things_have_a_story_too(record: dict[str, Any]) -> None:
    """A transcript may come from another version."""
    assert all(isinstance(line, str) for line in story(record))


def test_the_terminal_gets_the_short_version() -> None:
    record = {"kind": "saw", "time": 1, "defcon": 5, "turn": 1, "text": "\n".join(f"line {index}" for index in range(40))}
    assert len(story(record)) == 40
    short = story(record, brief=True)
    assert len(short) == 5 and short[-1] == "    ... 36 more lines in the log"
    did = {"kind": "did", "tool": "situation", "arguments": {}, "result": "one\ntwo\nthree\nfour\nfive"}
    assert len(story(did, brief=True)) == 2 and len(story(did)) == 6


def test_what_just_fits_is_shown_whole() -> None:
    record = {"kind": "saw", "time": 1, "defcon": 5, "turn": 1, "text": "\n".join(f"line {index}" for index in range(SHORT))}
    assert story(record, brief=True) == story(record) and len(story(record)) == SHORT


# ---------------------------------------------------------------------------------------------------------------------
# Files


def test_a_match_leaves_a_log_and_a_transcript(tmp_path: Path) -> None:
    echo = io.StringIO()
    journal = Journal(tmp_path / "evenings" / "matches", "Claude / Guest's match", echo=echo)
    for record, _ in RECORDS:
        journal.write(**{("time_" if name == "time" else name): value for name, value in record.items()})
    journal.close()
    journal.close()
    assert journal.log_path is not None and journal.transcript_path is not None
    assert journal.log_path.parent == tmp_path / "evenings" / "matches" and "Claude---Guest-s-match" in journal.log_path.name
    records = list(read(journal.transcript_path))
    assert [record["kind"] for record in records] == [record["kind"] for record, _ in RECORDS]
    for wrote, (record, _) in zip(records, RECORDS):
        assert {name: wrote[name] for name in record} == record
    log = journal.log_path.read_text("utf-8").splitlines()
    assert [line for line in log if line] == [line for _, lines in RECORDS for line in lines]

    told = io.StringIO()
    assert tell(journal.transcript_path, told) == len(RECORDS)
    assert told.getvalue().splitlines() == [line for _, lines in RECORDS for line in lines], "`defcon-player --replay` tells the same story"
    assert len(echo.getvalue().splitlines()) <= len(log)


def test_without_a_folder_nothing_is_written(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    journal = Journal(None, "test")
    journal.write("note", text="Hello")
    journal.close()
    assert journal.log_path is None and list(tmp_path.iterdir()) == []


def test_everything_is_on_disk_at_once(tmp_path: Path) -> None:
    """A match that is cut off leaves all that has happened until then."""
    journal = Journal(tmp_path, "test")
    journal.write("note", text="one")
    assert journal.transcript_path is not None
    assert [record["text"] for record in read(journal.transcript_path)] == ["one"]
    with open(journal.transcript_path, "a", encoding="utf-8") as file:
        file.write('{"kind": "note", "text": "half a li')
    assert [record["text"] for record in read(journal.transcript_path)] == ["one"]
    journal.close()


def test_what_json_does_not_know_is_written_as_text(tmp_path: Path) -> None:
    journal = Journal(tmp_path, "test")
    journal.write("note", text="x", path=Path("a/b"), group={1, 2} and frozenset([1]))
    assert journal.transcript_path is not None
    record, = read(journal.transcript_path)
    assert record["path"] in ("a/b", "a\\b") and isinstance(record["group"], str)
    journal.close()


def test_pictures_are_kept_only_when_asked(tmp_path: Path) -> None:
    picture = Picture(width=10, height=5, data=PNG, view="globe", zoom=2.0, time=3725.0)
    journal = Journal(tmp_path / "a", "test")
    assert journal.picture(picture, 1) == {"width": 10, "height": 5, "tokens": 1, "view": "globe", "zoom": 2.0}
    keeping = Journal(tmp_path / "b", "test", keep_pictures=True)
    first, second = keeping.picture(picture, 1), keeping.picture(picture, 1)
    assert Path(first["file"]).name == "0001-010205.png" and Path(second["file"]).name == "0002-010205.png"
    assert Path(first["file"]).read_bytes() == picture.image
    journal.close()
    keeping.close()


def test_what_others_write_down_about_the_match_lies_beside_the_transcript(tmp_path: Path) -> None:
    """The logbook of a commander, for one."""
    journal = Journal(tmp_path, "test")
    beside = journal.beside("logbook.jsonl")
    journal.close()
    assert journal.transcript_path is not None and beside == journal.transcript_path.with_name(f"{journal.transcript_path.stem}-logbook.jsonl")
    assert Journal(None, "test").beside("logbook.jsonl") is None, "who writes no files gets none"


@defect("journal.py:85 __init__", "the name has only seconds in it, so that a second match in the same second (two players started by a script) overwrites the record of the first")
def test_two_matches_do_not_share_a_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from defcon_ai.player import journal as module
    monkeypatch.setattr(module.time, "strftime", lambda pattern: "20261225-120000")
    one, two = Journal(tmp_path, "Claude"), Journal(tmp_path, "Claude")
    one.close()
    two.close()
    assert one.transcript_path != two.transcript_path


# ---------------------------------------------------------------------------------------------------------------------
# Answers, given once more


def test_a_transcript_answers_like_the_model_did(tmp_path: Path) -> None:
    journal = Journal(tmp_path, "test")
    journal.write("saw", text="report")
    journal.write("reply", text="First.", thoughts="Hm.", stop="tools", calls=[{"id": "a", "name": "place", "arguments": {"what": "silo"}}, {"id": "b", "name": "wait", "arguments": {}}])
    journal.write("did", tool="place", arguments={}, result="ok")
    journal.write("reply", text="Second.", calls=[])
    journal.write("reply", text="", calls=[{"id": 5, "name": "wait", "arguments": None}])
    journal.close()
    assert journal.transcript_path is not None

    model = Replay(journal.transcript_path)
    assert model.check() == f"3 answers from {journal.transcript_path.name} are played again."
    model.begin("system", [])
    first, second, third = (model.send(Message(text="whatever happens this time"), 1.0) for _ in range(3))
    assert (first.text, first.thoughts, first.stop) == ("First.", "Hm.", "tools")
    assert [(call.id, call.name, call.arguments) for call in first.calls] == [("a", "place", {"what": "silo"}), ("b", "wait", {})]
    assert (second.text, second.stop, second.calls) == ("Second.", "end", [])
    assert third.stop == "tools" and third.calls[0].id == "5"
    assert first.usage.total == 0 and model.context() == 0, "it costs nothing"
    with pytest.raises(ModelFailure, match="no more answers") as over:
        model.send(Message(), 1.0)
    assert over.value.kind == "gone", "the autopilot plays the rest"
