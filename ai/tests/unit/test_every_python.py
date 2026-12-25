"""Where the standard library does things in another way from one Python to the next, and nobody must notice."""

from __future__ import annotations

from typing import Any

import pytest

from defcon_ai import cli


@pytest.mark.parametrize("line, meant", [
    ("place silo 3 --near Paris", {"what": "silo", "count": 3, "near": "Paris"}),
    ("place silo --near Paris 3", {"what": "silo", "count": 3, "near": "Paris"}),
    ("place --near Paris silo 3", {"what": "silo", "count": 3, "near": "Paris"}),
    ("place silo --near Paris", {"what": "silo", "count": 1, "near": "Paris"}),
    ("diplomacy ceasefire --timeout 5 t1", {"action": "ceasefire", "team": "t1", "timeout": 5.0}),
    ("diplomacy leave_alliance --timeout 5", {"action": "leave_alliance", "team": None, "timeout": 5.0}),
    ("api unit --json id=57", {"method": "unit", "params": ["id=57"], "json": True}),
    ("api unit --json id=57 --timeout 5", {"method": "unit", "params": ["id=57"], "json": True, "timeout": 5.0}),
])
def test_options_may_stand_anywhere(line: str, meant: dict[str, Any]) -> None:
    """Before 3.12.7 and 3.13.1, a word that may be left out was given up when an option came first, and then complained about: "unrecognized arguments: 3"."""
    said = vars(cli.build_parser().parse_args(line.split()))
    assert {name: said[name] for name in meant} == meant


def test_a_word_too_many_is_still_refused(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as caught:
        cli.build_parser().parse_args("place silo --near Paris 3 4".split())
    assert caught.value.code == 2 and "unrecognized arguments: 4" in capsys.readouterr().err
