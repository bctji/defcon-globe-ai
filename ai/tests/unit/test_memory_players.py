"""What the two players make of their memory: a commander and a full player that are started again, asked again, and reminded."""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import pytest

from defcon_ai.autopilot import Autopilot, Reflexes
from defcon_ai.models import Waited
from defcon_ai.player import commander, main as program, memory as memories, persona
from defcon_ai.player.brain import Player, Settings
from defcon_ai.player.budget import Budget, estimate_tokens
from defcon_ai.player.chat_completions import ChatCompletions
from defcon_ai.player.commander import Commander
from defcon_ai.player.journal import Journal
from defcon_ai.player.memory import NOTES, Memory, place_of

from .local_endpoint import Endpoint, call, refuse, say
from .small_game import SmallGame, seat
from .test_memory import another_match
from .test_small_commander import NOTHING, answers


class Desk:
    """A commander with a memory. `Desk(game, ...)` a second time is the same player after his program was started again."""

    def __init__(self, game: SmallGame, server: Endpoint, memory: bool = True, fresh: bool = False, **settings: Any) -> None:
        self.game, self.server, self.log = game, server, io.StringIO()
        model = ChatCompletions(server.model, server.url, effort="none")
        model.check()
        cockpit = seat(game)
        cockpit._autopilot, cockpit._reflexes = Autopilot(cockpit.toolbox), Reflexes(cockpit.toolbox)
        self.memory = Memory(place_of("Qwen")) if memory else None
        self.said = self.memory.enter(cockpit.board, fresh) if self.memory else ""
        self.player = Commander(cockpit, model, Budget(), Journal(None, "test", echo=self.log, memory=self.memory),
                                Settings(**{"name": "Qwen", "eyes_every": 0, "linger": 0.0, "retry_first": 0.0, "min_gap": 0.0, **settings}))
        self.player.tools = {tool.name: tool for tool in self.player._make_tools()}

    def turn(self, at: float | None = None) -> str:
        """One question. Returns the brief, without the form."""
        self.game.time = self.game.time if at is None else at
        self.player.cockpit.board.refresh()
        self.player._take_turn()
        content = self.server.requests[-1]["messages"][-1]["content"]
        return str(content if isinstance(content, str) else content[0]["text"]).split("\n\nANSWER with")[0]

    def leave(self) -> SmallGame:
        assert self.memory is not None
        self.memory.close()
        return self.game


def a_war(time: float = 1900.0, **more: Any) -> SmallGame:
    game = SmallGame(time=time, **more)
    game.happen("phase", phase="connecting")
    return game


def decision(number: int, **orders: Any) -> dict[str, Any]:
    return {"why": f"Reason {number}.", "note": f"Note {number}.", "say": "", **orders}


def test_the_last_decisions_with_their_reasons_are_in_every_brief() -> None:
    with Endpoint(answers(decision(1, first=["t2"]), decision(2), decision(3, silos="all_out"), decision(4, first=["t1"]), NOTHING)) as server:
        desk = Desk(a_war(), server)
        assert "WHAT YOU DECIDED LATELY" not in desk.turn()
        text = desk.turn(1970.0)
        assert 'WHAT YOU DECIDED LATELY:\n  00:31:40 you: first=t2, because "Reason 1."\nYOU hold Europe' in text and text.index("YOUR NOTE") < text.index("WHAT YOU DECIDED LATELY")
        desk.turn(2040.0)
        desk.turn(2110.0)
        assert desk.turn(2180.0).split("WHAT YOU DECIDED LATELY:\n")[1].splitlines()[:3] == [
            '  00:32:50 you changed nothing: "Reason 2."', '  00:34:00 you: silos=all_out, because "Reason 3."', '  00:35:10 you: first=t1, because "Reason 4."']
        assert "Reason 1." not in server.requests[-1]["messages"][-1]["content"]


def test_without_a_memory_everything_is_as_it_was() -> None:
    with Endpoint(answers(decision(1, first=["t2"]), NOTHING)) as server:
        desk = Desk(a_war(), server, memory=False)
        desk.turn()
        text = desk.turn(1970.0)
        assert 'YOUR NOTE from last time, before all that follows: "Note 1."' in text and "DECIDED LATELY" not in text and "THE COURSE" not in text


