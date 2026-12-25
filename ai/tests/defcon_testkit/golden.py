"""Golden files: texts that somebody has read and found good, kept next to the tests that make them again.

    check_golden("report/defcon3_scouting.txt", text)

compares a text with `recorded/golden/report/defcon3_scouting.txt`. When a text was changed on purpose, in the folder `tests`:

    python -m defcon_testkit.golden --write                     runs the tests in `recorded` and writes all golden files anew. The same in every shell, also on Windows
    git diff recorded/golden                                    and this is the review: read what a model or a person will read now

What follows `--write` goes to pytest: `--write -k doctrines`. A new file is written the same way. Setting DEFCON_TEST_UPDATE=1 for a run of pytest does the same.
`python -m defcon_testkit.golden` alone lists golden files that no test asks for any more.
"""

from __future__ import annotations

import difflib
import os
import re
import sys
from pathlib import Path
from typing import Sequence

import pytest

from . import TESTS

GOLDEN = TESTS / "recorded" / "golden"
UPDATE = "DEFCON_TEST_UPDATE"
SHOWN = 60                          # Lines of a difference that a failed test shows


def check_golden(name: str, text: str) -> None:
    """Fails with the difference when the text is not the one in the golden file. With DEFCON_TEST_UPDATE set it writes the file instead."""
    path = GOLDEN / name
    text = "\n".join(line.rstrip() for line in text.splitlines()) + "\n"
    if os.environ.get(UPDATE):
        if not path.exists() or path.read_text(encoding="utf-8") != text:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")
        return
    how = "If that is meant to be: python -m defcon_testkit.golden --write (in the folder tests), and read the change with git diff."
    if not path.exists():
        pytest.fail(f"There is no golden file {name}. {how}", pytrace=False)
    golden = path.read_text(encoding="utf-8")
    if golden == text:
        return
    lines = [line.rstrip("\n") for line in difflib.unified_diff(golden.splitlines(), text.splitlines(), f"golden/{name}", "what the code writes now", lineterm="", n=1)]
    more = [f"... and {len(lines) - SHOWN} more lines"] if len(lines) > SHOWN else []
    pytest.fail("\n".join([f"The text is not the one in the golden file {name}. {how}", *(line[:400] for line in lines[:SHOWN]), *more]), pytrace=False)


def main(words: Sequence[str] = ()) -> int:
    if words and words[0] == "--write":
        os.environ[UPDATE] = "1"
        return int(pytest.main([str(TESTS / "recorded"), "-q", *words[1:]]))
    asked = {match for file in (TESTS / "recorded").glob("*.py") for match in re.findall(r"check_golden\(f?\"([^\"]+)\"", file.read_text(encoding="utf-8"))}
    patterns = [re.compile(re.sub(r"\\{[^}]*\\}", "[^/]+", re.escape(name))) for name in asked]
    orphans = [path for path in sorted(GOLDEN.rglob("*.txt")) if not any(pattern.fullmatch(path.relative_to(GOLDEN).as_posix()) for pattern in patterns)]
    for path in orphans:
        print(f"no test asks for {Path(path).relative_to(TESTS)}")
    return 1 if orphans else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
