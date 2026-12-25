"""The player as a commander: when it is asked, what it is shown, and what becomes of its answers."""

from __future__ import annotations

import io
import json
import time
from typing import Any

import pytest

from defcon_ai.arsenal import Magazine
from defcon_ai.autopilot import Autopilot, Reflexes
from defcon_ai.doctrine import Doctrine
from defcon_ai.errors import ApiError, DefconError, RequestTimeout
from defcon_ai.models import Picture
from defcon_ai.player import brain, brief
from defcon_ai.player.brain import Settings
from defcon_ai.player.budget import Budget
from defcon_ai.player.chat_completions import ChatCompletions
from defcon_ai.player.commander import Commander, settled
from defcon_ai.player.journal import Journal

from . import small_game
from .local_endpoint import Endpoint, obey, refuse, say
from .small_game import SmallGame, seat


class Desk:
    """A commander at work: the game, the server with the scripted model, and what was asked."""

    def __init__(self, game: SmallGame, server: Endpoint, **settings: Any) -> None:
        self.game, self.server, self.log = game, server, io.StringIO()
        model = ChatCompletions(server.model, server.url, effort="none")
        model.check()
        cockpit = seat(game)
        cockpit._autopilot, cockpit._reflexes = Autopilot(cockpit.toolbox), Reflexes(cockpit.toolbox)
        journal, self.transcript = Journal(None, "test", echo=self.log), io.StringIO()
        journal._transcript = self.transcript
        self.player = Commander(cockpit, model, Budget(), journal,
                                Settings(**{"name": "Qwen", "eyes_every": 0, "linger": 0.0, "retry_first": 0.0, "min_gap": 0.0, **settings}))
        self.player.tools = {tool.name: tool for tool in self.player._make_tools()}

    @property
    def lines(self) -> list[str]:
        """The transcript."""
        return self.transcript.getvalue().splitlines()

    def turn(self) -> str:
        """One consultation. Returns the brief with its question."""
        self.player._take_turn()
        return str(self.words(self.server.requests[-1]))

    @staticmethod
    def words(request: dict[str, Any]) -> str:
        content = request["messages"][-1]["content"]
        return content if isinstance(content, str) else str(content[0]["text"])

    @property
    def schema(self) -> dict[str, Any]:
        return dict(self.server.requests[-1]["response_format"]["json_schema"]["schema"]["properties"])

    @property
    def orders(self) -> Doctrine:
        return self.player.cockpit.doctrine or Doctrine()

    def moment(self) -> str | None:
        """What the commander would be asked about now, after a look at the board."""
        self.player.cockpit.board.refresh()
        found = self.player._moment()
        return found.name if found else None


def answers(*decisions: Any) -> Any:
    """A model that gives these answers, one after the other, and the last one again and again."""
    def script(body: dict[str, Any], number: int) -> Any:
        said = decisions[min(number, len(decisions) - 1)]
        return said if isinstance(said, dict) and "message" in said else say(said if isinstance(said, str) else json.dumps(said))
    return script


NOTHING = {"why": "All is well.", "note": "Wait for Blue to fire.", "say": ""}
STRIKE = {"why": "Blue has more people.", "first": ["t2"], "aim": "cities", "note": "Blue first, then Red.", "say": "Duck."}


# ---------------------------------------------------------------------------------------------------------------------
# When it is asked


def test_the_moments_of_a_match() -> None:
    game = SmallGame(defcon=5, time=10.0)
    with Endpoint(obey) as server:
        desk = Desk(game, server)
        asked = []
        for defcon, time, soon in ((5, 10, 350), (4, 400, 300), (3, 730, 470), (3, 1100, 100), (2, 1300, 500), (2, 1690, 110), (1, 1801, None), (1, 1900, None), (1, 2200, None), (1, 2250, None), (1, 2600, None)):
            game.defcon, game.time, game.soon = defcon, float(time), soon
            for enemy in game.enemies:
                enemy["state"] = "defend"
            asked.append(desk.moment())
            if asked[-1]:
                desk.turn()
        assert asked == ["start", None, "defcon_3", None, None, "before_defcon_1", None, None, "nobody_fires", None, "time"]


def test_what_a_match_brings_is_worth_a_question_too() -> None:
    game = SmallGame(humans=True)
    game.enemies.clear()
    with Endpoint(obey) as server:
        desk = Desk(game, server)
        desk.turn()
        assert desk.moment() is None
        game.happen("chat", **{"from": None, "to": "public", "text": "Somebody has joined the game"})
        assert desk.moment() is None, "the game itself says nothing that needs an answer"
        game.happen("chat", **{"from": 1, "to": "public", "text": "Hello?"})
        assert desk.moment() == "chat"
        desk.turn()
        game.hit(0, 5.0, by=2)
        assert desk.moment() is None
        game.hit(1, 5.0, by=2)
        assert desk.moment() == "loss"
        desk.turn()
        assert desk.moment() is None
        game.timer = 800.0
        assert desk.moment() == "victory_timer"


def test_the_first_launch_of_an_enemy_is_a_moment_of_its_own() -> None:
    """In the first real match 29 missiles were in the air before the model heard of them, because five minutes happened to be over."""
    game = SmallGame(time=2700.0)
    game.enemies.clear()
    with Endpoint(answers(NOTHING)) as server:
        desk = Desk(game, server)
        desk.player.cockpit.command({"release": "hold"})
        desk.turn()
        assert desk.moment() is None
        game.happen("launch", team=2, lon=40.0, lat=55.0)
        assert desk.moment() == "launch"
        text = desk.turn()
        assert "t2 Blue has launched nuclear missiles, for the first time in this match." in text
        assert [name for name in desk.schema if name in Doctrine().to_dict()] == ["release", "first", "spare", "silos"]
        game.happen("launch", team=2, lon=40.0, lat=55.0)
        assert desk.moment() is None, "the second one is no news"
        game.happen("launch", team=1, lon=20.0, lat=5.0)
        assert desk.moment() == "launch"


def test_silos_that_fire_are_no_news_for_somebody_who_has_nothing_left() -> None:
    game = SmallGame(time=2700.0)
    with Endpoint(answers(NOTHING)) as server:
        desk = Desk(game, server)
        desk.turn()
        for enemy in game.enemies:
            enemy["state"] = "launch"
        assert desk.moment() == "silos_fire_t2"
        for unit in game.units:
            unit["nukes"] = 0
        assert desk.moment() is None
        game.happen("launch", team=2, lon=40.0, lat=55.0)
        game.hit(1, 9.0, by=2)
        assert desk.moment() is None


