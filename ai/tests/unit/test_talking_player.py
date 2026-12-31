"""A player that commands a staff and talks while it plays: what the two halves know of each other, who fires when nobody decides, and what the program makes of its options."""

from __future__ import annotations

import io
import json
import random
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from defcon_ai.autopilot import Autopilot
from defcon_ai.models import Seat, Waited
from defcon_ai.player import brain, services
from defcon_ai.player import main as program
from defcon_ai.player.brain import Settings
from defcon_ai.player.budget import Budget, Prices
from defcon_ai.player.chat_completions import ChatCompletions
from defcon_ai.player.journal import Journal, Replay
from defcon_ai.player.keys import Secret
from defcon_ai.player.voice import EAR, Voice

from .local_endpoint import Endpoint, call, obey, refuse, say
from .small_game import SmallGame
from .test_local_player import Table
from .test_small_commander import Desk, pass_time
from .test_voice import NOTHING, Chair, Mind

WAITS = lambda body, number: say("", call("wait"))      # noqa: E731
KEPT = {"why": "All is well.", "note": "Wait for Blue to fire."}


def table(server: Endpoint, script: Any = None, humans: bool = False, **settings: Any) -> tuple[Table, Mind]:
    """A full player with a staff and a voice, whose mind answers by a script of its own."""
    made, mind = Table(server, **{"staff": True, "chat": True, "stay": 0.0, **settings}), Mind(script)
    for team in made.game.teams:
        team["kind"] = "human" if humans else "cpu"
    made.cockpit.board.refresh()
    voice = Voice(made.cockpit, mind, made.player.budget, name="Qwen", beside=False)
    voice._told.add("hello")
    made.player.voice = voice
    return made, mind


def reports(server: Endpoint) -> list[str]:
    return [str(request["messages"][-1]["content"]) for request in server.requests]


# ---------------------------------------------------------------------------------------------------------------------
# The staff


def test_the_staff_goes_to_work_when_the_first_turn_is_over() -> None:
    """What the model wants to place itself it can place, and after that nobody waits for it."""
    modes = []
    with Endpoint(lambda body, number: modes.append(made.cockpit.mode) or say("", call("wait"))) as server:        # type: ignore[func-returns-value]
        made, _ = table(server)
        made.play()
    assert modes[0] == "reflexes" and set(modes[1:]) == {"full"}
    system, first = server.requests[0]["messages"][0]["content"], reports(server)[0]
    assert "YOUR STAFF" in system and "You are a large language model (local)" in system and "a second part of you listens to the chat" in system
    assert "command" in [tool["function"]["name"] for tool in server.requests[0]["tools"]]
    assert "Nuclear weapons: not until this order is changed." in first and "Dead hand: armed" in first, "nothing nuclear without its word, unless it falls silent"
    assert "The staff goes to work." in made.log.getvalue()


def test_the_model_commands_its_staff() -> None:
    script = [say("", call("command", release="when_attacked", first=["t2"], aim=None), call("wait")), say("", call("command", release="tomorrow"), call("wait")), say("", call("wait"))]
    with Endpoint(lambda body, number: script[min(number, 2)]) as server:
        made, _ = table(server)
        made.play()
    orders = made.cockpit.autopilot.doctrine
    assert (orders.release, orders.first, orders.dead_hand) == ("when_attacked", ["t2"], "armed")
    answers = [str(message["content"]) for message in server.requests[2]["messages"] if message["role"] == "tool"]
    assert "ORDERS IN FORCE\nNuclear weapons: when an enemy has fired one." in answers[0] and answers[2].startswith("ERROR: ") and "tomorrow" in answers[2]


def test_whoever_forgets_to_release_the_weapons_is_reminded() -> None:
    with Endpoint(WAITS) as server:
        made, _ = table(server)
        made.play()
    later = [text for text in reports(server)[1:] if "THE MATCH IS OVER" not in text]
    assert later and all("Your staff holds back all nuclear weapons until you change that" in text for text in later)


