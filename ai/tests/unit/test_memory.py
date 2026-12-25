"""The place of its own that every AI player has: the tape that the program writes, the notebook that the model writes, and what comes back from both."""

from __future__ import annotations

import dataclasses
import io
import json
import re
import sqlite3
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from defcon_ai import cli, launcher
from defcon_ai.board import Board
from defcon_ai.errors import DefconError
from defcon_ai.player import memory as memories
from defcon_ai.player.journal import Journal, read
from defcon_ai.player.keys import Secret
from defcon_ai.player.memory import NOTES, TAPE, Memory, Notebook, Tape, happenings, place_of, tokens

from .small_game import SmallGame

PERIMETER = Path(__file__).parent / "data" / "20261225-055943-Perimeter.jsonl"     # A real match: a commander of four billion parameters against five computer players
KEY = "sk-ant-api03-Zq8Xv2Lm9Rt4Wb7Nc1Kd6Hf3"


class Evening:
    """A match and the memory of whoever plays in it, with a journal between them."""

    def __init__(self, name: str | Path = "Tester", game: SmallGame | None = None, fresh: bool = False, secrets: tuple[Secret, ...] = ()) -> None:
        self.game = game or a_match()
        self.board = Board(self.game)                                   # type: ignore[arg-type]
        self.board.refresh()
        self.memory = Memory(name if isinstance(name, Path) else place_of(name, only_a_name=True), secrets)
        self.said = self.memory.enter(self.board, fresh)
        self.log = io.StringIO()
        self.journal = Journal(None, str(name), secrets, self.log, memory=self.memory)

    def write(self, kind: str, at: float | None = None, **data: Any) -> None:
        if at is not None:
            self.game.time = at
        self.journal.write(kind, self.game.time, self.game.defcon, **data)

    def decide(self, at: float, why: str, **orders: Any) -> None:
        """What a commander leaves behind when it is asked."""
        self.write("reply", at, text=json.dumps({"why": why, "note": "...", **orders}), stop="end", calls=[])
        if orders:
            self.write("orders", text="ORDERS IN FORCE", changed=orders, by="model")

    def chat(self, at: float, text: str, to: str = "all") -> None:
        self.write("did", at, tool="chat", arguments={"text": text, "to": to}, result=f"Said to {to}: {text}", failed=False)

    def hear(self, at: float, who: str, text: str, to: str = "all") -> None:
        self.write("heard", at, who=who, name="Blue", to=to, text=text)

    @property
    def file(self) -> Path:
        return self.memory.place / NOTES

    @property
    def notebook(self) -> str:
        return self.file.read_text("utf-8")


def a_match(time_: float = 100.0, defcon: int = 5) -> SmallGame:
    """A match that began at event number 1 of its game client."""
    game = SmallGame(defcon=defcon, time=time_)
    game.happen("phase", phase="connecting")
    return game


def another_match(game: SmallGame, time_: float = 0.0) -> SmallGame:
    """The next match in the same game client."""
    game.happen("phase", phase="idle")
    game.time = time_
    return game


# ---------------------------------------------------------------------------------------------------------------------
# What goes in


def test_everything_that_the_journal_hears_is_on_the_tape() -> None:
    evening = Evening()
    evening.write("saw", 120.0, turn=3, text="SITUATION\nline two", pictures=[{"width": 1456, "height": 728, "tokens": 1352, "file": "/somewhere/0001.png"}])
    evening.write("reply", text="I place silos.", thoughts="Hm.", stop="tools", calls=[{"id": "1", "name": "place", "arguments": {"what": "silo"}}])
    evening.write("did", tool="place", arguments={"what": "silo"}, result="Placed 1 silo.", failed=False)
    evening.write("did", tool="strike", arguments={}, result="Strike needs targets.", failed=True)
    evening.chat(130.0, "Hello, Blue.", "t2")
    evening.hear(140.0, "t2", "Hello.", "you alone")
    evening.write("orders", text="ORDERS IN FORCE", changed={"release": "hold"}, by="leadership")
    evening.write("switch", to="autopilot", why="The model is away.")
    evening.write("end", text="Over.", winner=0, scores={"Tester": 5})
    assert evening.memory.tape is not None
    rows = evening.memory.tape.rows(evening.memory.match)
    assert [(row.kind, row.time, row.defcon, row.who, row.whom, row.text) for row in rows] == [
        ("saw", 120.0, 5, "", "", "SITUATION\nline two"), ("reply", 120.0, 5, "me", "", "I place silos."), ("did", 120.0, 5, "me", "", "Placed 1 silo."),
        ("did", 120.0, 5, "me", "", "Strike needs targets."), ("did", 130.0, 5, "me", "t2", "Hello, Blue."), ("heard", 140.0, 5, "t2", "you alone", "Hello."),
        ("orders", 140.0, 5, "leadership", "", "ORDERS IN FORCE"), ("switch", 140.0, 5, "", "", "The model is away."), ("end", 140.0, 5, "", "", "Over.")]
    assert rows[0].data == {"turn": 3, "pictures": [{"width": 1456, "height": 728, "tokens": 1352, "file": "/somewhere/0001.png"}]}, "a picture is where it lies, not what it shows"
    assert rows[1].data["thoughts"] == "Hm." and rows[2].data == {"tool": "place", "arguments": {"what": "silo"}} and rows[3].data["failed"] is True
    assert rows[8].data == {"winner": 0, "scores": {"Tester": 5}}, "zero is a value: team 0 has won"
    assert not evening.memory.troubles()


