"""`defcon replays`: which matches were recorded, and what is made of the words of `defcon-headless --verify`. Without the game.

data/2026-12-25_042245.dcrec is a real recording of preview 5b. Its client was ended by force some seconds after the match had begun, and until then the game had written
the file only once: 17 ticks. Where the game would play it again, a small program prints what the real one prints, byte for byte."""

from __future__ import annotations

import errno
import json
import os
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

import pytest

from defcon_ai import cinema, cli, launcher, replays
from defcon_ai.cli import main
from defcon_ai.client import GameClient
from defcon_ai.errors import NotReachable
from defcon_ai.replays import NoVerdict
from defcon_ai.tape import HEAD, CinemaError, Damaged
from defcon_testkit import TESTS

from .test_album_tape import packed, recording, wish

DATA = Path(__file__).parent / "data"
REAL = DATA / "2026-12-25_042245.dcrec"
TICKS = 17
TEAMS_AT = REAL.read_bytes().index(b"\x05Teams\x01") + 7           # Where the number of teams is, four bytes
HEAD_ENDS = 16 + struct.unpack_from("<I", REAL.read_bytes(), 12)[0]
Capture = pytest.CaptureFixture[str]


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Nothing of this computer is found: no client that was started, no game, no archive of anybody, and no folder `data` that happens to be above the temporary one."""
    for name in ("DEFCON_HEADLESS", "DEFCON_GAME", "DEFCON_DATA", "DEFCON_REPLAYS", "DEFCON_WINE", "APPDATA"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DEFCON_AI_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("WINEPREFIX", str(tmp_path / "wine"))
    monkeypatch.setenv("PATH", "")
    monkeypatch.setattr(launcher, "_source_trees", lambda: [])
    monkeypatch.setattr(launcher, "_package_folders", lambda: [])
    near = launcher.data_near
    monkeypatch.setattr(launcher, "data_near", lambda program: found if (found := near(program)) and Path(found).is_relative_to(tmp_path.resolve()) else None)
    return tmp_path / "home"


# ---------------------------------------------------------------------------------------------------------------------
# What there is


def test_a_real_recording_in_the_list(capsys: Capture) -> None:
    """The folder is named once, and the files by their names: with a path in every line, no line would fit on a screen."""
    assert main(["replays", "list", "--folder", str(DATA)]) == 0
    assert capsys.readouterr().out.splitlines() == [
        str(DATA),
        "date              winner        game time  file                     players",
        f"2026-12-25 04:22  not finished  00:00:00   {REAL.name}  Ender 0, Player 1 (computer) 0"]


def test_the_list_for_programs(capsys: Capture) -> None:
    assert main(["replays", "list", "--folder", str(DATA), "--json"]) == 0
    printed = capsys.readouterr().out
    assert printed.count("\n") == 1 and json.loads(printed) == {"folders": [str(DATA)], "unreadable": [], "elsewhere": [], "replays": [{
        "file": str(REAL), "date": "2026-12-25 04:22", "version": "1.6", "start_tick": 16, "ticks": TICKS, "game_time": 0.0, "finished": False, "winner": None, "dead": 0,
        "teams": [{"id": 0, "name": "Ender", "computer": False, "score": 0, "dead": 0, "kills": 0},
                  {"id": 1, "name": "Player 1", "computer": True, "score": 0, "dead": 0, "kills": 0}]}]}


def match(folder: Path, name: str, **facts: Any) -> Path:
    """A recording of a match between a person and a computer player."""
    seats = {"Teams": 2, "Team0Id": 0, "Team0Name": "Tester", "Team0Score": 99, "Team1Id": 1, "Team1Name": "Player 1", "Team1AI": True, "Team1Score": 137}
    folder.mkdir(parents=True, exist_ok=True)
    return recording(folder, wish(22, 0, 20), **{**seats, **facts}).rename(folder / name)


def test_the_list_is_what_it_shows_when_nothing_else_is_said(capsys: Capture) -> None:
    assert main(["replays", "list", "--folder", str(DATA)]) == 0
    shown = capsys.readouterr().out
    assert main(["replays", "--folder", str(DATA)]) == 0 and capsys.readouterr().out == shown


def test_who_has_won_and_the_latest_match_first(tmp_path: Path, capsys: Capture) -> None:
    """By the date of the match. Files that were copied or unpacked are all of the same minute, and one that somebody has given another name says nothing of its day."""
    archive = tmp_path / "archive"
    match(archive, "2026-12-25_100000.dcrec", Date="2026-12-25 10:00", Winner=1)
    match(archive, "2026-12-26_100000.dcrec", Date="2026-12-26 10:00", Winner=999, GameTime=16314)
    match(archive, "final.dcrec", Date="2026-12-24 10:00", Winner=-1, Finished=False)
    (archive / "notes.txt").write_text("no recording")
    assert main(["replays", "list", "--folder", str(archive)]) == 0
    assert capsys.readouterr().out.splitlines() == [
        str(archive),
        "date              winner        game time  file                     players",
        "2026-12-26 10:00  nobody        04:31:54   2026-12-26_100000.dcrec  Player 1 (computer) 137, Tester 99",
        "2026-12-25 10:00  Player 1      02:30:00   2026-12-25_100000.dcrec  Player 1 (computer) 137, Tester 99",
        "2026-12-24 10:00  not finished  02:30:00   final.dcrec              Player 1 (computer) 137, Tester 99"]


def sides(count: int) -> dict[str, Any]:
    """The head of a match of so many sides, as long as real ones are."""
    known: dict[str, Any] = {"Teams": count, "Winner": 0, "Team0Id": 0, "Team0Name": "Perimeter", "Team0Score": 613}
    for team in range(1, count):
        known |= {f"Team{team}Id": team, f"Team{team}Name": f"Player {team}", f"Team{team}AI": True, f"Team{team}Score": 90 - 40 * team}
    return known


def test_the_table_fits_on_a_screen(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Capture) -> None:
    """120 letters are what a console of Windows has. Players who do not fit stand below, and whatever their number is, the other columns line up. In a file, and for `grep`,
    every match is one line."""
    archive = tmp_path / "archive"
    match(archive, "2026-12-25_100000.dcrec", Date="2026-12-25 10:00", Finished=False)
    match(archive, "2026-12-26_100000.dcrec", Date="2026-12-26 10:00", **sides(3))
    match(archive, "2026-12-27_100000.dcrec", Date="2026-12-27 10:00", **sides(6))
    words = ["replays", "list", "--folder", str(archive), "--colour", "never"]
    monkeypatch.setattr(cli, "_terminal_width", lambda: 120)
    assert main(words) == 0
    assert list(map(len, capsys.readouterr().out.splitlines()[2:])) == [205, 129, 102]

    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    assert main(words) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines == [
        str(archive),
        "date              winner        game time  file                     players",
        "2026-12-27 10:00  Perimeter     02:30:00   2026-12-27_100000.dcrec  Perimeter 613, Player 1 (computer) 50,",
        "                                                                    Player 2 (computer) 10, Player 3 (computer) -30,",
        "                                                                    Player 4 (computer) -70, Player 5 (computer) -110",
        "2026-12-26 10:00  Perimeter     02:30:00   2026-12-26_100000.dcrec  Perimeter 613, Player 1 (computer) 50,",
        "                                                                    Player 2 (computer) 10",
        "2026-12-25 10:00  not finished  02:30:00   2026-12-25_100000.dcrec  Player 1 (computer) 137, Tester 99"]
    assert max(map(len, lines[1:])) < 120


def test_nobody_is_lost_or_torn_apart_on_a_small_screen(tmp_path: Path) -> None:
    """Where not even one player fits behind the other columns, nothing helps, and every match is one line again."""
    matches = [replays.read(match(tmp_path, f"{count}.dcrec", Date="2026-12-25 10:00", **sides(count))) for count in (6, 1, 3)]
    whole, before = [replays.row(recording) for recording in matches], len("2026-12-25 10:00  Perimeter  game time  6.dcrec  ")
    assert replays.rows(matches) == whole
    for room in range(200):
        table = replays.rows(matches, before + room)
        assert " ".join(line[-1] for line in table) == " ".join(line[-1] for line in whole)
        assert [line[:-1] for line in table if line[0]] == [line[:-1] for line in whole]
        if room < len("Player 2 (computer) 10,"):
            assert table == whole
        if room >= len("Player 5 (computer) -110,"):
            assert all(len(line[-1]) <= room for line in table)
    exactly = before + len(whole[2][-1])
    assert replays.rows(matches[2:], exactly) == whole[2:] and len(replays.rows(matches[2:], exactly - 1)) == 2


def test_without_a_folder_it_looks_where_our_clients_keep_their_matches(home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Capture) -> None:
    """Every folder has a table of its own, the one with the latest match first."""
    match(home / "replays", "2026-12-25_100000.dcrec", Date="2026-12-25 10:00")
    match(tmp_path / "elsewhere", "2026-12-25_110000.dcrec", Date="2026-12-25 11:00")
    assert main(["replays"]) == 0
    first = capsys.readouterr().out.splitlines()
    assert len(first) == 3 and first[0] == str(home / "replays") and "2026-12-25_100000.dcrec" in first[2]
    monkeypatch.setenv("DEFCON_REPLAYS", str(tmp_path / "elsewhere"))
    assert main(["replays", "list"]) == 0
    second = capsys.readouterr().out.splitlines()
    assert second[0] == str(tmp_path / "elsewhere") and "2026-12-25_110000.dcrec" in second[2] and second[3] == ""
    assert second[4:] == first, "`defcon client start --record` goes into our home all the same"


def test_a_client_that_runs_knows_its_folder(home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """`defcon client start --record DIR`"""
    clients = [SimpleNamespace(replays=folder) for folder in (str(tmp_path / "asked for"), None, str(home / "replays"), str(tmp_path / "asked for"))]
    monkeypatch.setattr(launcher, "running", lambda: clients)
    assert replays.folders() == [tmp_path / "asked for", home / "replays"], "each once, and nothing for one that records nothing"
    assert replays.folders(str(tmp_path)) == [tmp_path], "whoever names a folder gets that one"


@pytest.mark.parametrize("variable", [None, "of the user"])
def test_the_launcher_records_where_the_list_looks(variable: str | None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Both work it out by themselves, so this holds them together."""
    told: list[str] = []

    def popen(command: list[str], **options: Any) -> None:
        told.append(options["env"]["DEFCON_REPLAYS"])
        raise OSError("this is no game")

    game = tmp_path / "game.py"
    game.write_text("")
    monkeypatch.setenv("DEFCON_GAME", str(game))
    if variable:
        monkeypatch.setenv("DEFCON_REPLAYS", str(tmp_path / variable))
    monkeypatch.setattr(launcher, "subprocess", SimpleNamespace(Popen=popen, DEVNULL=subprocess.DEVNULL, STDOUT=subprocess.STDOUT))
    with pytest.raises(launcher.LaunchFailure, match="this is no game"):
        launcher.start(eyes=True, port=launcher.free_port(0))
    assert len(told) == 1 and Path(told[0]) == replays.folders()[0]