def test_the_turns_of_the_war_are_worth_an_order_and_come_once() -> None:
    with Endpoint(WAITS) as server:
        made, _ = table(server, until=3200.0)
        made.play()
    told = [text.split("WORTH AN ORDER NOW: ")[1] for text in reports(server) if "WORTH AN ORDER NOW" in text]
    assert told and len(told) == len(set(told)) and any("has 1 of the 1 silos that we know ready to launch" in text for text in told) and "See command: first" in told[0]


@pytest.mark.parametrize("script, release", [
    ([refuse(401, "Wrong key.")], "at_once"),
    ([say("", call("wait")), refuse(401, "Wrong key.")], "at_once"),
    ([say("", call("command", release="hold"), call("wait")), refuse(401, "Wrong key.")], "hold"),
    ([say("", call("command", release="when_attacked"), call("wait")), refuse(401, "Wrong key.")], "when_attacked")])
def test_nuclear_weapons_do_not_wait_for_ever_for_a_word_that_never_comes(script: list[Any], release: str) -> None:
    """What the model has decided stands, also when it is gone. But that it had not decided yet is no decision."""
    with Endpoint(lambda body, number: script[number]) as server:
        made, _ = table(server)
        player = made.player
        player.tools = {tool.name: tool for tool in player._make_tools()}
        for _ in script:
            player._take_turn()
    assert player.gone and made.cockpit.autopilot.doctrine.release == release and made.cockpit.mode == "full"


def test_the_leadership_may_say_something_else_first() -> None:
    with Endpoint(WAITS) as server:
        made, _ = table(server, orders={"release": "when_attacked", "spare": ["t1"]})
        made.play()
    orders = made.cockpit.autopilot.doctrine
    assert (orders.release, orders.spare, orders.dead_hand) == ("when_attacked", ["t1"], "armed")


def test_without_a_staff_everything_is_as_before() -> None:
    with Endpoint(WAITS) as server:
        made, _ = table(server, staff=False)
        made.player.voice = None
        made.play()
    assert made.cockpit.mode == "reflexes" and "command" not in [tool["function"]["name"] for tool in server.requests[0]["tools"]]
    assert "YOUR STAFF" not in server.requests[0]["messages"][0]["content"] and "WORTH AN ORDER" not in "".join(reports(server))


def test_a_dead_hand_that_would_strike_soon_wakes_the_model() -> None:
    """It is there for a commander who has fallen silent, not for one who said: wake me in fifteen minutes."""
    with Endpoint(lambda body, number: say("", call("wait", seconds=900, until=["victory_timer"]))) as server:
        made, _ = table(server, until=3200.0)
        made.game.hit(1, 5.0, by=2)
        made.game.enemies = []                          # No turn of the war gets in between
        wait = made.game.wait

        def watched(*arguments: Any, **options: Any) -> Waited:
            made.cockpit.autopilot.dead_hand_due()      # What the watch does twice a second
            return wait(*arguments, **options)

        made.game.wait = watched                        # type: ignore[method-assign]
        made.play()
    assert len(server.requests) >= 5, "every three minutes, although it wanted to sleep for fifteen"


# ---------------------------------------------------------------------------------------------------------------------
# The two halves


