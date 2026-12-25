"""What the tests of pure Python share."""

from __future__ import annotations

import pytest

from defcon_testkit import leave_the_usual_port_alone


@pytest.fixture(autouse=True)
def _nobody_elses_game(monkeypatch: pytest.MonkeyPatch) -> None:
    leave_the_usual_port_alone(monkeypatch)
