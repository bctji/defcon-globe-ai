"""What the arena makes of its results: means, how sure they are, and who is better."""

from __future__ import annotations

import json
import math
import random
from pathlib import Path
from typing import Any

import pytest

from defcon_ai import arena
from defcon_ai.arena import Spread, by_chance, comparisons, describe, read_results, share, showings, student, summary, tell


def result(match: int, scores: dict[str, float], ai: float = 50, territory: str = "europe", deal: int = 0, winner: int | None = None, ended: str = "finished",
           code: str = "c0de", **more: Any) -> dict[str, Any]:
    """A match in which some pilots and one computer player took part. The territories of the pilots follow each other."""
    lands = arena.TERRITORY_NAMES[arena.TERRITORY_NAMES.index(territory):]
    teams = [{"team": number, "pilot": name, "score": score, "killed": 100.0, "lost": 40.0, "nukes": 6, "territory": lands[number]}
             for number, (name, score) in enumerate(scores.items())]
    teams.append({"team": len(teams), "pilot": None, "score": ai, "killed": 20.0, "lost": 90.0, "nukes": 0, "territory": "russia"})
    if winner is None:
        winner = max(teams, key=lambda team: team["score"])["team"]
    pilots = [{"name": name, "team": number, "territory": lands[number], "code": code, "fired": {"silo": 100, "sub": 20}, "shot_down": 5, "wrecked": {"silo": 3, "sub": 1},
               "lost_units": {"silo": 6, "fighter": 30}} for number, name in enumerate(scores)]
    return {"match": match, "deal": deal, "ai": 1, "options": {}, "speed": 20, "ended": ended, "winner": winner, "game_time": 5800.0, "real_time": 290.0, "teams": teams,
            "pilots": pilots, "trouble": [], **more}


# -- Statistics


def test_student_agrees_with_the_tables() -> None:
    for freedom, value in ((1, 12.706), (4, 2.776), (9, 2.262), (10, 2.228), (12, 2.179), (20, 2.086), (30, 2.042), (120, 1.980)):
        assert student(freedom) == pytest.approx(value, abs=0.004)


def test_spread_of_known_values() -> None:
    spread = Spread.of([10, 20, 30, 40])
    assert (spread.count, spread.mean, spread.deviation) == (4, 25, pytest.approx(12.910, abs=0.001))
    assert (spread.low, spread.high) == (pytest.approx(25 - 3.182 * 12.910 / 2, abs=0.01), pytest.approx(25 + 3.182 * 12.910 / 2, abs=0.01))


def test_one_value_tells_nothing_about_the_spread() -> None:
    assert Spread.of([7.0]) == Spread(1, 7.0, 0.0, -math.inf, math.inf)
    assert Spread.of([]).count == 0


def test_the_interval_holds_the_true_mean_as_often_as_it_says() -> None:
    dice, inside = random.Random(4), 0
    for _ in range(2000):
        spread = Spread.of([dice.gauss(100, 40) for _ in range(6)])
        inside += spread.low < 100 < spread.high
    assert 0.935 < inside / 2000 < 0.965


def test_the_rate_of_wins_is_never_certain() -> None:
    low, high = share(10, 10)
    assert (low, high) == (pytest.approx(0.722, abs=0.001), pytest.approx(1.0))
    low, high = share(5, 10)
    assert (low, high) == (pytest.approx(0.237, abs=0.001), pytest.approx(0.763, abs=0.001))
    assert share(0, 0) == (0.0, 1.0)


def test_how_often_chance_does_as_much() -> None:
    assert by_chance([5, 5, 5, 5, 5]) == pytest.approx(2 / 32)              # Only all heads or all tails
    assert by_chance([3, -3, 3, -3]) == 1.0
    assert by_chance([10.0] * 30) < 0.001
    assert by_chance([]) == 1.0


def test_chance_alone_is_called_a_difference_as_rarely_as_it_should() -> None:
    dice = random.Random(2)
    called = sum(by_chance([dice.gauss(0, 50) for _ in range(15)], tries=500) < 0.05 for _ in range(400))
    assert 0.02 < called / 400 < 0.085


# -- From the results to the tables


def test_a_row_per_territory_and_one_for_all() -> None:
    results = [result(1, {"a": 100}), result(2, {"a": 200}, territory="africa"), result(3, {"a": 40}, territory="africa")]
    [group] = summary(results)["groups"]
    europe, africa, both = group["rows"]
    assert [row["territory"] for row in (europe, africa, both)] == ["europe", "africa", "all"]
    assert (europe["matches"], europe["won"], europe["score"], europe["low"]) == (1, 1, 100, None)
    assert (africa["matches"], africa["won"], africa["score"], africa["ahead"]) == (2, 1, 120, pytest.approx((150 - 10) / 2))
    assert (both["matches"], both["won"], both["score"]) == (3, 2, pytest.approx(340 / 3))
    assert (both["fired"], both["shot_down"], both["unused"], both["wrecked"], both["units_lost"]) == (120, 5, 6, 4, 6)


