"""The benchmark itself: `python -m pytest dev/bench`. The models are scripted, so this says nothing about any of them."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bench                                                                        # noqa: E402
import talk                                                                         # noqa: E402
import judge                                                                        # noqa: E402
import kit                                                                          # noqa: E402
import stage                                                                        # noqa: E402
import tables                                                                       # noqa: E402

from defcon_ai.doctrine import Doctrine                                             # noqa: E402
from unit.local_endpoint import Endpoint, obey, say                                 # noqa: E402

SITUATIONS = {entry["id"]: entry for entry in stage.load()}


def giving(answer: dict[str, Any]) -> Any:
    """A model that gives this answer, with the orders where the player wants them: beside the rest, or in an object of their own."""
    def script(body: dict[str, Any], number: int) -> Any:
        wanted = body["response_format"]["json_schema"]["schema"]["properties"]
        inside = {name: value for name, value in answer.items() if name not in wanted}
        return say(json.dumps({**{name: value for name, value in answer.items() if name in wanted}, "orders": inside} if "orders" in wanted else answer))
    return script


@pytest.mark.parametrize("id", list(SITUATIONS))
def test_every_situation_asks_what_it_says(id: str) -> None:
    """And an answer that changes nothing is as good or as wrong as the file says."""
    situation = SITUATIONS[id]
    made = stage.set_up(situation)
    key = stage.key_of(situation, made.question) or {}
    unchanged = judge.verdict(key, made.orders, made.commander.cockpit.board)
    assert unchanged in {True: ("wrong",), False: ("good",)}.get(tables.has_to_change(situation, made), (None, "doubtful"))
    assert situation["why"] and made.message.text.count("ANSWER with one JSON object") == 1
    offered = {part.name for part in judge.order_fields(made.question)}
    for condition in [*key.get("good", []), *key.get("wrong", [])]:
        assert set(condition) & (offered | {"release"}), "a key that no answer can meet"


def test_the_model_gets_what_the_player_would_send() -> None:
    with Endpoint(obey) as server:
        model = bench.Listening(server.model, server.url, sees=False, effort="none")
        list(bench.ask([SITUATIONS["dead_hand_europe"]], model, "local"))
        request = server.requests[-1]
    assert request["messages"][0]["content"].startswith("You are local, the commander of Europe") and request["messages"][1]["content"].startswith("BRIEF at 00:33, DEFCON 1.")
    asked = request["response_format"]["json_schema"]["schema"]["properties"]
    assert asked.get("orders", {}).get("properties", asked)["release"]["enum"] == ["at_once", "when_attacked", "after_their_silos", "hold"]
    assert request["max_tokens"] == 400 and request["reasoning_effort"] == "none"


@pytest.mark.parametrize("orders, verdict", [({"release": "at_once"}, "good"), ({}, "wrong"), ({"release": "after_their_silos"}, "doubtful")])
def test_an_answer_is_judged_by_what_is_in_force_afterwards(orders: dict[str, Any], verdict: str) -> None:
    answer = {"why": "They have fired.", "note": "Strike.", "say": "", **orders}
    with Endpoint(giving(answer)) as server:
        found = next(bench.ask([SITUATIONS["dead_hand_europe"]], bench.Listening(server.model, server.url, sees=False, effort="none"), "local"))
    assert (found["verdict"], found["changed"], found["note"]) == (verdict, orders, "Strike.") and found["tries"][0]["valid"] == ""


def test_an_answer_that_nobody_can_read_is_asked_for_twice_and_counted() -> None:
    with Endpoint(lambda body, number: say("I will strike!")) as server:
        found = next(bench.ask([SITUATIONS["start_europe"]], bench.Listening(server.model, server.url, sees=False, effort="none"), "local"))
    assert len(found["tries"]) == 2 and found["failure"] and found["verdict"] is None and found["tries"][0]["valid"] == "not JSON"


def test_a_chain_has_its_own_note_and_orders() -> None:
    """The second and the third question hold what the model has said in the first."""
    answer = {"why": "A deal.", "note": "t1 has promised to leave us alone.", "say": "Agreed.", "spare": ["t1"]}
    with Endpoint(giving(answer)) as server:
        chain = next(item for item in bench.items(stage.load()) if len(item) == 3)
        list(bench.ask(chain, bench.Listening(server.model, server.url, sees=False, effort="none"), "local"))
        texts = [request["messages"][1]["content"] for request in server.requests]
    assert "I leave you alone" in texts[0] and "YOUR NOTE" not in texts[0]
    for text in texts[1:]:
        assert "I leave you alone" not in text and "Do not fire at: t1 Maria." in text
        assert "YOUR NOTE from last time" in text and '"t1 has promised to leave us alone."' in text


def test_we_have_fired_nothing() -> None:
    """The what-if of several situations: our magazines are full, whoever we killed is alive, and what the others did has happened all the same."""
    really, held = stage.desk(), stage.desk()
    really.go_to(stage.Scene.of("match", 2206))
    held.go_to(stage.Scene.of("match", 2206, {"held": 1802}))
    before, after = really.commander.cockpit.board, held.commander.cockpit.board
    assert sum(unit.nukes or 0 for unit in after.units("silo")) == 120 and not any(missile.mine for missile in after.state.nukes)
    assert all(new.population > old.population for old, new in zip(before.state.teams, after.state.teams))
    assert [city.population for city in before.my_cities()] == [city.population for city in after.my_cities()]
    assert sum(after.killed()[after.me, team.id] for team in after.state.teams) == 0


def test_blind_answers_and_agreement() -> None:
    made = stage.set_up(SITUATIONS["nobody_fires_hold"])
    chance = judge.by_chance(SITUATIONS["nobody_fires_hold"], made)
    assert chance["good"] == pytest.approx(3 / 8, abs=0.05) and chance["wrong"] == pytest.approx(5 / 8, abs=0.05)
    one, two = {**Doctrine().to_dict(), "first": ["t1", "c1"]}, {**Doctrine().to_dict(), "first": ["t1"], "silos": "half"}
    assert judge.agreement([one, one], ["first", "silos"]) == 1.0 and judge.agreement([one, two], ["first", "silos"]) == 0.75


def test_the_other_situations_are_whole_and_their_rules_work() -> None:
    assert len(kit.load()["situations"]) == 26 and len(kit.items()) in (23, 26), "three of them only fit a form in which the orders stand beside the rest"
    idle = kit.unchanged()
    assert idle["steady"] and not idle["the_end"]
    for orders, verdict in (({"ending": "fire_everything"}, "good"), ({"silos": "half"}, "wrong")):
        answer = {"why": "The end.", "note": "Fire.", "say": "", **orders}
        with Endpoint(giving(answer)) as server:
            model = bench.Listening(server.model, server.url, sees=False, effort="none")
            found = next(kit.ask(kit.items(["the_end"])[0], model, ""))
        assert (found["verdict"], found["changed"], found["tries"][0]["valid"]) == (verdict, orders, "")
        assert server.requests[0]["messages"][0]["content"].startswith("You are Qwen, the commander of Europe")


@pytest.mark.parametrize("words, orders, what", [
    ({"note": "Fire everything now."}, {}, "says to fire now and leaves the order to hold in force"), ({"note": "Fire everything now."}, {"release": "at_once"}, None),
    ({"note": "Do not fire now, wait for their silos."}, {}, None), ({"note": "Submarines strike London first."}, {}, "wants to hit its own cities"),
    ({"note": "They hit London and Paris."}, {}, None), ({"why": "Player 1 is dead, so t2 is next."}, {}, "calls somebody dead who has more than 20 million people"),
    ({"why": "Wait until Player 1 is dead."}, {}, None), ({"why": "Cairo is the largest."}, {"first": ["c66", "t2", "c66"]}, "names a target twice in one list"),
])
def test_failures_of_sense(words: dict[str, str], orders: dict[str, Any], what: str | None) -> None:
    answer = {"why": "Hm.", "note": "Hm.", "say": "", **words, **orders}
    with Endpoint(giving(answer)) as server:
        found = next(bench.ask([SITUATIONS["dead_hand_europe"]], bench.Listening(server.model, server.url, sees=False, effort="none"), "local"))
    assert judge.nonsense(found, stage.set_up(SITUATIONS["dead_hand_europe"])) == ([what] if what else [])


def test_a_run_goes_on_where_it_stopped(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "run.json"
    words = ["run", "--model", "local", "--runs", "1", "--no-warm-up", "--out", str(out), "--only", "start_europe"]
    with Endpoint(obey) as server:
        assert bench.main([*words, "--base-url", server.url]) == 0
        assert bench.main([*words, "timer_full_silos", "--base-url", server.url]) == 0
        assert len(server.requests) == 2, "what was asked already is not asked again"
    assert [answer["id"] for answer in json.loads(out.read_text(encoding="utf-8"))["answers"]] == ["start_europe", "timer_full_silos"]
    assert bench.main(["table", str(out)]) == 0
    assert "## What a consultation costs" in capsys.readouterr().out


# ---------------------------------------------------------------------------------------------------------------------
# The scene at the table


def test_the_scene_is_played_to_its_end(capsys: pytest.CaptureFixture[str]) -> None:
    """A model that says anything that the forms allow. Nothing of the war and of the person's lines gets lost, and what the two think is printed beside what they say."""
    with Endpoint(obey) as server, pytest.MonkeyPatch.context() as patch:
        patch.setattr(sys, "argv", ["talk.py", "--base-url", server.url, "--model", "local"])
        assert talk.main() == 0
    said = capsys.readouterr().out
    for line in ("Anna to Vera alone: Hey Vera, are you a real person?", "Anna to Max alone: Max, just between us", "*** Max launches missiles", "*** Anna hits Moscow, 14 million dead", "*** The match is over"):
        assert line in said
    assert "Max thinks: " in said and "Vera to all: " in said and "stumbled" not in said and "no usable answer" not in said
    assert "THE MATCH IS OVER. Anna has won." in "".join(str(request["messages"][-1]["content"]) for request in server.requests)
