"""The arena decides who plays when, and from where, before the first match begins."""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

import pytest

from defcon_ai import arena
from defcon_ai.arena import DEALS, Arena, Match, Pilot, Setup, schedule, seconds_until, spread_seconds
from defcon_ai.doctrine import Doctrine
from defcon_ai.models import TERRITORY_NAMES
from defcon_ai.tooling import ToolFailure

SIX = list(TERRITORY_NAMES)


# -- Pilots


def test_a_pilot_is_named_after_its_kind_and_settings() -> None:
    assert Pilot.parse("autopilot") == Pilot("autopilot", "autopilot")
    assert Pilot.parse("autopilot:fierceness=1,seed=7") == Pilot("autopilot:fierceness=1,seed=7", "autopilot", {"fierceness": 1.0, "seed": 7})


def test_a_pilot_can_have_a_name_and_another_version_of_the_code() -> None:
    assert Pilot.parse("old = autopilot:fierceness=0.2 @../a=b") == Pilot("old", "autopilot", {"fierceness": 0.2}, "../a=b")
    assert Pilot.parse(r"old=autopilot@C:\games\old").folder == r"C:\games\old"


def test_a_pilot_can_play_with_standing_orders(tmp_path: Path) -> None:
    orders = Pilot.parse("a=autopilot:release=when_attacked,first=t1+c31,seed=3").settings
    assert orders == {"seed": 3, "doctrine": Doctrine(release="when_attacked", first=["t1", "c31"]).to_dict()}
    file = tmp_path / "calm.json"
    file.write_text('{"release": "hold", "silos": "half"}')
    assert Pilot.parse(f"autopilot:doctrine={file},silos=all_out").settings["doctrine"] == Doctrine(release="hold", silos="all_out").to_dict()
    with pytest.raises(ToolFailure, match="release cannot be"):
        Pilot.parse("autopilot:release=never")


def test_a_pilot_can_be_any_program() -> None:
    pilot = Pilot.parse("claude=run:defcon-player --api {api} --fierceness=1")
    assert (pilot.name, pilot.kind, pilot.command) == ("claude", "run", "defcon-player --api {api} --fierceness=1")
    assert Pilot.parse(r"run:C:\tools\bot.exe --x").name == "bot.exe"


@pytest.mark.parametrize("text, hint", [("autopliot", "There is no pilot"), ("idle:fierceness=1", "has no setting"), ("autopilot:fierceness=wild", "not a number"),
                                        ("autopilot:mood=1", "Settings: fierceness, seed, habits, doctrine, release"), ("x=run:", "names no program")])
def test_mistakes_in_a_pilot_are_explained(text: str, hint: str) -> None:
    with pytest.raises(ToolFailure, match=hint):
        Pilot.parse(text)


# -- The schedule


def test_one_pilot_takes_the_territories_in_turn() -> None:
    plan = schedule(["a"], 30, SIX)
    assert [match.match for match in plan] == list(range(1, 31))
    assert Counter(match.seats[0][1] for match in plan) == dict.fromkeys(SIX, 5)
    assert len({match.deal for match in plan}) == 30


def test_two_pilots_swap_their_territories_on_the_same_deal() -> None:
    plan = schedule(["old", "new"], 30, SIX)
    for first, second in zip(plan[::2], plan[1::2]):
        assert first.deal == second.deal
        assert first.seats == [("old", first.seats[0][1]), ("new", first.seats[1][1])]
        assert second.seats == [("old", first.seats[1][1]), ("new", first.seats[0][1])]
    for name in ("old", "new"):                     # 15 pairs of territories, each played from both sides
        assert Counter(territory for match in plan for pilot, territory in match.seats if pilot == name) == dict.fromkeys(SIX, 5)


def test_two_pilots_see_all_territories_early() -> None:
    lands = {territory for match in schedule(["old", "new"], 6, SIX) for pilot, territory in match.seats if pilot == "new"}
    assert lands == set(SIX)


def test_three_pilots_take_every_seat_of_a_group() -> None:
    plan = schedule(["a", "b", "c"], 3, SIX)
    assert len({match.deal for match in plan}) == 1
    assert {pilot: {dict(match.seats)[pilot] for match in plan} for pilot in "abc"} == dict.fromkeys("abc", {land for _, land in plan[0].seats})


def test_apart_everybody_plays_the_same_matches() -> None:
    plan = schedule(["calm", "wild"], 24, SIX, apart=True)
    assert all(len(match.seats) == 1 for match in plan)
    calm, wild = ([(match.deal, match.seats[0][1]) for match in plan if match.seats[0][0] == name] for name in ("calm", "wild"))
    assert calm == wild and len(set(calm)) == 12


def test_the_number_of_matches_is_kept() -> None:
    assert len(schedule(["old", "new"], 7, SIX)) == 7