CLIENT = """
import os, shutil, sys, threading
sys.path[:0] = {paths!r}
from defcon_testkit.server import TapeServer
from defcon_testkit.world import World
gone = threading.Event()
game = TapeServer(World.at("lobby", "idle"), port=int(sys.argv[sys.argv.index("--api-port") + 1]))
game.answers["quit"] = lambda params: (gone.set(), {{"result": {{}}}})[1]
if "--record" in sys.argv:
    shutil.copy({recording!r}, os.environ["DEFCON_REPLAYS"])
gone.wait(20)
threading.Timer(0.1, game.close).start()
"""


def test_the_matches_of_a_client_that_has_ended(home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Capture) -> None:
    """`defcon client start --record DIR`: nobody but the client knew the folder, and it is gone."""
    monkeypatch.delenv("DEFCON_API", raising=False)
    monkeypatch.delenv("DEFCON_API_TOKEN", raising=False)
    program, port = tmp_path / "client.py", str(launcher.free_port(0))
    program.write_text(CLIENT.format(paths=[str(TESTS), str(Path(launcher.__file__).parent.parent)], recording=str(REAL)), encoding="utf-8")
    for folder in ("wars", "wars", "other wars"):
        assert main(["client", "start", "--no-eyes", "--program", str(program), "--port", port, "--record", str(tmp_path / folder)]) == 0
        assert main(["client", "stop", "--port", port]) == 0
    assert launcher.running() == []
    capsys.readouterr()
    assert main(["replays"]) == 0
    printed = capsys.readouterr().out
    assert [line for line in printed.splitlines() if str(tmp_path) in line] == [str(tmp_path / "wars"), str(tmp_path / "other wars")] and printed.count(REAL.name) == 2
    shutil.rmtree(tmp_path / "wars")
    assert replays.folders() == [tmp_path / "other wars", home / "replays"], "a folder that somebody has deleted is no news"


def test_a_folder_is_written_down_once_and_ours_not_at_all(home: Path, tmp_path: Path) -> None:
    for name in ("Kriege, größer", "wars", "Kriege, größer"):
        (tmp_path / name).mkdir(exist_ok=True)
        home.mkdir(exist_ok=True)
        replays.remember(str(tmp_path / name))
    replays.remember(str(home / "replays"))
    assert (home / "replays.txt").read_text("utf-8").splitlines() == [str(tmp_path / "Kriege, größer"), str(tmp_path / "wars")]
    assert replays.folders() == [tmp_path / "Kriege, größer", tmp_path / "wars", home / "replays"]


