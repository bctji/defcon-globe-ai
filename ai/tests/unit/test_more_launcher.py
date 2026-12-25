"""The launcher once more, on computers that the tests make up: where it keeps its files, which programs and folders it finds, and what it tells people to type
and to give to friends. Nothing is started."""

from __future__ import annotations

import ctypes
import ipaddress
import os
import socket
import sys
from pathlib import Path
from typing import Any, Sequence
from unittest.mock import MagicMock

import pytest

from defcon_ai import launcher
from defcon_ai.launcher import LaunchFailure
from defcon_testkit import defect

posix = pytest.mark.skipif(os.name == "nt", reason="Windows finds its programs in another way")


@pytest.fixture
def computer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A computer that has nothing but this package. What the real one has is out of sight: its programs, its variables, and the folders around us."""
    place = tmp_path.resolve()
    for name in ("DEFCON_AI_HOME", "DEFCON_HEADLESS", "DEFCON_GAME", "DEFCON_DATA", "DEFCON_WINE", "XDG_STATE_HOME", "LOCALAPPDATA"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PATH", str(place / "bin"))
    monkeypatch.setattr(Path, "home", lambda: place / "me")
    monkeypatch.setattr(sys, "executable", str(place / "python" / "bin" / "python"))
    monkeypatch.setattr(launcher, "__file__", str(place / "python" / "lib" / "defcon_ai" / "launcher.py"))
    (place / "work").mkdir()
    monkeypatch.chdir(place / "work")
    return place


def install(file: Path, text: str = "#!/bin/sh\n", age: float = 0.0) -> Path:
    """Puts a program there. `age` in seconds."""
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding="utf-8")
    file.chmod(0o755)
    os.utime(file, (1.8e9 - age, 1.8e9 - age))
    return file


# ---------------------------------------------------------------------------------------------------------------------
# Folders and commands


def test_our_files_have_a_folder_of_their_own_on_every_system(computer: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """All programs of this package have to find the same clients and seats there, and nothing of ours may lie about among the files of others."""
    monkeypatch.setattr(launcher, "_WINDOWS", False)
    monkeypatch.setattr(sys, "platform", "linux")
    assert launcher.home() == computer / "me" / ".local" / "state" / "defcon-ai"
    monkeypatch.setenv("XDG_STATE_HOME", str(computer / "state"))
    assert launcher.home() == computer / "state" / "defcon-ai"
    monkeypatch.setattr(sys, "platform", "darwin")
    assert launcher.home() == computer / "me" / "Library" / "Application Support" / "defcon-ai"
    monkeypatch.setattr(launcher, "_WINDOWS", True)
    assert launcher.home() == computer / "me" / "AppData" / "Local" / "defcon-ai"
    monkeypatch.setenv("LOCALAPPDATA", str(computer / "local"))
    assert launcher.home() == computer / "local" / "defcon-ai"
    monkeypatch.setenv("DEFCON_AI_HOME", str(computer / "mine"))
    assert launcher.home() == computer / "mine"


@defect("launcher.py:57-58", "no shell spells out ~ in the configuration of an MCP client, and unlike DEFCON_HEADLESS, DEFCON_GAME and DEFCON_DATA this one is taken as "
                             "it is. A folder with the name ~ is made wherever a program happens to run, and none finds the clients and seats of another")
def test_the_place_of_our_files_can_be_named_with_a_tilde(computer: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(computer / "me"))
    monkeypatch.setenv("DEFCON_AI_HOME", "~/defcon")
    assert launcher.home() == computer / "me" / "defcon"


def test_on_windows_our_commands_are_spelled_so_that_they_can_be_typed(computer: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """In the folder of the game the word alone starts the game, and PowerShell does not look into the current folder by itself."""
    monkeypatch.setattr(launcher, "_WINDOWS", False)
    assert launcher.typed("defcon-player") == "defcon-player"
    package = computer / "Games\\DEFCON Globe" / "ai"             # A path from there always has a backslash in it, here too
    install(package / "defcon.bat")
    monkeypatch.setattr(launcher, "_WINDOWS", True)
    monkeypatch.setattr(launcher, "__file__", str(package / "src" / "defcon_ai" / "launcher.py"))
    assert launcher.typed() == f"py -{sys.version_info[0]}.{sys.version_info[1]} -m defcon_ai", "the .bat is there, and we do not run from it"
    monkeypatch.setattr(sys, "prefix", str(package / ".venv"))
    assert launcher.typed() == f'"{package / "defcon"}"'
    monkeypatch.chdir(package)
    assert launcher.typed() == ".\\defcon"


# ---------------------------------------------------------------------------------------------------------------------
# Programs


@posix
def test_the_package_is_found_wherever_the_command_is_started(computer: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Claude Desktop starts its servers in a folder of its own. In the package we are in the folder `ai`, next to the programs."""
    wine, package = install(computer / "bin" / "wine"), computer / "DEFCON Globe"
    client, game = install(package / "defcon-headless.exe"), install(package / "Defcon.exe")
    (package / "data").mkdir()
    monkeypatch.setattr(launcher, "__file__", str(package / "ai" / "src" / "defcon_ai" / "launcher.py"))
    assert launcher.find_program() == [str(wine), str(client)] and launcher.find_game() == [str(wine), str(game)]