def test_a_commander_that_is_started_again_has_his_note_his_notebook_and_his_course() -> None:
    with Endpoint(answers(decision(1, first=["t2"]), decision(2, silos="all_out"), decision(3), NOTHING)) as server:
        first = Desk(a_war(), server)
        first.turn()
        first.game.happen("launch", team=2, lon=40.0, lat=55.0)
        first.turn(1970.0)
        again = Desk(first.leave(), server)
        assert "This match is in the memory of Qwen already" in again.said and again.player.note == "Note 2."
        text = again.turn(2100.0)
        assert 'YOUR NOTE from last time, before all that follows: "Note 2."' in text
        assert "YOUR NOTEBOOK, what you wrote down in this match\n  00:31:40 Note 1.\n  00:32:50 Note 2.\n" in text
        course = text.split("THE COURSE SO FAR")[1]
        assert '00:31:40 you: first=t2, because "Reason 1."' in course and "t2 Blue launched his first missile" in course and '00:32:50 you: silos=all_out, because "Reason 2."' in course
        assert "WHAT YOU DECIDED LATELY" not in text, "it stands in the course already"
        after = again.turn(2170.0)
        assert "THE COURSE SO FAR" not in after and "YOUR NOTEBOOK" not in after and '"Reason 3."' in after, "once is enough"


def test_in_another_match_he_only_has_the_lines_from_earlier_ones_and_only_once() -> None:
    with Endpoint(answers(decision(1, first=["t2"]), NOTHING)) as server:
        desk = Desk(a_war(), server)
        assert "EARLIER MATCHES" not in desk.turn(), "there were none"
        after = Desk(another_match(desk.leave(), 1900.0), server)
        text = after.turn()
        assert "FROM YOUR NOTEBOOK, EARLIER MATCHES. They are over, and t1, t2 and so on were others then\n  2" in text and "    00:31:40 Note 1." in text
        assert "YOUR NOTE from last time" not in text and "THE COURSE SO FAR" not in text and after.player.note == "Wait for Blue to fire."
        assert "EARLIER MATCHES" not in after.turn(1970.0)


def test_who_wants_to_begin_afresh_is_told_nothing_of_this_match() -> None:
    with Endpoint(answers(decision(1, first=["t2"]), NOTHING)) as server:
        desk = Desk(a_war(), server)
        desk.turn()
        fresh = Desk(desk.leave(), server, fresh=True)
        text = fresh.turn(1970.0)
        assert "Note 1." not in text and "Reason 1." not in text and "left aside" in fresh.said


def test_his_course_comes_again_at_its_interval_and_not_before() -> None:
    with Endpoint(answers(*(decision(number) for number in range(1, 9)))) as server:
        desk = Desk(a_war(), server, refresh=10.0)
        desk.turn()
        assert ["THE COURSE SO FAR" in desk.turn(1900.0 + 60 * minutes) for minutes in (2, 5, 9.9, 10, 12, 19, 20.5)] == [False, False, False, True, False, False, True]
        never = Desk(desk.leave(), server, refresh=0.0)
        assert ["THE COURSE SO FAR" in never.turn(3400.0 + 60 * minutes) for minutes in (0, 30, 90)] == [True, False, False], "but always after a new start"


def test_what_he_has_not_answered_he_has_not_read() -> None:
    """The first question after a new start finds a server that is just starting. The next one has it all again."""
    def script(body: dict[str, Any], number: int) -> Any:
        return refuse(503, "Loading model") if number == 1 else say(json.dumps(decision(number)))

    with Endpoint(script) as server:
        desk = Desk(a_war(), server)
        desk.turn()
        again = Desk(desk.leave(), server)
        assert "THE COURSE SO FAR" in again.turn(1970.0) and again.player.away_until is not None
        assert "THE COURSE SO FAR" in again.turn(2040.0) and again.player.away_until is None
        assert "THE COURSE SO FAR" not in again.turn(2110.0)


def test_what_he_knows_of_the_others_and_has_said_himself_comes_back() -> None:
    talk = {"why": "He wants peace.", "say": "Why not.", "remember": "Blue wants peace, 4 of 10.", "change": "no"}
    with Endpoint(answers(NOTHING, talk, NOTHING)) as server:
        desk = Desk(a_war(humans=True), server)
        desk.turn()
        desk.game.happen("chat", **{"from": 2, "to": "private", "text": "Peace?"})
        assert "Somebody has spoken to you" in desk.turn(1970.0)
        again = Desk(desk.leave(), server)
        assert again.player.notes.lines() == ["[00:32] Blue wants peace, 4 of 10."] and again.player._mine == [(1970.0, "t2", "Why not.")]
        assert again.player.note == "Wait for Blue to fire.", "what he noted about Blue is no note to himself"
        text = again.turn(2100.0)
        assert '00:31:40 t2 Blue to you alone: "Peace?"' in text and '00:32:50 you to t2: "Why not."' in text and "NOTED EARLIER about the others:\n  [00:32] Blue wants peace, 4 of 10." in text


