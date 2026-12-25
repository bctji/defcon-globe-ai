"""The launcher on Windows. What asks the system runs only there; the rest looks at a computer that the test makes up."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from defcon_ai import launcher

windows = pytest.mark.skipif(os.name != "nt", reason="asks Windows")
SOURCE = str(Path(launcher.__file__).parent.parent)


@pytest.fixture
def package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The unpacked package, in a folder with a blank in its name, and nothing else that could be found."""
    folder = tmp_path / "DEFCON Globe"
    (folder / "data").mkdir(parents=True)
    (folder / "ai").mkdir()
    for name in ("defcon-headless.exe", "Defcon.exe"):
        (folder / name).write_bytes(b"MZ")
    for name in ("DEFCON_HEADLESS", "DEFCON_GAME", "DEFCON_DATA"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(launcher, "_source_trees", lambda: [])
    monkeypatch.setattr(launcher, "__file__", str(tmp_path / "elsewhere" / "launcher.py"))
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    monkeypatch.chdir(tmp_path)
    return folder


@windows
@pytest.mark.parametrize("where", [".", "ai"])
def test_programs_are_found_with_their_full_path(package: Path, monkeypatch: pytest.MonkeyPatch, where: str) -> None:
    """`shutil.which` finds what lies in the current folder as .\\defcon-headless.EXE, and whoever is told that from another folder finds nothing."""
    monkeypatch.chdir(package / where)
    assert launcher.find_program() == [str(package / "defcon-headless.exe")]
    assert launcher.find_game() == [str(package / "Defcon.exe")]
    monkeypatch.setenv("DEFCON_HEADLESS", "defcon-headless")
    if where == ".":
        assert launcher.find_program() == [str(package / "defcon-headless.exe")]


@pytest.mark.parametrize("name, value", [("DEFCON_GAME", "Defcon.exe"), ("DEFCON_DATA", ".")])
def test_naming_the_game_is_enough_to_find_the_client_without_pictures(package: Path, monkeypatch: pytest.MonkeyPatch, name: str, value: str) -> None:
    """The entry for Claude Desktop. If it named DEFCON_HEADLESS, that would be the client that is taken, and no chat would ever see a picture."""
    monkeypatch.setattr(launcher, "wine", lambda: "/usr/bin/wine")
    monkeypatch.setenv(name, str(package / value))
    assert launcher.find_program()[-1] == str(package / "defcon-headless.exe")
    game = launcher.find_game()
    assert game is not None and game[-1] == str(package / "Defcon.exe")


@windows
def test_its_files_are_where_windows_keeps_such_things(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DEFCON_AI_HOME", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", r"C:\Users\Jo M\u00fcller\AppData\Local")
    assert launcher.home() == Path(r"C:\Users\Jo M\u00fcller\AppData\Local\defcon-ai")
    monkeypatch.delenv("LOCALAPPDATA")
    assert launcher.home() == Path.home() / "AppData" / "Local" / "defcon-ai"


@windows
def test_a_command_is_shown_the_way_it_can_be_typed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Never the bare word: in the folder of the game that starts the game."""
    assert launcher.typed() == f"py -{sys.version_info[0]}.{sys.version_info[1]} -m defcon_ai"
    game = tmp_path / "DEFCON Globe"
    (game / "ai" / "src" / "defcon_ai").mkdir(parents=True)
    for command in ("defcon", "defcon-player"):
        (game / "ai" / f"{command}.bat").write_text("", encoding="ascii")
    monkeypatch.setattr(launcher, "__file__", str(game / "ai" / "src" / "defcon_ai" / "launcher.py"))
    monkeypatch.setattr(sys, "prefix", str(game / "ai" / ".venv"))
    monkeypatch.chdir(game)
    assert (launcher.typed(), launcher.typed("defcon-player")) == (r"ai\defcon", r"ai\defcon-player")
    monkeypatch.chdir(game / "ai")
    assert launcher.typed() == r".\defcon"
    monkeypatch.chdir(tmp_path)
    assert launcher.typed() == r'"DEFCON Globe\ai\defcon"'
    monkeypatch.chdir(os.environ["SYSTEMROOT"])
    assert launcher.typed() == f'"{game}\\ai\\defcon"'


@pytest.mark.parametrize("text, shown", [
    ("No DEFCON client answers at 127.0.0.1:5030. Start one with: defcon client start", r"No DEFCON client answers at 127.0.0.1:5030. Start one with: ai\defcon client start"),
    ("Host a match with: defcon host --ai 1 - or join one with: defcon join ADDRESS", r"Host a match with: ai\defcon host --ai 1 - or join one with: ai\defcon join ADDRESS"),
    ("It can take pictures: defcon look", r"It can take pictures: ai\defcon look"),
    ("`defcon map` draws the world as text.", r"`ai\defcon map` draws the world as text."),
    ("Try defcon-player --help", r"Try ai\defcon-player --help"),
    (r"C:\Games\defcon client and DEFCON 1, defcon-mcp listens, the folder defcon-ai", r"C:\Games\defcon client and DEFCON 1, defcon-mcp listens, the folder defcon-ai")])
def test_advice_can_be_typed_as_it_stands(monkeypatch: pytest.MonkeyPatch, text: str, shown: str) -> None:
    """Whoever follows "Start one with: defcon client start" in the folder of the game starts the game."""
    monkeypatch.setattr(launcher, "typed", lambda command="defcon": f"ai\\{command}")
    assert launcher.as_typed(text) == shown


def test_advice_stays_as_it_is_on_other_systems(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(launcher, "_WINDOWS", False)
    assert launcher.as_typed("Start one with: defcon client start") == "Start one with: defcon client start"


@windows
def test_a_client_ends_with_the_program_that_it_was_started_for() -> None:
    """Somebody closes the console window or ends the program in the task manager. Nothing of ours runs any more then, so Windows has to see to it."""
    code = (f"import subprocess, sys, time; sys.path.insert(0, {SOURCE!r}); from defcon_ai import launcher; "
            "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'], creationflags=0x08000200); launcher._tie(child.pid); "
            "print(child.pid, launcher._born(child.pid), flush=True); time.sleep(60)")
    program = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
    assert program.stdout is not None
    pid, born = map(int, program.stdout.readline().split())
    assert launcher._lives(pid, born)
    os.kill(program.pid, 9)                                 # TerminateProcess: no `finally`, no `atexit`
    program.wait(20)
    program.stdout.close()
    give_up = time.monotonic() + 10
    while launcher._lives(pid, born) and time.monotonic() < give_up:
        time.sleep(0.05)
    assert not launcher._lives(pid, born)


@windows
def test_a_client_that_was_still_starting_ends_too(tmp_path: Path) -> None:
    """The program is ended in the second between starting its client and hearing from it."""
    client, note = tmp_path / "slow client.py", tmp_path / "number.txt"
    client.write_text(f"import os, time\nwith open({str(note)!r}, 'w') as file:\n    file.write(str(os.getpid()))\ntime.sleep(60)\n", encoding="utf-8")
    code = f"import sys; sys.path.insert(0, {SOURCE!r}); from defcon_ai import launcher; launcher.start(program={str(client)!r}, port=launcher.free_port(0), eyes=False, timeout=50, stays=False)"
    program = subprocess.Popen([sys.executable, "-c", code], env={**os.environ, "DEFCON_AI_HOME": str(tmp_path / "home")})
    give_up = time.monotonic() + 30
    while not (note.exists() and note.read_text()) and time.monotonic() < give_up:
        time.sleep(0.05)
    pid = int(note.read_text())
    born = launcher._born(pid)
    assert born and program.poll() is None
    os.kill(program.pid, 9)
    program.wait(20)
    while launcher._lives(pid, born) and time.monotonic() < give_up:
        time.sleep(0.05)
    assert not launcher._lives(pid, born)