def test_matches_that_were_broken_off_do_not_count_and_those_at_the_limit_do() -> None:
    results = [result(1, {"a": 100}, ended="crashed"), result(2, {"a": 90}, ended="game limit", winner=-1), result(3, {"a": 30}, ended="real limit", winner=-1)]
    numbers = summary(results)
    assert numbers["endings"] == {"crashed": 1, "game limit": 1, "real limit": 1}
    [row] = numbers["groups"][0]["rows"]
    assert (row["matches"], row["won"]) == (2, 1)           # Nobody had won yet, so whoever was ahead


def test_other_conditions_are_other_tables() -> None:
    results = [result(1, {"a": 100}), result(2, {"a": 100}, options={"VictoryTimer": 10}), result(3, {"a": 100}, ai=3) | {"ai": 3}]
    assert [group["setting"] for group in summary(results)["groups"]] == ["1 computer player", "1 computer player, VictoryTimer 10", "3 computer players"]


def test_pilots_that_met_are_compared_match_by_match() -> None:
    results = [result(number, {"old": 100, "new": 100 + gain}) for number, gain in enumerate((30, 10, -5, 25))]
    [pair] = comparisons(showings(results))
    assert (pair["first"], pair["second"], pair["where"], pair["pairs"]) == ("old", "new", "in the same match", 4)
    assert (pair["difference"], pair["better"], pair["worse"], pair["won"]) == (15, 3, 1, [1, 3])


def test_pilots_that_played_apart_are_compared_on_the_same_deals() -> None:
    results = [result(1, {"old": 100}, deal=7), result(2, {"new": 130}, deal=7), result(3, {"new": 999}, deal=8), result(4, {"old": 50}, deal=9), result(5, {"new": 60}, deal=9),
               result(6, {"new": 500}, deal=9, territory="africa")]
    [pair] = comparisons(showings(results))
    assert (pair["where"], pair["pairs"], pair["difference"]) == ("on the same deal", 2, 20)


def test_two_versions_of_a_pilot_are_two_pilots() -> None:
    results = [result(number, {"a": score}, deal=number % 2, code=code) for number, (score, code) in enumerate(((100, "aaaa"), (110, "aaaa"), (140, "bbbb"), (150, "bbbb")))]
    numbers = summary(results)
    assert [group["pilot"] for group in numbers["groups"]] == ["a aaaa", "a bbbb"]
    [pair] = numbers["comparisons"]
    assert (pair["first"], pair["second"], pair["difference"]) == ("a aaaa", "a bbbb", 40)


def test_the_tables_can_be_read() -> None:
    results = [result(number, {"old": 100, "new": 100 + 10 * number}, territory=territory) for number, territory in enumerate(("europe", "russia", "europe"), 1)]
    text = describe(summary(results))
    assert text.startswith("3 matches: 3 finished. On average 01:36:40 of game time in 290 s.")
    assert "== 2 pilots and 1 computer player" in text
    assert "new minus old, 3 times in the same match" in text and "+20" in text
    lines = text.splitlines()
    table = lines[lines.index("old") + 1:lines.index("old") + 5]
    assert table[0].split()[0] == "territory" and [line.split()[0] for line in table[1:]] == ["europe", "russia", "all"]
    assert describe(summary([])).startswith("0 matches")


def test_one_line_for_a_match() -> None:
    line = tell(result(4, {"new": 120, "old": 80}, trouble=["The pilot old ended at 00:31:12 with code 1."]))
    assert line == "new (europe) 120 won, old (russia) 80 | computer 50 | 01:36:40 in 290 s\n    The pilot old ended at 00:31:12 with code 1."


def test_results_are_read_from_several_files_and_a_broken_line_is_left_out(tmp_path: Path) -> None:
    first, second = tmp_path / "a.jsonl", tmp_path / "b.jsonl"
    first.write_text(json.dumps(result(1, {"a": 1})) + "\n" + json.dumps(result(2, {"a": 2}))[:50])
    second.write_text(json.dumps(result(1, {"b": 1})) + "\n\n[]\n")
    assert [entry["pilots"][0]["name"] for entry in read_results([first, second])] == ["a", "b"]
    with pytest.raises(arena.ToolFailure, match="missing.jsonl"):
        read_results([tmp_path / "missing.jsonl"])


def test_the_command_prints_the_summary_of_a_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    file = tmp_path / "results.jsonl"
    file.write_text(json.dumps(result(1, {"a": 100})))
    assert arena.main(["summary", str(file)]) == 0
    assert "1 match: 1 finished" in capsys.readouterr().out
    assert arena.main(["summary", "--json", str(file)]) == 0
    assert json.loads(capsys.readouterr().out)["groups"][0]["rows"][0]["score"] == 100
    assert arena.main(["summary", str(tmp_path / "none.jsonl")]) == 1
    assert "none.jsonl" in capsys.readouterr().err