def test_all_that_happens_while_he_is_away_is_on_the_tape_once() -> None:
    with Endpoint(answers(NOTHING)) as server:
        desk = Desk(a_war(humans=True), server)
        desk.game.happen("chat", **{"from": 1, "to": "public", "text": "Good evening."})
        desk.turn()
        game = desk.leave()
        game.time = 1950.0
        game.happen("chat", **{"from": 2, "to": "public", "text": "Where is he?"})
        again = Desk(game, server)
        again.turn(1970.0)
        again.turn(2040.0)
        assert again.memory is not None and [line.split(": ", 1)[1] for line in again.memory.talk(10)] == ['"Good evening."', '"Where is he?"']


def test_the_past_does_not_take_the_room_of_the_present() -> None:
    """A server that holds 4,096 tokens has to hold a picture and an answer as well. Reasons of a small model can be as long as its form allows."""
    long = {"why": " ".join(["because"] * 32), "note": " ".join(["remember"] * 35), "say": "", "first": ["t2"]}
    with Endpoint(answers(long), window=4096) as server:
        bare = Desk(a_war(), server, memory=False)
        for number in range(8):
            before = bare.turn(1900.0 + 60 * number)
        desk = Desk(a_war(), server, refresh=5.0)
        extra = {"always": 0, "again": 0}
        for number in range(12):
            text = desk.turn(1900.0 + 60 * number)
            past = text[text.index("before all that follows"):text.index("YOU hold")] if "before all that follows" in text else ""
            kind = "again" if "THE COURSE" in text else "always"
            extra[kind] = max(extra[kind], estimate_tokens(past) - estimate_tokens(long["note"]) - 10)
        assert 0 < extra["always"] <= commander.LATELY_ROOM + 10 and extra["always"] < extra["again"] <= commander.NOTEBOOK + commander.SHORT_COURSE + 10
        assert estimate_tokens(before) < 700


# ---------------------------------------------------------------------------------------------------------------------
# From the command line


@pytest.mark.parametrize("words, place", [
    (["--provider", "openai", "--model", "m"], "Vera/Bo"), (["--provider", "openai", "--model", "m", "--memory", "Other"], "Other"), (["--provider", "openai", "--model", "m", "--memory", "off"], None),
    (["--provider", "openai", "--model", "m", "--no-log"], None), (["--provider", "openai", "--model", "m", "--no-log", "--memory", "Other"], "Other"), (["--autopilot"], None),
])
def test_every_player_has_a_place_unless_nobody_could_use_it(words: list[str], place: str | None) -> None:
    arguments = program.build_parser().parse_args(words)
    model, secrets = program.make_model(arguments)
    memory = program.memory_of(arguments, "Vera/Bo", model, secrets)
    assert (memory.place if memory else None) == (place_of(place, only_a_name=True) if place else None)


def test_a_place_can_be_named_by_its_path(tmp_path: Path) -> None:
    arguments = program.build_parser().parse_args(["--provider", "openai", "--model", "m", "--memory", str(tmp_path / "Vera")])
    memory = program.memory_of(arguments, "Bo", *program.make_model(arguments))
    assert memory is not None and memory.place == tmp_path / "Vera" and memory.place.name + "/" + NOTES == "Vera/notes.md"


# ---------------------------------------------------------------------------------------------------------------------
# The full player


class Table:
    """A full player with a memory. Time passes when it waits, 30 seconds at a time. `Table(server, game=...)` with the game of another one is the same player, started again."""

    def __init__(self, server: Endpoint, until: float = 2600.0, game: SmallGame | None = None, memory: bool = True, fresh: bool = False, **settings: Any) -> None:
        self.server, self.until, self.log = server, until, io.StringIO()
        self.game = game or a_war(humans=True)
        model = ChatCompletions(server.model, server.url, effort="none")
        model.check()
        self.cockpit = seat(self.game)
        self.cockpit._autopilot, self.cockpit._reflexes = Autopilot(self.cockpit.toolbox), Reflexes(self.cockpit.toolbox)
        self.game.wait = self.wait                                      # type: ignore[method-assign]
        self.memory = Memory(place_of("Qwen")) if memory else None
        self.said = self.memory.enter(self.cockpit.board, fresh) if self.memory else ""
        self.player = Player(self.cockpit, model, Budget(), Journal(None, "test", echo=self.log, memory=self.memory),
                             Settings(**{"name": "Qwen", "eyes_every": 0, "linger": 0.0, "retry_first": 0.0, "min_gap": 0.0, "min_game_gap": 0.0, "stay": 0.0, "refresh": 0.0, **settings}))

    def wait(self, *_: Any, **__: Any) -> Waited:
        self.game.time += 30.0
        if self.game.time >= self.until:
            self.game.phase = "finished"
        self.cockpit.board.refresh()
        return Waited(reason="timeout", time=self.game.time, last=len(self.game.happened))

    def play(self) -> "Table":
        self.player.play()
        return self

    def leave(self) -> SmallGame:
        """The program ends in the middle of the match, and the game goes on."""
        assert self.memory is not None
        self.memory.close()
        self.game.phase = "playing"
        self.game.wait = SmallGame.wait.__get__(self.game)              # type: ignore[method-assign]
        return self.game