def test_where_nothing_can_be_written_a_client_starts_all_the_same(home: Path, tmp_path: Path) -> None:
    (home / "replays.txt").mkdir(parents=True)
    replays.remember(str(tmp_path))
    assert replays.folders() == [home / "replays"]


def test_there_is_more_in_other_archives(home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Capture) -> None:
    """That of the person who plays here, for one. It is named whether there is something in ours or not, because the list looks complete. An empty one is not."""
    (home / "replays").mkdir(parents=True)
    (tmp_path / "empty").mkdir()
    match(tmp_path / "of the game", "2026-12-25_100000.dcrec")
    match(tmp_path / "of a friend", "2026-12-25_100000.dcrec")
    match(tmp_path / "of a friend", "2026-12-25_110000.dcrec")
    monkeypatch.setattr(cinema, "archives", lambda: [home / "replays", tmp_path / "empty", tmp_path / "of the game", tmp_path / "of a friend"])
    hints = [f'One recorded match is in another archive: defcon replays list --folder "{tmp_path / "of the game"}"',
             f'2 recorded matches are in another archive: defcon replays list --folder "{tmp_path / "of a friend"}"']
    monkeypatch.setattr(launcher, "typed", lambda: "defcon")
    assert main(["replays", "list"]) == 0
    assert capsys.readouterr().out.splitlines() == [f"There are no recorded matches in {home / 'replays'}.",
                                                    "The headless game client keeps its matches when it is told to: defcon client start --record", *hints]
    match(home / "replays", "2026-12-25_120000.dcrec")
    assert main(["replays"]) == 0
    assert capsys.readouterr().out.splitlines()[3:] == hints

    assert main(["replays", "list", "--folder", str(home)]) == 0
    assert capsys.readouterr().out == f"There are no recorded matches in {home}.\n", "whoever names a folder asks for that one"
    assert main(["--json", "replays", "list", "--folder", str(home)]) == 0
    assert json.loads(capsys.readouterr().out) == {"folders": [str(home)], "replays": [], "unreadable": [], "elsewhere": [
        {"folder": str(home / "replays"), "count": 1}, {"folder": str(tmp_path / "of the game"), "count": 1}, {"folder": str(tmp_path / "of a friend"), "count": 2}]}


@pytest.mark.parametrize("variable", ["DEFCON_DATA", "DEFCON_GAME", "DEFCON_HEADLESS"])
def test_a_game_that_is_not_there_does_not_spoil_the_list(variable: str, home: Path, monkeypatch: pytest.MonkeyPatch, capsys: Capture) -> None:
    """Its archive is one of the others, and where it is says a variable."""
    match(home / "replays", "2026-12-25_100000.dcrec")
    for value in ("~nobodyhere/game", str(home / "nowhere")):
        monkeypatch.setenv(variable, value)
        assert main(["replays"]) == 0
        assert len(capsys.readouterr().out.splitlines()) == 3


def test_a_folder_that_is_not_there(tmp_path: Path, capsys: Capture) -> None:
    (tmp_path / "file").write_text("no folder")
    for name in ("nowhere", "file"):
        assert main(["replays", "list", "--folder", str(tmp_path / name)]) == 1
        assert capsys.readouterr() == ("", f"There is no folder {tmp_path / name}.\n")


@pytest.mark.skipif(os.name == "nt", reason="Windows finds other words for it")
def test_a_folder_with_a_name_that_nothing_can_have(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Capture) -> None:
    folder = tmp_path / ("a" * 300)
    assert main(["replays", "list", "--folder", str(folder), "--json"]) == 1
    assert json.loads(capsys.readouterr().err) == {"error": {"code": "cinema", "message": f"Cannot read {folder}: File name too long"}}
    monkeypatch.setenv("DEFCON_REPLAYS", str(folder))
    assert main(["replays"]) == 0
    assert capsys.readouterr().out.splitlines()[-1] == f"Cannot read {folder}: File name too long"


