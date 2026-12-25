"""The launcher finds the programs of the Windows package on other systems and runs them through Wine."""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from defcon_ai import launcher

pytestmark = pytest.mark.skipif(os.name == "nt", reason="On Windows the programs run by themselves")


@pytest.fixture
def package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A folder that looks like the unpacked Windows package, and nothing else that could be found."""
    folder = tmp_path / "DEFCON Globe"
    (folder / "data").mkdir(parents=True)
    for name in ("defcon-headless.exe", "Defcon.exe"):
        (folder / name).write_bytes(b"MZ")
    for name in ("DEFCON_HEADLESS", "DEFCON_GAME", "DEFCON_WINE", "DEFCON_DATA"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    monkeypatch.setattr(launcher, "_source_trees", lambda: [])
    monkeypatch.chdir(tmp_path)
    return folder


@pytest.fixture
def wine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    """Something on the PATH that is called wine."""
    program = tmp_path / "bin" / "wine"
    program.parent.mkdir(exist_ok=True)
    program.write_text("#!/bin/sh\nexit 0\n")
    program.chmod(program.stat().st_mode | stat.S_IXUSR)
    return str(program)


def test_a_windows_program_that_is_named_runs_through_wine(package: Path, wine: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEFCON_HEADLESS", str(package / "defcon-headless.exe"))
    assert launcher.find_program() == [wine, str(package / "defcon-headless.exe")]
    assert launcher.find_game() == [wine, str(package / "Defcon.exe")]


def test_the_package_is_found_from_inside_it(package: Path, wine: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(package)
    assert launcher.find_program() == [wine, str(package / "defcon-headless.exe")]
    assert launcher.find_game() == [wine, str(package / "Defcon.exe")]


def test_the_package_is_found_from_a_folder_inside_it(package: Path, wine: str, monkeypatch: pytest.MonkeyPatch) -> None:
    (package / "ai").mkdir()
    monkeypatch.chdir(package / "ai")
    assert launcher.find_program() == [wine, str(package / "defcon-headless.exe")]


def test_the_data_folder_belongs_to_the_program_not_to_wine(package: Path, wine: str) -> None:
    assert launcher.data_near(launcher._command(str(package / "defcon-headless.exe"))[-1]) == str(package)


def test_without_wine_the_reason_is_named(package: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEFCON_HEADLESS", str(package / "defcon-headless.exe"))
    with pytest.raises(launcher.LaunchFailure, match="no Wine"):
        launcher.find_program()
    monkeypatch.delenv("DEFCON_HEADLESS")
    monkeypatch.chdir(package)
    with pytest.raises(launcher.LaunchFailure, match="no Wine"):
        launcher.find_program()


def test_wine_can_be_switched_off(package: Path, wine: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEFCON_WINE", "0")
    monkeypatch.setenv("DEFCON_HEADLESS", str(package / "defcon-headless.exe"))
    assert launcher.wine() is None
    with pytest.raises(launcher.LaunchFailure, match="no Wine"):
        launcher.find_program()


def test_another_wine_can_be_named(package: Path, wine: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    other = tmp_path / "bin" / "wine-staging"
    other.write_text("#!/bin/sh\nexit 0\n")
    other.chmod(other.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("DEFCON_WINE", "wine-staging")
    assert launcher.wine() == str(other)


def test_a_program_of_this_system_is_preferred(package: Path, wine: str, tmp_path: Path) -> None:
    native = tmp_path / "bin" / "defcon-headless"
    native.write_text("#!/bin/sh\nexit 0\n")
    native.chmod(native.stat().st_mode | stat.S_IXUSR)
    assert launcher.find_program() == [str(native)]


def test_paths_are_given_the_way_wine_shows_them(package: Path, wine: str) -> None:
    """Without the tool `winepath` the usual drive Z is assumed."""
    assert launcher.windows_path("/home/somebody/DEFCON Globe", wine) == "Z:\\home\\somebody\\DEFCON Globe"


def test_tmpdir_is_dropped_where_it_would_kill_wine(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TMPDIR", "/tmp")
    monkeypatch.setattr(os, "getuid", lambda: 987654321)            # Nobody is logged in under this number
    environment = launcher.wine_environment()
    assert "TMPDIR" not in environment
    assert environment["WINEDEBUG"] == "-all"


def test_a_debug_setting_of_the_user_is_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WINEDEBUG", "+relay")
    assert launcher.wine_environment()["WINEDEBUG"] == "+relay"
