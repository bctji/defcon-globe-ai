"""install.bat and the commands next to it: what can be checked anywhere, and on Windows also what they do."""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PACKAGE = Path(__file__).resolve().parents[2]
COMMANDS = {"defcon.bat": "defcon_ai.__main__", "defcon-mcp.bat": "defcon_ai.mcp_server", "defcon-player.bat": "defcon_ai.player.main",
            "defcon-table.bat": "defcon_ai.player.table", "defcon-album.bat": "defcon_ai.album", "defcon-arena.bat": "defcon_ai.arena"}
FILES = ["install.bat", *COMMANDS]

pytestmark = pytest.mark.skipif(not (PACKAGE / "install.bat").is_file(), reason="the batch files are not here")


@pytest.mark.parametrize("name", FILES)
def test_cmd_can_read_them(name: str) -> None:
    """cmd.exe jumps to wrong places in files whose lines end like those of Linux, and shows other letters than ASCII by the code page of the day."""
    data = (PACKAGE / name).read_bytes()
    assert data.isascii()
    assert data.count(b"\n") == data.count(b"\r\n") > 10 and data.endswith(b"\r\n")
    assert data.startswith(b"@echo off\r\n")


@pytest.mark.parametrize("name", FILES)
def test_every_jump_has_a_place_to_land(name: str) -> None:
    text = (PACKAGE / name).read_text("ascii")
    labels = {label.lower() for label in re.findall(r"^:(\w+)", text, re.MULTILINE)} | {"eof"}
    jumps = {label.lower() for label in re.findall(r"(?:goto|call) +:?(\w+)", re.sub(r"^rem.*$", "", text, flags=re.MULTILINE)) if label.lower() in text.lower()}
    assert {jump for jump in jumps if re.search(rf"goto +:?{jump}\b|call +:{jump}\b", text, re.IGNORECASE)} <= labels


@pytest.mark.parametrize("name", FILES)
def test_no_bracket_stands_open_to_misreading(name: str) -> None:
    """`if ... echo something (in brackets)` is read as a block by some versions of cmd."""
    for line in (PACKAGE / name).read_text("ascii").splitlines():
        if re.match(r"\s*if\b.*\becho\b", line, re.IGNORECASE):
            assert "(" not in line.split("echo", 1)[1], line


@pytest.mark.parametrize("name, module", COMMANDS.items())
def test_each_command_starts_a_module_that_there_is(name: str, module: str) -> None:
    text = (PACKAGE / name).read_text("ascii")
    assert f'" -m {module.removesuffix(".__main__")} %*' in text
    assert importlib.util.find_spec(module) is not None


def test_every_command_of_the_package_has_its_file() -> None:
    """The README says: write ai\\ in front of any of them."""
    scripts = re.search(r"\[project\.scripts\]\n(.*?)\n\n", (PACKAGE / "pyproject.toml").read_text("utf-8"), re.DOTALL)
    assert scripts is not None
    assert {f"{line.split(' = ')[0]}.bat" for line in scripts[1].splitlines()} == set(COMMANDS)


# ---------------------------------------------------------------------------------------------------------------------
# On Windows


@pytest.fixture
def game(tmp_path: Path) -> Path:
    """A folder of the game with a blank and a bracket in its name, and the tools in it."""
    folder = tmp_path / "DEFCON Globe (new)"
    (folder / "ai").mkdir(parents=True)
    for name in FILES:
        shutil.copy(PACKAGE / name, folder / "ai")
    shutil.copytree(PACKAGE / "src", folder / "ai" / "src", ignore=shutil.ignore_patterns("__pycache__", "*.egg-info"))
    return folder


def run(folder: Path, line: str) -> tuple[int, str]:
    """What a person gets who types this line in that folder."""
    environment = {name: value for name, value in os.environ.items() if not name.startswith(("PYTHON", "DEFCON"))}
    done = subprocess.run(f"cmd /d /c {line}", cwd=folder, env=environment, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
    return done.returncode, done.stdout.decode("utf-8", "replace").replace("\r\n", "\n")


@pytest.mark.skipif(os.name != "nt", reason="needs cmd.exe")
def test_without_the_environment_they_say_what_to_do(game: Path) -> None:
    code, said = run(game, r"ai\defcon doctor")
    assert code == 9 and "Start install.bat first" in said and str(game) in said


@pytest.mark.skipif(os.name != "nt", reason="needs cmd.exe")
def test_they_run_the_code_that_lies_next_to_them(game: Path) -> None:
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(game / "ai" / ".venv")], check=True, timeout=120)
    version = game / "ai" / "src" / "defcon_ai" / "__init__.py"
    version.write_text(version.read_text("utf-8").replace('__version__ = "', '__version__ = "this very '), encoding="utf-8")
    if sys.version_info >= (3, 11):                 # Before that, Python itself puts the current folder first
        (game / "json.py").write_text("raise SystemExit('a file in the current folder was taken for a part of Python')\n", encoding="utf-8")
    for command in COMMANDS:
        assert run(game, rf"ai\{Path(command).stem} --version") == (0, f"defcon-ai {_version(version)}\n")
    code, said = run(game, r"ai\defcon launch")
    assert code == 2 and "TARGET" in said, "the exit code of the program comes through"
    moved = game.rename(game.with_name("somewhere else"))
    assert run(moved / "ai", r".\defcon --version")[0] == 0, "the folder may be moved"


def _version(file: Path) -> str:
    found = re.search(r'__version__ = "([^"]+)"', file.read_text("utf-8"))
    assert found is not None
    return found[1]


@pytest.mark.skipif(os.name != "nt", reason="needs cmd.exe")
def test_install_bat_from_inside_the_zip_file(tmp_path: Path) -> None:
    """The Explorer unpacks only the file that was double-clicked."""
    shutil.copy(PACKAGE / "install.bat", tmp_path)
    code, said = run(tmp_path, "install.bat --no-pause")
    assert code == 1 and "Unpack that first" in said
