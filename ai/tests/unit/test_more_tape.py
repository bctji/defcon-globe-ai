"""Recordings once more: sides with other numbers, names with other letters, files that break off anywhere, and who has said and held what."""

from __future__ import annotations

import struct
import zlib
from pathlib import Path
from typing import Any

import pytest

from defcon_ai.cinema import recordings
from defcon_ai.tape import HEAD, CinemaError, Clock, Recording, Said, Tape


def directory(entries: dict[str, Any], *inner: bytes, name: str = "d") -> bytes:
    """Names and values as the game writes them."""
    def text(words: str) -> bytes:
        return bytes([len(words)]) + words.encode("latin-1")

    data = b"<" + text(name) + bytes([len(entries)])
    for key, value in entries.items():
        data += text(key) + (b"\x05" + bytes([value]) if isinstance(value, bool) else b"\x01" + struct.pack("<i", value) if isinstance(value, int) else
                             b"\x07" + struct.pack("<d", value) if isinstance(value, float) else b"\x04" + text(value))
    return data + bytes([len(inner)]) + b"".join(inner) + b">"


def letter(tick: int, **entries: Any) -> bytes:
    """What a player has done, in a letter of the server."""
    data = directory({"c": "sh"}, directory(entries)) + b"\x00"
    return b"L" + struct.pack("<iI", tick, len(data)) + data


def said(tick: int, team: int, words: str) -> bytes:
    return letter(tick, c="cs", db=team, dq=100, dr=words)


def written(folder: Path, *blocks: bytes, name: str = "war.dcrec", **facts: Any) -> Path:
    """A file of the war archive."""
    head = directory({"Date": "2026-12-25 04:13", "StartTick": 16, "Ticks": 4000, "GameTime": 6000, "Finished": True, "Winner": 1, "Dead": 48800000, "Teams": 0, **facts}, name="Replay")
    body = b"".join(struct.pack("<II", len(block), len(small)) + small for block in blocks for small in [zlib.compress(block)])
    file = folder / name
    file.write_bytes((b"DEFCONRC" + struct.pack("<II", HEAD, len(head)) + head).ljust(HEAD, b"\x00") + body)
    return file


# ---------------------------------------------------------------------------------------------------------------------
# The head


def test_sides_keep_the_numbers_that_the_game_has_given_them(tmp_path: Path) -> None:
    """Who has won, who held what and who said what goes by them, and they need not begin at 0."""
    head = Recording.read(written(tmp_path, Teams=2, Team0Id=3, Team0Name="Tester", Team1Id=5, Team1Name="Guest", Winner=5))
    assert [(team.id, team.name) for team in head.teams] == [(3, "Tester"), (5, "Guest")] and head.winner == 5


@pytest.mark.parametrize("finished", [True, False])
def test_a_match_that_was_left_is_not_told_as_finished(finished: bool, tmp_path: Path) -> None:
    assert Recording.read(written(tmp_path, Finished=finished)).finished is finished


def test_names_and_words_may_have_other_letters(tmp_path: Path) -> None:
    head = Recording.read(written(tmp_path, said(900, 0, "Schöne Grüße."), Teams=1, Team0Name="Gäst"))
    assert head.teams[0].name == "Gäst" and Tape.read(head).chat == [Said(900, 0, "Schöne Grüße.")]


def test_a_folder_is_no_recording(tmp_path: Path) -> None:
    """Nor is a file that the game does not let others read."""
    with pytest.raises(CinemaError, match="Cannot read"):
        Recording.read(tmp_path)


def test_a_recording_may_break_off_anywhere(tmp_path: Path) -> None:
    """The game writes it anew every half minute, and somebody may read meanwhile. What is there already is read, and the rest is no reason to stop."""
    file = written(tmp_path, *(letter(tick, c="cp", db=0, do=speed) for tick, speed in ((22, 20), (222, 5), (300, 1))), Teams=1, Team0Name="Tester")
    whole, all_of_it = file.read_bytes(), [(22, 20.0), (222, 5.0), (300, 1.0)]
    found = set()
    for end in [*range(20, 16 + struct.unpack("<I", whole[12:16])[0]), *range(HEAD, len(whole) + 1)]:
        file.write_bytes(whole[:end])
        head = Recording.read(file)
        tape = Tape.read(head)
        assert "2026-12-25 04:13".startswith(head.date) and tape.speeds == all_of_it[:len(tape.speeds)]
        found.add((bool(head.date), len(head.teams), len(tape.speeds)))
    assert found == {(False, 0, 0), (True, 0, 0), (True, 1, 0), (True, 1, 1), (True, 1, 2), (True, 1, 3)}