def test_what_the_voice_has_done_stands_in_the_next_report() -> None:
    with Endpoint(lambda body, number: say("", call("plan", text="Blue first."), call("wait", seconds=300))) as server:
        made, mind = table(server, lambda text: {"to": "t1", "deal": "ceasefire with t1", "say": "Agreed.", "remember": "t1 wants peace.", "tell": "Do not hit t1."}, humans=True, until=2500.0)
        voice = made.player.voice
        assert voice
        voice.clock = lambda: made.game.time                                                        # A real second is one of the game here
        wait = made.game.wait

        def talk(*arguments: Any, **options: Any) -> Waited:
            if made.game.time == 1960.0:
                made.game.happen("chat", **{"from": 1, "name": "Red", "to": "private", "text": "Peace?"})
            return wait(*arguments, **options)

        made.game.wait = talk                                                                       # type: ignore[method-assign]
        made.play()
    assert "YOUR PLAN, which nobody else knows:\n  Blue first.\n  The orders of your staff: Nuclear weapons" in mind.asked[0][1]
    told = next(text for text in reports(server) if "YOUR VOICE IN THE CHAT" in text)
    assert 't1 "Red" to you alone: "Peace?"' in told
    for line in ("it has dealt with that at once (ceasefire with t1)", 'it has said to t1 alone: "Agreed."', "it has noted: t1 wants peace.", "it tells you: Do not hit t1."):
        assert line in told
    assert sum("YOUR VOICE IN THE CHAT" in text for text in reports(server)) == 1
    assert made.cockpit.board.time - 1960.0 > 0 and len(server.requests) >= 3, "it has woken the playing half, which wanted to sleep for five minutes"


def test_talk_alone_does_not_wake_whoever_has_a_voice() -> None:
    def turns(voiced: bool) -> int:
        with Endpoint(lambda body, number: say("", call("wait", seconds=600))) as server:
            made, _ = table(server, lambda text: {"to": "all", "say": f"Bla {len(text)}"}, humans=True, until=2400.0, staff=False)
            voice = made.player.voice
            assert voice
            voice.clock = lambda: made.game.time
            made.player.voice = voice if voiced else None
            wait = made.game.wait

            def talk(*arguments: Any, **options: Any) -> Waited:
                before = len(made.game.happened)
                made.game.happen("chat", **{"from": 1, "name": "Red", "to": "public", "text": f"Bla {before}"})
                waited = wait(*arguments, **options)
                return Waited(reason="event", time=waited.time, last=len(made.game.happened), events=made.game.happened[before:])

            made.game.wait = talk                                                                   # type: ignore[method-assign]
            made.play()
            return len(server.requests)

    assert turns(voiced=False) > 5 and turns(voiced=True) <= 2


def test_the_voice_says_the_last_words() -> None:
    with Endpoint(WAITS) as server:
        made, mind = table(server, lambda text: {"to": "all", "say": "Good game."} if "MATCH IS OVER" in text else {}, humans=True, until=2000.0, stay=0.05, longest_stay=2.0)
        made.play()
    assert "NOW: THE MATCH IS OVER. You have won. Final scores: " in mind.asked[-1][1]
    assert made.game.given("chat")[-1] == {0: "Good game.", 1: "public"}
    assert "MATCH IS OVER" not in reports(server)[-1], "one of them is enough"


def test_what_the_voice_did_is_told_again_when_a_report_is_lost() -> None:
    script = [say("", call("wait", seconds=30)), refuse(503, "Busy"), say("", call("wait", seconds=30))]
    with Endpoint(lambda body, number: script[min(number, 2)]) as server:
        made, _ = table(server, humans=True, until=2200.0)
        assert made.player.voice
        made.player.voice._news = []
        made.player.voice.notes.add(1800.0, "t1 lies.")
        real = made.player._compose

        def compose() -> Any:
            if made.player.turn == 1:
                assert made.player.voice
                made.player.voice._news.append("it has noted: t1 lies.")
            return real()

        made.player._compose = compose                                                              # type: ignore[method-assign]
        made.play()
    assert "it has noted: t1 lies." in reports(server)[1] and "it has noted: t1 lies." in reports(server)[2]


def test_a_new_conversation_begins_with_the_notes() -> None:
    with Endpoint(WAITS) as server:
        made, _ = table(server, until=2300.0, context_limit=1)
        assert made.player.voice
        made.player.voice.notes.add(1800.0, "t1 lies.")
        made.play()
    assert "WHAT YOU HAVE NOTED ABOUT THE OTHERS\n  [00:30] t1 lies." in reports(server)[1] and "WHAT YOU HAVE NOTED" not in reports(server)[0]


