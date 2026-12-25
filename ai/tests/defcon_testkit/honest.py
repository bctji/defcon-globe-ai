"""A test for a known mistake is expected to fail, and pytest is content with any failure. This is not: such a test has to fail at its claim.

The last statement of a test is its claim. It says how it should be, and everything before it leads there. A test that fails earlier has not shown the mistake that it is
marked with, it has one of its own, and nobody would ever hear of it: it would go on failing "as expected" when the mistake has long been mended. So that counts as an
ordinary failure. If the claim is not the last statement, or if the mistake shows as an exception on the way, the mark says at which line: `defect(..., at="journal.write(")`.
What a claim takes for granted is checked before it, in a statement of its own: `assert len(orders) > 1`, and then what is to be said about them.

When a mistake is mended its test passes, and the last lines of the run say so, with every other mark that needs a hand (see README.md, "When a test with a mark passes").

The three hooks below do it for every test whose conftest.py imports them, also where pytest-xdist runs the tests in several processes (`-n 4`).
"""

from __future__ import annotations

import ast
import inspect
import textwrap
from dataclasses import dataclass, field
from types import CodeType
from typing import Any, Callable, Generator

import pytest


class Mistake(str):
    """The reason of an expected failure, as `defect` gives it."""

    at: str | tuple[str, ...] | None = None


def claim(function: Callable[..., Any], at: str | tuple[str, ...] | None = None) -> set[int]:
    """The lines at which a test may fail to show a mistake. In a `with`, a `for` or a `try` at the end it is the last statement in there, and `pytest.raises` complains at its own line."""
    lines, first = inspect.getsourcelines(function)
    if at is not None:
        return {first + index for index, line in enumerate(lines) if any(piece in line for piece in ([at] if isinstance(at, str) else at)) and "defect(" not in line}
    definition = ast.parse(textwrap.dedent("".join(lines))).body[0]
    assert isinstance(definition, (ast.FunctionDef, ast.AsyncFunctionDef))
    statement, found = definition.body[-1], set[int]()
    while isinstance(statement, (ast.With, ast.AsyncWith, ast.For, ast.AsyncFor, ast.While, ast.Try, ast.If)):
        if isinstance(statement, (ast.With, ast.AsyncWith)):
            found |= {statement.lineno, *range(statement.lineno, statement.body[0].lineno)}
        statement = statement.body[-1]
    found |= set(range(statement.lineno, (statement.end_lineno or statement.lineno) + 1))
    return {first + line - 1 for line in found}


def went_wrong_elsewhere(function: Callable[..., Any], at: str | tuple[str, ...] | None, call: pytest.CallInfo[Any]) -> str | None:
    """What to say if a test did not fail at its claim, or None if it did."""
    if call.excinfo is None:
        return None
    error = f"{call.excinfo.typename}: {(str(call.excinfo.value).splitlines() or [''])[0][:200]}"
    if call.when != "call":
        return f"It failed in its {call.when}, before it had claimed anything. {error}"
    code: CodeType = function.__code__
    lines = [entry.lineno + 1 for entry in call.excinfo.traceback if entry.frame.code.raw is code]
    wanted = claim(function, at)
    if not wanted:
        return f"No line of it has {at!r} in it, which is where its mark expects it to fail."
    if lines and lines[-1] in wanted:
        return None
    return (f"It failed at line {lines[-1] if lines else '?'}, and its claim is at line {min(wanted)}{f' to {max(wanted)}' if len(wanted) > 1 else ''}, so it has not shown the mistake. {error}\n"
            "Mend what leads to the claim. If the claim is another line than the last one, name it: defect(..., at=\"a piece of that line\").")


@dataclass
class Marked:
    """What became of a test with a mark, case by case if it has several."""

    reason: str
    mended: list[str] = field(default_factory=list)
    still: list[str] = field(default_factory=list)
    elsewhere: list[str] = field(default_factory=list)          # Failed, but not at the claim or not in the way that the mark says


_marked: dict[str, Marked] = {}             # By the name of the test, without the case


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo[Any]) -> Generator[None, Any, None]:
    outcome = yield
    report = outcome.get_result()
    if isinstance(getattr(report, "wasxfail", None), Mistake):
        report.wasxfail = str(report.wasxfail)              # On its way from one process to another a report can hold plain texts only
    reason = next((mark.kwargs["reason"] for mark in item.iter_markers("xfail") if isinstance(mark.kwargs.get("reason"), Mistake)), None)
    if reason is None or not isinstance(item, pytest.Function) or call.when == "teardown" or call.when == "setup" and call.excinfo is None or item.config.option.runxfail:
        return
    if report.skipped and not hasattr(report, "wasxfail"):  # Nobody has tried it: it knows a match by heart (`knows`), or needs something that is not here
        return
    name, _, case = item.nodeid.partition("[")
    what = "still"
    if call.excinfo is None:
        what = "mended"
    elif not hasattr(report, "wasxfail"):
        what = "elsewhere"
    elif text := went_wrong_elsewhere(item.function, reason.at, call):
        what = "elsewhere"
        report.outcome = "failed"
        report.longrepr = f"This test is marked with a known mistake, and fails for another reason.\nThe mistake: {reason}\n{text}"
        del report.wasxfail
    report.marked = [name, str(reason), case.rstrip("]"), what]


def pytest_runtest_logreport(report: Any) -> None:
    """Every report comes by here once in the process that has the last word, wherever the test has run."""
    if hasattr(report, "marked"):
        name, reason, case, what = report.marked
        cases = getattr(_marked.setdefault(name, Marked(reason)), what)
        if case not in cases:                   # Both folders have this hook
            cases.append(case)


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_terminal_summary(terminalreporter: Any) -> Generator[None, Any, None]:
    """After everything else that pytest has to say, so that nobody has to look for it."""
    yield
    mended = {name: marked for name, marked in _marked.items() if marked.mended and not marked.still and not marked.elsewhere}
    partly = {name: marked for name, marked in _marked.items() if marked.mended and (marked.still or marked.elsewhere)}
    wrong = {name: marked for name, marked in _marked.items() if marked.elsewhere and not marked.mended}
    _marked.clear()                         # Both folders have this hook, and once is enough
    for title, advice, found in (
            ("mended", 'These tests are marked with a known mistake and pass now. Take the whole @defect(...) off: tests/README.md, "When a test with a mark passes".', mended),
            ("partly mended", "Some cases of these tests pass now, others do not. The mark stays until all of them pass.", partly),
            ("marks that say something else", "These tests fail, but not at their claim or not in the way that their mark says. What it says of each stands above.", wrong)):
        if found:
            terminalreporter.section(f"{title}: {len(found)}")
            terminalreporter.line(advice)
            for name, marked in found.items():
                cases = f"\n      still failing: {', '.join([*marked.still, *marked.elsewhere][:12])}" if title == "partly mended" else ""
                terminalreporter.line(f"  {name}\n      {marked.reason}{cases}")