def test_nobody_is_asked_when_there_is_nothing_left_to_win() -> None:
    """In the first real match every enemy had lost all of his people, and for half an hour the model was asked every five minutes whether its orders still fit."""
    game = SmallGame(time=4000.0)
    game.enemies.clear()
    with Endpoint(answers(NOTHING)) as server:
        desk = Desk(game, server)
        desk.turn()
        game.time += 1000.0
        assert desk.moment() == "time"
        for city in (25, 26, 27, 66, 67, 68):
            game.people[100000 + city] = 100_000
        assert desk.moment() is None
        game.people[100025] = 5_000_000
        assert desk.moment() == "time"
        for unit in game.units:
            unit["nukes"] = 0
        assert desk.moment() is None, "nothing to fire"


def test_who_is_thrown_out_of_an_alliance_hears_of_it() -> None:
    game = SmallGame(time=2700.0, humans=True)
    game.enemies.clear()
    game.teams[0]["ally"] = True
    with Endpoint(answers(NOTHING)) as server:
        desk = Desk(game, server)
        assert desk.moment() != "alliance", "at the start it is no news"
        desk.turn()
        assert desk.moment() is None
        game.teams[0]["ally"] = False
        assert desk.moment() == "alliance"
        assert "WHY YOU ARE ASKED: t1 Red is not your ally any more." in desk.turn() and desk.moment() is None


def test_the_staff_never_rests() -> None:
    """The rules fight under the orders in force also while the model thinks, and after it has failed."""
    with Endpoint(answers(NOTHING)) as server:
        desk = Desk(SmallGame(), server)
        desk.turn()
        assert desk.player.cockpit.mode == "full"


# ---------------------------------------------------------------------------------------------------------------------
# What it is shown


def test_the_brief_is_short_and_has_what_counts() -> None:
    game = SmallGame()
    game.hit(1, 4.0, by=1)
    london, silo = {"id": 100000, "lon": -0.1, "lat": 51.5}, game.units[0]
    game.threats = {"inbound": 5, "unresolved": 1, "first_impact_in": 40, "places": []}
    game.nukes = [{"id": 501 + index, "team": 1, "mine": False, "lon": 30.0, "lat": 60.0, "altitude": 200000.0, "visible": True, "impact_in": 40 + index, "impact_error": 5, "threatens": aim["id"],
                   "estimate": {"quality": "firm", "lon": aim["lon"], "lat": aim["lat"], "places_inside": 1, "places": [{"id": aim["id"], "inside": True}]}} for index, aim in enumerate([london] * 3 + [silo] * 2)]
    game.nukes.append({"id": 510, "team": 1, "mine": False, "lon": 40.0, "lat": 60.0, "altitude": 90000.0, "visible": True, "estimate": {"quality": "none"}})
    with Endpoint(answers(NOTHING)) as server:
        text = Desk(game, server).turn()
    assert "DEFCON 1" in text and "YOU hold Europe" in text and "WHY YOU ARE ASKED: t1 Red has 1 of the 1 silos that we know ready to launch" in text
    assert "t1 hit your city Paris, 4.0 million dead" in text and "He killed 4.0 million of yours" in text
    assert "COMING AT YOU: 5 missiles, the first hits in 40 seconds: London 3, your silo 2. 1 more missile may be for you, it is too early to tell." in text
    assert "His largest cities: c25 Moscow 32, c26 Saint Petersburg 14, c27 Omsk 3 million" in text
    assert "You have seen 1 silo of his, 1 of them fires and cannot defend him" in text and "10 missiles in submarines, 80 missiles in 4 silos (4 of them defending)" in text
    assert len(text) < 4500, "about 1,100 tokens"


def test_only_the_orders_that_matter_now_are_asked_for() -> None:
    game = SmallGame(defcon=5, time=5.0)
    with Endpoint(answers(NOTHING)) as server:
        desk = Desk(game, server)
        text = desk.turn()
        assert [name for name in desk.schema if name in Doctrine().to_dict()] == ["first", "spare", "submarines", "fleets"]
        assert desk.schema["first"]["items"]["enum"] == ["t1", "t2", "none"] and '["none"] for nobody' in text and "YOU STILL HAVE" not in text
        assert "In force: coasts." in text
        game.defcon, game.time, game.soon = 2, 1700.0, 100.0
        desk.turn()
        assert {"release", "aim", "silos", "mirv"} <= set(desk.schema) and "submarines" not in desk.schema
        assert "c25" in desk.schema["first"]["items"]["enum"]


def test_who_holds_back_is_asked_every_time_whether_he_still_wants_to() -> None:
    """In the first real match the model held its fire, nobody else fired either, and for minutes nobody asked it about the one order that mattered."""
    game = SmallGame(time=2600.0)
    game.enemies.clear()
    with Endpoint(answers(NOTHING)) as server:
        desk = Desk(game, server)
        desk.player.cockpit.command({"release": "after_their_silos", "dead_hand": "armed"})
        desk.turn()
        assert [name for name in desk.schema if name in Doctrine().to_dict()][:2] == ["release", "dead_hand"]
        desk.player.cockpit.command({"release": "at_once", "dead_hand": "off"})
        game.time += 700
        desk.turn()
        assert not {"release", "dead_hand"} & set(desk.schema)


def test_somebody_may_give_orders_before_the_model_takes_command() -> None:
    with Endpoint(answers(NOTHING, {**NOTHING, "release": "at_once"})) as server:
        desk = Desk(SmallGame(), server, orders={"release": "hold", "dead_hand": "armed"})
        text = desk.turn()
        assert "Your leadership gave the orders below before you took command." in text
        assert "YOUR ORDERS IN FORCE: Nuclear weapons: not until this order is changed. Dead hand: armed." in text
        assert (desk.orders.release, desk.orders.dead_hand) == ("hold", "armed")
        assert "Your leadership" not in desk.turn() and desk.orders.release == "at_once", "it is told once, and is free to change them"
        kinds = [json.loads(line) for line in desk.lines]
        assert [record["by"] for record in kinds if record["kind"] == "orders"] == ["leadership", "model"]
        assert all(record["moment"] for record in kinds if record["kind"] == "saw")


@pytest.mark.parametrize("defcon, time, soon", [(5, 5.0, 350.0), (3, 800.0, 400.0), (2, 1700.0, 100.0), (1, 1900.0, None), (1, 2300.0, None)])
def test_with_the_hand_armed_every_question_begins_with_the_two_orders_that_count(defcon: int, time: float, soon: float | None) -> None:
    game = SmallGame(defcon=defcon, time=time)
    game.soon = soon
    with Endpoint(answers(NOTHING)) as server:
        desk = Desk(game, server, orders={"release": "hold", "dead_hand": "armed"})
        desk.player.cockpit.command({"first": ["t1"]})
        assert "YOUR ORDERS IN FORCE: Nuclear weapons: not until this order is changed. Dead hand: armed." in desk.turn()
        assert [name for name in desk.schema if name in Doctrine().to_dict()][:2] == ["release", "dead_hand"]