# ---------------------------------------------------------------------------------------------------------------------
# The commander


def commander(server: Endpoint, script: Any = None) -> tuple[Desk, Mind]:
    desk, mind = Desk(SmallGame(humans=True), server), Mind(script)
    desk.player.voice = Voice(desk.player.cockpit, mind, Budget(), Journal(None, "test"), name="Qwen", beside=False)
    desk.player.voice._told.add("hello")
    desk.player.voice.intends = desk.player._intent
    return desk, mind


def test_a_commander_with_a_voice_leaves_the_talking_to_it() -> None:
    with Endpoint(lambda body, number: say(json.dumps(KEPT))) as server:
        desk, mind = commander(server, lambda text: {"to": "t1", "say": "Never.", "remember": "t1 is afraid.", "tell": "Hit t1 now."})
        voice, now = desk.player.voice, 5000.0
        assert voice
        voice.clock = lambda: now
        desk.turn()
        assert "say" not in desk.schema and "note" in desk.schema
        voice.step()
        desk.game.happen("chat", **{"from": 1, "name": "Red", "to": "private", "text": "Mercy!"})
        desk.player.cockpit.board.refresh()
        voice.step()
        assert desk.moment() != "chat", "the commander is not asked because somebody talks"
        now += EAR
        assert voice.step() and "YOUR PLAN, which nobody else knows:\n  Wait for Blue to fire." in mind.asked[0][1]
        assert desk.moment() == "chat", "but because of what came of it"
        text = desk.turn()
    assert 'WHY YOU ARE ASKED: You have talked with the others, and this came of it: "Hit t1 now."' in text
    assert 't1 "Red" says to you alone: "Mercy!"' in text and 'it has said to t1 alone: "Never."' in text and "NOTED EARLIER" not in text
    assert desk.moment() != "chat"
    with Endpoint(lambda body, number: say(json.dumps(KEPT))) as server:
        desk.server, desk.player.model = server, ChatCompletions("local", server.url, effort="none")
        assert "NOTED EARLIER about the others:\n  [00:31] t1 is afraid." in desk.turn()


def test_a_commander_whose_voice_is_gone_speaks_himself() -> None:
    with Endpoint(lambda body, number: say(json.dumps({**KEPT, "say": "Hm."}))) as server:
        desk, _ = commander(server)
        assert desk.player.voice
        desk.player.voice.off = "The key is wrong."
        while desk.moment():
            desk.turn()                                 # The turns of the war come first
        desk.game.happen("chat", **{"from": 1, "to": "public", "text": "Hello?"})
        assert desk.moment() == "chat"
        desk.turn()
        assert "say" in desk.schema