def plays(*turns: Any, words: str = "I wait and see.") -> Any:
    """A model with tools: these calls, turn after turn, and then only `wait`. Every call has an id of its own."""
    def script(body: dict[str, Any], number: int) -> Any:
        calls = turns[number] if number < len(turns) else [("wait", {"seconds": 60})]
        return say(f"Answer {number}. {words}", *(call(name, id=f"call_{number}_{index}", **arguments) for index, (name, arguments) in enumerate(calls)))
    return script


WAIT = ("wait", {"seconds": 60})


def check_shape(messages: list[dict[str, Any]]) -> None:
    """What every server insists on: the premise first, then somebody else and the model in turns, and every result right behind its call."""
    assert [entry["role"] for entry in messages].count("system") == 1 and messages[0]["role"] == "system" and messages[-1]["role"] in ("user", "tool")
    open_calls: set[str] = set()
    before = "system"
    for entry in messages[1:]:
        if entry["role"] == "tool":
            assert entry["tool_call_id"] in open_calls, "a result without its call"
            open_calls.discard(entry["tool_call_id"])
        else:
            assert not open_calls, "a call without its result"
            assert entry["role"] != before or before == "system", f"two of {before} in a row"
            open_calls = {one["id"] for one in entry.get("tool_calls") or []}
        before = entry["role"]
    assert not open_calls


def answers_in(request: dict[str, Any]) -> list[str]:
    return [entry["content"].split(".")[0] for entry in request["messages"] if entry["role"] == "assistant"]


def last_words(request: dict[str, Any]) -> str:
    return str(request["messages"][-1]["content"])


def test_the_tools_note_and_recall_come_with_a_memory() -> None:
    turns = [[("note", {"text": "Blue promised  not to\nfire."}), ("note", {"text": "x" * 401}), ("note", {"text": " "}), WAIT],
             [("recall", {"about": "blue"}), ("recall", {}), ("recall", {"about": "elephant"}), WAIT]]
    with Endpoint(plays(*turns)) as server:
        table = Table(server, until=2000.0).play()
        assert [tool["function"]["name"] for tool in server.requests[0]["tools"]][-4:] == ["plan", "note", "recall", "wait"]
        assert "write down with `note`" in server.requests[0]["messages"][0]["content"] and "your plan is all that you get back" not in server.requests[0]["messages"][0]["content"]
        told = {entry["tool_call_id"]: entry["content"] for request in server.requests for entry in request["messages"] if entry["role"] == "tool"}
        assert told["call_0_0"] == "Noted." and "a note has 400 at most" in told["call_0_1"] and "The note is empty." in told["call_0_2"]
        assert "(your notebook) 00:31:40 Blue promised not to fire." in told["call_1_0"] and "YOUR NOTEBOOK" in told["call_1_1"] and "Nothing in your memory" in told["call_1_2"]
        assert table.memory is not None and table.memory.last_note == "Blue promised not to fire." and "NOTED Blue promised not to fire." in table.log.getvalue()
    with Endpoint(plays()) as server:
        Table(server, until=2000.0, memory=False).play()
        assert [tool["function"]["name"] for tool in server.requests[0]["tools"]][-2:] == ["plan", "wait"] and "your plan is all that you get back" in server.requests[0]["messages"][0]["content"]