def test_too_many_pilots_for_the_territories() -> None:
    with pytest.raises(ToolFailure, match="need as many territories"):
        schedule(["a", "b", "c"], 6, ["europe", "russia"])


# -- Deals


def test_the_first_matches_begin_one_after_the_other_and_the_others_whenever() -> None:
    deals = spread_seconds(60, 250, 8)
    assert deals[:8] == [250, 251, 252, 253, 254, 255, 0, 1]
    assert len(set(deals)) == 60
    gaps = sorted(deals[8:])
    assert max(second - first for first, second in zip(gaps, gaps[1:])) <= 8        # Never long until one of them can begin


def test_deals_come_again_only_when_there_are_no_others() -> None:
    deals = spread_seconds(DEALS + 10, 0, 4)
    assert len(set(deals[:DEALS])) == DEALS
    assert spread_seconds(3, 5, 8) == [5, 6, 7]


def test_seconds_until_the_right_one_begins() -> None:
    assert seconds_until(12, 1000 * DEALS + 10.25) == pytest.approx(1.75)
    assert seconds_until(3, 1000 * DEALS + 10.25) == pytest.approx(DEALS - 7.25)
    assert seconds_until(10, 1000 * DEALS + 10.25) == pytest.approx(DEALS - 0.25)      # This second has begun already


# -- What an arena keeps, and going on later


@pytest.fixture
def package(tmp_path: Path) -> Path:
    """An older version of this package, in a worktree of the project."""
    folder = tmp_path / "older" / "tools" / "ai" / "src" / "defcon_ai"
    folder.mkdir(parents=True)
    for name in ("__init__.py", "autopilot.py", "arena.py"):
        (folder / name).write_text(f"# {name}\n")
    return tmp_path / "older"


def test_the_code_is_found_in_a_worktree(package: Path) -> None:
    assert arena.package_in(package) == package / "tools" / "ai" / "src"
    with pytest.raises(ToolFailure, match="no version of defcon_ai"):
        arena.package_in(package / "tools" / "ai" / "src" / "defcon_ai")


def test_the_copy_of_the_code_is_named_after_what_is_in_it(package: Path, tmp_path: Path) -> None:
    source, store = arena.package_in(package), tmp_path / "code"
    name = arena.keep_code(source, store)
    assert (store / name / "defcon_ai" / "autopilot.py").read_text() == "# autopilot.py\n"
    (source / "defcon_ai" / "arena.py").write_text("# The arena is not what plays\n")
    assert arena.keep_code(source, store) == name
    (source / "defcon_ai" / "autopilot.py").write_text("# Better\n")
    assert arena.keep_code(source, store) != name
    assert (store / name / "defcon_ai" / "autopilot.py").read_text() == "# autopilot.py\n"


def test_going_on_plays_what_is_left_with_the_same_code(package: Path, tmp_path: Path) -> None:
    out = tmp_path / "results.jsonl"
    matches = [Match(1, 10, [("old", "europe")]), Match(2, 11, [("old", "russia")]), Match(3, 12, [("old", "africa")])]
    first = Arena(Setup(ai=1, options={"VictoryTimer": 10}), [Pilot("old", "autopilot", {"fierceness": 1.0}, str(package))], out)
    first.prepare(matches)
    out.write_text(json.dumps({"match": 2, "teams": [], "pilots": []}) + "\n" + '{"match": 3, "tea')       # The last line was cut off
    second, left = Arena.resume(out, at_once=7)
    assert left == [matches[0], matches[2]]
    assert second.pilots == first.pilots and second.pilots["old"].code
    assert second.setup == first.setup and second.at_once == 7


def test_there_must_be_a_plan_to_go_on_with(tmp_path: Path) -> None:
    with pytest.raises(ToolFailure, match="no plan"):
        Arena.resume(tmp_path / "results.jsonl")


# -- Playing them