def test_any_program_that_knows_sqlite_can_read_it_while_a_match_runs() -> None:
    evening = Evening()
    evening.write("plan", 3661.0, text="Blue first.")
    with sqlite3.connect(evening.memory.place / TAPE) as other:
        assert other.execute("SELECT clock, defcon, kind, text FROM story").fetchall() == [("01:01:01", 5, "plan", "Blue first.")]
        evening.write("plan", 3700.0, text="Red first.")
        assert other.execute("SELECT count(*) FROM records").fetchone() == (2,)
    assert "Red first." in memories.tell("Tester")[1] and evening.memory.troubles() == []


def test_a_key_reaches_neither_tape_nor_notebook() -> None:
    secret = Secret(KEY)
    evening = Evening(secrets=(secret,))
    evening.write("plan", text=f"Use {KEY} wisely.")
    evening.write("noted", text=f"The key is {KEY}")
    evening.write("did", tool="chat", arguments={"text": f"My key is {KEY}", "to": "all"}, result=f"Said to all: {KEY}", failed=False)
    evening.write("reply", text="", thoughts=f"{KEY}?", stop="end", calls=[{"id": "1", "name": "x", "arguments": {"key": KEY}}])
    evening.memory.note(f"Without a journal: {KEY}")
    evening.memory.plan(f"And a plan: {KEY}")
    evening.memory.close()
    files = [file for file in evening.memory.place.rglob("*") if file.is_file()]
    assert {file.name for file in files} >= {TAPE, NOTES}
    for file in files:
        assert KEY.encode() not in file.read_bytes(), file.name
        assert b"[key]" in file.read_bytes() or file.name not in (TAPE, NOTES), "it was there, and was taken out"


def test_the_notebook_is_markdown_that_a_person_can_read() -> None:
    evening = Evening()
    evening.write("noted", 61.0, text="Blue promised  not to\nfire first.")
    evening.write("plan", 62.0, text="Wait for Blue.")
    evening.write("noted", 3700.0, text="Blue lied.")
    evening.write("plan", 3701.0, text="Blue first.")
    head, _, part = evening.notebook.partition("\n## ")
    assert head.startswith("# The notebook of Tester\n") and "You may change this file at any time" in head
    title, *lines = part.splitlines()
    assert re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d, Europe \(t0\), with Red \(Africa\), Blue \(Russia\) <!-- \d{8}-\d{6} -->", title)
    assert lines == ["", "PLAN (01:01:41): Blue first.", "", "- 00:01:01 Blue promised not to fire first.", "- 01:01:40 Blue lied."], "the newest plan is at the top, and no note was touched"
    assert evening.memory.last_plan == "Blue first." and evening.memory.last_note == "Blue lied."
    assert evening.memory.notes(100).splitlines()[1:] == ["  00:01:01 Blue promised not to fire first.", "  01:01:40 Blue lied."]
    assert "00:01:02 your plan: Wait for Blue." in evening.memory.recall("wait"), "an older plan is still on the tape"


def test_a_note_that_only_repeats_the_last_one_is_not_written_again() -> None:
    evening = Evening()
    for at, text in ((1.0, "Wait."), (2.0, "Wait."), (3.0, "Strike."), (4.0, "Wait.")):
        evening.write("noted", at, text=text)
    assert [line for line in evening.notebook.splitlines() if line.startswith("- ")] == ["- 00:00:01 Wait.", "- 00:00:03 Strike.", "- 00:00:04 Wait."]


# ---------------------------------------------------------------------------------------------------------------------
# A match goes on, whatever is wrong with the memory


def plays_on(evening: Evening) -> str:
    """The player goes on: it notes something, and gets its course back. Returns what the journal said about the memory, which it says once."""
    for at in (200.0, 210.0, 220.0):
        evening.decide(at, f"Reason {at:.0f}.", release="hold" if at < 220 else "at_once")
        evening.write("noted", at, text=f"Note {at:.0f}.")
    assert "Reason 220." in evening.memory.course(400) and "release=at_once" in evening.memory.course(400)
    said = [line for line in evening.log.getvalue().splitlines() if "The memory of" in line]
    assert len(said) == len(set(said)), "everything is said once"
    evening.memory.close()
    return "\n".join(said)


def test_a_folder_that_cannot_be_made(tmp_path: Path) -> None:
    (tmp_path / "file").write_text("I am no folder.")
    evening = Evening(tmp_path / "file" / "Tester")
    said = plays_on(evening)
    assert "cannot write its tape" in said and "cannot write its notebook" in said and "The match goes on." in said


@pytest.mark.parametrize("content", [b"This is no database.\n" * 400, b"SQLite format 3\x00" + b"\xff" * 5000], ids=["another file", "a broken one"])
def test_a_damaged_tape_is_left_alone(content: bytes) -> None:
    file = place_of("Tester") / TAPE
    file.parent.mkdir(parents=True)
    file.write_bytes(content)
    evening = Evening()
    said = plays_on(evening)
    assert "cannot write its tape" in said and "only remembered until this program ends" in said and file.read_bytes() == content
    assert "Note 220." in evening.notebook, "the notebook is another file, and it is fine"


@pytest.mark.parametrize("state, says", [("query_only = ON", "readonly"), ("max_page_count = 1", "full")])
def test_a_tape_that_cannot_be_written_any_more(state: str, says: str) -> None:
    evening = Evening()
    evening.decide(150.0, "Before it happened.", aim="cities")
    assert evening.memory.tape is not None
    evening.memory.tape.base.execute(f"PRAGMA {state}")
    if "full" in says:
        evening.write("saw", 160.0, text="x" * 200_000)
    said = plays_on_with_the_past(evening)
    assert says in said and "any more" in said


def plays_on_with_the_past(evening: Evening) -> str:
    said = "Before it happened." in evening.memory.course(400)
    evening.write("event", 170.0, text="Something happened")
    assert said and "Before it happened." in evening.memory.course(600), "what was read from the file is still known"
    return plays_on(evening)