@pytest.mark.parametrize("window, limit, until", [(16384, 11884, 9000.0), (32768, 26215, 20000.0)])
def test_a_new_conversation_goes_on_with_the_end_of_the_old_one(window: int, limit: int, until: float) -> None:
    """The premise at the head, what is newest at the end, word for word, and between them what the model's own record makes of the middle."""
    turns = [[("plan", {"text": "Blue first, then Red."}), ("note", {"text": "Blue promised peace."}), ("order", {"units": ["u11"], "action": "set_state", "state": "active"}), WAIT]]
    with Endpoint(plays(*turns, words="A long thought about the war. " * 40), window=window) as server:
        table = Table(server, until=until, context_limit=limit).play()
        assert set(server.answers) == {200} and table.player.gone is None
        begun = [number for number, request in enumerate(server.requests) if number and len(request["messages"]) <= len(server.requests[number - 1]["messages"])]
        assert len(begun) >= 2 and all(later - earlier > 3 for earlier, later in zip(begun, begun[1:])), "and it does not begin anew at every turn"
        for request in server.requests:
            check_shape(request["messages"])
        for number in begun:
            before, messages = server.requests[number - 1], server.requests[number]["messages"]
            kept = answers_in(server.requests[number])
            assert messages[0] == before["messages"][0], "the same premise"
            head = messages[1]["content"]
            assert head.startswith("The older part of this conversation was dropped to keep it short. This is what your own record says about it.")
            assert "00:31:40 Blue promised peace." in head and "THE COURSE SO FAR" in head and "00:31:40 you: order" in head, "what was done longest ago is told shortest"
            assert 1 <= len(kept) <= 4 and kept[-1] == f"Answer {number - 1}" and kept == [f"Answer {one}" for one in range(number - len(kept), number)]
            assert messages[2:-2] == before["messages"][len(before["messages"]) - len(messages[2:-2]) + 1:] or len(kept) == 1 or messages[2] in before["messages"], "word for word"
            assert "This is the full situation again." in last_words(server.requests[number]) and "YOUR PLAN, as you wrote it down\n  Blue first, then Red." in last_words(server.requests[number])
        for earlier, later in zip(server.requests, server.requests[1:]):
            if len(later["messages"]) > len(earlier["messages"]):
                assert later["messages"][:len(earlier["messages"])] == earlier["messages"], "within a conversation nothing is ever changed, only added"
        assert "in it word for word." in table.log.getvalue() and "which `recall` finds)" in server.requests[begun[-1]]["messages"][1]["content"]


def test_without_a_memory_the_last_answers_stay_all_the_same() -> None:
    with Endpoint(plays(words="A long thought about the war. " * 40)) as server:
        Table(server, until=6000.0, context_limit=11884, memory=False).play()
        heads = [request["messages"][1]["content"] for request in server.requests if len(answers_in(request)) and request["messages"][1]["content"].startswith("The older part")]
        assert heads and all(head.endswith("Below stand your last answers and what followed them, word for word.") for head in heads)
        for request in server.requests:
            check_shape(request["messages"])
        none = Endpoint(plays(words="A long thought about the war. " * 40))
    with none as server:
        Table(server, until=6000.0, context_limit=11884, keep=0).play()
        assert all(not answers_in(request) or answers_in(request)[0] == "Answer 0" or "This is the full situation again." in request["messages"][1]["content"] for request in server.requests)


@pytest.mark.parametrize("window", [7000, 9000, 12000])
def test_a_server_that_holds_less_than_it_says_is_given_what_fits(window: int) -> None:
    """The end of the old conversation is the first thing that a new one goes without, and only then a part of the instructions."""
    turns = [[("note", {"text": "Blue promised peace."}), WAIT]] * 4        # Whose first requests may be refused, before the model has said anything
    with Endpoint(plays(*turns, words="A long thought about the war. " * 40), kind="hearth", tells=False, window=window) as server:
        table = Table(server, until=7000.0, context_limit=60000).play()
        log = table.log.getvalue()
        assert 400 in server.answers and server.answers[-1] == 200 and table.player.gone is None and "AUTOPILOT" not in log
        assert server.answers.count(400) <= 4, "it does not run into the wall at every turn"
        for request, code in zip(server.requests, server.answers):
            check_shape(request["messages"])
        assert any(code == 200 and "Blue promised peace." in str(request["messages"][1:]) for request, code in list(zip(server.requests, server.answers))[-3:])


def test_what_could_not_be_used_is_not_carried_over() -> None:
    def script(body: dict[str, Any], number: int) -> Any:
        return say("Half an ans", finish="length") if number == 2 else plays()(body, number)

    with Endpoint(script) as server:
        Table(server, until=2400.0).play()
        begins = next(request for number, request in enumerate(server.requests) if number > 2)
        assert not answers_in(begins) and "dropped to keep it short. This is the full situation again." in last_words(begins)
        check_shape(begins["messages"])