@pytest.mark.parametrize("seed", range(4))
def test_a_whole_match_with_talk_of_every_kind(seed: int) -> None:
    """Every answer that the forms allow, and lines at every moment. Nothing of it may stop the match, or go wrong in silence."""
    dice, game = random.Random(seed), SmallGame(defcon=5, time=0.0, humans=True)
    with Endpoint(lambda body, number: obey(body, number, seed)) as server:
        desk = Desk(game, server, stay=0.0)
        player, board = desk.player, desk.player.cockpit.board
        now = [0.0]
        voice = Voice(player.cockpit, ChatCompletions("local", server.url, effort="none"), player.budget, name="Qwen", beside=False, knows={"Blue": "a language model like you"} if seed % 2 else None)
        voice.clock, player.voice = lambda: now[0], voice
        plain = player.cockpit.client.ceasefire

        def ceasefire(team: int, on: bool = True) -> None:
            plain(team, on)
            next(entry for entry in game.teams if entry["id"] == team)["we_ceasefire"] = on

        game.ceasefire = ceasefire                                                                  # type: ignore[attr-defined]

        def tick(_: float) -> None:
            game.time, now[0] = game.time + 10.0, now[0] + 2.0
            game.defcon = 5 if game.time < 360 else 4 if game.time < 720 else 3 if game.time < 1200 else 2 if game.time < 1800 else 1
            game.soon = {5: 360, 4: 720, 3: 1200, 2: 1800, 1: 0}[game.defcon] - game.time if game.defcon > 1 else None
            happens = dice.random()
            if happens < 0.12:
                who = dice.choice([1, 2, None])
                game.happen("chat", **{"from": who, "name": "Tom" if who is None else "x", "to": dice.choice(["public", "private", "alliance"]) if who else "spectators", "text": dice.choice(["Hi", "Truce?", "Liar!", "x" * 119, "\u00a7 {} %s \n"])})
            elif happens < 0.15 and game.defcon == 1:
                game.hit(dice.choice([0, 1]), 1.0, by=dice.choice([1, 2]))
            elif happens < 0.17:
                game.teams[dice.randrange(2)]["ally"] = dice.random() < 0.5
            elif happens < 0.18:
                game.votes = [{"vote": 7, "by": 1, "what": "join"}] if not game.votes else []
            if game.time > 3000:
                game.phase = "finished"
            board.refresh()

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr("defcon_ai.player.commander.time.sleep", tick)
            assert player.play().phase == "finished"
    log = desk.log.getvalue()
    talks = sum('"to"' in str(request["messages"][-1]["content"]) for request in server.requests)
    assert talks > 15 and "stumbled" not in log and "no usable answer" not in log and "AUTOPILOT" not in log
    assert "TALKS to" in log and "DEALS" in log and "NOTES" in log and "WHY YOU ARE ASKED: You have talked with the others" in "".join(str(request["messages"][-1]["content"]) for request in server.requests)


# ---------------------------------------------------------------------------------------------------------------------
# A line for the chat and the dead hand


@pytest.mark.parametrize("commands", [True, False], ids=["while it commands", "when it can only talk"])
def test_a_model_at_home_that_looks_for_its_words_is_there(monkeypatch: pytest.MonkeyPatch, commands: bool) -> None:
    """Our land is hit, and the dead hand counts. Somebody says hello, and the only server works on the answer for thirteen minutes of the war. The hand struck meanwhile, for a commander who was
    just saying good evening. It is there for one who is gone, though, also when his mouth still talks."""
    monkeypatch.setattr(brain, "PULSE", 0.02)
    with Endpoint(lambda body, number: say(json.dumps(KEPT))) as server:
        desk = Desk(SmallGame(defcon=1, time=2000.0, humans=True), server, orders={"release": "hold", "dead_hand": "armed"})
        player, game, rules, now = desk.player, desk.game, desk.player.cockpit.autopilot, [5000.0]

        def slowly(text: str) -> dict[str, Any]:
            for _ in range(8):
                pass_time(desk, 100.0)
                time.sleep(0.03)
            return {"say": "Good evening."}

        player.voice = Voice(player.cockpit, Mind(slowly), player.budget, name="Qwen", beside=False)
        player.voice.clock, player.voice.at_work = lambda: now[0], player._works_on_a_line
        player.voice._told.add("hello")
        player.voice.step()
        desk.turn()
        game.hit(1, 1.0, by=2)
        pass_time(desk, 10.0)
        assert rules.dead_hand_at is not None
        player.gone = None if commands else "The key is wrong."
        game.happen("chat", **{"from": 1, "name": "Red", "to": "public", "text": "Hello Qwen!"})
        player.cockpit.board.refresh()
        player.voice.step()
        now[0] += EAR
        assert player.voice.step() and {0: "Good evening.", 1: "public"} in game.given("chat")
    assert (rules.dead_hand_fired is None) is commands and rules.doctrine.release == ("hold" if commands else "at_once")


