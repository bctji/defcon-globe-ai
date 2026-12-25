"""`defcon strike` at DEFCON 1, against a recorded match: the command line hands its words to the tool by name.

The tool had got a new parameter in the middle of its list, and the command line, which passed everything by position, filled it with the
word for --weapons: no strike from a shell worked any more, and the recorded shell session did not notice, because both of its strikes come
before DEFCON 1 and are refused for that."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

import pytest

from defcon_ai import cli
from defcon_ai import client as client_module
from defcon_ai.cli import main as command
from defcon_testkit import knows
from defcon_testkit.server import TapeServer

Run = Callable[..., tuple[int, str]]


@pytest.fixture
def strike(server: Callable[..., TapeServer], capsys: pytest.CaptureFixture[str], clock: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Run:
    """Runs `defcon strike` with these words at the first second of DEFCON 1 of the recorded match, and returns its exit code and all that it printed."""
    for module in (cli, client_module):
        monkeypatch.setattr(module, "time", clock)
    for name in ("DEFCON_API", "DEFCON_API_TOKEN", "DEFCON_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DEFCON_AI_HOME", str(tmp_path / "home"))

    def run(*words: str, name: str = "strike") -> tuple[int, str]:
        game = server("match", "defcon1_begins", obliging=True)        # Every order is accepted, and what is fired is gone
        capsys.readouterr()
        code = command([name, *words, "--api", game.address])
        printed = capsys.readouterr()
        return code, printed.out + printed.err

    return run


@knows("match")
@pytest.mark.parametrize("words", [("c1",), ("c1", "e32"), ("c1", "--count", "2"), ("c1", "--weapons", "mirv"), ("e32", "--weapons", "doomsday"), ("e32", "--from", "2 silos"),
                                   ("t1", "--missiles", "12"), ("c1", "--weapons", "subs", "--all-out")], ids=" ".join)
def test_a_strike_from_a_shell_is_launched(strike: Run, words: tuple[str, ...]) -> None:
    code, printed = strike(*words)
    assert code == 0, printed
    assert "Traceback" not in printed and "no missiles left of that kind" not in printed


@knows("match")
def test_the_weapon_that_was_asked_for_is_the_one_that_fires(strike: Run) -> None:
    _, mirvs = strike("c1", "--weapons", "mirv")
    _, silos = strike("e32", "--weapons", "silos")
    first = [text.split(".")[0] for text in (mirvs, silos)]             # The first sentence says what was ordered, the last what is left
    assert "MIRV" in first[0] and "MIRV" not in first[1] and "missiles ordered" in first[1], first


def test_launch_is_the_old_name_of_strike(strike: Run) -> None:
    assert strike("c1", name="launch") == strike("c1")


def test_the_weapons_of_the_command_are_those_of_the_tool() -> None:
    from defcon_ai.toolbox import Toolbox
    from defcon_ai.tooling import parameters
    parser = cli.build_parser() if hasattr(cli, "build_parser") else None
    words = set(parameters(Toolbox.strike)["properties"]["weapons"]["enum"])
    assert {"mirv", "doomsday"} <= words
    if parser is not None:
        with pytest.raises(SystemExit):
            parser.parse_args(["strike", "c1", "--weapons", "catapults"])
        assert parser.parse_args(["strike", "c1", "--weapons", "doomsday"]).weapons == "doomsday"
