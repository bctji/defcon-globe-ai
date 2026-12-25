"""Ways that lead straight to a pole, as those of missiles between Russia and America do."""

from __future__ import annotations

import pytest

from defcon_ai import geo


@pytest.mark.parametrize("pole", [90.0, -90.0], ids=["north", "south"])
def test_every_way_to_a_pole_ends_there(pole: float) -> None:
    """From about one place in sixty the rounding ends a last digit beyond the pole, and what lies there is no latitude."""
    for thousandth in range(-89_900, 89_901, 37):
        lat = thousandth / 1000                         # As the game gives positions
        arc = abs(pole - lat)
        assert geo.destination(25.0, lat, 0.0 if pole > 0 else 180.0, arc)[1] == pytest.approx(pole, abs=1e-5), lat
        if arc < 89.9:                                  # Else the short way between the two leads over the other pole
            assert geo.between(25.0, lat, -155.0, lat, 0.5)[1] == pytest.approx(pole, abs=1e-5), lat
