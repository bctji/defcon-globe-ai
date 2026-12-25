"""What is in a recording, without the game: its head, its letters, and the clock that they give."""

from __future__ import annotations

import struct
import zlib
from pathlib import Path
from typing import Any

import pytest

from defcon_ai import cinema
from defcon_ai.tape import HEAD, CinemaError, Clock, Damaged, Recording, Said, Tape, directory, letters


def packed(entries: dict[str, Any], *inner: bytes, name: str = "d") -> bytes:
    """A directory as the game writes it."""
    def text(words: str) -> bytes:
        return bytes([len(words)]) + words.encode("latin-1")

    data = b"<" + text(name) + bytes([len(entries)])
    for key, value in entries.items():
        data += text(key)
        if isinstance(value, bool):
            data += b"\x05" + bytes([value])
        elif isinstance(value, int):
            data += b"\x01" + struct.pack("<i", value)
        elif isinstance(value, float):
            data += b"\x07" + struct.pack("<d", value)
        else:
            data += b"\x04" + text(value)
    return data + bytes([len(inner)]) + b"".join(inner) + b">"


def letter(tick: int, data: bytes) -> bytes:
    return b"L" + struct.pack("<iI", tick, len(data) + 1) + data + b"\x00"


def recording(folder: Path, *records: bytes, **facts: Any) -> Path:
    """A file as the war archive has them, with the records in blocks of two."""
    head = packed({"Date": "2026-12-25 04:13", "StartTick": 16, "Ticks": 6000, "GameTime": 9000, "Finished": True, "Winner": 1, "Teams": 0, **facts}, name="Replay")
    body = b""
    for at in range(0, len(records), 2):
        block = b"".join(records[at:at + 2])
        small = zlib.compress(block)
        body += struct.pack("<II", len(block), len(small)) + small
    file = folder / "war.dcrec"
    file.write_bytes((b"DEFCONRC" + struct.pack("<II", HEAD, len(head)) + head).ljust(HEAD, b"\x00") + body)
    return file


def wish(tick: int, team: int, speed: int) -> bytes:
    """The server puts what the players want into letters of its own."""
    return letter(tick, packed({"c": "sh", "i": tick}, packed({"c": "cp", "sd": team, "db": team, "do": speed})))


def said(tick: int, team: int, words: str, to: int = 100) -> bytes:
    return letter(tick, packed({"c": "sh"}, packed({"c": "cs", "db": team, "dq": to, "dr": words})))


def test_the_letters_of_a_recording(tmp_path: Path) -> None:
    file = recording(tmp_path, wish(22, 0, 20), b"E" + struct.pack("<iI", 23, 100), b"H" + struct.pack("<i", 123) + b"checksum", said(1746, 0, "Dead hand: our land was hit"),
                     said(1746, 0, "and nobody stopped the clock."), b"M" + b"\x01" * 40, said(1750, 1, "What dead hand?"), said(1760, 1, "To my friends only.", to=101),
                     letter(7, packed({"c": "cf", "db": 0, "df": 2})), letter(8, packed({"c": "cf", "db": 1, "df": 5})), letter(9, packed({"c": "cf", "db": 1, "df": 5})))
    tape = Tape.read(Recording.read(file))
    assert tape.speeds == [(22, 20.0)] and tape.lands == {0: ["europe"], 1: []}, "asking for a land again gives it back"
    assert tape.chat == [Said(1746, 0, "Dead hand: our land was hit and nobody stopped the clock."), Said(1750, 1, "What dead hand?")], "a long message comes in pieces"
    assert [tick for tick, _ in letters(file)][:2] == [22, 22]


def test_the_clock_of_a_match_that_stood_still(tmp_path: Path) -> None:
    """Ticks go by while nothing moves, and a recording goes on when the match is over. The speeds tell what the ticks alone cannot."""
    recorded = Recording.read(recording(tmp_path, wish(22, 0, 20), wish(222, 0, 0), wish(1222, 0, 10), wish(1422, 0, 20)))
    clock = Clock.of(recorded, Tape.read(recorded))
    assert [clock.time(tick) for tick in (16, 22, 122, 222, 700, 1222, 1322, 1422, 1522)] == pytest.approx([0, 3, 203, 403, 403, 403, 503, 603, 803])
    assert clock.tick(203) == 122 and clock.tick(503) == 1322 and clock.tick(403) == 222, "the first tick of a moment"
    assert all(clock.tick(clock.time(tick)) <= tick and clock.time(clock.tick(clock.time(tick))) == clock.time(tick) for tick in range(16, 5000, 37))