def test_the_loops_give_the_voice_that_sign_of_life() -> None:
    with Endpoint(WAITS) as server:
        made, _ = table(server)
        made.play()
        assert made.player.voice and made.player.voice.at_work == made.player._works_on_a_line


# ---------------------------------------------------------------------------------------------------------------------
# The program


def options(*words: str) -> Any:
    return program.build_parser().parse_args(list(words))


def made_voice(model: Any, *words: str, **settings: Any) -> Voice | None:
    return program.make_voice(options(*words), model, object(), Budget(), Settings(name="Qwen", **settings))      # type: ignore[arg-type]


def test_who_gets_a_voice() -> None:
    cloud, home = ChatCompletions("big", "https://api.openai.com/v1", effort="high"), ChatCompletions("small", "http://127.0.0.1:8811/v1", effort="high")
    for silent in (["--no-chat"], ["--no-voice"]):
        assert made_voice(cloud, *silent) is None
    assert made_voice(cloud, personality="Silent ") is None and made_voice(None) is None
    voice = made_voice(cloud)
    assert voice and voice.beside and voice.model is not cloud and (voice.model.name, voice.model.effort, voice.priced_as) == ("big", "low", ""), "who talks must not think for long"
    voice = made_voice(home)
    assert voice and not voice.beside and voice.model.effort == "none", "a server at home does one thing at a time"
    voice = made_voice(cloud, "--talk-model", "quick", "--talk-effort", "medium")
    assert voice and (voice.model.name, voice.model.effort, voice.priced_as) == ("quick", "medium", "quick") and cloud.name == "big"


def test_where_a_line_takes_long_the_player_writes_it_beside_his_orders() -> None:
    """A model with four billion parameters on a processor reads 50 tokens in a second and writes 4 or 5: a minute for every line, in which the war has to wait. On a graphics card it is quick."""
    home = ChatCompletions("small", "http://127.0.0.1:8811/v1", effort="none")
    assert made_voice(home), "nobody has measured it, so it will show"
    home.reads, home.writes = 50.0, 4.5
    assert 50 < program.line_takes(home) < 60 and made_voice(home) is None
    assert made_voice(home, "--talk-model", "tiny"), "another one may be faster"
    home.reads, home.writes = 1500.0, 50.0
    assert program.line_takes(home) < 5 and made_voice(home)
    assert program.line_takes(ChatCompletions("big", "https://api.openai.com/v1")) == 0.0


def test_a_riddle_is_kept_from_the_model_and_not_from_the_program() -> None:
    arguments = options("--knows", "Vera=a language model like you", "--knows", "Max=a person", "--riddle")
    voice = program.make_voice(arguments, ChatCompletions("big", "https://api.openai.com/v1"), object(), Budget(), Settings(name="Qwen", knows=None))      # type: ignore[arg-type]
    assert voice and voice.knows is None and voice.programs == {"vera"}


def test_a_transcript_has_no_voice(tmp_path: Path) -> None:
    (tmp_path / "match.jsonl").write_text("", encoding="utf-8")
    assert made_voice(Replay(tmp_path / "match.jsonl")) is None


def test_claude_has_one_too() -> None:
    pytest.importorskip("anthropic")
    from defcon_ai.player.claude import Claude
    voice = made_voice(Claude(key=Secret("no-key-at-all"), base_url="http://127.0.0.1:9"), "--talk-model", "claude-haiku-5-5")
    assert voice and voice.beside and (voice.model.name, voice.model.effort) == ("claude-haiku-5-5", "low")
    with pytest.raises(program.Misuse, match="--talk-effort low"):
        program.make_model(options("--talk-effort", "none"))