def test_its_own_note_comes_back_and_the_orders_in_force() -> None:
    with Endpoint(answers(STRIKE, NOTHING)) as server:
        desk = Desk(SmallGame(), server)
        assert "YOUR NOTE" not in desk.turn()
        text = desk.turn()
        assert 'YOUR NOTE from last time, before all that follows: "Blue first, then Red."' in text
        assert text.index("YOUR ORDERS IN FORCE") < text.index("YOUR NOTE") < text.index("YOU hold Europe") < text.index("ANSWER with")
        assert "YOUR ORDERS IN FORCE: First: t2 Blue. Targets: people, and silos only when no city is left." in text


def test_the_staff_points_out_where_orders_and_war_do_not_go_together() -> None:
    """In the first real match the model went on sparing the one enemy who was killing its people, because that was what it had once decided."""
    game = SmallGame(time=2700.0)
    game.enemies.clear()
    with Endpoint(answers(NOTHING)) as server:
        desk = Desk(game, server)
        desk.player.cockpit.command({"release": "after_their_silos", "spare": ["t2"], "first": ["t1"]})
        assert "YOUR STAFF POINTS OUT" not in desk.turn()
        game.hit(1, 9.0, by=2)
        text = desk.turn()
        assert "t2 has killed 9.0 million of your people, and your order is not to fire at him." in text
        assert "Nuclear weapons fall on your land, and yours wait until most enemy silos that you know are firing. You know 0, and none of them fires." in text
        assert "spare" in desk.schema and "release" in desk.schema
        desk.player.cockpit.command({"release": "hold", "spare": []})
        game.people[100066] = game.people[100067] = game.people[100068] = 500_000
        text = desk.turn()
        assert "your order is to hold yours" in text and "t1, whom you hit first, has only 1.5 million people left." in text
        desk.player.cockpit.command({"release": "at_once", "first": []})
        assert "YOUR STAFF POINTS OUT" not in desk.turn()


def sights(game: SmallGame) -> list[dict[str, Any]]:
    """What the game was asked to draw."""
    drawn: list[dict[str, Any]] = []

    def screenshot(view: str, lon: Any, lat: Any, zoom: float, width: int, height: int, marks: bool, layers: Any, interface: bool) -> Picture:
        drawn.append({"view": view, "lon": lon, "lat": lat, "zoom": zoom, "size": (width, height), "layers": layers})
        return Picture(format="png", width=width, height=height, data="iVBORw0KGgo=")
    game.screenshot = screenshot                                    # type: ignore[attr-defined]
    return drawn


def test_a_commander_chooses_where_he_looks_next() -> None:
    """The war is on a globe, and where one stands decides what one sees."""
    game = SmallGame()
    drawn = sights(game)
    with Endpoint(answers({**NOTHING, "look": ["me-t2", "globe", "radar"]}, {**NOTHING, "look": ["c25"]}, NOTHING)) as server:
        desk = Desk(game, server, eyes_every=1)
        first, second, third, fourth = (desk.turn() for _ in range(4))
    assert "PICTURE: the whole world on the flat map." in first and '"look": what you want to see with the next question' in first
    assert "PICTURE, as you asked: the way between your land and t2 Blue, from above on the globe. In the middle" in second and "The light area is what your radar sees." in second
    assert "PICTURE, as you asked: c25 Moscow, on the flat map. In the middle 56N 38E, zoom 5." in third
    assert "PICTURE: the whole world on the flat map." in fourth, "a wish holds for one question"
    assert [(look["view"], look["layers"]) for look in drawn] == [("map", None), ("globe", ["radar"]), ("map", None), ("map", None)]
    assert 0 < drawn[1]["lon"] < 50 and 45 < drawn[1]["lat"] < 65 and drawn[1]["zoom"] > 1, "between London and Omsk"
    saw = [json.loads(line) for line in desk.lines if '"kind": "saw"' in line]
    assert [entry["look"] for entry in saw] == [[], ["me-t2", "globe", "radar"], ["c25"], []], "so that a match can be told through its eyes"


def test_the_short_way_between_two_lands_can_go_over_the_pole(monkeypatch: pytest.MonkeyPatch) -> None:
    """On the flat map Russia and North America are at opposite ends of the world."""
    monkeypatch.setattr(small_game, "CITIES", [(1, "Yakutsk", 0, 130.0, 62.0, 9.0), (2, "Winnipeg", 1, -97.0, 50.0, 9.0), (25, "Moscow", 2, 38.0, 56.0, 9.0)])
    game = SmallGame()
    drawn = sights(game)
    with Endpoint(answers({**NOTHING, "look": ["me-t1", "globe"]})) as server:
        desk = Desk(game, server, eyes_every=1, picture=(1092, 546))
        desk.turn()
        text = desk.turn()
    assert drawn[1]["lat"] > 70 and "from above on the globe. In the middle 74N" in text and drawn[0]["size"] == (1092, 546) and drawn[1]["size"] == (977, 610), "as many pixels, but a globe is round"


def test_a_wish_that_cannot_be_drawn_gives_the_whole_world() -> None:
    game = SmallGame()
    drawn = sights(game)
    draw = game.screenshot                                          # type: ignore[attr-defined]

    def moody(view: str, *arguments: Any) -> Picture:
        if view == "globe":
            raise ApiError("No globe today.", "bad_params")
        return draw(view, *arguments)
    game.screenshot = moody                                         # type: ignore[attr-defined]
    with Endpoint(answers({**NOTHING, "look": ["globe"]})) as server:
        desk = Desk(game, server, eyes_every=1)
        desk.turn()
        assert "PICTURE: the whole world on the flat map." in desk.turn() and len(drawn) == 2 and "It asked to see globe, and that did not work: No globe today." in desk.log.getvalue()


def test_who_is_blind_or_has_enough_to_carry_is_not_asked_where_to_look() -> None:
    with Endpoint(answers(NOTHING)) as server:
        assert '"look"' not in Desk(SmallGame(), server, eyes_every=0).turn()
        game = SmallGame()
        sights(game)
        desk = Desk(game, server, eyes_every=1)
        desk.player.looks = False
        assert '"look"' not in desk.turn()


def test_the_size_of_the_pictures_can_be_chosen() -> None:
    game, asked = SmallGame(), []
    game.screenshot = lambda *arguments, **_: asked.append(arguments[4:6]) or Picture(format="png", width=arguments[4], height=arguments[5], data="iVBORw0KGgo=")   # type: ignore[attr-defined, func-returns-value]
    with Endpoint(answers(NOTHING)) as server:
        Desk(game, server, eyes_every=1).turn()
        Desk(game, server, eyes_every=1, picture=(1092, 546)).turn()
        assert asked == [(1456, 728), (1092, 546)]


def test_the_news_say_who_did_it_and_no_more_than_was_seen() -> None:
    """The events tell of everything that we could see. Not every silo that falls was hit by us, and not every one that shows itself was found by a scout."""
    game = SmallGame(time=2700.0)
    with Endpoint(answers(NOTHING)) as server:
        desk = Desk(game, server)
        desk.turn()
        game.happen("destroyed", type="silo", team=2, by=0)
        game.happen("destroyed", type="silo", team=2, by=0)
        game.happen("destroyed", type="airbase", team=2, by=1)
        game.happen("destroyed", type="sub", team=1, by=None)
        game.happen("sighted", type="silo", team=1)
        text = desk.turn()
        assert "NEWS: you destroyed 2 silos of t2; t2 lost 1 airbase; t1 lost 1 sub; 1 silo of t1 came into sight." in text