def test_a_full_player_that_is_started_again_goes_on_where_he_was() -> None:
    turns = [[("plan", {"text": "Blue first, then Red."}), ("note", {"text": "Blue promised peace."}), ("command", {"release": "when_attacked", "first": ["t2"]}), WAIT]]
    with Endpoint(plays(*turns)) as server:
        first = Table(server, until=2000.0, staff=True).play()
        game = first.leave()
        again = Table(server, until=game.time + 100.0, game=game, staff=True)
        assert "in the memory of Qwen already" in again.said and again.player.plan_text == "Blue first, then Red."
        asked = len(server.requests)
        again.play()
        text = last_words(server.requests[asked])
        assert text.startswith("You are in the middle of this match: you have played it until now, and were interrupted.")
        assert "YOUR PLAN, as you wrote it down\n  Blue first, then Red." in text and "  00:31:40 Blue promised peace." in text and "THE COURSE SO FAR" in text and "command(release=" in text
        orders = again.cockpit.autopilot.doctrine
        assert orders.release == "when_attacked" and orders.first == ["t2"] and orders.dead_hand == "armed", "his own orders are in force again, and not those of the first minute"
        assert not again.player._undecided
        fresh = Table(server, until=again.leave().time + 100.0, game=again.game, fresh=True, staff=True)
        asked = len(server.requests)
        fresh.play()
        assert "Blue promised" not in last_words(server.requests[asked]) and fresh.cockpit.autopilot.doctrine.release == "hold"


def test_a_commander_that_is_started_again_has_his_orders_in_force() -> None:
    """Asked the same question with its own orders in force again, a small model stopped a false strike six times out of six, and only once when it was merely told."""
    with Endpoint(answers(decision(1, first=["t2"]), NOTHING)) as server:
        desk = Desk(a_war(), server, orders={"release": "hold"})
        assert "Your leadership gave the orders below before you took command." in desk.turn()
        again = Desk(desk.leave(), server)
        assert again.player.cockpit.autopilot.doctrine.release == "hold" and again.player.cockpit.autopilot.doctrine.first == ["t2"]
        text = again.turn(1970.0)
        assert "You have commanded this match until now, and were interrupted. Your own orders are in force again." in text and "YOUR ORDERS IN FORCE: Nuclear weapons: not until this order is changed." in text
        assert "Your own orders are in force again" not in again.turn(2040.0)


def test_a_target_that_is_gone_does_not_set_the_missiles_free() -> None:
    """Whoever had a silo first on his list, and has destroyed it since, must find "hold" in force again all the same. All orders were refused because of that one name."""
    with Endpoint(answers(decision(1, first=["t2"]), NOTHING)) as server:
        desk = Desk(a_war(), server, orders={"release": "hold", "dead_hand": "armed"})
        desk.turn()
        desk.player.journal.write("orders", 1950.0, 1, text="", changed={"first": ["e201", "t2"], "spare": ["e999"]}, by="model")
        game = desk.leave()
        game.enemies, game.time = [enemy for enemy in game.enemies if enemy["id"] != 201], 1960.0
        again = Desk(game, server)
        orders = again.player.cockpit.autopilot.doctrine
        assert orders.release == "hold" and orders.dead_hand == "armed" and orders.first == ["t2"] and orders.spare == []


def test_an_order_that_makes_no_sense_any_more_does_not_take_the_others_with_it() -> None:
    """The tape may be from another version of the rules."""
    with Endpoint(answers(NOTHING)) as server:
        desk = Desk(a_war(), server, orders={"release": "hold"})
        desk.turn()
        desk.player.journal.write("orders", 1900.0, 1, text="", changed={"mood": "grim", "silos": "sing", "aim": "cities"}, by="model")
        again = Desk(desk.leave(), server)
        assert again.player.cockpit.autopilot.doctrine.release == "hold" and again.player.cockpit.autopilot.doctrine.aim == "cities"
        assert again.log.getvalue().count("An order of before could not be given again") == 2


def test_the_first_message_of_another_match_has_the_lines_from_earlier_ones() -> None:
    with Endpoint(plays([("note", {"text": "Red keeps his word."}), WAIT])) as server:
        game = Table(server, until=2000.0).play().leave()
        asked = len(server.requests)
        Table(server, until=2100.0, game=another_match(game, 1900.0)).play()
        text = last_words(server.requests[asked])
        assert "FROM YOUR NOTEBOOK, EARLIER MATCHES" in text and "00:31:40 Red keeps his word." in text and "YOUR PLAN" not in text and "THE COURSE SO FAR" not in text


