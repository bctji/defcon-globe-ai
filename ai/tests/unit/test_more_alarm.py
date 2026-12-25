"""What can wait does: a commander has just read how it stands, and his dead hand begins to count."""

from __future__ import annotations

from typing import Any

from defcon_ai.cockpit import Cockpit
from defcon_ai.mcp_server import MatchTools
from defcon_ai.models import Waited

from .small_game import SmallGame


class War(SmallGame):
    """Ten seconds go by with every look, and somebody keeps watch."""

    cockpit: Cockpit

    def wait(self, seconds: float | None = None, until: Any = None, timeout_real: float = 30.0, since: int | None = None) -> Waited:
        self.time += 10.0
        self.cockpit.tick()
        return Waited(reason="timeout", time=self.time, events=self.events(since or 0)[0], last=len(self.happened))


def test_a_commander_who_waits_is_not_called_sooner_because_his_dead_hand_counts() -> None:
    """He is there, so it does not strike. He hears of the dead like everybody else: when his last brief is a minute ago, so that the turns of the war come together."""
    for armed in ("armed", "off"):
        game = War()
        cockpit = game.cockpit = Cockpit("127.0.0.1:1", may_start=False, mode="full", interval=3600.0)
        cockpit._client = game                                          # type: ignore[assignment]
        cockpit._renew()
        tools = MatchTools(cockpit)
        tools.command(release="hold", dead_hand=armed)
        tools.wait()
        game.time += 10.0
        game.hit(0, 9.0, by=2)
        text = tools.wait().text
        cockpit.close()
        assert text.splitlines()[0] == "Woken by: 9.0M of your people have died since the last report." and game.time == 1960.0