@posix
def test_of_several_builds_the_latest_is_started(computer: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name, age in (("debug", 86400.0), ("release", 60.0), ("before", 3600.0)):
        install(computer / "source" / "targets" / "headless" / "build" / name / "defcon-headless", age=age)
        install(computer / "source" / "targets" / "linux" / "build" / name / "defcon", age=age)
    monkeypatch.chdir(computer / "source" / "targets")
    assert launcher.find_program() == [str(computer / "source" / "targets" / "headless" / "build" / "release" / "defcon-headless")]
    assert launcher.find_game() == [str(computer / "source" / "targets" / "linux" / "build" / "release" / "defcon")]


@posix
def test_a_client_that_is_only_linked_into_the_path_belongs_to_the_folder_that_it_lies_in(computer: Path) -> None:
    client = install(computer / "globe" / "defcon-headless")
    (computer / "globe" / "data").mkdir()
    (computer / "bin").mkdir()
    (computer / "bin" / "defcon-headless").symlink_to(client)
    assert launcher.data_near(launcher.find_program()[-1]) == str(computer / "globe")


@posix
@defect("launcher.py:412-415", "the game is looked for next to the headless client as `defcon`, which is also the name of our own command. Where both lie in one folder, "
                               "/usr/local/bin or that of a virtual environment, we start ourselves: `defcon client start --eyes` ends with the usage of our own command "
                               "line, the doctor finds a game that can draw, and `defcon doctor --mcp` writes ourselves down as DEFCON_GAME")
def test_our_own_command_is_not_taken_for_the_game(computer: Path) -> None:
    client = install(computer / "bin" / "defcon-headless")
    install(computer / "bin" / "defcon", "#!/usr/bin/python3\nimport sys\nfrom defcon_ai.cli import main\nif __name__ == '__main__':\n    sys.exit(main())\n")
    assert launcher.find_program() == [str(client)]
    assert launcher.find_game() is None


@pytest.mark.parametrize("port", [65536, 503000, -5030])
@defect("launcher.py:445-452", "a number that is no port ends `defcon client start --port` in a traceback", raises=OverflowError)
def test_a_number_that_is_no_port_is_refused_in_words(port: int, computer: Path) -> None:
    with pytest.raises((LaunchFailure, ValueError), match=str(port)):
        launcher.start(program=str(install(computer / "client.py")), port=port, eyes=False)


# ---------------------------------------------------------------------------------------------------------------------
# What Windows is asked for, and what friends are told


def test_windows_is_told_to_end_the_client_with_this_program(monkeypatch: pytest.MonkeyPatch) -> None:
    """The task manager and a console window that is closed leave us no time for anything. The numbers are those of the documentation of Windows: 9 is
    JobObjectExtendedLimitInformation, and 0x2000 is JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE."""
    kernel, wishes = MagicMock(), []

    def set_information(job: int, kind: int, information: Any, size: int) -> int:
        wishes.append((job, kind, information._obj.basic.flags))
        return 1

    kernel.CreateJobObjectW.return_value, kernel.OpenProcess.return_value = 77, 88
    kernel.SetInformationJobObject.side_effect = set_information
    monkeypatch.setattr(ctypes, "WinDLL", lambda *_, **__: kernel, raising=False)
    monkeypatch.setattr(launcher, "_WINDOWS", True)
    monkeypatch.setattr(launcher, "_job", None)
    launcher._tie(4321)
    assert wishes == [(77, 9, 0x2000)] and kernel.OpenProcess.call_args.args[2] == 4321
    kernel.AssignProcessToJobObject.assert_called_once_with(77, 88)
    kernel.CloseHandle.assert_called_once_with(88)                              # The job itself stays open for as long as we live


@pytest.mark.parametrize("routes, told", [
    ([("0.0.0.0/0", "192.168.1.20")], [("192.168.1.20", "local network")]),
    ([("100.64.0.0/10", "100.64.0.7"), ("0.0.0.0/0", "192.168.1.20")], [("100.64.0.7", "Tailscale"), ("192.168.1.20", "local network")]),
    ([("10.0.0.0/8", "10.8.0.2"), ("0.0.0.0/0", "100.128.3.4")], [("100.128.3.4", "local network"), ("10.8.0.2", "local network")]),
    ([("0.0.0.0/0", "127.0.0.1")], []),
    ([], [])], ids=["at home", "with Tailscale", "a company", "only itself", "no network"])
def test_friends_hear_which_network_an_address_belongs_to(routes: Sequence[tuple[str, str]], told: list[tuple[str, str]], monkeypatch: pytest.MonkeyPatch) -> None:
    """Whoever is told that an address is one of Tailscale tries it from everywhere. Those are 100.64.0.0 to 100.127.255.255, and nothing else that begins with 100."""

    class Probe:
        """In place of a socket: which address of this computer the system would use for a target."""

        def __init__(self, *_: Any) -> None:
            self.address = ""

        def __enter__(self) -> "Probe":
            return self

        def __exit__(self, *_: object) -> None:
            pass

        def connect(self, target: tuple[str, int]) -> None:
            found = [address for network, address in routes if ipaddress.ip_address(target[0]) in ipaddress.ip_network(network)]
            if not found:
                raise OSError(101, "Network is unreachable")
            self.address = found[0]

        def getsockname(self) -> tuple[str, int]:
            return self.address, 40000

    with monkeypatch.context() as patch:
        patch.setattr(socket, "socket", Probe)
        assert launcher.own_addresses() == told
