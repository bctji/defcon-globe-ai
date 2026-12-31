"""Where the standard library does things in another way from one Python to the next, and nobody must notice."""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from defcon_ai import cli

from .test_arena_numbers import result

NAME = "\u042e\u0440\u0438\u0439"        # Letters that the code page of most computers with Windows does not have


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


@pytest.mark.parametrize("module, words", [("defcon_ai", ["client", "find"]), ("defcon_ai", ["--json", "client", "find"]), ("defcon_ai.arena", ["summary", "results.jsonl"]),
                                           ("defcon_ai.album", ["page", NAME])])
def test_what_goes_into_a_file_has_every_letter(module: str, words: list[str], tmp_path: Path) -> None:
    """Before 3.15 Windows takes its code page for what is not shown in a window, and a letter that is not in it was an error."""
    folder = tmp_path / NAME
    folder.mkdir()
    (folder / "client.py").write_text("", encoding="utf-8")
    (folder / "album.json").write_text(json.dumps({"album": 2, "title": "T", "moments": []}), encoding="utf-8")
    (tmp_path / "results.jsonl").write_text(json.dumps(result(1, {NAME: 100})), encoding="utf-8")
    environment = {**os.environ, "PYTHONIOENCODING": "cp1252", "DEFCON_HEADLESS": str(folder / "client.py"), "DEFCON_AI_HOME": str(tmp_path / "home")}
    run = subprocess.run([sys.executable, "-m", module, *words], cwd=tmp_path, env=environment, capture_output=True, timeout=60)
    assert run.returncode == 0 and NAME in run.stdout.decode("utf-8"), run.stderr.decode("utf-8", "replace")


def test_windows_gets_past_the_head_of_every_test_file() -> None:
    """What a decorator says is carried out while pytest collects the tests, also above a test that is skipped on Windows. One signal there that Windows does not have, and none of the tests runs."""
    windows = {"SIGABRT", "SIGBREAK", "SIGFPE", "SIGILL", "SIGINT", "SIGSEGV", "SIGTERM", "SIG_DFL", "SIG_IGN"}
    for file in Path(__file__).parents[1].rglob("test_*.py"):
        text = file.read_text(encoding="utf-8")
        if "signal.SIG" not in text:
            continue
        tree = ast.parse(text)
        for function in [node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)]:
            function.body = []              # Carried out later, if at all
        named = {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute) and ast.unparse(node).startswith("signal.SIG")}
        assert named <= windows, f"{file.name} names {', '.join(sorted(named - windows))}: say it as a text, and take getattr(signal, name) in the test"