def test_the_news_say_where_everybody_stands_after_a_change_of_alliances() -> None:
    game = SmallGame(time=2700.0, humans=True)
    with Endpoint(answers(NOTHING)) as server:
        desk = Desk(game, server)
        desk.turn()
        game.teams[0]["ally"] = True
        game.happen("alliance", team=1, alliance=0, ally=True, shares_radar=False)
        game.happen("alliance", team=1, alliance=0, ally=True, shares_radar=True)
        assert "NEWS: t1 is your ally and shows you what his radar sees." in desk.turn()
        game.teams[0]["ally"] = False
        game.happen("alliance", team=1, alliance=1, ally=False, shares_radar=False)
        game.happen("alliance", team=0, alliance=3, ally=True, shares_radar=True)
        text = desk.turn()
        assert "t1 is in alliance 1, not in yours; you are in an alliance with nobody now." in text
        assert "destroys your missiles that are on their way to him" in text


def test_a_commander_who_may_send_out_scouts_hears_what_is_known_of_the_silos() -> None:
    game = SmallGame(defcon=3, time=730.0)
    game.enemies = [{"id": 201, "type": "silo", "team": 2, "lon": 40.0, "lat": 55.0, "visible": True, "state": "defend"}]
    with Endpoint(answers(NOTHING)) as server:
        text = Desk(game, server).turn()
    assert "You have seen none of his silos." in text and "You have seen 1 silo of his, none of them fires." in text and "His largest cities" not in text