def lock(folder: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The folder of somebody else, which he keeps to himself. A superuser may enter every folder, so what the system answers is changed here."""
    def shut(ask: Callable[..., Any], inside_only: bool) -> Callable[..., Any]:
        def answer(path: Any = ".", *more: Any, **options: Any) -> Any:
            there = Path(path) if isinstance(path, (str, os.PathLike)) else Path()
            if folder in there.parents or there == folder and not inside_only:
                raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), str(path))
            return ask(path, *more, **options)
        return answer

    folder.mkdir(parents=True, exist_ok=True)
    for name in ("stat", "lstat", "listdir", "scandir"):
        monkeypatch.setattr(os, name, shut(getattr(os, name), "stat" in name))
    return folder


def test_a_folder_that_we_may_not_read(home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Capture) -> None:
    """Whoever names one gets an error, and not the news that it is empty. With DEFCON_REPLAYS in such a place, the others are listed all the same."""
    match(home / "replays", "2026-12-25_100000.dcrec")
    match(tmp_path / "locked", "2026-12-25_110000.dcrec")
    match(tmp_path / "locked" / "replays", "2026-12-25_120000.dcrec")
    locked, why = lock(tmp_path / "locked", monkeypatch), os.strerror(errno.EACCES)
    for folder in (locked, locked / "replays"):
        assert main(["replays", "list", "--folder", str(folder)]) == 1
        assert capsys.readouterr() == ("", f"Cannot read {folder}: {why}\n")
        monkeypatch.setenv("DEFCON_REPLAYS", str(folder))
        assert main(["replays"]) == 0
        printed = capsys.readouterr().out.splitlines()
        assert printed[0] == str(home / "replays") and "2026-12-25_100000.dcrec" in printed[2] and printed[3:] == [f"Cannot read {folder}: {why}"]
        assert main(["replays", "--json"]) == 0
        listed = json.loads(capsys.readouterr().out)
        assert len(listed["replays"]) == 1 and listed["unreadable"] == [{"file": str(folder), "why": f"Cannot read {folder}: {why}"}]
    (home / "replays" / "2026-12-25_100000.dcrec").unlink()
    assert main(["replays"]) == 0
    first, *_, last = capsys.readouterr().out.splitlines()
    assert first == f"There are no recorded matches in {home / 'replays'}." and last == f"Cannot read {folder}: {why}", "nobody knows what is in the other"


def test_a_tilde_is_the_home_folder_or_the_name_of_a_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Capture, game: Game) -> None:
    """In quotation marks it arrives as it was typed, and on Windows it always does."""
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(tmp_path))
    wars = tmp_path / "wars"
    wars.mkdir()
    shutil.copy(REAL, wars / "x.dcrec")
    game.says(SAME)
    assert main(["replays", "list", "--folder", "~/wars"]) == 0 and "x.dcrec" in capsys.readouterr().out
    assert main(["replays", "verify", "~/wars/x.dcrec"]) == 0 and game.asked["words"] == ["--verify", str((wars / "x.dcrec").resolve())]
    monkeypatch.chdir(wars)
    shutil.copy("x.dcrec", "~old.dcrec")
    assert main(["replays", "verify", "~old.dcrec"]) == 0 and game.asked["words"] == ["--verify", str((wars / "~old.dcrec").resolve())]


def test_windows_takes_every_tilde_for_a_user(home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, game: Game) -> None:
    """It has no list of them to look into, so ~old.dcrec becomes C:/Users/old.dcrec. A file that is there comes first, here and in the archive."""
    monkeypatch.setattr(os.path, "expanduser", lambda name: str(tmp_path / "Users" / name[1:]) if name.startswith("~") else name)
    (home / "replays").mkdir(parents=True)
    (tmp_path / "here").mkdir()
    monkeypatch.chdir(tmp_path / "here")
    game.says(SAME)
    for folder in (home / "replays", tmp_path / "here"):
        shutil.copy(REAL, folder / "~old.dcrec")
        assert main(["replays", "verify", "~old.dcrec"]) == 0 and game.asked["words"] == ["--verify", str((folder / "~old.dcrec").resolve())]


def test_a_tilde_with_the_name_of_nobody(monkeypatch: pytest.MonkeyPatch, capsys: Capture) -> None:
    """There is a sentence for it, and 1 is not the exit code of `verify`: that would say that a recording is bad."""
    assert main(["replays", "list", "--folder", "~nobodyhere/replays", "--json"]) == 1
    assert "There is no folder" in json.loads(capsys.readouterr().err)["error"]["message"]
    assert main(["replays", "verify", "~nobodyhere/x.dcrec"]) == 2 and main(["replays", "verify", "~old.dcrec"]) == 2
    monkeypatch.setenv("DEFCON_HEADLESS", "~nobodyhere/defcon-headless")
    assert main(["replays", "verify", str(REAL)]) == 3
    assert capsys.readouterr().err.splitlines()[-1] == "~nobodyhere/defcon-headless is not a program that can be started."


def with_teams(count: int) -> bytes:
    """The real recording, with a head that speaks of so many teams."""
    data = REAL.read_bytes()
    return data[:TEAMS_AT] + struct.pack("<i", count) + data[TEAMS_AT + 4:]


def test_a_damaged_file_does_not_spoil_the_list(tmp_path: Path, capsys: Capture) -> None:
    """One wrong byte in a head can make a text of a number, or two billion teams of two, which take all the memory of the computer. Here there are a hundred thousand."""
    archive = tmp_path / "archive"
    archive.mkdir()
    shutil.copy(REAL, archive / "good.dcrec")
    (archive / "empty.dcrec").write_bytes(b"")
    long = packed({**{f"Filler{number}": "x" * 250 for number in range(20)}, "Teams": 100_000})
    (archive / "long.dcrec").write_bytes(b"DEFCONRC" + struct.pack("<II", 4096, len(long)) + long)
    (archive / "many.dcrec").write_bytes(with_teams(100_000))
    (archive / "minus.dcrec").write_bytes(with_teams(-2))
    (archive / "nested.dcrec").write_bytes(b"DEFCONRC" + struct.pack("<II", 4096, 4080) + b"<\x00\x00\x01" * 1020)
    (archive / "text.dcrec").write_bytes(REAL.read_bytes().replace(b"\x06Winner\x01", b"\x06Winner\x04"))
    assert main(["replays", "list", "--folder", str(archive)]) == 0
    _, _, good, *others = capsys.readouterr().out.splitlines()
    assert good == "2026-12-25 04:22  not finished  00:00:00   good.dcrec  Ender 0, Player 1 (computer) 0"
    assert others == [f"{archive / 'empty.dcrec'} is not a recorded match.",
                      *(f"{archive / name}.dcrec is damaged: its head makes no sense." for name in ("long", "many", "minus", "nested", "text"))]
    assert main(["replays", "list", "--folder", str(archive), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["unreadable"] == [
        {"file": str(archive / f"{name}.dcrec"), "why": why} for name, why in zip(("empty", "long", "many", "minus", "nested", "text"), others)], "nobody has to look for the file in it"


@pytest.mark.parametrize("length", [8, 14, 16, 19, 40, 200, HEAD_ENDS - 1])
def test_a_head_that_is_not_all_there(length: int, tmp_path: Path, capsys: Capture) -> None:
    """What is left of it would be a match without a date, or with half of its players."""
    file = tmp_path / "x.dcrec"
    file.write_bytes(REAL.read_bytes()[:length])
    assert main(["replays", "list", "--folder", str(tmp_path), "--json"]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert listed["replays"] == [] and listed["unreadable"] == [{"file": str(file), "why": f"{file} is damaged: its head is not all there."}]


def test_a_head_that_says_it_has_another_length_than_it_has(tmp_path: Path) -> None:
    """One wrong byte again. What is behind it is empty up to the first block of the match."""
    file, data = tmp_path / "x.dcrec", REAL.read_bytes()
    for length in (*range(HEAD_ENDS - 16 - 1), HEAD + 10):
        file.write_bytes(data[:12] + struct.pack("<I", length) + data[16:])
        with pytest.raises(Damaged, match="x.dcrec is damaged: its head makes no sense."):
            replays.read(file)


def test_the_head_of_a_newer_game_tells_what_we_understand_of_it(tmp_path: Path) -> None:
    """It may have values of a kind that is not known here. That is no damage."""
    data = REAL.read_bytes()
    unknown = data.replace(b"\x05Teams\x01", b"\x05Teams\x09")
    for file, head in ((tmp_path / "older.dcrec", unknown), (tmp_path / "newer.dcrec", unknown.replace(b"\x06Format\x01\x01", b"\x06Format\x01\x02"))):
        file.write_bytes(head)
    with pytest.raises(Damaged):
        replays.read(tmp_path / "older.dcrec")
    known = replays.read(tmp_path / "newer.dcrec")
    assert (known.date, known.ticks, known.teams) == ("2026-12-25 04:22", TICKS, [])


@pytest.mark.parametrize("name, value", [("GameTime", float("inf")), ("GameTime", float("nan")), ("GameTime", 1e223), ("GameTime", -5), ("Ticks", float("inf")),
                                         ("Teams", "two")])
def test_a_number_that_no_match_has(name: str, value: Any, tmp_path: Path) -> None:
    with pytest.raises(CinemaError, match="x.dcrec is damaged: its head makes no sense."):
        replays.read(match(tmp_path, "x.dcrec", **{name: value}))


def test_whatever_byte_of_a_head_is_wrong(tmp_path: Path) -> None:
    """The file is in the list, or there is a sentence about it. 4 and 7 make another kind of a value: a text, and a number of eight bytes. The number of teams is left
    alone here: if it were believed, this would fill the memory."""
    data, file, refused = REAL.read_bytes(), tmp_path / "x.dcrec", 0
    for at in range(16 + struct.unpack_from("<I", data, 12)[0]):
        for value in (4, 7, data[at] ^ 0x80):
            if not 0 <= at - TEAMS_AT < 4:
                file.write_bytes(data[:at] + bytes([value]) + data[at + 1:])
                try:
                    row = replays.row(replays.read(file))
                    assert len(row) == len(replays.COLUMNS) and len(row[2]) <= len("277:46:40"), "a million seconds"
                except CinemaError:
                    refused += 1
    assert 150 < refused < 250, "a wrong kind or length is noticed. In names, scores and other numbers nobody can see it"


# ---------------------------------------------------------------------------------------------------------------------
# What the game says, and what is made of it

GRUMBLE = "\r\nCannot open main.dat\r\nFile not found."                 # It misses the files of the original game, and what it says next stands in the same line
NOTHING = "\r\nNo files to extract"                                    # The same on standard output
PLAYED = "FILE: recorded 2026-12-25 04:22 by version 1.6, protocol 4, 2 teams, TICKS ticks, not finished\r\n"
PROGRAM = """
import json, os, pathlib, subprocess, sys, time
here = pathlib.Path(__file__)
here.with_suffix(".asked").write_text(json.dumps({"words": sys.argv[1:], "debug": os.environ.get("WINEDEBUG")}))
plan, file = json.loads(here.with_suffix(".plan").read_text()), sys.argv[sys.argv.index("--verify") + 1]
exec(plan["first"])
for stream, text in ((sys.stdout, plan["out"]), (sys.stderr, plan["err"])):
    stream.buffer.write(text.replace("FILE", file).encode())
    stream.flush()
sys.exit(plan["code"])
"""


class Game:
    """A program that is taken for `defcon-headless`."""

    def __init__(self, folder: Path) -> None:
        self.file = folder / "game.py"
        self.file.write_text(PROGRAM, encoding="utf-8")

    def says(self, out: str = "", err: str = "", code: int = 0, first: str = "") -> None:
        """What it does when it is started. `first`: Python that it runs before. FILE stands for the name that it was given. Of a damaged file the game says how many
        ticks it has found, and nothing of the number in the head."""
        found = re.match(r"SAME: (\d+)", out)
        played = PLAYED.replace("TICKS", found[1] if found else str(TICKS)) if out else ""
        plan = {"out": NOTHING + played + out, "err": GRUMBLE + err, "code": code, "first": first}
        self.file.with_suffix(".plan").write_text(json.dumps(plan), encoding="utf-8")

    @property
    def asked(self) -> dict[str, Any]:
        """The arguments that it got, and what WINEDEBUG was."""
        return dict(json.loads(self.file.with_suffix(".asked").read_text("utf-8")))


@pytest.fixture
def game(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Game:
    program = Game(tmp_path)
    monkeypatch.setenv("DEFCON_HEADLESS", str(program.file))
    return program


SAME = "SAME: 17 ticks, 1 hashes, 1.1 seconds (15 ticks per second)\r\n"
SHORT = "SAME: 9 ticks, 0 hashes, 1.1 seconds (8 ticks per second)\r\n"
OTHER = "DIFFERENT: the world of this program is not the recorded one after tick 16 (0 hashes were the same before that)\r\n"
STOPPED = "STOPPED at tick 9 of 17\r\n"


@pytest.mark.parametrize("line, code, verdict, tick, text", [
    (SAME, 0, "same", 17, f"{REAL.name} plays the same: all 17 ticks. It ends at 00:00:00, before the match was over."),
    (SHORT, 0, "damaged", 9, f"{REAL.name} is damaged: only 9 of its 17 ticks can be read."),
    (SAME.replace("17", "26"), 0, "damaged", 26, f"{REAL.name} is damaged: its head speaks of 17 ticks, and there are 26."),
    (OTHER, 1, "different", 16, f"This version of the game makes another war of {REAL.name}, from tick 16 on at the latest. It was recorded with version 1.6."),
    (STOPPED, 1, "stopped", 9, f"{REAL.name} cannot be played to its end: the game stopped at tick 9 of 17."),
])
def test_what_is_made_of_the_words_of_the_game(game: Game, capsys: Capture, line: str, code: int, verdict: str, tick: int, text: str) -> None:
    """That it ends with 0 is not enough: it does so for a damaged file, too."""
    game.says(line, code=code)
    ours = 0 if verdict == "same" else 1
    assert main(["replays", "verify", str(REAL)]) == ours
    assert capsys.readouterr() == (text + "\n", "")
    assert main(["replays", "verify", str(REAL), "--json"]) == ours
    printed = capsys.readouterr()
    assert printed.err == "" and json.loads(printed.out) == {"file": str(REAL), "verdict": verdict, "ticks": TICKS, "tick": tick, "text": text, "game": line.strip()}


@pytest.mark.parametrize("reason", ["This match was recorded by a newer version of the game.",
                                    "This match was played with protocol 73. This game speaks protocol 4 and would not get the same war out of it."])
def test_the_reason_of_the_game_is_passed_on(game: Game, capsys: Capture, reason: str) -> None:
    """Exit code 2, because this says nothing against the recording."""
    game.says(err=f"FILE: {reason}\r\n", code=2)
    assert main(["replays", "verify", str(REAL)]) == 2
    assert capsys.readouterr() == ("", f"The game cannot play {REAL.name} again: {reason}\n")
    assert main(["replays", "verify", str(REAL), "--json"]) == 2
    printed = capsys.readouterr()
    assert printed.out == "" and json.loads(printed.err) == {"error": {"code": "no_verdict", "message": f"The game cannot play {REAL.name} again: {reason}"}}


@pytest.mark.parametrize("out, err, code, why", [
    ("", "Can not find the data of the game. Start this in its directory, or use --data DIR\r\n", 1,
     "Can not find the data of the game. Start this in its directory, or use --data DIR"),
    ("", "\r\nthere is no option --verify\r\nTry --help\r\n", 2, "there is no option --verify / Try --help"),               # A client from before the war archive
    ("", "", 5, "it ended with code 5 and did not say why."),
    (SAME, "", 1, "it ended with code 1 and did not say why."),
    (OTHER, "", 0, "it ended with code 0 and did not say why."),
    ("Agent API on 127.0.0.1:5030\r\n", "", 0, "it ended with code 0 and did not say why."),
])
def test_anything_else_is_no_verdict(game: Game, out: str, err: str, code: int, why: str) -> None:
    game.says(out, err, code)
    with pytest.raises(NoVerdict) as refusal:
        replays.verify(REAL)
    assert refusal.value.message == f"The game cannot play {REAL.name} again: {why}"


def test_a_file_that_is_no_recording_is_not_given_to_the_game(game: Game, tmp_path: Path, capsys: Capture) -> None:
    (tmp_path / "x.dcrec").write_bytes(b"this is no recording")
    for name, why in (("x", "is not a recorded match."), ("missing", "No such file or directory")):
        assert main(["replays", "verify", str(tmp_path / f"{name}.dcrec")]) == 2
        assert why in capsys.readouterr().err
    assert not game.file.with_suffix(".asked").exists()


@pytest.mark.parametrize("data, why", [(with_teams(100_000), "its head makes no sense"), (REAL.read_bytes()[:200], "its head is not all there"),
                                       (REAL.read_bytes().replace(b"\x05Ticks\x01", b"\x05Ticks\x04"), "its head makes no sense")])
def test_a_damaged_head_is_damage(data: bytes, why: str, tmp_path: Path, capsys: Capture) -> None:
    """1, as for any other damage, and the same words for programs. The game has nothing to say about it, so none is needed."""
    file = tmp_path / "x.dcrec"
    file.write_bytes(data)
    assert main(["replays", "verify", str(file)]) == 1
    assert capsys.readouterr() == (f"{file} is damaged: {why}.\n", "")
    assert main(["replays", "verify", str(file), "--json"]) == 1
    assert json.loads(capsys.readouterr().out) == {"file": str(file), "verdict": "damaged", "ticks": None, "tick": 0, "text": f"{file} is damaged: {why}.", "game": ""}


EMPTY = "This match ended before it began."


@pytest.mark.parametrize("data", [REAL.read_bytes()[:4300], REAL.read_bytes()[:HEAD], REAL.read_bytes()[:HEAD + 6],
                                  REAL.read_bytes()[:4300] + b"?" + REAL.read_bytes()[4301:]], ids=["cut", "at a block of the disk", "in the length of the first block", "one byte"])
def test_a_match_of_which_nothing_can_be_read(data: bytes, game: Game, tmp_path: Path, capsys: Capture) -> None:
    """The game has read no tick, and takes it for a match without any. Its head knows better."""
    file = tmp_path / "x.dcrec"
    file.write_bytes(data)
    game.says(err=f"FILE: {EMPTY}\r\n", code=2)
    assert main(["replays", "verify", str(file)]) == 1
    assert capsys.readouterr() == ("x.dcrec is damaged: not one of its 17 ticks can be read.\n", "")
    assert main(["replays", "verify", str(file), "--json"]) == 1
    assert json.loads(capsys.readouterr().out) == {"file": str(file), "verdict": "damaged", "ticks": TICKS, "tick": 0, "game": EMPTY,
                                                   "text": "x.dcrec is damaged: not one of its 17 ticks can be read."}
    game.says("SAME: 0 ticks, 0 hashes, 0.1 seconds (0 ticks per second)\r\n")
    assert replays.verify(file).text == "x.dcrec is damaged: not one of its 17 ticks can be read.", "and if it should ever say it like this"


@pytest.mark.parametrize("facts, reason", [({"Ticks": 0}, EMPTY), ({"Format": 2}, "This match was recorded by a newer version of the game.")])
def test_a_match_that_is_empty_for_another_reason(facts: dict[str, Any], reason: str, game: Game, tmp_path: Path) -> None:
    """One that really had no ticks, and one of a game that may write its blocks in a way that we do not know. That is no damage."""
    file = match(tmp_path, "x.dcrec", **facts)
    file.write_bytes(file.read_bytes()[:HEAD])
    game.says(err=f"FILE: {reason}\r\n", code=2)
    with pytest.raises(NoVerdict, match=f"^The game cannot play x.dcrec again: {reason}$"):
        replays.verify(file)


def test_a_recording_is_found_by_its_name(home: Path, game: Game, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Capture) -> None:
    """The list shows nothing but the names of the files. What is in the current folder comes first, and nobody guesses which of two is meant."""
    (home / "replays").mkdir(parents=True)
    ours = Path(shutil.copy(REAL, home / "replays" / "x.dcrec"))
    game.says(SAME)
    for words, code in ((["x.dcrec"], 0), (["./x.dcrec"], 2), (["y.dcrec"], 2)):
        assert main(["replays", "verify", *words]) == code
    assert game.asked["words"][1] == str(ours.resolve())
    assert "Cannot read y.dcrec" in capsys.readouterr().err

    (tmp_path / "wars").mkdir()
    theirs = Path(shutil.copy(REAL, tmp_path / "wars" / "x.dcrec"))
    monkeypatch.setenv("DEFCON_REPLAYS", str(theirs.parent))
    assert main(["replays", "verify", "x.dcrec"]) == 2
    assert capsys.readouterr().err == f"There are 2 recordings called x.dcrec: {theirs}, {ours}. Name one with its folder.\n"
    assert main(["replays", "--folder", str(theirs.parent), "verify", "x.dcrec"]) == 0 and game.asked["words"][1] == str(theirs.resolve())
    monkeypatch.chdir(theirs.parent)
    assert main(["replays", "verify", "x.dcrec"]) == 0 and game.asked["words"][1] == str(theirs.resolve())
    assert main(["replays", "--folder", str(tmp_path / "nowhere"), "verify", "z.dcrec"]) == 2, "1 would say that the recording is bad"


def test_when_it_became_another_war(game: Game, tmp_path: Path) -> None:
    """A tick means nothing to a person, so the clock of the match is named as well: half a second for each in the beginning, and two from tick 22 on, at twenty times the
    speed."""
    file = match(tmp_path, "war.dcrec", Ticks=429, Version="1.7")
    game.says(OTHER.replace("16", "125"), code=1)
    verdict = replays.verify(file)
    assert verdict.text == ("This version of the game makes another war of war.dcrec, from tick 125 on at the latest (00:03:29 on the clock of the match). "
                            "It was recorded with version 1.7.")
    game.says(SHORT.replace("9", "26"))
    assert replays.verify(file).text == "war.dcrec is damaged: only 26 of its 429 ticks can be read (00:00:11 on the clock of the match)."


def test_the_time_of_somebody_who_asks_late_for_another_speed(game: Game, tmp_path: Path) -> None:
    """Five real minutes at the speed with which a match begins are 25 of the match."""
    seats = {"Teams": 2, "Team0Id": 0, "Team0Name": "Tester", "Team1Id": 1, "Team1Name": "Player 1", "Team1AI": True}
    file = recording(tmp_path, wish(3016, 0, 20), StartTick=16, Ticks=6000, **seats)
    for tick, time in ((1216, "00:10:00"), (3016, "00:25:00"), (3046, "00:26:00")):
        game.says(f"STOPPED at tick {tick} of 6000\r\n", code=1)
        assert replays.verify(file).text == f"war.dcrec cannot be played to its end: the game stopped at tick {tick} of 6000 ({time} on the clock of the match)."


def test_a_match_that_still_goes_on(game: Game, tmp_path: Path) -> None:
    """The game writes the recording of a running match anew every half minute, so it can be longer when it is played than when its head was read. That is no damage."""
    file = Path(shutil.copy(REAL, tmp_path))
    longer = f"open({str(file)!r}, 'ab').close(); os.utime({str(file)!r}, (4e9, 4e9))"
    for answer in ({"out": SAME.replace("17", "318")}, {"err": f"FILE: {EMPTY}\r\n", "code": 2}):
        os.utime(file, (3e9, 3e9))
        game.says(**answer, first=longer)
        with pytest.raises(NoVerdict, match=f"The match in {file.name} still goes on"):
            replays.verify(file)
    os.utime(file, (3e9, 3e9))
    game.says(SAME, first=longer)
    assert replays.verify(file).verdict == "same"


# ---------------------------------------------------------------------------------------------------------------------
# How the game is started


def test_the_command(game: Game, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Full paths, because the folder of the game becomes the current one of the program."""
    game.says(SAME)
    monkeypatch.chdir(DATA)
    assert replays.verify(Path(REAL.name)).code == 0
    assert game.asked["words"] == ["--verify", str(REAL.resolve())], "without a data folder it looks for one itself"
    monkeypatch.setenv("DEFCON_DATA", str(tmp_path))
    replays.verify(REAL)
    assert game.asked["words"] == ["--verify", str(REAL.resolve()), "--data", str(tmp_path.resolve())]


def test_the_advice_of_the_game_can_be_followed(game: Game, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Capture) -> None:
    """It says "use --data DIR", and that is what it says to us as well. Whoever starts his clients with --program needs the same here."""
    advice = "Can not find the data of the game. Start this in its directory, or use --data DIR"
    game.says(err=f"{advice}\r\n", code=1)
    assert main(["replays", "verify", str(REAL)]) == 2 and capsys.readouterr().err.endswith(f"{advice}\n")
    game.says(SAME)
    assert main(["replays", "verify", str(REAL), "--data", str(tmp_path)]) == 0 and game.asked["words"][2:] == ["--data", str(tmp_path.resolve())]
    (tmp_path / "another").mkdir()
    another = Game(tmp_path / "another")
    another.says(OTHER, code=1)
    assert main(["replays", "verify", "--program", str(another.file), str(REAL)]) == 1 and another.asked["words"] == ["--verify", str(REAL.resolve())]
    monkeypatch.delenv("DEFCON_HEADLESS")
    assert main(["replays", "verify", str(REAL)]) == 3, "nothing remembers it"


@pytest.fixture
def through_wine(game: Game, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The program of the Windows package, on another system. `wine` is a script here that starts ours."""
    package, emulator = tmp_path / "DEFCON Globe", tmp_path / "bin" / "wine"
    (package / "data").mkdir(parents=True)
    (package / "defcon-headless.exe").write_bytes(b"MZ")
    emulator.parent.mkdir()
    emulator.write_text(f'#!/bin/sh\nshift\nexec "{sys.executable}" "{game.file}" "$@"\n')
    emulator.chmod(emulator.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", str(emulator.parent))
    monkeypatch.delenv("WINEDEBUG", raising=False)
    monkeypatch.setenv("DEFCON_HEADLESS", str(package / "defcon-headless.exe"))
    return package


@pytest.mark.skipif(os.name == "nt", reason="On Windows the programs run by themselves")
def test_through_wine(game: Game, through_wine: Path, tmp_path: Path) -> None:
    """Both paths as Wine shows them."""
    package, file = through_wine, Path(shutil.copy(REAL, tmp_path))
    game.says(SAME)
    assert replays.verify(file).verdict == "same"
    assert game.asked == {"words": ["--verify", "Z:" + str(file).replace("/", "\\"), "--data", "Z:" + str(package).replace("/", "\\")], "debug": "-all"}
    game.says(err="FILE: This match ended before it began.\r\n", code=2)
    with pytest.raises(NoVerdict, match=f"^The game cannot play {file.name} again: This match ended before it began.$"):
        replays.verify(file)


@pytest.mark.skipif(os.name == "nt", reason="No file of Windows can have some of these names")
@pytest.mark.parametrize("name", ["Записи/x.dcrec", "größer/x.dcrec", "what?.dcrec", "a\\b.dcrec"])
def test_a_path_that_a_windows_program_cannot_open(name: str, game: Game, through_wine: Path, tmp_path: Path) -> None:
    """It gets its words in the code page of the computer, and finds nothing at "??????\\x.dcrec". What it says then, that this is no recorded match, is not true. It plays a
    copy with a plain name, and nobody hears of that."""
    file = tmp_path / name
    file.parent.mkdir(exist_ok=True)
    shutil.copy(REAL, file)
    keep = f"import shutil; shutil.copy(file[2:].replace(chr(92), '/'), {str(tmp_path / 'played')!r})"
    game.says(SAME, first=keep)
    assert replays.verify(file).text.startswith(f"{file.name} plays the same")
    asked = game.asked["words"][1]
    assert asked.isascii() and asked.endswith("\\recording.dcrec") and "?" not in asked and (tmp_path / "played").read_bytes() == REAL.read_bytes()
    assert not Path(asked[2:].replace("\\", "/")).parent.exists(), "nothing of it stays"
    game.says(err="FILE: This match was recorded by a newer version of the game.\r\n", code=2)
    with pytest.raises(NoVerdict, match="again: This match was recorded by a newer version of the game.$"):
        replays.verify(file)


@pytest.mark.skipif(os.name == "nt", reason="Its code page may have these letters")
def test_a_computer_on_which_no_copy_has_a_plain_path(game: Game, through_wine: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """On Windows the folder for temporary files is below that of the user, and his name can have such letters. There is a sentence for it, as for films."""
    folder = tmp_path / "Иван"
    folder.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(folder))
    monkeypatch.setattr(cinema, "LETTERS", "cp1252")
    with pytest.raises(NoVerdict, match='^The game cannot read a path with "Иван" in it. Copy the recording to a folder whose path has only plain letters'):
        replays.verify(Path(shutil.copy(REAL, folder)))
    assert not game.file.with_suffix(".asked").exists()


def test_a_program_of_this_system_gets_every_path_as_it_is(game: Game, tmp_path: Path) -> None:
    if os.name == "nt":
        pytest.skip("There is no other than Windows programs")
    folder = tmp_path / "Записи"
    folder.mkdir()
    game.says(SAME)
    assert replays.verify(Path(shutil.copy(REAL, folder))).code == 0 and game.asked["words"] == ["--verify", str((folder / REAL.name).resolve())]


def test_where_no_temporary_file_can_be_written(game: Game, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Capture) -> None:
    """A full disk, or a container that may only read. That says nothing against the recording either."""
    game.says(SAME)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "gone"))
    assert main(["replays", "verify", str(REAL)]) == 2
    assert capsys.readouterr().err.startswith(f"The game cannot be asked about {REAL.name}, because nothing can be written to a temporary file here: ")


def test_there_is_no_client_to_ask(monkeypatch: pytest.MonkeyPatch, capsys: Capture) -> None:
    """Exit code 3, as for every command. With 1, a computer without the game would call every recording a bad one."""
    monkeypatch.setenv("DEFCON_HEADLESS", str(DATA / "defcon-headless"))
    with pytest.raises(NotReachable):
        replays.verify(REAL)
    assert main(["replays", "verify", str(REAL), "--json"]) == 3
    error = json.loads(capsys.readouterr().err)["error"]
    assert error["code"] == "launch_failure" and "is not a program that can be started" in error["message"]


def test_a_program_that_cannot_be_started(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(launcher, "find_program", lambda explicit: [str(tmp_path / "gone")])
    with pytest.raises(NotReachable, match="Cannot start .*gone: "):
        replays.verify(REAL)


@pytest.fixture
def waited(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """How long the game would have been given."""
    limits: list[float] = []

    def play(file: Path, limit: float, *_: Any) -> tuple[int, str, str]:
        limits.append(limit)
        return 0, SAME.strip(), ""

    monkeypatch.setattr(replays, "_play_again", play)
    return limits


@pytest.mark.parametrize("ticks, limit", [(TICKS, 60.85), (8210, 470.5), (-5, 60.0), (2_000_000_000, 50_060.0)])
def test_how_long_the_game_may_take(ticks: int, limit: float, tmp_path: Path, waited: list[float]) -> None:
    """A minute, and a second for every twenty ticks. There are limits to what a damaged head is believed: Windows cannot wait for years."""
    replays.verify(match(tmp_path, "war.dcrec", Ticks=ticks))
    assert waited == [limit]


def test_whoever_knows_better_says_how_long(waited: list[float], monkeypatch: pytest.MonkeyPatch) -> None:
    """--timeout, wherever it stands, and also if it is the ten seconds that all other commands wait by themselves."""
    for words in (["replays", "verify", str(REAL), "--timeout", "300"], ["--timeout", "300", "replays", "verify", str(REAL)], ["--timeout", "10", "replays", "verify", str(REAL)]):
        assert main(words) == 0
    assert waited == [300.0, 300.0, 10.0]

    asked: list[float] = []

    def connect(address: str | None, name: str, timeout: float) -> GameClient:
        asked.append(timeout)
        raise NotReachable("nobody is there")

    monkeypatch.setattr(GameClient, "from_environment", connect)
    assert main(["status", "--api", "127.0.0.1:1"]) == 3 and main(["status", "--api", "127.0.0.1:1", "--timeout", "3"]) == 3
    assert asked == [10.0, 3.0]


def test_a_game_that_does_not_come_to_an_end(game: Game, monkeypatch: pytest.MonkeyPatch, capsys: Capture) -> None:
    """It is ended, and nothing is said against the recording: perhaps this computer has too much to do."""
    started: list[subprocess.Popen[bytes]] = []

    class Watched(subprocess.Popen):                            # type: ignore[type-arg]
        def __init__(self, *words: Any, **options: Any) -> None:
            super().__init__(*words, **options)
            started.append(self)

    monkeypatch.setattr(subprocess, "Popen", Watched)
    game.says(SAME, first="time.sleep(60)")
    assert main(["replays", "verify", str(REAL), "--timeout", "1"]) == 2
    assert capsys.readouterr().err == f"The game did not get through {REAL.name} within 1 seconds. If this computer has much to do, give it more with --timeout.\n"
    [process] = started
    assert process.returncode is not None, "it is ended, and does not go on behind our back"


def test_what_the_game_leaves_behind_does_not_hold_us_up(game: Game, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The first program that runs through Wine starts its helpers, which stay when it has ended, and inherit where it writes to. Whoever reads from a pipe waits for
    them."""
    over = tmp_path / "over"
    helper = f"import os, time\nfor _ in range(600):\n    if os.path.exists({str(over)!r}): break\n    time.sleep(0.1)"
    game.says(SAME, first=f"subprocess.Popen([sys.executable, '-c', {helper!r}], stdout=sys.stdout, stderr=sys.stderr)")
    monkeypatch.setattr(replays, "PATIENCE", 25.0)
    try:
        assert replays.verify(REAL).verdict == "same", "the helper still runs, and ends only when we are through"
    finally:
        over.touch()


# ---------------------------------------------------------------------------------------------------------------------
# What the help says


def test_the_help_tells_how_a_match_is_recorded_and_where_it_is(home: Path, monkeypatch: pytest.MonkeyPatch, capsys: Capture) -> None:
    monkeypatch.setenv("COLUMNS", "80")
    for words in (["replays"], ["replays", "list"]):
        with pytest.raises(SystemExit):
            main([*words, "--help"])
        told = capsys.readouterr().out
        for piece in ("defcon client start --record", "--record DIR", "DEFCON_REPLAYS", f"\n    {home / 'replays'}\n", "--folder DIR", "war archive"):
            assert piece in told, piece
        assert max(len(line) for line in told.splitlines() if str(home) not in line) <= (80 if os.name != "nt" else 120)


def test_the_help_tells_what_verify_needs(monkeypatch: pytest.MonkeyPatch, capsys: Capture) -> None:
    monkeypatch.setenv("COLUMNS", "200")
    with pytest.raises(SystemExit):
        main(["replays", "verify", "--help"])
    told = capsys.readouterr().out
    for piece in ("0 it is the same war", "1 it is damaged", "2 that cannot be found out", "3 there is no defcon-headless", "DEFCON_HEADLESS", "DEFCON_DATA", "--timeout"):
        assert piece in told, piece
