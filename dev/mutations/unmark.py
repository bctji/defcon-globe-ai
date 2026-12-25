"""Takes the mark @defect(...) off every test whose mistake has been mended meanwhile.

    cd ai
    python -m pytest tests/unit tests/recorded > run.txt          # two to four minutes
    python ../dev/mutations/unmark.py run.txt                     # changes the test files. Then look at `git diff`

It believes the last lines of that run: whatever stands there under "mended" loses its mark. What stands under "partly mended" or under "marks that say something else" needs somebody who
reads it, and so does every other test that failed. All of these are listed at the end.
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

TESTS = Path(__file__).resolve().parents[2] / "ai" / "tests"
HEADS = {"mended": "mended", "partly mended": "partly mended", "marks that say something else": "says something else"}


def without_mark(text: str, name: str) -> str | None:
    """The file without the mark of this test. None: the mark is on one case only (pytest.param) or not there, and somebody has to look."""
    for node in ast.parse(text).body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            for mark in node.decorator_list:
                if isinstance(mark, ast.Call) and getattr(mark.func, "id", "") == "defect":
                    lines = text.splitlines(keepends=True)
                    del lines[mark.lineno - 1:mark.end_lineno]
                    return "".join(lines)
    return None


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    said, part, found = Path(sys.argv[1]).read_text(encoding="utf-8", errors="replace"), "", dict[str, list[str]]()
    for line in said.splitlines():
        head = re.match(r"=+ ([a-z ]+): \d+ =+$", line.strip())
        part = HEADS.get(head[1], "") if head else part
        test = re.match(r"  (?:.*/)?(unit|recorded)/(\w+\.py)::(\w+)$", line)
        if part and test:
            found.setdefault(part, []).append(f"{test[1]}/{test[2]}::{test[3]}")
    by_hand = [f"{part}: {test}" for part, tests in found.items() if part != "mended" for test in tests]
    for test in found.get("mended", []):
        file, name = test.split("::")
        path = TESTS / file
        text = without_mark(path.read_text(encoding="utf-8"), name)
        if text is None:
            by_hand.append(f"mended, take the mark off by hand: {test}")
            continue
        if "defect(" not in re.sub(r"^from .*$", "", text, flags=re.MULTILINE):         # Nobody needs the name any more
            text = re.sub(r"^from defcon_testkit import defect\n", "", text, flags=re.MULTILINE)
            text = re.sub(r"^(from defcon_testkit import .*?)(?:, defect\b|\bdefect, )", r"\1", text, flags=re.MULTILINE)
        path.write_text(text, encoding="utf-8", newline="\n")
        print(f"mark taken off: {test}")
    listed = {test for tests in found.values() for test in tests}
    for test in dict.fromkeys(re.findall(r"^(?:FAILED|ERROR) (?:.*?/)?((?:unit|recorded)/\w+\.py::\w+)", said, re.MULTILINE)):
        if test not in listed:
            by_hand.append(f"fails: {test}")
    print("\n".join(["", f"{len(by_hand)} need somebody who reads them:", *by_hand]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