@pytest.fixture
def quick(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Arena:
    """An arena whose matches need no game: they last as many hundredths of a second as their number says, or until somebody stops them."""
    played = Arena(Setup(), [Pilot("a", "idle")], tmp_path / "results.jsonl", at_once=2)

    def play(match: Match) -> dict[str, object] | None:
        stopped = played.stopping.wait(match.match / 100)
        return None if stopped and match.match > 5 else {"match": match.match, "teams": [], "pilots": []}

    monkeypatch.setattr(played, "_play", play)
    monkeypatch.setattr(played, "_start_janitor", lambda: None)
    return played


def test_every_result_is_written_when_it_is_there(quick: Arena) -> None:
    results = list(quick.run([Match(number, number, []) for number in range(1, 6)]))
    assert sorted(result["match"] for result in results) == [1, 2, 3, 4, 5]
    assert arena.read_results([quick.out]) == results


def test_the_number_of_matches_at_once_can_be_changed_on_the_way(quick: Arena) -> None:
    assert quick._places() == 2
    quick.folder.mkdir()
    (quick.folder / "at_once").write_text("7\n")
    assert quick._places() == 7
    (quick.folder / "at_once").write_text("many")
    assert quick._places() == 2


def test_a_match_that_ends_while_the_arena_stops_still_counts(quick: Arena, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    def interrupt(*_: object) -> None:
        raise KeyboardInterrupt

    playing = quick.run([Match(1, 0, []), Match(5, 0, []), Match(500, 0, []), Match(501, 0, [])])
    assert next(playing)["match"] == 1
    monkeypatch.setattr(arena.concurrent.futures, "wait", interrupt)
    assert list(playing) == [] and quick.interrupted
    assert [result["match"] for result in arena.read_results([quick.out])] == [1, 5]
    assert "Stopping" in capsys.readouterr().err


# -- The command


def _begin(monkeypatch: pytest.MonkeyPatch, *words: str) -> tuple[Arena, list[Match]]:
    monkeypatch.setenv("DEFCON_HEADLESS", sys.executable)       # Any program will do, nothing is started
    return arena._begin(arena.build_parser().parse_args(["play", *words]))


def test_playing_like_before_repeats_territories_deals_and_conditions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def result(match: int, deal: int, territory: str) -> str:
        return json.dumps({"match": match, "deal": deal, "ai": 3, "options": {"CitiesPerTerritory": 10}, "speed": 10, "teams": [], "pilots": [{"territory": territory}]})

    before = tmp_path / "before.jsonl"
    before.write_text("\n".join([result(2, 9, "russia"), result(1, 200, "europe")]))        # In the order in which they ended
    played, matches = _begin(monkeypatch, "--like", str(before), "--out", str(tmp_path / "after.jsonl"))
    assert matches == [Match(1, 200, [("autopilot", "europe")]), Match(2, 9, [("autopilot", "russia")])]
    assert (played.setup.ai, played.setup.options, played.setup.speed) == (3, {"CitiesPerTerritory": 10}, 10)
    _, matches = _begin(monkeypatch, "--like", str(before), "--out", str(tmp_path / "both.jsonl"), "--apart", "--pilot", "a=idle", "--pilot", "b=autopilot")
    assert [match.seats for match in matches] == [[("a", "europe")], [("b", "europe")], [("a", "russia")], [("b", "russia")]]


def test_an_existing_file_is_not_touched(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    out = tmp_path / "results.jsonl"
    out.write_text("")
    with pytest.raises(ToolFailure, match="exists already"):
        _begin(monkeypatch, "--out", str(out))


@pytest.mark.parametrize("words, hint", [(["--ai", "6"], "2 to 6 players"), (["--ai", "0"], "2 to 6 players"), (["--pilot", "idle", "--pilot", "idle"], "Two pilots are called idle"),
                                         (["--territory", "atlantis"], "no territory"), (["--option", "VictoryTimer"], "NAME=VALUE")])
def test_mistakes_in_the_command_are_explained(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, words: list[str], hint: str) -> None:
    with pytest.raises(ToolFailure, match=hint):
        _begin(monkeypatch, "--out", str(tmp_path / "results.jsonl"), *words)


def test_nobody_can_slow_a_match_down_unless_the_options_say_so() -> None:
    assert Setup(speed=20).all_options()["SlowestSpeed"] == 4
    assert Setup(speed=5).all_options()["SlowestSpeed"] == 2
    assert Setup(options={"SlowestSpeed": 0}).all_options()["SlowestSpeed"] == 0


def test_a_busy_computer_gets_more_time_to_prepare_a_match(tmp_path: Path) -> None:
    """Whoever misses the second of his deal waits four minutes for the next one."""
    arena = Arena(Setup(), [], tmp_path / "x.jsonl")
    match = Match(1, 100, [("me", "europe")])
    arena._slowness = 0.5
    usual = arena._preparation(match)
    arena._slowness = 4.0
    assert arena._preparation(match) == pytest.approx(5.2 * usual), "as long as the last one took, and a little more"


def test_a_deal_that_somebody_has_begun_is_finished_first(tmp_path: Path) -> None:
    """Otherwise the first pilot of every deal plays early, and the last one late, when the computer has more or less to do."""
    arena = Arena(Setup(), [], tmp_path / "x.jsonl")
    arena._slowness = 0.0
    soon, begun, later = Match(1, 40, [("old", "europe")]), Match(4, 130, [("new", "russia")]), Match(5, 200, [("new", "africa")])
    waiting = [soon, begun, later]
    assert arena._next(waiting, 0.0) == soon
    arena._begun = [Match(3, 130, [("old", "russia")])]
    assert arena._next(waiting, 0.0) == begun, "90 seconds later, but then both have played it"
    arena._begun = [Match(3, 200, [("old", "africa")])]
    assert arena._next(waiting, 0.0) == soon, "160 seconds are too long"
    arena._begun = [Match(3, 130, [("old", "europe")])]
    assert arena._next(waiting, 0.0) == soon, "the same second from another territory is another deal"