def test_own_words_and_what_is_known_of_the_others(tmp_path: Path) -> None:
    text = tmp_path / "captain.txt"
    text.write_text("You are Captain Iglo.\n", encoding="utf-8")
    assert program.own_words_of(options("--system-prompt", str(text))) == "You are Captain Iglo.\n" and program.own_words_of(options()) == ""
    (tmp_path / "picture.png").write_bytes(b"\x89PNG\xff\xfe")
    for wrong in ("nothing.txt", "picture.png"):
        with pytest.raises(program.Misuse, match="--system-prompt"):
            program.own_words_of(options("--system-prompt", str(tmp_path / wrong)))
    assert program.known_of(options("--knows", "Vera=a language model like you (x=1)", "--knows", " Max = a person ")) == {"Vera": "a language model like you (x=1)", "Max": "a person"}
    assert program.known_of(options()) is None
    with pytest.raises(program.Misuse, match="NAME=WHAT"):
        program.known_of(options("--knows", "Vera"))


@pytest.mark.parametrize("name, variable", [(name, service.key) for name, service in services.SERVICES.items()])
def test_every_service_gets_its_own_key_and_no_other(name: str, variable: str, monkeypatch: pytest.MonkeyPatch) -> None:
    for service in services.SERVICES.values():
        if service.key:
            monkeypatch.setenv(service.key, f"key-of-{service.key.lower()}-0123456789")
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    model, known = program.make_model(options("--provider", "openai", "--base-url", name, "--model", "m"))
    assert isinstance(model, ChatCompletions) and model.base_url == services.SERVICES[name].url
    assert (model._key.reveal() if model._key else "") == (f"key-of-{variable.lower()}-0123456789" if variable else "")
    assert model.at_home == (not variable)
    assert len([key for key in known if key]) >= 7, "all of them are known, so that none gets into a log"


def test_an_address_is_taken_as_it_is() -> None:
    assert services.address_of("https://example.com/v1") == "https://example.com/v1" and services.address_of("LM-Studio") == "http://127.0.0.1:1234/v1"
    assert services.variable_of("https://eu.api.openai.com/v1") == "OPENAI_API_KEY"
    for stranger in ("https://example.com/v1", "https://api.openai.com.evil.example/v1", "http://127.0.0.1:11434/v1", "nonsense"):
        assert services.variable_of(stranger) == ""


def test_another_program_can_hand_over_the_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "stdin", io.StringIO("sk-handed-over-0123456789\nsomething else\n"))
    model, known = program.make_model(options("--provider", "openai", "--model", "m", "--key-stdin"))
    assert isinstance(model, ChatCompletions) and model._key and model._key.reveal() == "sk-handed-over-0123456789" and known[-1] is model._key
    monkeypatch.setattr(sys, "stdin", io.StringIO("\n"))
    with pytest.raises(ValueError, match="no key in the first line"):
        program.make_model(options("--provider", "openai", "--model", "m", "--key-stdin"))


def test_the_lobby_can_talk_with_a_model_at_home() -> None:
    """On a thread of its own a voice needs nobody. One at home gets its turn from whoever waits."""
    turns: list[int] = []

    class Quiet:
        beside = False

        def step(self) -> bool:
            turns.append(1)
            return False

    from .test_local_player import Lobby, _Client
    place = Lobby("lobby")
    place.client = _Client(place)                                                                   # type: ignore[assignment]
    looks = 0

    def look() -> None:
        nonlocal looks
        looks += 1
        place.ready = looks > 3

    place.on_look = look
    place.guests = [Seat(id=1, kind="human", name="Anna", ready=False)]
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(program.time, "sleep", lambda _: setattr(place.guests[0], "ready", looks > 3))
        program.take_seat(place, options("--join", "10.0.0.5"), "Qwen", lambda _: None, Quiet())     # type: ignore[arg-type]
    assert len(turns) >= 2


