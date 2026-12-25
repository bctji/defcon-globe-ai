"""Names of lands and seas in the reports of real matches: nothing may be told from where it cannot be."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Callable

from defcon_ai import geo
from defcon_ai.places import CLOSED_SEAS, region_name
from defcon_testkit import defect, knows


@knows("russia")
@defect("report.py:266, 312, alarm.py:122, cli.py:414", "where missiles were launched is named by the map alone, which is exact to a degree. The silo e47 on the coast "
                                                        "of Louisiana fires \"from Gulf of Mexico\", a sea that no ship can enter, while the same report lists it in "
                                                        "US South. Whoever reads that looks for submarines")
def test_a_silo_at_a_coast_does_not_fire_from_the_sea(seat: Callable[..., SimpleNamespace]) -> None:
    here = seat("russia", "defcon1_late")
    silo = here.board.enemy(47)
    assert silo.type == "silo" and region_name(silo.lon, silo.lat, "silo") == "US South"
    assert any(geo.distance(launch.lon, launch.lat, silo.lon, silo.lat) < 0.1 for launch in here.board.launches)
    told, = [line for line in here.reporter.full().splitlines() if line.startswith("  t1 from ")]
    assert "US Rockies" in told
    assert [sea.name for sea in CLOSED_SEAS if sea.name in told] == []