def test_a_tape_that_somebody_holds_gets_what_has_waited(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(memories, "BUSY", 0.01)
    evening = Evening()
    other = sqlite3.connect(evening.memory.place / TAPE, isolation_level=None)
    other.execute("BEGIN IMMEDIATE")
    began = time.monotonic()
    for number in range(300):
        evening.write("event", 200.0 + number, text=f"Event {number}")
    assert time.monotonic() - began < 2.0, "nobody waits for it again and again"
    assert evening.log.getvalue().count("because another program holds it") == 1
    other.execute("ROLLBACK")
    evening.memory._again = 0.0
    evening.write("event", 600.0, text="The last one")
    assert other.execute("SELECT count(*) FROM records").fetchone()[0] == 302, "all of them, in their order, and the journal's word about it"
    texts = [text for text, in other.execute("SELECT text FROM records WHERE kind = 'event' ORDER BY id")]
    assert texts == [*(f"Event {number}" for number in range(300)), "The last one"]


def test_a_tape_that_somebody_holds_from_the_beginning(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(memories, "BUSY", 0.01)
    first = Evening()
    first.memory.close()
    other = sqlite3.connect(place_of("Tester") / TAPE, isolation_level=None)
    other.execute("BEGIN EXCLUSIVE")
    assert "because another program holds it" in plays_on(Evening(game=first.game)), "in the same match its records wait, and are known all the same"
    said = plays_on(Evening(game=another_match(first.game, 150.0)))
    assert "cannot write its tape" in said and "only remembered until this program ends" in said, "a new match cannot even be begun on it"


def test_a_mistake_of_ours_does_not_stop_a_match_either(monkeypatch: pytest.MonkeyPatch) -> None:
    evening = Evening()
    monkeypatch.setattr(memories, "_columns", lambda *_: 1 / 0)
    evening.write("event", text="x")
    evening.write("event", text="y")
    assert evening.log.getvalue().count("does not take what happens") == 1

    class Broken:
        def __getattr__(self, name: str) -> Any:
            raise RuntimeError("no board")

    memory = Memory(place_of("Other"))
    assert memory.enter(Broken()) == "This player has no memory in this match."      # type: ignore[arg-type]
    memory.take({"kind": "noted", "text": "x"})
    assert memory.course(100) == memory.notes(100) == memory.earlier(100) == "" and len(memory.troubles()) == 1 and memory.troubles() == []


@pytest.mark.parametrize("edit", [
    lambda file: file.write_text("", "utf-8"),
    lambda file: file.unlink(),
    lambda file: file.write_text("Somebody has written a shopping list here.\n\n- milk", "utf-8"),
    lambda file: file.write_bytes(bytes(range(256)) * 20),
    lambda file: (file.unlink(), file.mkdir()),
    lambda file: file.write_text(file.read_text("utf-8").replace("## ", "# "), "utf-8"),
], ids=["emptied", "deleted", "a shopping list", "no text", "a folder", "no heading"])
def test_a_notebook_that_somebody_left_in_a_strange_state(edit: Any) -> None:
    evening = Evening()
    evening.write("plan", 110.0, text="Blue first.")
    evening.write("noted", 110.0, text="Blue lied.")
    edit(evening.file)
    assert evening.memory.last_plan == "Blue first." and evening.memory.last_note == "Blue lied.", "the tape has them all the same"
    evening.write("noted", 120.0, text="Blue lied again.")
    if evening.file.is_file():
        assert "- 00:02:00 Blue lied again." in evening.notebook and evening.memory.last_note == "Blue lied again."
    plays_on(evening)


def test_what_a_person_writes_into_the_notebook_is_what_the_model_reads() -> None:
    evening = Evening()
    evening.write("plan", 110.0, text="Blue first.")
    evening.write("noted", 110.0, text="Blue lied.")
    text = evening.notebook.replace("Blue first.", "Red first,\nand then Blue.").replace("- 00:01:50 Blue lied.", "- 00:01:50 Blue lied.\nBe kind to Guest.")
    evening.file.write_text(re.sub(r", Europe.*? <!--", ", my own words <!--", text), "utf-8")
    assert evening.memory.last_plan == "Red first, and then Blue."
    assert evening.memory.notes(100).splitlines()[1:] == ["  00:01:50 Blue lied.", "  Be kind to Guest."]
    evening.write("noted", 130.0, text="So be it.")
    evening.write("plan", 131.0, text="Peace.")
    assert evening.notebook.count("## ") == 1 and "Be kind to Guest.\n\n- 00:02:10 So be it." in evening.notebook and "PLAN (00:02:11): Peace.\n\n- 00:01:50" in evening.notebook


@pytest.mark.parametrize("encoding, ends", [("utf-8-sig", "\r\n"), ("utf-16", "\r\n"), ("cp1252", "\r\n"), ("utf-8", "\n")])
def test_nobody_loses_a_letter_by_the_way_in_which_an_editor_saves(encoding: str, ends: str) -> None:
    evening = Evening()
    evening.write("noted", 110.0, text="K\u00f6ln is hit.")
    evening.file.write_bytes(evening.notebook.replace("is hit", "is hit, f\u00fcrs Erste").replace("\n", ends).encode(encoding))
    assert evening.memory.last_note == "K\u00f6ln is hit, f\u00fcrs Erste."
    evening.write("noted", 120.0, text="And Z\u00fcrich.")
    raw = evening.file.read_bytes()
    text = raw.decode("utf-8-sig")
    assert "- 00:01:50 K\u00f6ln is hit, f\u00fcrs Erste." + ends + "- 00:02:00 And Z\u00fcrich." + ends in text and (ends == "\n" or "\n" not in text.replace("\r\n", ""))


# ---------------------------------------------------------------------------------------------------------------------
# Whose it is


def test_two_names_have_two_places() -> None:
    first, second = Evening("Red/Blue"), Evening("Red-Blue")
    assert first.memory.place != second.memory.place and first.memory.place.parent == second.memory.place.parent == memories.home()
    first.write("noted", text="Mine.")
    assert "Mine" not in second.memory.recall("mine") + second.memory.earlier(300)
    assert place_of("red-blue") == second.memory.place, "one name, however it is written"
    assert place_of("CON").name != "CON" and place_of("a.").name != "a." and place_of("../../x") == Path("../../x"), "whoever writes a path means it"


def test_two_players_of_one_name_at_the_same_time_have_two_places_and_say_so() -> None:
    first, second = Evening(), Evening(game=a_match(105.0))
    assert second.memory.place.name == "Tester-2" and "Another player of the name Tester runs at this moment" in second.said
    first.write("noted", text="I will betray Tester.")
    assert "I will" not in second.memory.recall("betray") + second.memory.earlier(300) + second.memory.course(300)
    first.memory.close()
    third = Evening(game=another_match(first.game))
    assert third.memory.place.name == "Tester" and "Another player" not in third.said, "a place is free again when its player has gone"


def test_what_an_opponent_of_the_same_name_has_noted_is_no_earlier_match() -> None:
    """One of two at a table is stopped, and the other one comes into the place that he has left. The same match, seen from another seat."""
    first = Evening()
    first.write("noted", 110.0, text="I will betray them all.")
    first.write("end", text="The program was told to stop.")
    first.memory.close()

    class OtherSeat(SmallGame):
        def state(self, *_: str) -> Any:
            state = super().state()
            assert state.me is not None
            return dataclasses.replace(state, me=dataclasses.replace(state.me, team=2))

    game = OtherSeat(defcon=5, time=120.0)
    game.port = 5032
    second = Evening(game=game)
    assert second.memory.place == first.memory.place and second.board.me == 2 and second.memory.known == 0
    assert "I will" not in second.memory.recall("betray") + second.memory.earlier(300)
    second.memory.close()
    game.time = 10.0
    assert "I will betray" in Evening(game=game).memory.earlier(300), "a rematch of the same people is another match, and there it is a memory"


def test_who_is_started_again_finds_his_own_match_also_in_the_second_place() -> None:
    first, second = Evening(), Evening(game=a_match(105.0))
    second.game.port = 5032                                             # Another game client: two seats at one table
    for evening in (first, second):
        evening.memory.close()
    two = Evening(game=second.game)
    two.write("noted", text="I am the second.")
    two.memory.close()
    Evening(game=first.game).memory.close()
    again = Evening(game=second.game)
    assert again.memory.last_note == "I am the second." and "in the memory of" in again.said


def test_the_place_of_a_player_that_has_died_is_free() -> None:
    folder = place_of("Tester")
    folder.mkdir(parents=True)
    gone = subprocess.run([sys.executable, "-c", "import os; print(os.getpid())"], capture_output=True, text=True, check=True)
    (folder / memories.IN_USE).write_text(json.dumps({"pid": int(gone.stdout), "born": 1, "program": "defcon-player"}))
    assert Evening().memory.place == folder
    lives = place_of("Other")
    lives.mkdir(parents=True)
    with subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE) as other:
        (lives / memories.IN_USE).write_text(json.dumps({"pid": other.pid, "born": launcher._born(other.pid), "program": "defcon-player"}))
        assert Evening("Other").memory.place.name == "Other-2"
        other.communicate(b"\n")


# ---------------------------------------------------------------------------------------------------------------------
# The same match again, and another one


def an_evening_with_a_past(name: str = "Tester") -> Evening:
    evening = Evening(name)
    evening.write("plan", 110.0, text="Blue first.")
    evening.write("noted", 120.0, text="Blue promised peace.")
    evening.decide(130.0, "Blue has more people.", first=["t2"])
    evening.memory.close()
    return evening


def test_a_player_that_is_started_again_in_the_same_match_goes_on_in_it() -> None:
    past = an_evening_with_a_past()
    past.game.time = 160.0
    again = Evening(game=past.game)
    assert "This match is in the memory of Tester already: 4 records, the last at 00:02:10." in again.said and again.memory.known == 4
    assert again.memory.last_plan == "Blue first." and again.memory.last_note == "Blue promised peace." and "Blue has more people." in again.memory.course(300)
    assert again.memory.earlier(300) == "", "this one is no earlier match"
    again.write("noted", 170.0, text="And broke it.")
    assert again.notebook.count("\n## ") == 1 and "- 00:02:00 Blue promised peace.\n- 00:02:50 And broke it.\n" in again.notebook


def test_another_match_only_has_the_lines_from_earlier_ones() -> None:
    past = an_evening_with_a_past()
    after = Evening(game=another_match(past.game))
    assert after.memory.known == 0 and "is kept in the memory of Tester" in after.said
    assert after.memory.last_plan == after.memory.last_note == after.memory.notes(300) == after.memory.course(300) == ""
    earlier = after.memory.earlier(300)
    assert earlier.startswith("FROM YOUR NOTEBOOK, EARLIER MATCHES. They are over, and t1, t2 and so on were others then\n  2") and "    00:02:00 Blue promised peace." in earlier
    assert re.search(r"\[\d{4}-\d\d-\d\d \d\d:\d\d\] \(your notebook\) 00:02:00 Blue promised peace\.", after.memory.recall("promised")), "and whoever asks finds the rest"
    after.write("noted", 5.0, text="A new beginning.")
    assert after.notebook.count("\n## ") == 2 and "A new beginning." not in after.memory.earlier(300)


def test_a_match_with_an_earlier_clock_is_another_one_whatever_its_number() -> None:
    """A game client that was started anew counts its events from the beginning again, so that two matches can have the same number."""
    past = an_evening_with_a_past()
    game = a_match(20.0)
    assert Evening(game=game).memory.known == 0
    other = a_match(200.0)
    other.port = 5033
    assert Evening("Tester", other).memory.known == 0, "nor is one in another game client"
    assert past.memory.place.name == "Tester"


def test_whoever_wants_to_begin_afresh_gets_nothing_of_this_match_and_all_of_the_others() -> None:
    first = an_evening_with_a_past()
    second = Evening(game=another_match(first.game))
    second.write("noted", 10.0, text="Red cannot be trusted.")
    second.memory.close()
    second.game.time = 40.0
    fresh = Evening(game=second.game, fresh=True)
    assert "left aside, as you asked" in fresh.said and fresh.memory.last_note == "" and "cannot be" not in fresh.memory.earlier(300) + fresh.memory.recall("trusted")
    assert "Blue promised peace." in fresh.memory.earlier(300)
    fresh.write("noted", 50.0, text="Here we go.")
    fresh.memory.close()
    fresh.game.time = 60.0
    assert Evening(game=second.game).memory.last_note == "Here we go.", "it was kept all the same, and the newest beginning is the one that goes on"


# ---------------------------------------------------------------------------------------------------------------------
# What comes back


def a_long_match() -> Evening:
    evening = Evening()
    evening.write("orders", 0.0, text="ORDERS IN FORCE", changed={"release": "hold", "dead_hand": "armed"}, by="leadership")
    for number in range(40):
        at = 100.0 + 60 * number
        evening.game.defcon = max(1, 5 - number // 8)
        evening.decide(at, f"Reason number {number} is that Blue has more people than Red has.", first=[f"t{1 + number % 2}"], aim="cities")
        evening.chat(at + 5, f"My line {number}, Blue.", "t2" if number % 2 else "all")
        evening.hear(at + 9, "t2", f"His line {number}.", "you alone")
        evening.write("noted", at + 10, text=f"Note number {number}, which is worth a line of its own.")
    evening.write("by_itself", 1500.0, who="staff", text="DEAD HAND: nothing heard from the commander for 7 minutes.")
    evening.write("by_itself", 1510.0, who="staff", text="low on fuel: u363 sent home")
    return evening


def test_the_course_of_a_match_line_by_line() -> None:
    evening = Evening()
    evening.write("orders", 0.0, text="ORDERS IN FORCE", changed={"release": "hold"}, by="leadership")
    evening.decide(130.0, "Blue has more people.", first=["t2"], spare=[])
    evening.game.defcon = 4
    evening.decide(360.0, "All is well.")
    evening.hear(370.0, "t2", 'Peace? "Really."', "you alone")
    evening.chat(380.0, "Peace.", "t2")
    evening.write("did", 385.0, tool="chat", arguments={"text": "x"}, result="No such player.", failed=True)
    evening.write("reply", 400.0, text="I look, then I strike.", calls=[])
    evening.write("did", 401.0, tool="look", arguments={"at": "t2"}, result="A picture.", failed=False)
    evening.write("did", 402.0, tool="strike", arguments={"targets": ["t2"], "count": 2}, result="12 missiles ordered.\nMore.", failed=False)
    evening.write("did", 403.0, tool="strike", arguments={"targets": ["t1"]}, result="4 missiles ordered.", failed=False)
    evening.write("by_itself", 200.0, who="staff", text="The dead hand is armed.")
    assert evening.memory.course(600).splitlines()[1:] == [
        "  00:00:00 orders from leadership: release=hold",
        '  00:02:10 you: first=t2 spare=nobody, because "Blue has more people."',
        "  00:03:20 The dead hand is armed.",
        '  00:06:00 you changed nothing: "All is well."',
        "  00:06:00 DEFCON 4 has begun",
        "  00:06:10 t2 Blue to you alone: \"Peace? 'Really.'\"",
        '  00:06:20 you to t2: "Peace."',
        '  00:06:40 you: strike(targets=["t2"], count=2): 12 missiles ordered. More.; strike(targets=["t1"]): 4 missiles ordered., because "I look, then I strike."']
    assert evening.memory.lately(1) == [evening.memory.course(600).splitlines()[-1].strip()]
    assert evening.memory.talk(2) == ["00:06:10 t2 Blue to you alone: \"Peace? 'Really.'\"", '00:06:20 you to t2: "Peace."']


@pytest.mark.parametrize("most", [20, 40, 80, 150, 300, 600, 1200, 2500, 6000])
def test_every_budget_holds_and_no_line_is_cut(most: int) -> None:
    evening = a_long_match()
    evening.memory.recalls = True
    whole = {line for line in evening.memory.course(100_000).splitlines() if line.startswith("  0")}
    short = {re.sub(r", because .*", "", line) for line in whole}
    course = evening.memory.course(most)
    assert tokens(course) <= most and all(line in whole | short for line in course.splitlines() if line.startswith("  0"))
    notes = evening.memory.notes(most)
    assert tokens(notes) <= most and all(re.fullmatch(r"  \d\d:\d\d:\d\d Note number \d+, which is worth a line of its own\.", line) for line in notes.splitlines()[1:])
    assert tokens(evening.memory.recall("line", most)) <= max(most, 60)
    if most >= 150:
        lines = [line for line in course.splitlines() if line.startswith("  0")]
        assert "Reason number 39" in course, "the newest decision comes first"
        counted = sum(int(number) for number in re.findall(r"(\d+) (?:decision|answer|line|turning)", course.splitlines()[1]) if "left out here" in course)
        assert len(lines) + counted == len(whole), "what is not there is counted"
        shown = len(notes.splitlines()) - 1
        assert (f"{40 - shown} older lines not shown, `recall` finds them" in notes) == (shown < 40)
    if most >= 300:
        assert "DEAD HAND" in course and '"His line 39."' in course and "low on fuel" not in course


def test_what_was_done_counts_more_than_what_was_only_thought() -> None:
    """A model with tools says something every minute, and most of it changes nothing. One order an hour ago is worth more than forty such sentences since."""
    evening = Evening()
    evening.decide(100.0, "Blue has more people.", first=["t2"])
    for number in range(60):
        evening.decide(200.0 + 60 * number, f"Thought number {number}: I wait and see what he does, because it is too early for anything else, and he knows that as well as I do.")
    evening.hear(3900.0, "t2", "Hello?")
    for most in (350, 500, 900):
        course = evening.memory.course(most)
        assert "00:01:40 you: first=t2" in course and '"Hello?"' in course and re.search(r"left out here: \d+ answers that changed nothing\)", course) and "Thought number 59" in course and tokens(course) <= most


def test_the_newest_are_told_in_full_and_older_ones_without_their_reasons() -> None:
    lines = a_long_match().memory.course(1200).splitlines()
    decisions = [line for line in lines if " you: " in line]
    reasons = ["because" in line for line in decisions]
    assert reasons[-3:] == [True] * 3 and reasons == sorted(reasons) and not all(reasons)
    assert [line[2:10] for line in lines[2:]] == sorted(line[2:10] for line in lines[2:]), "in the order of the game's clock"


def test_from_earlier_matches_come_the_last_lines_of_each() -> None:
    game = a_match()
    for evening_number in range(12):
        evening = Evening(game=another_match(game))
        for number in range(5):
            evening.write("noted", 10.0 * number, text=f"Evening {evening_number}, note {number}.")
        evening.write("end", text="Over.")
        evening.memory.close()
    memory = Evening(game=another_match(game)).memory
    for most in (30, 100, 200, 400, 2000):
        assert tokens(memory.earlier(most)) <= most
    text = memory.earlier(200)
    assert "Evening 11, note 4." in text and "Evening 11, note 1." not in text and text.index("Evening 11") < text.index("Evening 10") and "Evening 0" not in text


@pytest.mark.parametrize("index", [True, False], ids=["with an index", "without one"])
def test_recall_finds_words_and_never_obeys_them(index: bool) -> None:
    evening = Evening()
    assert evening.memory.tape is not None
    if not index:
        evening.memory.tape.words = False
    elif not evening.memory.tape.words:
        pytest.skip("this SQLite cannot make an index")
    evening.hear(100.0, "t2", 'I promise peace" OR text:* NOT NEAR(', "you alone")
    evening.hear(110.0, "t2", "100% of my missiles_are for Red")
    evening.write("did", 120.0, tool="strike", arguments={"targets": ["c31"]}, result="5 missiles ordered.", failed=False)
    evening.write("saw", 130.0, text="A report that speaks of a promise and of c31.")
    evening.write("noted", 140.0, text="Blue promised peace.")
    recall = evening.memory.recall
    assert recall("promise").splitlines()[1:] == ["  (your notebook) 00:02:20 Blue promised peace.", "  00:01:40 t2 Blue to you alone: \"I promise peace' OR text:* NOT NEAR(\""], "the newest first, and no report"
    for words in ('peace" OR text:*', "NOT NEAR(", "text:peace", "* OR *", "'; DROP TABLE records; --", "(((", '"', "%", "_", "\\"):
        assert isinstance(recall(words), str) and not evening.memory.troubles()
    assert "100% of my" in recall("100%") and "Nothing in your memory" in recall("z%z") and "missiles_are" in recall("missiles_are")
    assert 'you did: strike(targets=["c31"]): 5 missiles ordered.' in recall("c31"), "also by what an order was about"
    assert "which have some of these words" in recall("promise elephant") and "Nothing in your memory has the words" in recall("elephant")
    assert len(evening.memory.tape.rows(evening.memory.match)) == 5
    everything = recall("")
    assert "YOUR NOTEBOOK" in everything and "THE COURSE SO FAR" in everything


def test_a_question_that_was_asked_before_is_no_answer() -> None:
    evening = Evening()
    evening.write("noted", 100.0, text="Blue promised peace.")
    evening.write("did", 110.0, tool="recall", arguments={"about": "peace"}, result=evening.memory.recall("peace"), failed=False)
    assert evening.memory.recall("peace").count("peace.") == 1


def test_mistakes_of_form_are_counted_and_come_with_what_is_right() -> None:
    evening = Evening()
    wrong = {"tool": "strike", "arguments": {}, "result": "strike needs targets: cities, enemy buildings or teams, such as c31.", "failed": True}
    for _ in range(3):
        evening.write("did", **wrong)
    evening.write("did", tool="place", arguments={"what": "tank"}, result="There is no tank.", failed=True)
    assert evening.memory.mistakes() == ["you called strike 3 times in a way that was refused: strike needs targets: cities, enemy buildings or teams, such as c31.",
                                         "you called place once in a way that was refused: There is no tank."]
    seen = evening.memory.position
    assert evening.memory.mistakes(seen) == []
    evening.write("did", **wrong)
    assert len(evening.memory.mistakes(seen)) == 1


def test_what_the_part_that_talks_says_and_notes_is_kept_like_everything_else() -> None:
    """The voice (voice.py) writes one record for each of its turns. Its notes about the others stand in the notebook, and it finds them again."""
    evening = Evening()
    evening.hear(100.0, "t2", "Peace?", "you alone")
    evening.write("talk", 110.0, heard=['[00:01] t2 "Blue" to you alone: "Peace?"'], why="", thought="He bluffs.", to="t2", say="Why not.", deal="You keep a ceasefire with t2 Blue.",
                  remember="Blue wants peace, 3 of 10.", tell="Watch Blue.", asked="WHAT IS NEW NOW: elephants")
    evening.write("talk", 120.0, heard=[], why="", thought="Nothing to say.", to="all", say="", deal="", remember="", tell="", asked="NOW")
    evening.write("noted", 130.0, text="Red is honest.", about="others")
    evening.write("noted", 140.0, text="Hold the fleets back.")
    evening.write("noted", 150.0, text="Red lied after all.", about="others")
    memory = evening.memory
    assert memory.course(300).splitlines()[1:] == ['  00:01:40 t2 Blue to you alone: "Peace?"', '  00:01:50 you to t2: "Why not."', "  00:01:50 you, while you talked: You keep a ceasefire with t2 Blue."]
    assert [line for line in evening.notebook.splitlines() if line.startswith("- ")] == [
        "- 00:01:50 Blue wants peace, 3 of 10.", "- 00:02:10 Red is honest.", "- 00:02:20 Hold the fleets back.", "- 00:02:30 Red lied after all."]
    assert memory.about_others() == [(110.0, "Blue wants peace, 3 of 10."), (130.0, "Red is honest."), (150.0, "Red lied after all.")]
    assert memory.last_note == "Hold the fleets back.", "the note to himself, not the newest line"
    assert memory.own_words() == [(110.0, "t2", "Why not.")] and "elephants" not in memory.recall("elephants").replace('"elephants"', "")


def test_what_others_say_and_the_turning_points_become_records() -> None:
    game = a_match(1000.0, 3)
    game.happen("chat", **{"from": 2, "to": "private", "text": "Peace?"})
    game.happen("chat", **{"from": 0, "to": "public", "text": "My own words"})
    game.happen("chat", **{"from": None, "to": "public", "text": "Somebody has joined the game"})
    game.happen("defcon", level=2)
    game.happen("launch", team=2, lon=40.0, lat=55.0)
    game.happen("launch", team=2, lon=40.0, lat=55.0)
    game.happen("alliance", team=1, ally=True, alliance=0)
    board = Board(game)                                                 # type: ignore[arg-type]
    board.refresh()
    assert [(record["kind"], record["text"]) for record in happenings(board, 0)] == [
        ("heard", "Peace?"), ("event", "DEFCON 2 has begun"), ("event", "t2 Blue launched his first missile"), ("event", "t1 Red is your ally")]
    assert happenings(board, 0)[0] == {"kind": "heard", "time_": 1000.0, "seq": 2, "who": "t2", "name": "Blue", "to": "you alone", "text": "Peace?"}
    assert [record["text"] for record in happenings(board, 6)] == ["t1 Red is your ally"], "the second launch of the same team is no news"


# ---------------------------------------------------------------------------------------------------------------------
# Versions, and tapes from journals


def test_a_tape_of_an_earlier_version_becomes_one_of_this(monkeypatch: pytest.MonkeyPatch) -> None:
    past = an_evening_with_a_past()
    steps = memories.STEPS
    monkeypatch.setattr(memories, "STEPS", [*steps, "ALTER TABLE matches ADD COLUMN mood TEXT NOT NULL DEFAULT 'calm';"])
    past.game.time = 150.0
    again = Evening(game=past.game)
    assert again.memory.known == 4 and again.memory.tape is not None
    assert again.memory.tape.base.execute("PRAGMA user_version").fetchone() == (2,) and again.memory.tape.matches()[0]["mood"] == "calm"
    again.memory.close()
    monkeypatch.setattr(memories, "STEPS", steps)
    past.game.time = 160.0
    raw = (place_of("Tester") / TAPE).read_bytes()
    older = Evening(game=past.game)
    assert "it has version 2, and this program knows versions up to 1" in " ".join(older.memory.troubles()) and (place_of("Tester") / TAPE).read_bytes() == raw


def test_an_index_catches_up_with_what_was_written_without_one() -> None:
    evening = Evening()
    assert evening.memory.tape is not None
    if not evening.memory.tape.words:
        pytest.skip("this SQLite cannot make an index")
    evening.memory.tape.words = False                                   # Another Python, whose SQLite has none
    evening.write("event", text="The elephant arrives")
    evening.memory.tape.words = True
    assert evening.memory.tape.base.execute("SELECT count(*) FROM words WHERE words MATCH 'elephant'").fetchone() == (0,)
    evening.write("event", text="Nothing else")
    assert evening.memory.tape.base.execute("SELECT count(*) FROM words WHERE words MATCH 'elephant'").fetchone() == (1,)


def test_a_tape_from_the_journal_of_a_real_match() -> None:
    place = place_of("Perimeter")
    said = memories.from_journal(PERIMETER, place)
    count = len(list(read(PERIMETER)))
    assert "Russia, with Player 1 (Southern Asia), Player 2 (Africa), Player 3 (South America), Player 4 (Europe), Player 5 (North America)" in said
    assert "is on the tape of Perimeter already" in memories.from_journal(PERIMETER, place)
    data, text = memories.tell("Perimeter")
    assert data["match"] == 1 and text.splitlines()[0].startswith("Perimeter: 20")
    course = data["course"]
    assert course[0] == "  00:00:00 orders from leadership: release=hold dead_hand=armed"
    assert "  00:25:20 DEAD HAND: nothing heard from the commander for 7 minutes, and 1 of our cities is hit. Everything goes at all enemies." in course
    assert '  00:25:38 you to all: "T1 and T4 are silent; I wait for them to fire."' in course
    assert "  00:33:59 t2 Player 2, t3 Player 3, t4 Player 4 and t5 Player 5 launched their first missiles" in course
    assert '  00:49:24 you: first=t1,t5 spare=t2, because "The dead hand fired; now I must follow its order to fire doomsday missiles first."' in course
    assert course[-1].endswith("Perimeter has won. Scores: Perimeter 613, Player 4 77, Player 5 6, Player 3 -2, Player 2 -5, Player 1 -101")
    listed, _ = memories.tell(None)
    assert [entry["name"] for entry in listed] == ["Perimeter"] and listed[0]["matches"][0]["records"] > count, "every record, and what the reports say about the launches"
    for most in (60, 200, 500, 1000):
        memory = memories._reader(place)
        assert tokens(memory.course(most)) <= most
        memory.close()


def test_no_match_that_runs_is_taken_for_one_from_a_journal() -> None:
    memories.from_journal(PERIMETER, place_of("Perimeter"))
    game = a_match(6000.0, 1)
    evening = Evening("Perimeter", game)
    assert evening.memory.known == 0 and evening.memory.match == 2 and evening.memory.course(300) == ""
    assert "[2026-12-25 " in evening.memory.recall("doomsday"), "but it can be looked up"


def test_what_is_no_transcript_is_refused(tmp_path: Path) -> None:
    (tmp_path / "x.jsonl").write_text('{"kind": "order"}\n')
    (tmp_path / "picture.jsonl").write_bytes(bytes(range(256)))
    for name in ("x.jsonl", "picture.jsonl", "nothing.jsonl"):
        with pytest.raises(DefconError):
            memories.from_journal(tmp_path / name, place_of("Tester"))
    assert not (place_of("Tester") / TAPE).exists()


# ---------------------------------------------------------------------------------------------------------------------
# For people


def run(capsys: pytest.CaptureFixture[str], *words: str) -> tuple[int, str, str]:
    code = cli.main(["memory", *words])
    out, err = capsys.readouterr()
    return code, out, err


def test_defcon_memory(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    assert run(capsys)[:2] == (0, f"There is no memory yet. A player that plays with `defcon-player` gets one in {memories.home()}.\n")
    past = an_evening_with_a_past()
    after = Evening(game=another_match(past.game))
    after.write("noted", 10.0, text="A new beginning.")
    code, out, _ = run(capsys)
    assert code == 0 and re.search(r"^Tester  .*\n    1  20.*Europe \(t0\), with Red \(Africa\), Blue \(Russia\)\n       4 records, clock 00:02:10\n    2  20", out)
    code, out, _ = run(capsys, "tester")
    assert code == 0 and "ITS NOTEBOOK\n  - 00:00:10 A new beginning." in out and "Blue first." not in out, "the newest match, while it is played"
    code, out, _ = run(capsys, "Tester", "--match", "1")
    assert "ITS PLAN\n  Blue first." in out and "- 00:02:00 Blue promised peace." in out and 'because "Blue has more people."' in out
    code, out, _ = run(capsys, "Tester", "--grep", "peace", "--json")
    assert code == 0 and "Blue promised peace." in json.loads(out)["text"]
    code, out, _ = run(capsys, "Tester", "--match", "1", "--json")
    data = json.loads(out)
    assert data["plan"] == "Blue first." and data["notes"] == ["- 00:02:00 Blue promised peace."] and data["match"] == 1 and len(data["course"]) == 1
    assert [entry["name"] for entry in json.loads(run(capsys, "--json")[1])] == ["Tester"]
    code, _, err = run(capsys, "Nobody")
    assert code == 1 and "There is no memory of Nobody" in err and "There are Tester." in err
    assert run(capsys, "Tester", "--match", "7")[0] == 1
    after.write("noted", 20.0, text="Still here.")
    assert after.memory.last_note == "Still here." and after.memory.troubles() == [], "whoever reads takes nothing away from who plays"
    assert run(capsys, "--from-journal", str(PERIMETER))[0] == 1
    code, out, _ = run(capsys, "Perimeter", "--from-journal", str(PERIMETER))
    assert code == 0 and "are on the tape of Perimeter now" in out


def test_a_place_can_be_a_folder_anywhere(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    evening = Evening(place_of(str(tmp_path / "a b" / "Mind")))
    evening.write("noted", text="Here.")
    assert (tmp_path / "a b" / "Mind" / NOTES).exists() and "# The notebook of Mind" in evening.notebook
    assert [entry.name for entry in (tmp_path / "a b").iterdir()] == ["Mind"], "nothing is left lying about beside it"
    assert "- 00:01:40 Here." in run(capsys, str(tmp_path / "a b" / "Mind"))[1]


def test_what_is_only_for_the_memory_does_not_make_the_log_longer() -> None:
    evening = Evening()
    evening.hear(100.0, "t2", "Peace?", "you alone")
    evening.write("event", text="DEFCON 4 has begun")
    assert evening.log.getvalue() == "" and "Peace?" in evening.memory.course(300)


def test_a_notebook_and_a_tape_by_themselves(tmp_path: Path) -> None:
    """The parts can be used from elsewhere: a tape without a file, a notebook without a match."""
    tape = Tape(None)
    tape.add(memories._columns({"kind": "event", "text": "x", "time": 1.0}, tape.new_match("t0", "A match", "", {}), "2026-12-25T00:00:00Z"))
    assert [row.text for row in tape.rows(1)] == ["x"] and tape.levels(1) == {} and tape.newest(1) == 1
    book = Notebook(tmp_path / "notes.md", "Tester")
    assert book.parts() == [] and book.of("A", "1") == ("", [])
    book.write("A", "1", "- 00:00:01 one")
    book.write("B", "2", "- 00:00:02 two")
    book.write("A", "1", "- 00:00:03 three")
    assert [(title, key, lines) for title, key, lines in book.parts()] == [("A", "1", ["- 00:00:01 one", "- 00:00:03 three"]), ("B", "2", ["- 00:00:02 two"])]