@pytest.mark.parametrize("words", [["--join", "10.0.0.5"], ["--host", "--ai", "1"]])
def test_no_match_begins_while_a_model_at_home_looks_for_its_words(words: list[str]) -> None:
    """Everybody else is ready, so the match begins five seconds after we are. A greeting takes a minute, twenty of the game: DEFCON 5 and 4 would be over, and nothing of ours built."""
    from .test_local_player import Lobby, _Client
    place, clock = Lobby("lobby"), [0.0]
    place.client = _Client(place)                                                                   # type: ignore[assignment]
    place.guests = [Seat(id=1, kind="human", name="Anna", ready=True)]
    place.on_look = lambda: setattr(place, "ready", clock[0] >= 5.0)
    place.take_seat = lambda *_, **__: []                                                           # type: ignore[method-assign]

    class Slow:
        beside = False

        def step(self) -> bool:
            clock[0] += 60.0
            return True

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(program.time, "sleep", lambda seconds: clock.__setitem__(0, clock[0] + seconds))
        program.take_seat(place, options(*words), "Qwen", lambda _: None, Slow())                    # type: ignore[arg-type]
    assert clock[0] < 6.0


def test_the_voice_works_beside_the_game() -> None:
    """The real thread, once: it answers although nobody calls it, and ends when it is told to."""
    game, mind = SmallGame(humans=True), Mind(lambda text: {**NOTHING, "to": "t1", "say": "Yes?"})
    from .small_game import seat
    cockpit = seat(game)
    cockpit._autopilot = Autopilot(cockpit.toolbox)
    voice = Voice(cockpit, mind, Budget(prices=Prices(1.0, 1.0, 1.0)), Journal(None, "test"), name="Qwen")
    voice._told.add("hello")
    voice.start()
    time.sleep(0.5)
    game.happen("chat", **{"from": 1, "name": "Red", "to": "private", "text": "Hello?"})
    cockpit.board.refresh()
    until = time.monotonic() + 10.0
    while not game.given("chat") and time.monotonic() < until:
        time.sleep(0.05)
    assert game.given("chat") == [{0: "Yes?", 1: 1}] and voice.budget.paid > 0
    voice.stop()
    assert voice._thread is None and not voice.step()


def test_nobody_says_goodbye_to_an_empty_table() -> None:
    """Whoever closes the game when the match is over does not hear it. The program waited three minutes for him."""
    with Endpoint(WAITS) as server:
        made, _ = table(server, humans=True, stay=20.0)
        voice = made.player.voice
        assert voice is not None
        made.game.phase = "finished"
        for team in made.game.teams:
            team["kind"] = "cpu"
        voice.happened("end", "THE MATCH IS OVER. Say a last word to the others.")
        assert voice.quiet_for() == 0.0, "it has something to say"
        began = time.monotonic()
        made.player._stay(voice)
        assert time.monotonic() - began < 5.0


@pytest.mark.parametrize("window, at_home, humans, told", [(16384, True, True, False), (131072, True, True, True), (131072, True, False, False), (1_000_000, False, True, True)])
def test_whoever_holds_a_lot_and_can_talk_with_somebody_is_told_about_deals(window: int, at_home: bool, humans: bool, told: bool) -> None:
    with Endpoint(WAITS, window=window) as server:
        made, mind = table(server, until=2100.0, humans=humans)
        model = made.player.model
        assert isinstance(model, ChatCompletions)
        if not at_home:
            model.at_home, model.server.window = False, None
        made.play()
    assert ("# DEFCON: the table" in str(server.requests[0]["messages"][0]["content"])) is told


def test_a_voice_at_home_is_not_told_everything_again_with_every_line() -> None:
    chair = Chair(lambda text: {"say": "Aha."})
    chair.spoken("Hello?")
    assert "# DEFCON: the table" in chair.mind.asked[-1][0], "a service keeps it in its cache"
    chair.mind.at_home = True                               # type: ignore[attr-defined]
    chair.spoken("And now?")
    assert "# DEFCON: the table" not in chair.mind.asked[-1][0] and "Silence is a move" in chair.mind.asked[-1][0]