@pytest.mark.parametrize("case", ["the time is a text", "the winner is a text", "a speed is a text"])
def test_a_strange_recording_is_no_trouble_for_the_others(case: str, tmp_path: Path) -> None:
    facts = {"the time is a text": {"GameTime": "01:40:00"}, "the winner is a text": {"Winner": "nobody"}}.get(case, {})
    speed: Any = "full" if case == "a speed is a text" else 20
    written(tmp_path, letter(22, c="cp", db=0, do=speed), name="strange.dcrec", **facts)
    written(tmp_path, letter(22, c="cp", db=0, do=20), name="good.dcrec")
    assert [Tape.read(found).speeds for found in recordings([tmp_path]) if found.file.name == "good.dcrec"] == [[(22, 20.0)]]
    assert all(isinstance(Tape.read(found), Tape) for found in recordings([tmp_path]))


@pytest.mark.parametrize("strange", ["full", float("nan"), float("inf"), -1])
def test_what_is_no_speed_does_not_change_it(strange: Any, tmp_path: Path) -> None:
    wishes = [letter(tick, c="cp", db=0, do=speed) for tick, speed in ((22, 20), (222, strange), (300, 5))]
    assert Tape.read(Recording.read(written(tmp_path, *wishes))).speeds == [(22, 20.0), (300, 5.0)]


# ---------------------------------------------------------------------------------------------------------------------
# What comes behind it


def test_nothing_is_lost_behind_a_mark(tmp_path: Path) -> None:
    """Marks, ticks without a letter and checksums stand between the letters, and each is as long as it is."""
    between = b"M" + b"\x01" * 40, b"E" + struct.pack("<iI", 23, 100), b"H" + struct.pack("<i", 123) + b"checksum"
    block = b"".join(part for number, other in enumerate(between) for part in (other, said(900 + number, 0, f"Message {number}.")))
    assert [words.text for words in Tape.read(Recording.read(written(tmp_path, block))).chat] == ["Message 0.", "Message 1.", "Message 2."]


def test_two_who_speak_at_the_same_moment_have_said_two_things(tmp_path: Path) -> None:
    file = written(tmp_path, said(900, 0, "Shall we stop?") + said(900, 1, "Never."))
    assert Tape.read(Recording.read(file)).chat == [Said(900, 0, "Shall we stop?"), Said(900, 1, "Never.")]


def test_who_has_chosen_which_land(tmp_path: Path) -> None:
    """The game numbers them as it lists them everywhere. What is no land chooses none."""
    choices = [letter(5 + number, c="cf", db=number, df=number) for number in range(6)] + [letter(20, c="cf", db=2, df=-1), letter(21, c="cf", db=3, df=6)]
    assert Tape.read(Recording.read(written(tmp_path, *choices))).lands == {
        0: ["north_america"], 1: ["south_america"], 2: ["europe"], 3: ["russia"], 4: ["south_asia"], 5: ["africa"]}


def test_the_clock_stands_still_when_the_match_is_over(tmp_path: Path) -> None:
    recorded = Recording.read(written(tmp_path, letter(16, c="cp", db=0, do=20), said(3616, 0, "Well played.")))
    tape = Tape.read(recorded)
    clock = Clock.of(recorded, tape)
    assert clock.time(3016) == recorded.game_time == 6000 and clock.time(tape.chat[0].tick) == 6000


def test_a_moment_after_the_end_is_the_end(tmp_path: Path) -> None:
    """Where the head breaks off before it says how late it was nobody knows the end, and the clock goes on."""
    recorded = Recording.read(written(tmp_path, letter(16, c="cp", db=0, do=20)))
    assert [Clock.of(recorded, Tape.read(recorded)).tick(seconds) for seconds in (5998.0, 6000.0, 9000.0)] == [3015, 3016, 3016]
    recorded.game_time = 0.0
    assert Clock.of(recorded, Tape.read(recorded)).time(4000) == 7968.0
