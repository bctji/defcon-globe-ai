"""What the tests of pure Python share."""

from __future__ import annotations

import pytest

from defcon_testkit import leave_the_home_folder_alone, leave_the_usual_port_alone
from defcon_testkit.honest import pytest_runtest_logreport, pytest_runtest_makereport, pytest_terminal_summary  # noqa: F401 (a test for a known mistake has to fail at its claim)


@pytest.fixture(autouse=True)
def _nobody_elses_game(monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory) -> None:
    leave_the_usual_port_alone(monkeypatch)
    leave_the_home_folder_alone(monkeypatch, tmp_path_factory)