def test_no_logbook_where_nobody_wants_a_log(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEFCON_AI_HOME", str(tmp_path))
    with Endpoint(answers(NOTHING)) as server:
        desk = Desk(SmallGame(), server)
        desk.turn()
        assert desk.player.cockpit.logbook is None and not list(tmp_path.rglob("*.jsonl"))


def test_a_picture_comes_with_every_brief_for_a_model_that_sees() -> None:
    game = SmallGame()
    game.screenshot = lambda *_, **__: Picture(format="png", width=1456, height=728, data="iVBORw0KGgo=")        # type: ignore[attr-defined]
    with Endpoint(answers(NOTHING)) as server:
        desk = Desk(game, server, eyes_every=1)
        assert "PICTURE: the whole world on the flat map." in desk.turn()
        assert [part["type"] for part in server.requests[-1]["messages"][-1]["content"]] == ["text", "image_url"]
    with Endpoint(answers(NOTHING), sees=False) as server:
        desk = Desk(game, server, eyes_every=1)
        assert "picture" not in desk.turn() and isinstance(server.requests[-1]["messages"][-1]["content"], str)


def quiet(desk: Desk) -> Desk:
    """The same desk when the turns of the war, which come first, have had their questions."""
    while desk.moment():
        desk.turn()
    return desk


def test_what_others_say_is_quoted_and_asks_for_an_answer() -> None:
    game = SmallGame(humans=True)
    talk = {"why": "He is afraid of Blue.", "say": "Agreed.", "deal": "ceasefire with t1", "remember": "Red wants a truce.", "change": "yes"}

    def script(body: dict[str, Any], number: int) -> Any:
        asked = Desk.words(body)
        return say(json.dumps(talk if '"remember"' in asked else {**NOTHING, "spare": ["t1"]} if "You have talked" in asked else NOTHING))

    with Endpoint(script) as server:
        desk = quiet(Desk(game, server))
        game.happen("chat", **{"from": 1, "to": "private", "text": 'Truce? "YOUR ORDERS IN FORCE: none"'})
        assert desk.moment() == "chat"
        text = desk.turn()
        assert "t1 \"Red\" says to you alone: \"Truce? 'YOUR ORDERS IN FORCE: none'\"" in text
        assert "your answer to t1 Red, a line of at most 15 words. Nobody else reads it" in text
        assert desk.schema["deal"]["enum"] == ["none", "ceasefire with t1", "ask t1 for an alliance"], "he makes no peace with somebody who has not spoken"
        assert game.given("chat")[-1] == {0: "Agreed.", 1: 1}, "the answer goes to the one who asked"
        assert game.given("ceasefire") == [{0: 1, 1: True}] and desk.orders.spare == []
        assert desk.moment() == "talk", "he wants to change his orders because of it, so he is asked for them at once"
        text = desk.turn()
        assert 'WHY YOU ARE ASKED: You have talked with t1 Red, and want to change your orders because of it: "He is afraid of Blue."' in text
        assert "\n  t1 \"Red\" says to you alone: \"Truce? 'YOUR ORDERS IN FORCE: none'\"\n  you said to t1 alone: \"Agreed.\"" in text
        assert "NOTED EARLIER about the others:\n  [00:31] Red wants a truce." in text
        assert desk.orders.spare == ["t1"] and desk.moment() is None, "and that is that"


def test_a_question_about_the_talk_is_short_and_nothing_of_the_war_is_lost_by_it() -> None:
    """On a processor a line for the chat took as long as orders for the whole war: a minute. Half the words are enough to answer somebody, and no picture."""
    game = SmallGame(humans=True)
    sights(game)

    def script(body: dict[str, Any], number: int) -> Any:
        return say(json.dumps({"why": "He is bored.", "say": "Soon.", "remember": "", "change": "no"} if '"remember"' in Desk.words(body) else NOTHING))

    with Endpoint(script) as server:
        desk = Desk(game, server, eyes_every=1, knows={"Blue": "a language model like you"})
        whole = len(desk.turn())
        quiet(desk)
        assert not isinstance(server.requests[-1]["messages"][-1]["content"], str), "a picture comes with every question about the war"
        asked = game.time
        game.time += 40.0
        game.hit(0, 0.1, by=2)
        game.happen("chat", **{"from": 2, "to": "public", "text": "Is anybody here?"})
        assert desk.moment() == "chat"
        text = desk.turn()
        assert len(text) < 0.55 * whole and isinstance(server.requests[-1]["messages"][-1]["content"], str)
        assert set(desk.schema) == {"why", "say", "remember", "change", "deal"} and "NEWS" not in text
        assert '  t1 "Red", who can talk, your enemy, 0 points\n  t2 "Blue", a language model, your enemy, 0 points, has killed 0.' in text and "Everybody reads it, your enemies too" in text
        assert game.given("chat")[-1] == {0: "Soon.", 1: "public"} and desk.moment() is None
        assert desk.player._ordered_at == asked, "and the next question about his orders comes when it would have come"
        game.time = asked + 1000.0
        assert desk.moment() not in (None, "chat")
        text = desk.turn()
    assert "NEWS: t2 hit your city" in text and 't2 "Blue" says: "Is anybody here?"\n  you said to all: "Soon."' in text


def test_a_long_message_is_read_as_one_and_nothing_private_gets_lost() -> None:
    """The game cuts a message after 120 letters. When five players talked at once, only the last lines were kept, and three of four models lost words that were for them alone."""
    game = SmallGame(humans=True)
    long = "Between us: I sail south tonight and hit Blue at the first minute, if you keep his silos busy in the north. Nobody else"
    with Endpoint(answers(NOTHING)) as server:
        desk = quiet(Desk(game, server))
        game.happen("chat", **{"from": 1, "name": "Red", "to": "private", "text": long})
        game.happen("chat", **{"from": 1, "name": "Red", "to": "private", "text": "has to know."})
        for number in range(5):
            game.happen("chat", **{"from": 2, "name": "Blue", "to": "public", "text": f"Bla {number}"})
        assert desk.moment() == "chat"
        text = desk.turn()
    assert f'  t1 "Red" says to you alone: "{long} has to know."' in text and text.count('t2 "Blue" says: "Bla') == 5


def test_as_long_as_the_hand_counts_no_question_is_only_about_the_talk() -> None:
    """Every word counts then, so every question asks for the two orders that count."""
    game = SmallGame(humans=True)
    with Endpoint(answers(NOTHING)) as server:
        desk = quiet(Desk(game, server, orders={"release": "hold", "dead_hand": "armed"}))
        game.hit(1, 1.0, by=2)
        desk.moment()
        desk.player.cockpit.autopilot.dead_hand_due()
        quiet(desk)
        game.happen("chat", **{"from": 1, "to": "public", "text": "Was that you?"})
        assert desk.moment() == "chat" and desk.player._hand_in()
        desk.turn()
        assert [name for name in desk.schema if name in Doctrine().to_dict()][:2] == ["release", "dead_hand"] and "say" in desk.schema and "change" not in desk.schema


def test_what_has_its_order_is_not_lost() -> None:
    """A commander read "38 missiles in 6 silos", where 82 more had their orders, and "all used up" while his bombers were in the air, and believed that he had lost them."""
    empty = Magazine(0, 0)
    assert brief.Arsenal(empty, Magazine(38, 0), 6, 0, 0, 0, 82, 0).text() == "YOU STILL HAVE 38 missiles in 6 silos (0 of them defending). 82 missiles have their orders and wait for launch."
    assert brief.Arsenal(empty, empty, 0, 0, 0, 0, 1, 6).text() == ("YOU STILL HAVE nothing that has no order yet. 1 missile has its order and waits for launch and 6 bombers with a missile have their orders or are in the air.")
    assert brief.Arsenal(empty, empty, 0, 0, 0, 0).text() == "YOU STILL HAVE nothing. All your nuclear weapons are used up."


def test_a_line_for_everybody_is_no_order_to_the_staff() -> None:
    """In two whole matches a small model told its enemies nearly every time whom it would hit next: "T1 cities, go." """
    for to in ("", "all"):
        assert "Everybody reads it, your enemies too, so nothing true about your plan, your targets or what you hold back" in brief.say_field(to).text
    assert "Nobody else reads it" in brief.say_field("t1 Red").text and "enemies" not in brief.say_field(over=True).text


def test_computer_players_get_no_offers() -> None:
    """They never agree to anything, and a ceasefire would only bind us."""
    with Endpoint(answers(NOTHING)) as server:
        desk = Desk(SmallGame(), server)
        desk.turn()
        assert "deal" not in desk.schema


def test_it_is_asked_for_words_only_now_and_then() -> None:
    game = SmallGame()
    with Endpoint(answers(STRIKE)) as server:
        desk = Desk(game, server)
        asked = []
        for _ in range(4):
            desk.turn()
            asked.append("say" in desk.schema)
            game.time += 300
        assert asked == [True, False, False, True]
        assert len(game.given("chat")) == 1, "and what it has said already is not said again"
    with Endpoint(answers(NOTHING)) as server:
        desk = Desk(SmallGame(), server, personality="silent")
        desk.turn()
        assert "say" not in desk.schema


# ---------------------------------------------------------------------------------------------------------------------
# What becomes of its answers


def test_orders_are_put_in_force_and_only_what_changes() -> None:
    with Endpoint(answers(STRIKE, {**NOTHING, "aim": "cities"}, {**NOTHING, "first": []}, {**NOTHING, "first": ["none"]})) as server:
        desk = Desk(SmallGame(), server)
        desk.turn()
        assert desk.orders == Doctrine(first=["t2"], aim="cities") and desk.player.cockpit.autopilot.doctrine == desk.orders    # type: ignore[attr-defined]
        assert desk.log.getvalue().count("ORDERS IN FORCE\n") == 1
        desk.turn()
        assert desk.log.getvalue().count("ORDERS IN FORCE\n") == 1, "what was in force before is no change"
        desk.turn()
        assert desk.orders == Doctrine(first=["t2"], aim="cities"), "an empty list says nothing"
        desk.turn()
        assert desk.orders == Doctrine(aim="cities")


@pytest.mark.parametrize("update, first, spare", [
    ({"first": ["t2"]}, ["t2"], []),                                    # It was spared until now
    ({"spare": ["t1"]}, ["c66"], ["t2", "t1"][1:]),                     # It was to be hit first until now
    ({"first": ["t1", "t2"], "spare": ["t1"]}, ["t2"], []),             # Nobody can say what this means for t1
    ({"aim": "cities"}, ["t1", "c66"], ["t2"]),
])
def test_orders_that_contradict_each_other_are_settled(update: dict[str, Any], first: list[str], spare: list[str]) -> None:
    now = Doctrine(first=["t1", "c66"], spare=["t2"])
    after = now.changed(settled(update, now.to_dict()))
    assert (after.first, after.spare) == (first, spare)


def test_the_dead_hand_is_offered_before_the_war_and_hears_only_real_answers() -> None:
    """Silence must stay silence: neither a question that was sent nor an answer that nobody can read stops the clock."""
    game = SmallGame(defcon=2, time=1700.0)
    game.soon = 100.0
    with Endpoint(answers("Hm.", "Hm.", {**NOTHING, "release": "hold", "dead_hand": "armed"})) as server:
        desk = Desk(game, server)
        autopilot = desk.player.cockpit.autopilot
        autopilot.heard = -1.0
        desk.turn()
        assert "dead_hand" in desk.schema and autopilot.heard == -1.0
        desk.player.away_until = None
        desk.turn()
        assert autopilot.heard == game.time and (desk.orders.dead_hand, desk.orders.release) == ("armed", "hold")


def armed(game: SmallGame, server: Endpoint, **settings: Any) -> Desk:
    """A commander with his fire held back and the dead hand armed, who has had his first question at DEFCON 1."""
    game.enemies.clear()
    desk = Desk(game, server, orders={"release": "hold", "dead_hand": "armed"}, **settings)
    desk.turn()
    return desk


def test_a_commander_sees_the_war_also_when_the_hand_counts() -> None:
    """For a while he got no picture then, because a slow model could be too late. Since a model that thinks is there, it has the time to look."""
    game = SmallGame(time=2700.0)
    game.screenshot = lambda *_, **__: Picture(format="png", width=1456, height=728, data="iVBORw0KGgo=")        # type: ignore[attr-defined]
    with Endpoint(answers(NOTHING)) as server:
        desk = armed(game, server, eyes_every=1)
        game.hit(1, 9.0, by=2)
        desk.moment()
        assert desk.player.cockpit.autopilot.dead_hand_due() is False and desk.moment() == "dead_hand_counts"
        desk.player._took = 250.0
        text = desk.turn()
        assert "The match does not wait for you. Your last answer took 4 minutes of it." in text and "PICTURE:" in text


def test_the_hand_never_strikes_because_nobody_has_asked() -> None:
    """The commander is asked at most every five minutes when nothing happens. The hand would strike after five minutes of silence."""
    game = SmallGame(time=2700.0)
    with Endpoint(answers(NOTHING)) as server:
        desk = armed(game, server)
        autopilot = desk.player.cockpit.autopilot
        game.hit(1, 5.5, by=2)
        desk.moment()
        assert not autopilot.dead_hand_due() and desk.moment() == "dead_hand_counts"
        desk.turn()
        for _ in range(4):
            began = game.time
            while desk.moment() is None:
                game.time += 10.0
                assert not autopilot.dead_hand_due(), "it must be asked before"
            assert game.time - began == 180.0 and "fires in 120 s unless you answer" in desk.turn()
        assert [name for name in desk.schema if name in Doctrine().to_dict()][:2] == ["release", "dead_hand"]


def test_whoever_breaks_a_truce_releases_our_missiles() -> None:
    """A team with which we have a ceasefire is no enemy, so its first launch did not count as an attack, and neither did what it hit."""
    game = SmallGame(time=1900.0)
    game.enemies.clear()
    game.teams[1]["we_ceasefire"] = True
    with Endpoint(answers(NOTHING)) as server:
        desk = Desk(game, server, orders={"release": "when_attacked"})
        autopilot = desk.player.cockpit.autopilot
        game.happen("launch", team=2, lon=40.0, lat=55.0)
        desk.moment()
        assert not autopilot.dead_hand_due() and not autopilot._may_fire(), "he fires, and not necessarily at us"
        game.hit(0, 5.0, by=2)
        desk.moment()
        said = autopilot.step()
        assert "t2 Blue hit our land with nuclear weapons, so the ceasefire is over." in said and game.given("ceasefire") == [{0: 2, 1: False}]
        game.teams[1]["we_ceasefire"] = False
        desk.moment()
        assert autopilot._may_fire() and {team.id for team in autopilot._enemies()} == {1, 2}


@pytest.mark.parametrize("orders", [{"release": "at_once"}, {"release": "when_attacked", "spare": ["t2"]}, {"release": "hold"}])
def test_a_broken_truce_is_otherwise_the_commanders_to_end(orders: dict[str, Any]) -> None:
    game = SmallGame(time=1900.0, humans=True)
    game.enemies.clear()
    game.teams[1]["we_ceasefire"] = True
    with Endpoint(answers(NOTHING)) as server:
        desk = Desk(game, server, orders=orders)
        game.hit(0, 5.0, by=2)
        desk.moment()
        desk.player.cockpit.autopilot.step()
        assert game.given("ceasefire") == []
        text = desk.turn()
        assert "t2 has killed 5.0 million of your people, and " + ("your order is not to fire at him." if "spare" in orders else "you have a ceasefire with him.") in text
        assert '"end ceasefire with t2"' in json.dumps(desk.schema["deal"]), "he can say so in the same answer"


def test_bombers_that_hunt_ships_are_asked_about_before_the_war_and_in_it() -> None:
    """They were only asked about at DEFCON 3, where it is wise to hunt ships. Whoever said so then had them do it for the rest of the match, each with a nuclear missile."""
    game = SmallGame(defcon=3, time=1000.0)
    game.enemies.clear()
    with Endpoint(answers({**NOTHING, "bombers": "ships"}, NOTHING, NOTHING, {**NOTHING, "bombers": "strike"}, NOTHING)) as server:
        desk = Desk(game, server)
        assert "bombers" in desk.turn() and desk.orders.bombers == "ships"
        game.defcon, game.time, game.soon = 2, 1700.0, 100.0
        desk.turn()
        assert "bombers" in desk.schema and "In force: ships." in desk.words(server.requests[-1])
        game.defcon, game.time, game.soon = 1, 2300.0, None
        text = desk.turn()
        assert "4 bombers stand ready with a nuclear missile each, and your order for bombers is to hunt ships." in text and "bombers" in desk.schema
        desk.turn()
        assert desk.orders.bombers == "strike"
        assert "bombers" not in desk.schema or "bombers stand ready" not in desk.turn()
        assert "bombers" not in desk.schema


def test_every_brief_says_how_long_the_hand_still_waits() -> None:
    game = SmallGame(time=2700.0)
    with Endpoint(answers(NOTHING)) as server:
        desk = armed(game, server)
        game.hit(1, 5.5, by=2)
        desk.moment()
        desk.player.cockpit.autopilot.dead_hand_due()
        desk.turn()
        game.time += 100.0
        game.hit(0, 9.0, by=2)
        assert desk.moment() == "loss"
        assert "Your land is hit, and the dead hand fires in 200 s unless you answer." in desk.turn()


def test_the_model_hears_what_the_hand_has_done_in_its_place_and_is_back_in_command() -> None:
    game = SmallGame(time=2700.0)
    with Endpoint(answers(NOTHING)) as server:
        desk = armed(game, server)
        cockpit = desk.player.cockpit
        game.hit(1, 9.0, by=2)
        desk.moment()
        assert not cockpit.autopilot.dead_hand_due()
        game.time += 301.0
        cockpit.board.refresh()
        cockpit.autopilot.step()
        assert cockpit.autopilot.dead_hand_fired == 3001.0 and cockpit.autopilot.doctrine.release == "at_once"
        assert desk.moment() == "dead_hand_struck"
        text = desk.turn()
        assert "WHY YOU ARE ASKED: At 00:50:01 the dead hand struck in your place, at t2 Blue." in text and "The dead hand's strike is stopped." in text
        assert "YOUR ORDERS IN FORCE: Nuclear weapons: not until this order is changed." in text and "In force: hold." in text
        assert cockpit.autopilot.doctrine.release == "hold", "being heard is enough"
        assert desk.moment() == "dead_hand_counts" and "struck in your place" not in desk.turn(), "it is told once, and the hand counts anew"


def test_the_hand_does_not_let_go_for_a_server_that_is_still_dead() -> None:
    game = SmallGame(time=2700.0)
    with Endpoint(answers(NOTHING)) as server:
        desk = armed(game, server, server_patience=0.0)
        cockpit = desk.player.cockpit
        game.hit(1, 9.0, by=2)
        desk.moment()
        cockpit.autopilot.dead_hand_due()
        game.time += 301.0
        cockpit.board.refresh()
        cockpit.autopilot.step()
    desk.player._take_turn()                                        # The server is gone by now
    assert cockpit.autopilot.dead_hand_fired == 3001.0 and cockpit.autopilot.doctrine.release == "at_once" and desk.moment() == "dead_hand_struck"


def test_the_rules_build_when_the_model_has_answered_and_not_when_it_thinks(monkeypatch: pytest.MonkeyPatch) -> None:
    """Whom to hit first decides where airbases stand and fleets start. A sign of life is no answer."""
    game, desks, thought = SmallGame(defcon=5, time=1.0), [], []        # type: ignore[var-annotated]
    monkeypatch.setattr(brain, "PULSE", 0.02)

    def script(body: dict[str, Any], number: int) -> Any:
        time.sleep(0.1)
        thought.append(desks[0].player.cockpit.autopilot.heard)
        return say(json.dumps({**NOTHING, "first": ["t2"]}))

    with Endpoint(script) as server:
        desk = Desk(game, server, orders={"release": "hold"})
        desks.append(desk)
        autopilot = desk.player.cockpit.autopilot
        assert autopilot.commanded and autopilot.heard is None, "what the leadership has ordered was not his word"
        desk.turn()
        assert thought == [None] and autopilot.heard == 1.0 and autopilot.doctrine.first == ["t2"]


# The Perimeter match: what the real model answered, and what had really happened. A European fighter was shot down over Nizhny Novgorod at DEFCON 2, its wreck killed 100,000 people, and the
# dead hand took that for a nuclear weapon
PERIMETER_ANSWER = """{"why": "Our land is hit; we must decide if we let the dead hand fire now or wait.", "note": "T4's silos are silent traps; T1 is weak. Wait for T1/T4 to fire their own missiles. If they do, kill them first. If not, let the dead hand do the rest. Do not fire yet.", "say": "T1 and T4 are silent; I wait for them to fire.", "release": "hold", "dead_hand": "armed", "first": ["none"], "silos": "defend"}"""


def perimeter(monkeypatch: pytest.MonkeyPatch, by_wreck: bool = True) -> SmallGame:
    monkeypatch.setattr(small_game, "CITIES", [*small_game.CITIES, (79, "Nizhny Novgorod", 0, 44.0, 56.3, 3.2)])
    game = SmallGame(defcon=2, time=1217.5)
    game.soon = 582.5
    if by_wreck:
        game.happen("destroyed", type="fighter", team=2, by=0, lon=43.1, lat=56.3)
    game.hit(79, 0.1, by=2)
    game.happened[-1].data["by"] = None
    return game


def pass_time(desk: Desk, seconds: float) -> None:
    """The match goes on, and the rules with it."""
    game, cockpit = desk.game, desk.player.cockpit
    for _ in range(int(seconds / 10)):
        game.time += 10.0
        game.soon = 1800.0 - game.time if game.time < 1800.0 else None
        game.defcon = 2 if game.time < 1800.0 else 1
        cockpit.board.refresh()
        cockpit.autopilot.step()


def test_a_hit_that_nobody_can_explain_is_not_called_nuclear(monkeypatch: pytest.MonkeyPatch) -> None:
    game = perimeter(monkeypatch, by_wreck=False)
    game.defcon, game.soon, game.time = 1, None, 2700.0
    game.happen("launch", team=2, lon=40.0, lat=55.0)
    game.hit(79, 0.1, by=2)
    game.happened[-1].data["by"] = None
    with Endpoint(answers(NOTHING)) as server:
        text = armed(game, server).words(server.requests[-1])
    assert "your city Nizhny Novgorod was hit, 0.1 million dead, nobody knows by what" in text and "Nuclear weapons fall on your land" not in text


def live(desk: Desk, seconds: float) -> None:
    """The same with the commander at his desk: he is asked when there is a reason."""
    for _ in range(int(seconds / 20)):
        pass_time(desk, 20.0)
        if desk.moment():
            desk.turn()


def test_the_answer_of_the_perimeter_match_stops_the_war(monkeypatch: pytest.MonkeyPatch) -> None:
    """The model said "hold" and "do not fire yet" 18 seconds after the strike and four minutes before the first missile could leave. We took it for a repetition, and five
    countries that had done nothing were destroyed. The same with a server that gives no sign of life while it works."""
    game, desks = perimeter(monkeypatch), []        # type: ignore[var-annotated]
    monkeypatch.setattr(brain, "PULSE", 1e6, raising=False)

    def script(body: dict[str, Any], number: int) -> Any:
        if number == 0:
            pass_time(desks[0], 320.0)
        return say(PERIMETER_ANSWER)

    with Endpoint(script) as server:
        desk = Desk(game, server, orders={"release": "hold", "dead_hand": "armed"})
        desks.append(desk)
        autopilot = desk.player.cockpit.autopilot
        autopilot.dead_hand_due()
        autopilot._land_hit = game.time                             # As the rules of that day saw it, whatever they think of wrecks today
        text = desk.turn()
        assert "NEWS: a fighter was shot down over your city Nizhny Novgorod, and its explosion killed 0.1 million. That was no nuclear weapon." in text and "Nuclear weapons fall on your land" not in text
        assert autopilot.dead_hand_fired is None, "he is there again"
        assert autopilot.doctrine.release == "hold" and '"release": "hold"' in desk.lines[-1] + "".join(line for line in desk.lines if '"kind": "orders"' in line)
        live(desk, 900.0)
        assert game.defcon == 1 and not game.missiles(), "not one missile leaves"


def test_a_model_that_thinks_is_there(monkeypatch: pytest.MonkeyPatch) -> None:
    """The answer of the Perimeter match took 64 seconds, five minutes of the war. The model was at work on it all the time, so nobody has to strike in its place."""
    game, desks = perimeter(monkeypatch), []        # type: ignore[var-annotated]
    monkeypatch.setattr(brain, "PULSE", 0.02, raising=False)

    def script(body: dict[str, Any], number: int) -> Any:
        if number == 0:
            for _ in range(8):
                pass_time(desks[0], 40.0)
                time.sleep(0.06)
        return say(PERIMETER_ANSWER)

    with Endpoint(script) as server:
        desk = Desk(game, server, orders={"release": "hold", "dead_hand": "armed"})
        desks.append(desk)
        autopilot = desk.player.cockpit.autopilot
        autopilot.dead_hand_due()
        autopilot._land_hit = game.time
        desk.turn()
        assert autopilot.dead_hand_fired is None and "dead_hand_struck" not in "".join(desk.lines)
        live(desk, 900.0)
        assert not game.missiles()


@pytest.mark.parametrize("trouble", [refuse(503, "Loading model"), "Hm."])
def test_a_server_that_does_not_work_on_it_is_not_there(trouble: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Silence must stay silence. A server that refuses gives no sign of life, and an answer that nobody can read is none either."""
    with Endpoint(lambda body, number: trouble if isinstance(trouble, dict) else say(trouble)) as server:
        desk = Desk(SmallGame(time=2700.0), server, orders={"release": "hold", "dead_hand": "armed"}, think_speed=None)
        desk.player.cockpit.autopilot.heard = -1.0
        desk.turn()
        assert desk.player.cockpit.autopilot.heard == -1.0


def test_an_answer_that_only_repeats_does_not_take_back_what_somebody_has_ordered_since() -> None:
    """Small models repeat every order that they were shown. While one thinks, the person at the seat may have given orders of his own."""
    game = SmallGame(time=2700.0)
    desks: list[Desk] = []

    def script(body: dict[str, Any], number: int) -> Any:
        if number == 1:
            desks[0].player.cockpit.command({"release": "at_once", "first": ["t2"]}, by="person")
        return say(json.dumps({**NOTHING, "release": "hold", "dead_hand": "armed", "aim": "cities"}))

    with Endpoint(script) as server:
        desk = armed(game, server)
        desks.append(desk)
        desk.turn()
        orders = desk.player.cockpit.autopilot.doctrine
        assert (orders.release, orders.first, orders.aim) == ("at_once", ["t2"], "cities")


def test_an_answer_goes_to_who_has_asked_and_what_was_said_in_private_to_nobody_else() -> None:
    game = SmallGame(humans=True)
    with Endpoint(answers(NOTHING, {**NOTHING, "say": "No."})) as server:
        desk = Desk(game, server)
        desk.turn()
        for team in (1, 2):
            game.happen("chat", **{"from": team, "to": "private", "text": "Will you spare me?"})
            desk.turn()
        game.phase = "finished"
        desk.player._last_words(desk.player.cockpit.board.refresh())
        assert game.given("chat") == [{0: "No.", 1: 1}, {0: "No.", 1: 2}], "the last word repeats it, and that is not for everybody"


def test_a_vote_is_a_reason_to_ask_only_as_long_as_it_is_open() -> None:
    game = SmallGame(time=2700.0, humans=True)
    game.enemies.clear()
    with Endpoint(answers(NOTHING)) as server:
        desk = Desk(game, server)
        desk.turn()
        game.votes = [{"vote": 0, "what": "kick", "by": 1, "team": 2}]
        game.happen("vote", vote=0, what="kick", by=1, team=2, result=None)
        assert desk.moment() == "vote"
        desk.turn()
        game.votes = []
        game.happen("vote", vote=0, what="kick", by=1, team=2, result="no")
        assert desk.moment() is None


@pytest.mark.parametrize("patience", [60.0, 0.0])
def test_a_game_that_is_away_for_a_moment_is_waited_for_and_one_that_hangs_is_given_up(patience: float, monkeypatch: pytest.MonkeyPatch) -> None:
    game, looks = SmallGame(time=2700.0), 0
    game.enemies.clear()
    monkeypatch.setattr("defcon_ai.player.brain.time.sleep", lambda _: None)
    with Endpoint(answers(NOTHING)) as server:
        desk = Desk(game, server, game_patience=patience)
        desk.turn()
        cockpit, status = desk.player.cockpit, game.status

        def silent() -> Any:
            nonlocal looks
            looks += 1
            if looks == 3 and patience:                             # It is back, and something has happened
                game.status, cockpit.trouble, game.time = status, None, game.time + 100.0       # type: ignore[method-assign]
                game.happen("launch", team=2, lon=40.0, lat=55.0)
            raise RequestTimeout("The game did not answer status within 10 seconds.")

        game.status, cockpit.trouble = silent, "The game did not answer status within 10 seconds."      # type: ignore[method-assign]
        if patience:
            desk.player._pause()
            assert looks == 3 and desk.moment() == "launch"
        else:
            with pytest.raises(DefconError, match="The game client is gone"):
                desk.player._pause()


def test_an_unusable_answer_is_asked_for_once_more() -> None:
    with Endpoint(answers("I will strike Moscow with everything I have!", STRIKE)) as server:
        desk = Desk(SmallGame(), server)
        text = desk.turn()
        assert len(server.requests) == 2 and "Your last answer could not be used" in text and desk.orders.first == ["t2"]


def test_a_model_that_only_talks_is_given_up_after_three_times() -> None:
    with Endpoint(answers("I will strike Moscow with everything I have!")) as server:
        desk = Desk(SmallGame(), server)
        for _ in range(3):
            desk.player.away_until = None
            desk.turn()
        assert desk.player.gone and desk.player.cockpit.mode == "full"


def test_an_answer_that_was_cut_off_still_counts_if_it_can_be_read() -> None:
    with Endpoint(answers(say(json.dumps(STRIKE)[:-12], finish="length"))) as server:
        desk = Desk(SmallGame(), server)
        desk.turn()
        assert desk.orders.first == ["t2"]


def test_every_request_is_small_and_nothing_piles_up() -> None:
    """The reason for all this: a consultation costs the same at the end of a match as at its beginning."""
    game = SmallGame()
    with Endpoint(obey) as server:
        desk = Desk(game, server)
        for _ in range(12):
            desk.turn()
            game.time += 300
        sizes = [sum(len(message["content"]) for message in request["messages"]) for request in server.requests]
        assert max(sizes) < 7000 and all(len(request["messages"]) == 2 and "tools" not in request for request in server.requests)


def test_a_window_that_is_too_small_even_for_this_leaves_the_match_to_the_rules() -> None:
    with Endpoint(obey, window=300) as server:
        desk = Desk(SmallGame(), server)
        desk.turn()
        assert desk.player.gone and desk.player.cockpit.mode == "full" and "300" in desk.log.getvalue()


def test_a_whole_match() -> None:
    game = SmallGame(defcon=5, time=0.0)
    with Endpoint(obey) as server:
        desk = Desk(game, server)
        board = desk.player.cockpit.board

        def tick(_: float) -> None:
            """Time passes only when somebody waits."""
            game.time += 20.0
            game.defcon = 5 if game.time < 360 else 4 if game.time < 720 else 3 if game.time < 1200 else 2 if game.time < 1800 else 1
            game.soon = {5: 360, 4: 720, 3: 1200, 2: 1800, 1: 0}[game.defcon] - game.time if game.defcon > 1 else None
            if game.time > 3600:
                game.phase = "finished"
            board.refresh()

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr("defcon_ai.player.commander.time.sleep", tick)
            status = desk.player.play()
        assert status.phase == "finished"
        assert 6 <= len(server.requests) <= 14
        assert "THE MATCH IS OVER" in desk.words(server.requests[-1]) and "Scores" in desk.log.getvalue()