def test_until_somebody_asks_a_match_runs_at_five_times_the_speed(tmp_path: Path) -> None:
    """As in a real recording whose player first thought for 46 ticks and then stopped the clock: its head has 3,493 seconds, and with a start at speed 1 they were 3,475."""
    recorded = Recording.read(recording(tmp_path, wish(73, 0, 0), wish(948, 0, 20), StartTick=27))
    clock = Clock.of(recorded, Tape.read(recorded))
    assert [clock.time(tick) for tick in (27, 72, 73, 948, 958)] == pytest.approx([0, 22.5, 23, 23, 43])


def test_whoever_has_said_nothing_wishes_for_five(tmp_path: Path) -> None:
    """A table with two people, of whom one asks for more speed and the other is silent for a while. The computer player has no say."""
    sides = {"Teams": 3, "Team0Id": 0, "Team0Name": "One", "Team0AI": False, "Team1Id": 1, "Team1Name": "Two", "Team1AI": False, "Team2Id": 2, "Team2Name": "Player 1", "Team2AI": True}
    found = Recording.read(recording(tmp_path, wish(216, 0, 20), wish(316, 1, 20), **sides))
    tape = Tape.read(found)
    assert tape.speeds == [(216, 5.0), (316, 20.0)]
    clock = Clock.of(found, tape)
    assert [clock.time(tick) for tick in (16, 216, 316, 416)] == [0.0, 100.0, 150.0, 350.0]


def test_the_slowest_wish_counts(tmp_path: Path) -> None:
    recorded = Recording.read(recording(tmp_path, wish(20, 0, 20), wish(30, 1, 5), wish(40, 0, 10), wish(50, 1, 20)))
    assert Tape.read(recorded).speeds == [(20, 20.0), (30, 5.0), (50, 10.0)]


def test_a_recording_that_was_not_finished(tmp_path: Path) -> None:
    """The game was still writing, or a newer version writes something else. What can be read is read."""
    file = recording(tmp_path, wish(22, 0, 20), wish(222, 0, 5), wish(300, 0, 1))
    file.write_bytes(file.read_bytes()[:-9])
    assert Tape.read(Recording.read(file)).speeds == [(22, 20.0), (222, 5.0)]
    strange = recording(tmp_path, wish(22, 0, 20), b"Z" + b"\x00" * 30, wish(222, 0, 5))
    assert Tape.read(Recording.read(strange)).speeds == [(22, 20.0)]
    assert Tape.read(Recording(tmp_path / "nothing.dcrec")) == Tape()


def test_without_a_tape_the_end_is_known(tmp_path: Path) -> None:
    recorded = Recording.read(recording(tmp_path))
    clock = Clock.of(recorded, Tape.read(recorded))
    assert clock.time(16) == 0 and clock.time(6000) == 9000 and clock.time(3008) == 4500


def test_entries_of_every_kind() -> None:
    data = b"<\x01d\x05" + b"\x01a\x03\x07" + b"\x01b\x02" + struct.pack("<f", 1.5) + b"\x01c\x07" + struct.pack("<d", -24.3) + b"\x01e\x05\x01" + b"\x01f\x09unknown"
    assert directory(data)[0] == {"a": 7, "b": 1.5, "c": -24.3, "e": True}, "and it stops at what it does not know"
    assert directory(b"no directory")[0] == {} and directory(b"")[0] == {}


@pytest.mark.parametrize("winner, found", [(1, 1), (0, 0), (999, None), (-1, None)])
def test_who_has_won(tmp_path: Path, winner: int, found: int | None) -> None:
    """The game writes 999 when nobody has."""
    head = Recording.read(recording(tmp_path, Winner=winner, Teams=2, Team0Id=0, Team0Name="Tester", Team1Id=1, Team1Name="Player 1", Team1AI=True))
    assert head.winner == found and [(team.name, team.computer) for team in head.teams] == [("Tester", False), ("Player 1", True)]


@pytest.mark.parametrize("facts", [{"Teams": 100_000}, {"Teams": -1}, {"Teams": "two"}, {"Winner": "nobody"}, {"Ticks": float("inf")}, {"GameTime": float("nan")}])
def test_a_head_that_makes_no_sense(tmp_path: Path, facts: dict[str, Any]) -> None:
    """One wrong byte makes two billion teams of two, and a list of them takes all the memory of the computer. Here there are a hundred thousand. Whoever looks through a whole
    archive leaves such a file out."""
    file = recording(tmp_path, **facts)
    with pytest.raises(Damaged, match="war.dcrec is damaged: its head makes no sense."):
        Recording.read(file)
    assert cinema.recordings([tmp_path]) == []


@pytest.mark.parametrize("data", [b"", b"DEFCON", b"MZ" + b"\x00" * 60])
def test_what_is_no_recording(tmp_path: Path, data: bytes) -> None:
    file = tmp_path / "x.dcrec"
    file.write_bytes(data)
    with pytest.raises(CinemaError, match="is not a recorded match"):
        Recording.read(file)
