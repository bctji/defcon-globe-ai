"""A test for a known mistake has to fail at its claim, or it has shown nothing."""

from __future__ import annotations

import importlib.util
import inspect
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable

import pytest

from defcon_testkit import TESTS
from defcon_testkit.honest import claim


def plain() -> None:
    left = 1
    assert left == 2


def over_several_lines() -> None:
    left = 1
    assert [left,
            left] == []


def in_a_with(tmp_path: Path) -> None:
    text = "7"
    with pytest.raises(
            ValueError):
        text = text.strip()
        int(text)


def in_a_loop_with_a_cleaner() -> None:
    seen = []
    try:
        for number in range(3):
            seen.append(number)
            assert number == 0
    finally:
        seen.clear()


def in_the_middle() -> None:
    left = 1
    assert left == 2, "this"
    assert left == 1


@pytest.mark.parametrize("function, at, lines", [
    (plain, None, ["assert left == 2"]),
    (over_several_lines, None, ["assert [left,", "left] == []"]),
    (in_a_with, None, ["with pytest.raises(", "ValueError):", "int(text)"]),
    (in_a_loop_with_a_cleaner, None, ["assert number == 0"]),
    (in_the_middle, None, ["assert left == 1"]),
    (in_the_middle, '"this"', ['assert left == 2, "this"']),
    (in_the_middle, ("left = 1", '"this"'), ["left = 1", 'assert left == 2, "this"']),
    (in_the_middle, "nowhere", [])])
def test_the_claim_is_the_last_thing_that_a_test_says(function: Callable[..., Any], at: str | tuple[str, ...] | None, lines: list[str]) -> None:
    source, first = inspect.getsourcelines(function)
    assert [source[line - first].strip() for line in sorted(claim(function, at))] == lines


SUITE = '''
import pytest
from defcon_testkit import defect

@pytest.fixture
def broken():
    assert False, "the fixture"

@defect("a.py:1", "one and one is three")
def test_shows_it():
    left = 1 + 1
    assert left == 3

@defect("a.py:1", "one and one is three")
def test_never_gets_there():
    assert "something else" == ""
    assert 1 + 1 == 3

@defect("a.py:1", "one and one is three")
def test_cannot_even_begin(broken):
    assert 1 + 1 == 3

@defect("a.py:1", "one and one is three", at="== 3")
def test_goes_on_afterwards():
    assert 1 + 1 == 3
    assert 1 + 1 == 2

@defect("a.py:1", "one and one is three", at="== 4")
def test_names_a_line_that_is_not_there():
    assert 1 + 1 == 3

@defect("a.py:1", "one and one is three")
def test_fails_in_another_way():
    raise KeyError("left")

@pytest.mark.skipif(True, reason="it knows by heart a match that is not on the tape any more")
@defect("a.py:1", "one and one is three")
def test_is_skipped():
    assert 1 + 1 == 3

@defect("a.py:1", "one and one is three")
def test_is_mended():
    assert 1 + 1 == 2

@defect("b.py:7", "sums are one too low")
@pytest.mark.parametrize("a, b, sum", [(1, 1, 2), (1, 2, 4), (2, 2, 5)])
def test_is_partly_mended(a, b, sum):
    assert a + b == sum
'''


RESULTS = {"test_shows_it": "XFAIL", "test_never_gets_there": "FAILED", "test_cannot_even_begin": "ERROR", "test_goes_on_afterwards": "XFAIL",
           "test_names_a_line_that_is_not_there": "FAILED", "test_fails_in_another_way": "FAILED", "test_is_mended": "FAILED",
           "test_is_partly_mended[1-1-2]": "FAILED", "test_is_partly_mended[1-2-4]": "XFAIL", "test_is_partly_mended[2-2-5]": "XFAIL"}


def run(folder: Path, *words: str) -> tuple[subprocess.CompletedProcess[str], dict[str, str]]:
    """The suite with the hooks of the kit: what pytest said, and what became of each test."""
    (folder / "conftest.py").write_text("from defcon_testkit.honest import pytest_runtest_logreport, pytest_runtest_makereport, pytest_terminal_summary\n", encoding="utf-8")
    (folder / "test_it.py").write_text(SUITE, encoding="utf-8")
    paths = os.pathsep.join([str(TESTS), str(TESTS.parent / "src")])
    ran = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rA", "-p", "no:cacheprovider", "--rootdir", str(folder), *words, str(folder)], capture_output=True, text=True, encoding="utf-8", timeout=120,
                         env={**os.environ, "PYTHONPATH": os.pathsep.join(filter(None, [paths, os.environ.get("PYTHONPATH")])), "PYTHONIOENCODING": "utf-8", "COLUMNS": "200"})
    return ran, {line.split("::")[1].split(" ")[0]: line.split(" ")[0] for line in ran.stdout.splitlines() if "::" in line and line.split(" ")[0] in ("PASSED", "FAILED", "ERROR", "XFAIL", "XPASS")}


def test_what_pytest_makes_of_it(tmp_path: Path) -> None:
    ran, results = run(tmp_path)
    assert results == RESULTS, ran.stdout + ran.stderr
    assert "fails for another reason" in ran.stdout and "its claim is at line" in ran.stdout and "before it had claimed anything" in ran.stdout and "'== 4'" in ran.stdout
    last = ran.stdout[ran.stdout.index(" mended: 1 "):].splitlines()
    assert [re.sub(r" in [\d.]+s.*", "", line.strip("= ")) for line in last] == [
        "mended: 1", 'These tests are marked with a known mistake and pass now. Take the whole @defect(...) off: tests/README.md, "When a test with a mark passes".',
        "test_it.py::test_is_mended", "a.py:1: one and one is three",
        "partly mended: 1", "Some cases of these tests pass now, others do not. The mark stays until all of them pass.",
        "test_it.py::test_is_partly_mended", "b.py:7: sums are one too low", "still failing: 1-2-4, 2-2-5",
        "marks that say something else: 4", "These tests fail, but not at their claim or not in the way that their mark says. What it says of each stands above.",
        "test_it.py::test_never_gets_there", "a.py:1: one and one is three", "test_it.py::test_cannot_even_begin", "a.py:1: one and one is three",
        "test_it.py::test_names_a_line_that_is_not_there", "a.py:1: one and one is three", "test_it.py::test_fails_in_another_way", "a.py:1: one and one is three",
        "5 failed, 1 skipped, 4 xfailed, 1 error"], "the last thing that is said"


@pytest.mark.skipif(importlib.util.find_spec("xdist") is None, reason="needs pytest-xdist")
def test_it_is_the_same_in_several_processes(tmp_path: Path) -> None:
    """The reports go from one process to another. One that could not ended the whole run, and the last line said how many tests had passed until then."""
    ran, results = run(tmp_path, "-n", "2")
    assert results == RESULTS, ran.stdout + ran.stderr
    last = ran.stdout[ran.stdout.index(" mended: 1 "):]
    assert {line.strip() for line in last.splitlines() if "test_it.py::" in line} == {f"test_it.py::test_{name}" for name in (
        "is_mended", "is_partly_mended", "never_gets_there", "cannot_even_begin", "names_a_line_that_is_not_there", "fails_in_another_way")}
    assert "partly mended: 1" in last and "marks that say something else: 4" in last and "still failing: " in last