def test_what_the_memory_brings_comes_again_if_it_did_not_arrive() -> None:
    starting = [False]

    def script(body: dict[str, Any], number: int) -> Any:
        return refuse(503, "Loading model") if starting[0] else plays([("note", {"text": "Blue promised peace."}), WAIT])(body, number)

    with Endpoint(script) as server:
        game = Table(server, until=1950.0).play().leave()
        again, asked, starting[0] = Table(server, until=2600.0, game=game, refresh=20.0), len(server.requests), True
        again.player.tools = {tool.name: tool for tool in again.player._make_tools()}
        again.player._take_turn()
        starting[0] = False
        again.play()
        assert server.answers[asked:asked + 2] == [503, 200], server.answers
        for number in (asked, asked + 1):
            text = last_words(server.requests[number])
            assert "00:31:40 Blue promised peace." in text and "THE COURSE SO FAR" in text and "A REMINDER" not in text, "all of it, and nothing twice"


def test_a_reminder_that_did_not_arrive_comes_again_with_all_that_was_in_it() -> None:
    wrong = ("order", {"units": ["u999"], "action": "set_state", "state": "active"})
    failed: list[int] = []

    def script(body: dict[str, Any], number: int) -> Any:
        if "A REMINDER" in str(body["messages"][-1]["content"]) and not failed:
            failed.append(number)
            return refuse(503, "Loading model")
        return plays([wrong, WAIT])(body, number)

    with Endpoint(script, window=131072) as server:
        Table(server, until=3000.0, refresh=10.0).play()
        reminded = [number for number, request in enumerate(server.requests) if "A REMINDER" in last_words(request)]
        assert reminded[:2] == [failed[0], failed[0] + 1] and all("you called order once" in last_words(server.requests[number]) for number in reminded[:2])


def test_a_commander_who_takes_over_knows_what_the_full_player_did() -> None:
    """When a server turns out to hold too little for all tools, the match goes on with short questions (main.py)."""
    with Endpoint(plays([("note", {"text": "Blue promised peace."}), ("order", {"units": ["u11"], "action": "set_state", "state": "active"}), WAIT])) as server:
        table = Table(server, until=2000.0).play()
        table.game.phase = "playing"
        table.cockpit.board.refresh()
        player = Commander(table.cockpit, table.player.model, Budget(), table.player.journal, Settings(name="Qwen", eyes_every=0))
        player.tools = {tool.name: tool for tool in player._make_tools()}
        text = player._compose().text
        assert "You have commanded this match until now" in text and "00:31:40 Blue promised peace." in text and "you: order(" in text and player.note == "Blue promised peace."


def test_the_model_is_reminded_at_its_interval_and_not_before() -> None:
    wrong = ("order", {"units": ["u999"], "action": "set_state", "state": "active"})
    turns = [[("plan", {"text": "Blue first."}), ("note", {"text": "Blue promised peace."}), wrong, wrong, WAIT]]
    with Endpoint(plays(*turns), window=131072) as server:
        table = Table(server, until=4200.0, refresh=10.0, personality="gambler").play()
        clocks = [text.split("HOW IT STANDS at ")[1][:5].split(":") for request in server.requests if "A REMINDER" in (text := last_words(request))]
        times = [60 * int(hours) + int(minutes) for hours, minutes in clocks]
        assert times[0] == 42 and all(10 <= later - earlier <= 12 for earlier, later in zip(times, times[1:])) and len(times) == 3, "ten minutes after the first message, which came at 31:40"
        first = next(last_words(request) for request in server.requests if "A REMINDER" in last_words(request))
        report, _, reminder = first.partition("\n\nA REMINDER, because this conversation has grown long\n")
        assert report and "\n\n" not in reminder, "it is the end of the message"
        assert reminder.startswith("You are Qwen, a player in a match of DEFCON, and you play to win. You are reckless and cheerful.")
        assert "- DEFCON 1: Nuclear weapons, MIRVs and doomsday missiles too." in reminder and "YOU hold Europe" in reminder and "YOUR PLAN: Blue first." in reminder and "  00:31:40 Blue promised peace." in reminder
        assert "you called order twice in a way that was refused:" in reminder and estimate_tokens(reminder) < 900
        assert "in a way that was refused" not in [last_words(request) for request in server.requests if "A REMINDER" in last_words(request)][1], "every mistake is told once"
        for earlier, later in zip(server.requests, server.requests[1:]):
            assert later["messages"][:len(earlier["messages"])] == earlier["messages"], "it is added at the end and stays there"
        assert table.player.gone is None
    with Endpoint(plays(), window=131072) as server:
        Table(server, until=6000.0, refresh=0.0).play()
        assert not any("A REMINDER" in last_words(request) for request in server.requests)


def test_a_new_conversation_is_a_reminder_too() -> None:
    with Endpoint(plays(words="A long thought about the war. " * 40)) as server:
        Table(server, until=9000.0, context_limit=11884, refresh=30.0).play()
        assert not any("A REMINDER" in last_words(request) for request in server.requests), "it began anew before the half hour was over, each time"


def test_every_turn_can_be_put_together_anew() -> None:
    """For a small window: never more than the premise, the record, the last exchanges and the situation, at the end of a match as at its beginning."""
    turns = [[("note", {"text": "Blue promised peace."}), WAIT]]
    with Endpoint(plays(*turns)) as server:
        table = Table(server, until=5000.0, sliding=True, keep=2, context_limit=11884).play()
        assert len(server.requests) > 30 and set(server.answers) == {200}
        for number, request in enumerate(server.requests[3:-1], 3):
            check_shape(request["messages"])
            assert answers_in(request) == [f"Answer {number - 2}", f"Answer {number - 1}"] and "Blue promised peace." in request["messages"][1]["content"] and "YOU" in last_words(request)
        lengths = [sum(len(str(entry["content"])) for entry in request["messages"]) for request in server.requests[5:-1]]
        assert max(lengths) - min(lengths) < 6000 and table.log.getvalue().count("NEW_CONVERSATION") == 0


@pytest.mark.parametrize("asked, profile, limit, minutes", [(None, "commander", 60000, 20.0), (None, "full", 60000, 15.0), (None, "full", 11884, 20.0), (7.0, "full", 60000, 7.0), (0.0, "commander", 24000, 0.0), (-3.0, "full", 60000, 0.0)])
def test_how_often_a_model_is_reminded(asked: float | None, profile: str, limit: int, minutes: float) -> None:
    assert program.refresh_of(asked, profile, limit) == minutes


def test_every_sentence_that_is_told_again_is_in_the_rules() -> None:
    """The reminder finds them by their beginnings. Whoever rewrites the rules must not lose them without noticing."""
    for level, beginnings in persona.AGAIN.items():
        told = persona.rules_again(level)
        assert len(told) == len(beginnings) + 1 and told[0].startswith(f"DEFCON {level}: ") and "The same" not in told[0] and "**" not in "".join(told)
        assert estimate_tokens(persona.reminder("Vera", "sporting", level)) < 420


def test_the_whole_program_twice_in_the_same_match(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    game = a_war(humans=True)
    game.timeout = 10.0                                                 # type: ignore[attr-defined]
    places: list[Any] = []

    def cockpit(*_: Any, **__: Any) -> Any:
        places.append(seat(game))
        places[-1]._autopilot, places[-1]._reflexes = Autopilot(places[-1].toolbox), Reflexes(places[-1].toolbox)
        return places[-1]

    def ends_after(turns: int, how: Any) -> Any:
        def wait(*_: Any, **__: Any) -> Waited:
            nonlocal turns
            turns -= 1
            game.time += 60.0
            assert turns > -20, "it does not see that the match is over"
            if turns < 0:
                how()
            places[-1].board.refresh()
            return Waited(reason="timeout", time=game.time, last=len(game.happened))
        return wait

    def killed() -> None:
        raise program.Stopped("SIGTERM")

    monkeypatch.setattr(program, "Cockpit", cockpit)
    monkeypatch.setattr(program.time, "sleep", lambda _: None)
    turns = [[("plan", {"text": "Blue first."}), ("note", {"text": "Blue promised peace."}), WAIT]]
    with Endpoint(plays(*turns)) as server:
        words = ["--provider", "openai", "--base-url", server.url, "--model", "local", "--no-check", "--profile", "full", "--no-voice", "--name", "Vera", "--log", str(tmp_path), "--eyes", "off"]
        game.wait = ends_after(4, killed)                               # type: ignore[method-assign]
        assert program.main(words) == 143
        assert f"MEMORY What happens in this match is kept in the memory of Vera ({place_of('Vera')})." in capsys.readouterr().err
        asked = len(server.requests)
        game.wait = ends_after(4, lambda: setattr(game, "phase", "finished"))       # type: ignore[method-assign]
        assert program.main(words) == 0
        told = capsys.readouterr().err
        assert "MEMORY This match is in the memory of Vera already" in told and "The memory of" not in told
        assert "Blue promised peace." in last_words(server.requests[asked]) and "THE COURSE SO FAR" in last_words(server.requests[asked])
        assert program.main([*words, "--memory", "off", "--fresh"]) == 2 or "MEMORY" not in capsys.readouterr().err
    assert not (place_of("Vera") / "in-use.json").exists(), "the place is free again"
    data, _ = memories.tell("Vera")
    assert data["plan"] == "Blue first." and data["notes"] == ["- 00:31:40 Blue promised peace."] and len(memories.tell(None)[0][0]["matches"]) == 1 and "won" in data["course"][-1]
