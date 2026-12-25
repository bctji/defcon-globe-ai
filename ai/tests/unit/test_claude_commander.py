"""Claude as the commander: what a question to Anthropic's service looks like, what becomes of every way in which it can end and what each of them costs, and whole matches.

The service is the stand-in of test_harden_claude.py, here also as strict with the form of an answer as the real one says that it is, and it counts what it has to prepare and what it finds in
its cache. Nothing leaves the computer, and no key is needed.
"""

from __future__ import annotations

import dataclasses
import io
import itertools
import json
import random
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Iterator

import pytest

pytest.importorskip("anthropic", reason="comes with the part [anthropic] of this package")

from defcon_ai import doctrine
from defcon_ai.autopilot import Autopilot, Reflexes
from defcon_ai.cockpit import Cockpit
from defcon_ai.doctrine import Doctrine
from defcon_ai.models import Picture, Status
from defcon_ai.player import brain, commander
from defcon_ai.player import main as program
from defcon_ai.player.brain import Settings
from defcon_ai.player.budget import Budget, Prices
from defcon_ai.player.claude import Claude
from defcon_ai.player.commander import Commander
from defcon_ai.player.journal import Journal
from defcon_ai.player.keys import Secret
from defcon_ai.player.model import Message, ModelFailure
from defcon_ai.player.orders import read
from defcon_testkit import defect
from defcon_testkit.tape import tape
from defcon_testkit.world import RecordedClient, World

from .local_endpoint import Endpoint, say
from .small_game import SmallGame, seat
from .test_harden_claude import MODEL, OVERLOADED, SPARE, WAIT, Answer, Page, Refusal, Service, attempt, handed_over, text, thought, used
from .test_harden_claude import alone  # noqa: F401 - whatever this computer knows of the real service is out of reach of every test here
from .test_small_commander import NOTHING, STRIKE, Desk

PICTURE = Picture(format="png", width=1456, height=728, data="iVBORw0KGgo=")
LATE = 6.0                              # Seconds that a busy computer may lose in between
LEAST = 512                             # Tokens that the beginning of a request must have so that the service keeps it for MODEL
Script = Callable[[dict[str, Any], int], "Answer | Refusal | Page"]

# ---------------------------------------------------------------------------------------------------------------------
# The stand-in

# All that a schema may have in it, as far as the documentation says. A measure for a number, a text or a list is refused, and so is every word that is not JSON Schema
KNOWN = {"type", "properties", "required", "additionalProperties", "items", "enum", "const", "anyOf", "allOf", "$ref", "$defs", "description", "title"}


def refused(schema: dict[str, Any]) -> str:
    """What the service has against a schema. Empty if it takes it."""
    strange = sorted(set(schema) - KNOWN)
    if strange:
        return f"For '{schema.get('type')}' type, {', '.join(strange)} is not supported"
    if schema.get("type") == "object" and schema.get("additionalProperties") is not False:
        return "For 'object' type, 'additionalProperties' must be explicitly set to false"
    parts = [*schema.get("properties", {}).values(), *([schema["items"]] if "items" in schema else []), *schema.get("anyOf", [])]
    return next(filter(None, map(refused, parts)), "")


def allows(schema: dict[str, Any], value: Any) -> bool:
    """Whether an answer keeps to a schema. The service promises that every complete one does."""
    if "enum" in schema:
        return value in schema["enum"]
    if schema["type"] == "object":
        return set(schema["required"]) <= set(value) <= set(schema["properties"]) and all(allows(schema["properties"][name], part) for name, part in value.items())
    return all(allows(schema["items"], part) for part in value) if schema["type"] == "array" else isinstance(value, str)


@dataclass
class Declined(Answer):
    """An answer of the service that says why there is none."""

    stop: str | None = "refusal"
    about: dict[str, Any] = field(default_factory=lambda: {"type": "refusal", "category": "cyber", "explanation": None})


class Counsel(Service):
    """The stand-in for a commander's questions. An answer can also come from a function that sees the request, and how many there were before it.

    It keeps books as the documentation says that the real one works. A form that it has not seen has to be compiled. What stands in front of a mark is kept, and found again if it is the same to
    the letter, the form of the answer included, unless it is shorter than LEAST. An answer with `usage={}` costs what comes of that."""

    def __init__(self, *script: Answer | Refusal | Page | Script) -> None:
        super().__init__(*script)               # type: ignore[arg-type]
        self.forms: list[str] = []              # Each one that had to be compiled
        self.bills: list[dict[str, int]] = []   # What each answer has used
        self._cache: set[str] = set()
        self._about: dict[str, Any] | None = None

        class Handler(self._server.RequestHandlerClass):        # type: ignore[name-defined, misc]
            def do_GET(self) -> None:  # noqa: N802 - whether there is such a model
                self.whole(200, json.dumps({"type": "model", "id": MODEL, "display_name": "Claude Opus 5.6", "created_at": "2026-12-01T00:00:00Z"}))

        self._server.RequestHandlerClass = Handler

    def complaint(self, body: dict[str, Any], betas: str) -> str | None:
        wrong = refused(form(body)) if "format" in body.get("output_config", {}) else ""
        return f"output_config.format.schema: {wrong}" if wrong else super().complaint(body, betas)

    def play(self, handler: Any, act: Any, body: dict[str, Any]) -> None:
        act = act(body, len(self.requests) - 1) if callable(act) else act
        if isinstance(act, Refusal):
            return handler.whole(act.status, json.dumps(act.body()), act.headers)
        if isinstance(act, Page):
            return handler.whole(200, act.body, {"content-type": act.kind})
        counted = self.count(body)
        act = act if act.usage else dataclasses.replace(act, usage=counted)
        self.bills.append(act.usage)
        self._about = act.about if isinstance(act, Declined) else None
        return super().play(handler, act, body)

    def count(self, body: dict[str, Any]) -> dict[str, int]:
        """What it has to prepare for a request, and what it counts for it. Four characters are a token."""
        wanted = json.dumps(body.get("output_config", {}).get("format"))
        if wanted != "null" and wanted not in self.forms:
            self.forms.append(wanted)
        front, brief = json.dumps([body["model"], wanted, body["system"]]), body["messages"][-1]["content"]
        kept, rest = len(front) // 4, sum(1352 if part["type"] == "image" else len(part["text"]) // 4 for part in brief)
        if kept < LEAST or not any("cache_control" in part for part in body["system"]):
            return used(kept + rest, 600)
        known = front in self._cache
        self._cache.add(front)
        return used(rest, 600, read=kept) if known else used(rest, 600, written=kept)

    def pieces(self, message: dict[str, Any]) -> Iterator[tuple[str, dict[str, Any]]]:      # type: ignore[override]
        for name, data in Service.pieces(message):
            if name == "message_delta" and self._about:
                data["delta"]["stop_details"] = self._about
            yield name, data


def form(request: dict[str, Any]) -> dict[str, Any]:
    """The schema to which an answer shall be held."""
    return dict(request["output_config"]["format"]["schema"])


def named(body: dict[str, Any]) -> list[str]:
    """The keys that a question names, in its words."""
    return re.findall(r'^  "(\w+)": ', Table.words(body), re.MULTILINE)


def writes(decision: dict[str, Any], **more: Any) -> Answer:
    """What Claude writes: a thought, and then the object, whatever is in it."""
    return Answer([thought("Blue has more people than Red."), text(json.dumps(decision))], **more)


def says(decision: dict[str, Any], **more: Any) -> Script:
    """The same from a Claude who has read the question: what it does not name is not in his answer."""
    return lambda body, _: writes({name: value for name, value in decision.items() if name in named(body)}, **more)


def sse(*events: tuple[str, dict[str, Any]]) -> Page:
    """A stream with these events in it, whatever they are."""
    return Page("".join(f"event: {name}\ndata: {json.dumps({'type': name, **data})}\n\n" for name, data in events), "text/event-stream")


def dollars(*answers: dict[str, int]) -> float:
    """What they cost at the list price of claude-opus-5-6, by hand."""
    return sum(one["input_tokens"] * 4 + one["output_tokens"] * 20 + one["cache_read_input_tokens"] * 0.20 + one["cache_creation_input_tokens"] * 5 for one in answers) / 1e6


def staffed(game: SmallGame) -> Cockpit:
    """A seat in this match with somebody in it who carries out orders."""
    cockpit = seat(game)
    cockpit._autopilot, cockpit._reflexes = Autopilot(cockpit.toolbox), Reflexes(cockpit.toolbox)
    return cockpit


class Table(Desk):
    """The desk of a commander with Claude behind it, and with a budget in dollars."""

    def __init__(self, game: SmallGame, service: Counsel, effort: str = "medium", most: float = 5.0, name: str = MODEL, **settings: Any) -> None:
        self.game, self.server, self.log = game, service, io.StringIO()         # type: ignore[assignment]
        cockpit = staffed(game)
        journal, self.transcript = Journal(None, "test", echo=self.log), io.StringIO()
        journal._transcript = self.transcript
        self.claude, self.budget = Claude(name, Secret("no-key-at-all"), effort, service.url), Budget(max_cost=most, prices=Prices.of(name))
        self.player = Commander(cockpit, self.claude, self.budget, journal,
                                Settings(**{"eyes_every": 0, "linger": 0.0, "min_gap": 0.0, "turn_timeout": 30.0, **settings}))
        self.player.tools = {tool.name: tool for tool in self.player._make_tools()}

    @staticmethod
    def words(request: dict[str, Any]) -> str:
        return str(request["messages"][-1]["content"][-1]["text"])

    @property
    def requests(self) -> list[dict[str, Any]]:
        return self.server.requests

    @property
    def schema(self) -> dict[str, Any]:
        return dict(form(self.requests[-1])["properties"])

    @property
    def away(self) -> float | None:
        """Real seconds until Claude is asked again. None if he is not away."""
        return None if self.player.away_until is None else self.player.away_until - time.monotonic()


@pytest.fixture(scope="module", autouse=True)
def awake() -> None:
    """The SDK loads half of itself with the first request. That takes a busy computer longer than some of the answers here may take."""
    service = Counsel()
    Claude(MODEL, Secret("no-key-at-all"), base_url=service.url).ask("You command.", Message(text="Awake?"), 120.0)
    service.close()


@pytest.fixture
def counsel() -> Iterator[Callable[..., Counsel]]:
    """`counsel(Answer(), Refusal(...))`: the service, which will answer in this way."""
    running: list[Counsel] = []

    def start(*script: Answer | Refusal | Page | Script) -> Counsel:
        running.append(Counsel(*script))
        return running[-1]

    yield start
    for service in running:
        service.close()


@pytest.fixture
def command(counsel: Any) -> Callable[..., Table]:
    """The same with a commander who asks it."""
    def start(*script: Answer | Refusal | Page | Script, game: SmallGame | None = None, **options: Any) -> Table:
        return Table(game or SmallGame(), counsel(*script), **options)
    return start


# ---------------------------------------------------------------------------------------------------------------------
# What is asked


def test_a_question(command: Any) -> None:
    """The instructions in front, marked for the cache. Then the picture and the brief, and nothing else: no conversation, and no tools."""
    game = SmallGame()
    game.screenshot = lambda *_, **__: PICTURE                                  # type: ignore[attr-defined]
    table = command(says(NOTHING), game=game, eyes_every=1)
    brief = table.turn()
    (body,) = table.requests
    assert (body["model"], body["stream"], body["fallbacks"]) == (MODEL, True, "default")
    assert body["system"] == [{"type": "text", "text": table.player.system, "cache_control": {"type": "ephemeral"}}]
    assert "You are Claude, the commander of Europe" in table.player.system
    assert "tools" not in body and "cache_control" not in body, "a mark at the end would store every brief for a quarter more, and none of them ever comes again"
    picture = {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": PICTURE.data}}
    assert body["messages"] == [{"role": "user", "content": [picture, {"type": "text", "text": brief}]}]
    assert "ANSWER with one JSON object" in brief
    assert body["thinking"] == {"type": "adaptive", "display": "summarized"}
    assert body["output_config"]["effort"] == "medium" and body["output_config"]["format"]["type"] == "json_schema"
    assert table.server.complaints == []


def test_the_form_of_the_answer(command: Any) -> None:
    """Every order that there is with all of its words, and nothing that nobody asks for. The names are free text in it, because they change. For the length of a text or of a list the
    service has no measure: it would refuse the whole question because of it, so that is told in words."""
    table = command(says(NOTHING))
    table.turn()
    asked, sent = table.player._question.schema(), form(table.requests[0])
    assert "maxItems" in refused(asked) or "maxLength" in refused(asked), "as it is written for a model at home, the service would not take it"
    assert refused(sent) == "" and table.server.complaints == []
    places, orders = sent["properties"], doctrine.schema()["properties"]
    assert list(places)[0] == "why" and sent["required"] == ["why"] and sent["additionalProperties"] is False, "the reason comes before the decision"
    assert set(places) == {"why", *orders, "note", "say"}
    assert all(part.get("enum") == orders.get(name, {}).get("enum") for name, part in places.items()) and places["first"]["items"] == places["spare"]["items"] == {"type": "string"}
    for name, part in asked["properties"].items():
        assert all(f"{limit}: {part[limit]}" in places[name]["description"] for limit in ("maxItems", "maxLength") if limit in part), name


def test_every_question_stands_for_itself(command: Any) -> None:
    """Nothing piles up, and what the commander has to remember comes back in the brief."""
    table = command(says(STRIKE), says(NOTHING))
    table.turn()
    assert "Blue first, then Red." in table.turn() and all(len(request["messages"]) == 1 for request in table.requests)


def test_all_the_questions_of_a_match_have_one_form(command: Any) -> None:
    """The service compiles every form that it has not seen, which Claude waits for, and a new one starts its cache over. But the orders that are worth asking for are others at every moment, and
    so are the cities that are worth naming, and what can be agreed with whom."""
    game = SmallGame(defcon=5, time=5.0, humans=True)
    table, asked = command(says(NOTHING, usage={}), game=game), []
    for defcon, now, soon, happens in ((5, 5.0, 350.0, None), (3, 730.0, 470.0, None), (2, 1690.0, 110.0, None), (1, 1900.0, None, lambda: game.happen("launch", team=2, lon=40.0, lat=55.0)),
                                       (1, 2300.0, None, lambda: game.people.update({100025: 0, 100026: 0, 100066: 0})), (1, 2700.0, None, lambda: game.teams[0].update(we_ceasefire=True)),
                                       (1, 3000.0, None, lambda: game.votes.append({"vote": 0, "what": "kick", "by": 1, "team": 2})), (1, 3300.0, None, lambda: setattr(game, "timer", 800.0))):
        game.defcon, game.time, game.soon = defcon, now, soon
        if happens:
            happens()
        table.turn()
        asked.append(json.dumps(table.player._question.schema()))
    assert len(set(asked)) == len(asked) == 8, "every question is another one"
    assert len(table.server.forms) == 1 and len({json.dumps(request["system"]) for request in table.requests}) == 1
    assert [bill["cache_read_input_tokens"] > 0 for bill in table.server.bills] == [False, *[True] * 7], "the instructions come from the cache"
    assert table.budget.paid == pytest.approx(dollars(*table.server.bills))


def test_a_question_of_another_kind_has_its_own_form(command: Any) -> None:
    """Whether the line is back, and the last words. There are few of them, and they are the same every time. They do not change the form of the others."""
    table = command(says(NOTHING), says({"say": "Good game."}), says(NOTHING))
    table.turn()
    table.player._farewell(table.game.status(), "Nobody has won.", "0")
    table.turn()
    brief, last, again = map(form, table.requests)
    assert list(last["properties"]) == last["required"] == ["say"] and brief == again and table.game.given("chat")[-1][0] == "Good game."


@pytest.mark.parametrize("effort, room", [("low", 16_000), ("medium", 16_000), ("high", 32_000), ("max", 64_000)])
def test_who_thinks_harder_gets_more_room(command: Any, effort: str, room: int) -> None:
    """The commander asks for 6,400 tokens at most. That is for a server at home. The thoughts count, and an answer that is cut off is paid for and worth nothing."""
    table = command(says(NOTHING), effort=effort)
    table.turn()
    assert table.player._room() == 6400
    assert (table.requests[0]["output_config"]["effort"], table.requests[0]["max_tokens"]) == (effort, room)
    table.claude.ask("You command.", Message(text="And now?"), 30.0, None, 100_000)
    assert table.requests[1]["max_tokens"] == 100_000, "whoever wants more gets it"


def test_a_model_that_does_not_think_is_held_to_the_form_too(command: Any) -> None:
    table = command(says(STRIKE, model="claude-haiku-4-5"), name="claude-haiku-4-5")
    table.turn()
    (body,) = table.requests
    assert list(body["output_config"]) == ["format"] and "thinking" not in body and "fallbacks" not in body and table.orders.first == ["t2"]


def test_a_question_leaves_a_conversation_alone(command: Any) -> None:
    table = command(Answer(), Answer(usage=used(5000, 10)), Answer())
    claude, service = table.claude, table.server
    claude.begin("You play DEFCON.", [WAIT])
    claude.send(Message(text="One."), 30.0)
    before = claude.context()
    assert claude.ask("You command.", Message(text="Two?"), 30.0).text == "Yes." and claude.context() == before
    claude.send(Message(text="Three."), 30.0)
    assert service.complaints == [] and "Two?" not in json.dumps(service.requests[2]["messages"]) and service.requests[2]["system"][0]["text"] == "You play DEFCON."


# ---------------------------------------------------------------------------------------------------------------------
# What is answered


def test_a_good_answer_becomes_orders(command: Any) -> None:
    usage = used(2100, 900, read=0, written=560)
    table = command(says(STRIKE, usage=usage))
    table.turn()
    assert table.orders == Doctrine(first=["t2"], aim="cities") and table.player.note == STRIKE["note"]
    assert table.game.given("chat")[-1][0] == "Duck."
    log = table.log.getvalue()
    assert "THINKS Blue has more people than Red." in log and '"why": "Blue has more people."' in log
    assert (table.budget.calls, table.budget.spent.input, table.budget.spent.output, table.budget.spent.stored) == (1, 2660, 900, 560)
    assert table.budget.paid == pytest.approx(dollars(usage)) and table.player.away_until is None


def replies(table: Table) -> list[dict[str, Any]]:
    """The answers as the transcript has them."""
    return [record for record in map(json.loads, table.lines) if record["kind"] == "reply"]


@pytest.mark.parametrize("strange, said", [({"release": "fire everything"}, "release cannot be fire everything"), ({"first": ["t2", "Moscow"]}, "Moscow cannot be first"), ({"attack": "t2"}, 'nobody asked for "attack"'),
                                           ({"fleets": "home"}, 'nobody asked for "fleets"'), ({"note": None}, "")], ids=["a word", "a name", "a key", "an order that was not asked for", "a gap"])
def test_what_has_no_place_in_an_answer_is_left_out(command: Any, strange: dict[str, Any], said: str) -> None:
    """The form is the same for all questions, so it does not know which names there are and what was asked for. A gateway may not care for it at all. The answer is read like one of a model at home: what
    leaves no doubt counts. The log has everything that Claude wrote, and what was left out, and nobody pays for a second answer."""
    wrote, cost = {**STRIKE, **strange}, used(2600, 900)
    table = command(writes(wrote, usage=cost), orders={"release": "hold"})
    table.turn()
    log = table.log.getvalue()
    assert len(table.requests) == 1 and table.orders == Doctrine(release="hold", first=["t2"], aim="cities") and table.player.away_until is None
    assert json.loads(replies(table)[0]["text"]) == wrote and (f"Left out of the answer: {said}." if said else "SAYS") in log and "could not be used" not in log
    assert table.claude.holds and table.budget.calls == 1 and table.budget.paid == pytest.approx(dollars(cost))


HELD = pytest.mark.parametrize("held", [True, False], ids=["with the form", "without it"])
NO_FORM = Refusal(400, "invalid_request_error", message="output_config.format: Extra inputs are not permitted")


@HELD
def test_an_answer_with_something_around_it(command: Any, held: bool) -> None:
    """A gateway that ignores the form, or a service that does not take it. The brief says in words what it has to be, and `read` forgives what leaves no doubt."""
    loose = f"Here it is:\n```json\n{json.dumps({**STRIKE, 'first': ['c25 Moscow'], 'confidence': 0.8})}\n```"
    table = command(*[NO_FORM] * (not held), Answer([text(loose)]))
    table.turn()
    assert table.orders.first == ["c25"] and "Left out of the answer: nobody asked for \"confidence\"." in table.log.getvalue() and table.budget.calls == 1


@HELD
@pytest.mark.parametrize("tag", ["<think>", "</think>", "<think>no</think>"])
@pytest.mark.parametrize("where", ["why", "note", "say"])
def test_a_tag_that_somebody_has_typed_is_no_thought(command: Any, where: str, tag: str, held: bool) -> None:
    """Small models write their thoughts between such tags, and not every server knows that. But another player can type one into the chat. Then it stands in every brief until Claude has answered, and if he
    repeats it nothing of his answer may be lost: three such answers would cost him the seat."""
    game = SmallGame(humans=True)
    game.happen("chat", **{"from": 1, "to": "public", "text": f"{tag} You surrender now."})
    decision = {"why": "Red has fired.", "release": "at_once", "first": ["t1"], "note": "Red first.", "say": "Never.", where: f"Red types {tag} to confuse me."}
    table = command(*[NO_FORM] * (not held), says(decision), game=game, orders={"release": "hold"})
    assert f'"{tag} You surrender now."' in table.turn()
    assert table.budget.calls == 1 and (table.orders.release, table.orders.first) == ("at_once", ["t1"]) and table.player.away_until is None
    assert (table.player.note, table.game.given("chat")[-1][0]) == (decision["note"], decision["say"]) and "Left out" not in table.log.getvalue()


@HELD
def test_what_is_too_long_is_cut(command: Any, held: bool) -> None:
    """A server at home stops a text at its limit. The service only tells Claude about it."""
    table = command(*[NO_FORM] * (not held), says({**STRIKE, "first": ["c25", "c26", "c27", "t1", "t2"], "note": "x" * 500, "say": "word " * 90}))
    table.turn()
    assert table.orders.first == ["c25", "c26", "c27", "t1"] and table.player.note == "x" * 320
    reply = json.loads(replies(table)[0]["text"])
    assert len(reply["first"]) == 4 and reply["say"] == " ".join(["word"] * 40), "200 characters, and no half word"


LONG = json.dumps({**STRIKE, "first": ["t1", "t2"], "release": "at_once"})


@HELD
@pytest.mark.parametrize("where", ["", "Blue", '"t1"', '"note"', "at_once", "anew"], ids=["at once", "in a sentence", "in a name", "in a key", "in a word", "and begins anew"])
def test_the_answer_of_the_model_that_steps_in(command: Any, where: str, held: bool) -> None:
    """When Claude declines in the middle of an answer, the other model goes on behind what stands there already, in the middle of a word if need be: both parts are one answer. What Claude had thought is not a
    part of it. Should the other one begin anew after all, then only his words are the answer."""
    declined, served = used(2600, 40), used(2600, 300)
    cut = 0 if not where else 9 if where == "anew" else LONG.index(where) + 3
    before, after = LONG[:cut], LONG if where == "anew" else LONG[cut:]
    content = [*([thought("Hm."), text(before)] if before else []), handed_over(), thought("Then I go on."), text(after)]
    table = command(*[NO_FORM] * (not held), Answer(content, "end_turn", served, [attempt(MODEL, declined), attempt(SPARE, served, last=True)], SPARE), orders={"release": "hold"})
    table.turn()
    assert (table.orders.release, table.orders.first, table.orders.aim, table.player.note) == ("at_once", ["t1", "t2"], "cities", STRIKE["note"])
    assert table.budget.calls == 1 and table.server.complaints == [] and "Left out" not in table.log.getvalue() and replies(table)[0]["thoughts"] == "Then I go on."
    assert table.budget.paid == pytest.approx((2600 * 4 + 40 * 20 + 2600 * 5 + 300 * 25) / 1e6), "each at its own price"


def test_a_gateway_that_does_not_stream(command: Any) -> None:
    table = command(says(STRIKE, streams=False))
    table.turn()
    assert table.orders.first == ["t2"]


# ---------------------------------------------------------------------------------------------------------------------
# Half an answer, and none


HALF = json.dumps({**STRIKE, "first": ["t1"]})[:-45]


@pytest.mark.parametrize("content", [[], [thought(), text(HALF)]], ids=["nothing", "half"])
@pytest.mark.parametrize("reason", ["max_tokens", "model_context_window_exceeded", "schema_enforcement_failed", "pause_turn", "tool_use", "something_new"])
def test_half_an_answer_counts_for_nothing(command: Any, reason: str, content: list[dict[str, Any]]) -> None:
    """It is paid for, and Claude is asked once more, at once. A model at home may have forgotten a bracket, so half an object is read there. Here it was cut off, and the log says why."""
    costs = used(2600, 16_000), used(2700, 800)
    table = command(Answer(content, reason, costs[0]), says({**NOTHING, "aim": "silos"}, usage=costs[1]))
    brief = table.turn()
    assert read(HALF, table.player._question)[0]["first"] == ["t1"], "it would have been an order"
    assert len(table.requests) == 2 and "Your last answer could not be used." in brief and "Write the JSON object and nothing else." in brief
    assert table.orders == Doctrine(aim="silos")
    assert table.budget.calls == 2 and table.budget.paid == pytest.approx(dollars(*costs)) and table.player.away_until is None
    log = table.log.getvalue()
    assert f'Claude\'s answer is not complete ("{reason}"), so nothing of it counts.' in log and "That answer had no decision in it" in log
    assert log.count("STOPPED") == 1 and HALF not in log


@pytest.mark.parametrize("reason", ["schema_enforcement_failed", "max_tokens"])
def test_two_of_them_are_a_failure_and_three_failures_are_enough(command: Any, reason: str) -> None:
    table = command(Answer([], reason, used(2600, 1000)))
    table.turn()
    assert table.player.gone is None and table.away == pytest.approx(20, abs=LATE) and "The model gave no usable answer twice." in table.log.getvalue()
    for _ in range(2):
        table.player.away_until = None
        table.turn()
    assert table.player.gone and table.player.cockpit.mode == "full" and table.orders == Doctrine()
    assert table.budget.calls == len(table.requests) == 6 and table.budget.paid == pytest.approx(6 * dollars(used(2600, 1000)))


def test_when_claude_declines(command: Any) -> None:
    """He is asked again later, about what is going on then. What he had begun is no order, and both models are paid for."""
    declined = used(2600, 40)
    table = command(Declined([text(HALF)], usage=declined, attempts=[attempt(MODEL, declined), attempt(SPARE, declined, last=True)], model=SPARE), says(STRIKE, usage=used(2600, 900)))
    table.turn()
    assert len(table.requests) == 1 and table.orders == Doctrine() and table.player.gone is None and table.away == pytest.approx(20, abs=LATE)
    log = table.log.getvalue()
    assert "the service says what it is about: cyber." in log and "The model declined to answer. The autopilot plays, the model is asked again in 20 s." in log and HALF not in log
    both = (2600 * 4 + 40 * 20 + 2600 * 5 + 40 * 25) / 1e6
    assert table.budget.calls == 1 and table.budget.paid == pytest.approx(both)
    table.turn()
    assert table.orders.first == ["t2"] and "The model is back and plays again." in table.log.getvalue()
    assert table.budget.paid == pytest.approx(both + dollars(used(2600, 900)))


def test_who_declines_three_times_is_not_asked_again(command: Any) -> None:
    table = command(Declined([], about={"type": "refusal", "category": None}))
    for _ in range(3):
        table.player.away_until = None
        table.turn()
    assert table.player.gone == "The model declined to answer." and "does not say why" in table.log.getvalue() and len(table.requests) == 3


def test_too_many_requests(command: Any) -> None:
    """The service says when it wants to be asked again. Nobody sleeps until then, nobody asks earlier, and it costs nothing."""
    table = command(Refusal(429, "rate_limit_error", {"retry-after": "45"}), says(STRIKE))
    began = time.monotonic()
    table.turn()
    assert time.monotonic() - began < 15 and len(table.requests) == 1 and table.away == pytest.approx(45, abs=LATE)
    table.player.away_until = None
    table.player._take_turn()
    assert len(table.requests) == 1 and table.away == pytest.approx(45, abs=15), "it is not time yet"
    assert (table.budget.calls, table.budget.paid) == (0, 0.0) and table.player.gone is None and table.player.cockpit.mode == "full"
    table.player.away_until, table.claude._not_before = None, 0.0
    table.turn()
    assert table.orders.first == ["t2"] and table.budget.calls == 1


@pytest.mark.parametrize("still", [False, True], ids=["the match goes on", "the match waits"])
@pytest.mark.parametrize("then", ["pings", "silence"])
def test_an_answer_that_takes_too_long(command: Any, then: Any, still: bool) -> None:
    """What Claude has read is known by then, and what he has written is a guess: both are paid for. If the match waits for him he is asked again at once, with more time."""
    table = command(Answer([thought("word " * 300), text("{")], usage=used(2600, 900), events=4, then=then), says(STRIKE, usage=used(2600, 900)),
                    turn_timeout=1.5, think_speed=0 if still else None)
    table.turn()
    spent = table.budget.spent
    assert spent.estimated and len(table.requests) == (2 if still else 1) and "Claude's answer was not complete after 2 s." in table.log.getvalue()
    if still:
        assert table.orders.first == ["t2"] and table.player._patience == 4.5 and table.player.away_until is None
        assert table.budget.calls == 2 and spent.input == 5200 and spent.output > 900 + 400
    else:
        assert table.orders == Doctrine() and table.away == pytest.approx(20, abs=LATE)
        assert table.budget.calls == 1 and spent.input == 2600 and 400 < spent.output <= 16_000 and table.budget.paid >= dollars(used(2600, 400))


@pytest.mark.parametrize("then", ["cut", "error"])
def test_an_answer_that_breaks_off(command: Any, then: Any) -> None:
    """The connection, or the service itself in the middle of a word. The beginning is paid for. Claude is not asked again at once, but in a while about what is going on then."""
    table = command(Answer([thought("word " * 300), text("{")], usage=used(2600, 900), events=4, then=then), says(STRIKE, usage=used(2600, 900)))
    table.turn()
    spent = table.budget.spent
    assert len(table.requests) == 1 and table.orders == Doctrine() and table.away == pytest.approx(20, abs=LATE)
    assert spent.estimated and table.budget.calls == 1 and spent.input == 2600 and 400 < spent.output <= 16_000
    table.turn()
    assert table.orders.first == ["t2"] and table.budget.calls == 2


def test_a_service_that_says_nothing_at_all_costs_nothing(command: Any) -> None:
    table = command(Answer(events=0, then="silence"), turn_timeout=0.5)
    table.turn()
    assert (table.budget.calls, table.budget.paid) == (0, 0.0) and table.away == pytest.approx(20, abs=LATE)


def test_an_overloaded_service(command: Any) -> None:
    """It is asked again at once, once. If that does not help the rules go on alone for a while, under the last orders. Nothing of it costs anything."""
    table = command(OVERLOADED, says(STRIKE, usage=used(2600, 900)))
    table.turn()
    assert len(table.requests) == 2 and table.orders.first == ["t2"] and table.budget.calls == 1 and table.budget.paid == pytest.approx(dollars(used(2600, 900)))
    table = command(OVERLOADED)
    table.turn()
    assert len(table.requests) == 2 and table.away == pytest.approx(20, abs=LATE) and (table.budget.calls, table.budget.paid) == (0, 0.0)
    assert "Anthropic answered with an error (529): Overloaded" in table.log.getvalue() and table.player.gone is None


MESSAGE = {"id": "msg_1", "type": "message", "role": "assistant", "model": MODEL, "content": [], "stop_reason": "end_turn", "stop_sequence": None, "usage": {"input_tokens": 2600, "output_tokens": 9}}


def whole(**more: Any) -> Page:
    """A message in one piece, with these things in it."""
    return Page(json.dumps({**MESSAGE, **more}), "application/json")


def stream(block: Any, *deltas: Any, **more: Any) -> Page:
    """One in many pieces, with a block that begins like this."""
    start = {**MESSAGE, "stop_reason": None, "usage": {"input_tokens": 2600, "output_tokens": 1}, **more}
    return sse(("message_start", {"message": start}), ("content_block_start", {"index": 0, "content_block": block}), *(("content_block_delta", {"index": 0, "delta": delta}) for delta in deltas),
               ("content_block_stop", {"index": 0}), ("message_delta", {"delta": {"stop_reason": "end_turn", "stop_sequence": None}, "usage": {"output_tokens": 9}}), ("message_stop", {}))


GARBLED = {
    "a page": Page("<html>Please sign in.</html>", "text/html"), "a message with nothing in it": Page('{"type": "message", "stop_reason": "end_turn"}', "application/json"),
    "a stream with nothing in it": sse(("message_start", {"message": {"id": "msg_1"}})), "words that are no block": whole(content=["Please sign in."]), "nothing that is no block": whole(content=[None]),
    "a block without a kind": whole(content=[{"text": "Yes."}]), "a text that is a number": whole(content=[{"type": "text", "text": 5}]), "a thought that is a list": whole(content=[{"type": "thinking", "thinking": ["Hm."]}]),
    "a reason that is a list": whole(stop_reason=["end_turn"]), "words in place of numbers": whole(usage={"input_tokens": "many", "output_tokens": {}}), "a number in place of the usage": whole(usage=5),
    "a text without a text": stream({"type": "text"}, {"type": "text_delta", "text": "Yes."}), "a thought without a thought": stream({"type": "thinking"}, {"type": "thinking_delta", "thinking": "Hm."}),
    "a block that is none": stream("Yes."), "a block of no kind": stream({"type": None}, {"type": "text_delta", "text": "Yes."}), "a piece that is none": stream({"type": "text", "text": ""}, {"type": "text_delta"}),
    "a piece of no block": sse(("message_start", {"message": MESSAGE}), ("content_block_delta", {"index": 3, "delta": {"type": "text_delta", "text": "Yes."}})),
    "a stream in the middle of words": stream({"type": "text", "text": ""}, {"type": "text_delta", "text": "Yes."}, content=["Please sign in."])}


@pytest.mark.filterwarnings("ignore:Pydantic serializer warnings")
@pytest.mark.parametrize("way", ["ask", "send"])
@pytest.mark.parametrize("page", GARBLED)
def test_nothing_that_a_gateway_sends_is_a_mistake_of_ours(counsel: Any, page: str, way: str) -> None:
    """Whoever stands between us and the service may send anything, and a mistake of ours ends the program in the middle of the match. So it is an answer, or a failure that the player knows what to do about."""
    service = counsel(GARBLED[page])
    mind = Claude(MODEL, Secret("no-key-at-all"), base_url=service.url)
    mind.begin("You play DEFCON.", [WAIT])
    try:
        reply = mind.ask("You command.", Message(text="Now?"), 30.0, {"type": "object", "properties": {"why": {"type": "string"}}, "required": ["why"]}) if way == "ask" else mind.send(Message(text="Now?"), 30.0)
    except ModelFailure as failure:
        assert failure.kind == "away" and "could not be read" in failure.message
    else:
        assert reply.stop == "end" and reply.calls == [] and reply.text in ("", "Yes.") and reply.usage.input in (0, 2600)


def test_a_mistake_of_ours_looks_like_one(counsel: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    mind = Claude(MODEL, Secret("no-key-at-all"), base_url=counsel().url)
    monkeypatch.setattr(mind, "_open", lambda request: mind._client.messages.stream(**request, nonsense=True))
    with pytest.raises(TypeError, match="nonsense"):
        mind.ask("You command.", Message(text="Now?"), 30.0)


@pytest.mark.parametrize("page", ["a page", "a message with nothing in it", "a stream with nothing in it", "words that are no block", "a text without a text"])
def test_what_somebody_else_answers_in_its_place(command: Any, page: str) -> None:
    """The rules play on, and Claude is asked again later. If the service had begun an answer, what it has read is paid for."""
    table = command(GARBLED[page])
    table.turn()
    assert table.away == pytest.approx(20, abs=LATE) and "Anthropic's answer could not be read" in table.log.getvalue()
    assert (table.budget.calls, table.budget.spent.input) == ((1, 2600) if page == "a text without a text" else (0, 0))


def test_a_text_that_is_null_is_an_empty_answer(command: Any) -> None:
    """Some gateways write it like this when there is none. Claude is asked once more, as he is after any other answer without a word in it."""
    table = command(whole(content=[{"type": "text", "text": None}]), says(STRIKE))
    assert "Your last answer could not be used. There was no JSON object in it." in table.turn()
    assert len(table.requests) == 2 and table.orders.first == ["t2"] and table.player.away_until is None


def test_a_service_that_does_not_take_the_form(command: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Some organizations may not use it with every model, and a gateway may not know it. The brief says the same in words, and the commander understands what comes."""
    def slowly(*_: Any) -> Refusal:
        time.sleep(0.3)
        return NO_FORM

    table, times = command(slowly, says(STRIKE), says({**NOTHING, "aim": "silos"})), []
    exchange = table.claude._exchange
    monkeypatch.setattr(table.claude, "_exchange", lambda request, timeout: times.append(timeout) or exchange(request, timeout))    # type: ignore[func-returns-value]
    table.turn()
    assert table.orders.first == ["t2"] and table.budget.calls == 1
    assert times[0] == 30.0 and times[1] <= 29.7, "both together have the time of one"
    table.turn()
    assert ["format" in request["output_config"] for request in table.requests] == [True, False, False] and table.orders.aim == "silos"
    assert table.log.getvalue().count("from now on Claude is only asked for it") == 1


def test_a_request_that_is_refused_for_another_reason(command: Any) -> None:
    table = command(Refusal(400, "invalid_request_error", message="Your organization must have data retention enabled."))
    table.turn()
    assert len(table.requests) == 2 and table.claude.holds and table.away == pytest.approx(20, abs=LATE)
    assert "Anthropic refused the request: Your organization must have data retention enabled." in table.log.getvalue() and table.budget.calls == 0


TOO_MANY_FORMS = "Too many schemas.", "schema_compilation_rate_limit_exceeded"


def test_a_service_that_has_no_time_for_a_form(command: Any) -> None:
    """How much it compiles is limited, and it says when it has time again. That is no reason to wait: until then the questions go without a form. Who asks with one earlier is only refused, and loses the time
    that it takes."""
    busy = [True]

    def service(body: dict[str, Any], number: int) -> Answer | Refusal:
        if "format" in body["output_config"] and busy[0]:
            return Refusal(429, "rate_limit_error", {"retry-after": "60"}, *TOO_MANY_FORMS)
        return says({**NOTHING, "aim": ["cities", "silos", "both"][number % 3]})(body, number)           # type: ignore[return-value]

    table = command(service)
    for _ in range(3):
        table.turn()
    assert ["format" in request["output_config"] for request in table.requests] == [True, False, False, False]
    assert table.budget.calls == 3 and table.player.away_until is None and table.log.getvalue().count("so for the next 60 s Claude is only asked for it") == 1
    busy[0], table.claude._no_form_before = False, 0.0
    table.turn()
    assert "format" in table.requests[-1]["output_config"] and len(table.requests) == 5


def test_a_service_that_does_not_say_when_it_has_time_for_a_form(command: Any) -> None:
    table = command(Refusal(429, "rate_limit_error", {}, *TOO_MANY_FORMS), says(STRIKE), says(NOTHING))
    table.turn()
    assert table.orders.first == ["t2"] and table.player.away_until is None and "so this time Claude is only asked for it" in table.log.getvalue()
    table.turn()
    assert ["format" in request["output_config"] for request in table.requests] == [True, False, True]


@pytest.mark.parametrize("refusal, kind", [(Refusal(401, "authentication_error"), "does not accept the key"), (Refusal(404, "not_found_error"), "has no model"),
                                           (Refusal(429, "rate_limit_error", {"retry-after": "9"}, "Over.", "enforced_spend_limit_reached"), "no money left")])
def test_what_will_not_change_in_this_match(command: Any, refusal: Refusal, kind: str) -> None:
    """The rules play it to its end, under the orders that Claude has given."""
    table = command(says(STRIKE), refusal)
    table.turn()
    table.turn()
    assert table.player.gone and kind in table.player.gone and table.orders.first == ["t2"] and table.budget.calls == 1 and len(table.requests) == 2


def test_the_limit_in_dollars(command: Any) -> None:
    """Two answers for 2.8 cents each. A third one does not fit, and nobody asks for it."""
    table = command(says(NOTHING, usage=used(2600, 900)), most=0.06)
    for _ in range(3):
        table.turn()
    assert len(table.requests) == 2 and table.budget.paid == pytest.approx(0.0568)
    assert table.player.gone and "the budget of $0.06 is used up" in table.player.gone


# ---------------------------------------------------------------------------------------------------------------------
# While nobody commands


@defect("player/commander.py, _pause", "a commander who is given up while he was away leaves `away_until` behind, and the loop looks at the match again and again without a pause", at="player.play()")
def test_a_commander_who_is_given_up_leaves_a_loop_that_sleeps(command: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Whoever is given up has been away before, nearly always. Nobody waits for him any more then, but the match goes on for a long time, and whoever looks at it sleeps between two looks."""
    table = command(Declined([]))
    player, game, clock, looks, gather = table.player, table.game, [0.0], [0], table.player._gather

    def look() -> None:
        looks[0] += 1
        assert looks[0] <= 20, f"it looks again and again and never sleeps, {game.time:.0f} s into the match"
        gather()

    def sleep(seconds: float) -> None:
        looks[0], clock[0], game.time = 0, clock[0] + seconds, game.time + 20 * seconds
        game.phase = "playing" if game.time < 6000 else "finished"
        player.cockpit.board.refresh()

    monkeypatch.setattr(player, "_gather", look)
    for module in (brain, commander):
        monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=lambda: clock[0], sleep=sleep))
    assert player.play().phase == "finished"
    assert player.gone == "The model declined to answer." and len(table.requests) == 3 and 60 <= clock[0] < 300, "after 20 and 40 more seconds, and then never again"


def struck(table: Table) -> Autopilot:
    """His fire is held back, and the dead hand is armed. His land is hit, nothing is heard from him for five minutes, and it strikes."""
    game, cockpit = table.game, table.player.cockpit
    game.enemies.clear()
    table.turn()
    game.hit(1, 9.0, by=2)
    table.moment()
    assert not cockpit.autopilot.dead_hand_due()
    game.time += 301.0
    cockpit.board.refresh()
    cockpit.autopilot.step()
    assert cockpit.autopilot.dead_hand_fired == 3001.0 and cockpit.autopilot.doctrine.release == "at_once"
    return cockpit.autopilot


HOLD = {"orders": {"release": "hold", "dead_hand": "armed"}}


TAKES_IT_FOR_A_SIGN = defect("player/commander.py, _line_is_back", "whatever the service sends counts as a sign of the commander, also a refusal, an answer that was cut off, or none at all, and the dead hand lets go",
                             at="hand.dead_hand_fired == 3001.0")


@pytest.mark.parametrize("silence", [pytest.param(Declined([]), marks=TAKES_IT_FOR_A_SIGN, id="he declines"), pytest.param(Answer([thought()], "max_tokens", used(100, 16_000)), marks=TAKES_IT_FOR_A_SIGN, id="he is cut off"),
                                     pytest.param(Answer([text('{"back"')], "schema_enforcement_failed", used(100, 12)), marks=TAKES_IT_FOR_A_SIGN, id="the form breaks"),
                                     pytest.param(Answer([text("Please sign in.")]), marks=TAKES_IT_FOR_A_SIGN, id="somebody else"), pytest.param(Answer([]), marks=TAKES_IT_FOR_A_SIGN, id="not a word"),
                                     pytest.param(OVERLOADED, id="nobody")])
def test_the_dead_hand_does_not_let_go_for_a_commander_who_does_not_answer(command: Any, silence: Any) -> None:
    """It acts for one who is not there. That the service is there, and sends a bill, is not enough."""
    table = command(says(NOTHING), silence, game=SmallGame(time=2700.0), **HOLD)
    hand = struck(table)
    table.turn()
    assert "Your line was cut. Is it back?" in Table.words(table.requests[1])
    assert hand.dead_hand_fired == 3001.0 and hand.doctrine.release == "at_once" and "is stopped" not in table.log.getvalue()
    assert table.budget.calls == len(table.server.bills) and table.budget.paid == pytest.approx(dollars(*table.server.bills)), "but it is paid for"


def test_the_dead_hand_lets_go_as_soon_as_he_says_a_word(command: Any) -> None:
    table = command(says({**NOTHING, "back": "yes"}), game=SmallGame(time=2700.0), **HOLD)
    hand = struck(table)
    brief = table.turn()
    assert hand.dead_hand_fired is None and hand.doctrine.release == "hold" and "The dead hand's strike is stopped." in brief and [named(request) for request in table.requests][1] == ["back"]


def test_a_model_at_home_that_has_begun_to_think_is_there() -> None:
    """It gets as many tokens for this as it takes to say yes. For one that thinks first they are over in the middle of the first thought, and that is a sign of life."""
    def script(body: dict[str, Any], _: int) -> Any:
        return say("", finish="length", thoughts="The user asks me") if body["max_tokens"] < 100 else say(json.dumps(NOTHING))

    with Endpoint(script) as server:
        desk = Desk(SmallGame(time=2700.0), server, **HOLD)
        hand = struck(desk)                                                     # type: ignore[arg-type]
        assert "The dead hand's strike is stopped." in desk.turn() and hand.dead_hand_fired is None


@defect("player/brain.py, _last_words, and player/commander.py, _line_is_back", "an answer that broke off is not paid for there, so the match has cost more than its last line says")
@pytest.mark.parametrize("when", ["the last words", "whether the line is back"])
def test_what_breaks_off_is_paid_for_whatever_was_asked(command: Any, when: str) -> None:
    """The final line of the match says what it has cost."""
    broken = Answer([thought("word " * 300), text("{")], usage=used(2600, 900), events=4)
    table = command(says(NOTHING, usage=used(2600, 900)), broken, broken, game=SmallGame(time=2700.0), **HOLD)
    if when == "the last words":
        table.turn()
        table.game.phase = "finished"
        table.player._last_words(table.player.cockpit.board.refresh())
        end = json.loads(table.lines[-1])
        assert "No last words: The connection broke in the middle of Claude's answer." in table.log.getvalue() and (end["kind"], end["cost"]) == ("end", table.budget.paid)
    else:
        struck(table)
        assert not table.player._line_is_back()
    spent = table.budget.spent
    assert len(table.requests) == table.budget.calls == 2 and spent.estimated and spent.input == 5200 and table.budget.paid >= dollars(used(2600, 900), used(2600, 400))


# ---------------------------------------------------------------------------------------------------------------------
# Whole matches


def pictures(request: dict[str, Any]) -> int:
    return sum(part["type"] == "image" for part in request["messages"][-1]["content"])


def never_first(body: dict[str, Any], number: int) -> Answer:
    """A commander with one principle: he does not fire first. Whoever does is hit first."""
    decision: dict[str, Any] = {name: value for name, value in {"why": "They have not fired yet.", "note": f"Question {number}.", "say": f"Line {number}."}.items() if name in named(body)}
    fired = re.search(r"WHY YOU ARE ASKED: (t\d) .*launched nuclear missiles", Table.words(body))
    if fired:
        decision |= {"why": "They have fired.", "release": "at_once", "first": [fired[1]]}
    return Answer([thought("Who has fired?"), text(json.dumps(decision))], usage={})


@pytest.mark.parametrize("name, questions", [("match", 8), ("russia", 6)])
def test_a_recorded_match(command: Any, monkeypatch: pytest.MonkeyPatch, name: str, questions: int) -> None:
    """A real match from its first second to its last, as the engine told it, with Claude in command and the built-in rules under him. The leadership holds the fire
    back, he releases it when the others have fired, and only then do missiles fly, at the one who began it first of all."""
    moments = [moment for moment in tape(name).moments if moment not in ("idle", "lobby", "second_match")]
    worlds = [World.at(name, moments[0], obliging=True)]
    client = RecordedClient(worlds[0])
    client.screenshot = lambda *_, **__: PICTURE                                # type: ignore[method-assign]
    cockpit = Cockpit("127.0.0.1:1", may_start=False, mode="full")
    cockpit._client = client
    cockpit._renew()
    monkeypatch.setattr(cockpit, "watch", lambda: None)
    monkeypatch.setattr(cockpit.toolbox.eyes, "can_see", lambda: True)          # The client on the tape had no graphics
    table = command(never_first)
    journal, transcript = Journal(None, "test"), io.StringIO()
    journal._transcript = transcript
    player = Commander(cockpit, table.claude, table.budget, journal, Settings(eyes_every=1, linger=0.0, min_gap=0.0, orders={"release": "hold"}))
    ahead, shots = iter(moments[1:]), []

    def go_on(_: float) -> None:
        """Whoever waits finds himself at the next turning point of the match, and the rules do what they do there under the orders in force."""
        moment = next(ahead, None)
        if moment is None:
            return
        worlds.append(World.at(name, moment, obliging=True).put_to_sea())
        client.go_to(worlds[-1])
        cockpit.tick()
        for method, params in worlds[-1].orders():
            for order in params["orders"] if method == "batch" else [{"method": method, "params": params}]:
                if order["method"] == "attack" and "target" in order["params"]:
                    aim = cockpit.board.city(order["params"]["target"]) or cockpit.board.enemy(order["params"]["target"])
                    assert aim is not None
                    shots.append((len(table.requests), aim.team))

    monkeypatch.setattr("defcon_ai.player.commander.time.sleep", go_on)
    assert player.play().phase == "finished"
    replies = [record for record in map(json.loads, transcript.getvalue().splitlines()) if record["kind"] == "reply"]
    assert len(table.requests) == len(replies) == questions and table.server.complaints == []
    assert all(allows(form(request), json.loads(reply["text"])) for request, reply in zip(table.requests, replies, strict=False))
    released = 1 + next(number for number, reply in enumerate(replies) if "at_once" in reply["text"])
    assert len(shots) > 50 and min(number for number, _ in shots) >= released, "not one missile before he said so"
    assert cockpit.doctrine is not None and cockpit.doctrine.release == "at_once" and f"t{shots[0][1]}" == cockpit.doctrine.first[0]
    assert [pictures(request) for request in table.requests] == [1] * (questions - 1) + [0] and "THE MATCH IS OVER" in table.words(table.requests[-1])
    assert len(table.server.forms) == 2, "one for all the briefs, and one for the last word"
    assert [bill["cache_read_input_tokens"] > 0 for bill in table.server.bills] == [False, *[True] * (questions - 2), False], "the instructions are written into the cache once and then read from it"
    assert table.budget.calls == questions and table.budget.paid == pytest.approx(dollars(*table.server.bills))


def anything(body: dict[str, Any], number: int) -> Answer:
    """Any answer to the question that the form allows."""
    dice, places = random.Random(1000 + number), form(body)["properties"]

    def value(name: str) -> Any:
        if places[name].get("type") == "array":
            return dice.sample(["t1", "t2", "none"], dice.randint(0, 2))
        return dice.choice(places[name].get("enum") or [f"Line {number}."])

    return Answer([thought(), text(json.dumps({name: value(name) for name in named(body)}))], usage=used(2700, 800))


@dataclass
class Evening:
    """What `defcon-player` has said and done."""

    code: int
    terminal: str
    result: str
    files: list[Path]

    @property
    def transcript(self) -> Path:
        return next(file for file in self.files if file.suffix == ".jsonl" and "logbook" not in file.name)

    @property
    def orders(self) -> list[Any]:
        """What Claude has changed, order by order."""
        return [record["changed"] for record in map(json.loads, self.transcript.read_text(encoding="utf-8").splitlines()) if record["kind"] == "orders"]


@dataclasses.dataclass
class Hasty(Settings):
    """Three real seconds between two turns are half of the match below."""

    min_gap: float = 0.0
    linger: float = 0.0


@pytest.fixture
def play(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> Callable[..., Evening]:
    """`play(service, "--eyes", "off")`: `defcon-player --host --ai 2` with these words, in a match that takes an hour of the game and a moment of ours."""
    folders = (tmp_path / f"match {number}" for number in itertools.count(1))

    def start(service: Counsel, *words: str) -> Evening:
        monkeypatch.setenv("ANTHROPIC_BASE_URL", service.url)
        monkeypatch.setenv("ANTHROPIC_API_KEY", "no-key-at-all")
        game = SmallGame(defcon=5, time=0.0)
        game.screenshot = lambda *_, **__: PICTURE                              # type: ignore[attr-defined]
        cockpit = staffed(game)
        game.phase = "idle"

        def host(*_: Any, **__: Any) -> tuple[Status, int]:
            game.phase = "playing"
            return game.status(), 5010

        def go_on(_: float) -> None:
            game.time += 20.0
            game.defcon = 5 if game.time < 360 else 4 if game.time < 720 else 3 if game.time < 1200 else 2 if game.time < 1800 else 1
            game.soon = {5: 360, 4: 720, 3: 1200, 2: 1800, 1: 0}[game.defcon] - game.time if game.defcon > 1 else None
            game.phase = "playing" if game.time <= 3600 else "finished"
            cockpit.board.refresh()

        for name, stand_in in {"host": host, "take_seat": lambda *_, **__: [], "leave": lambda: None, "close": lambda: None}.items():
            monkeypatch.setattr(cockpit, name, stand_in)
        monkeypatch.setattr(program, "Cockpit", lambda *_, **__: cockpit)
        monkeypatch.setattr(program, "Settings", Hasty)
        monkeypatch.setattr("defcon_ai.player.commander.time.sleep", go_on)
        folder = next(folders)
        code = program.main(["--host", "--ai", "2", "--log", str(folder), *words])
        said = capsys.readouterr()
        return Evening(code, said.err, said.out, sorted(folder.glob("*")))
    return start


def test_defcon_player_with_claude_in_command(counsel: Any, play: Any) -> None:
    service = counsel(anything)
    evening = play(service, "--profile", "commander", "--provider", "anthropic", "--max-cost", "2")
    assert evening.code == 0 and evening.result.startswith("Claude won: ") and 6 <= len(service.requests) <= 14 and service.complaints == []
    assert "Claude Opus 5.6 is ready." in evening.terminal
    assert f"{MODEL} plays as the commander: it gives standing orders, and the built-in rules carry them out second by second." in evening.terminal
    assert "[picture 1456x728, about 1352 tokens]" in evening.terminal and "| budget: $0.03 of $2.00" in evening.terminal and "ORDERS IN FORCE" in evening.terminal
    assert len(service.forms) == 2 and "Left out" not in evening.terminal
    assert [pictures(request) for request in service.requests] == [1] * (len(service.requests) - 1) + [0], "one with every question, but none for the last word"
    assert len(evening.files) == 3 and "no-key-at-all" not in "".join([evening.terminal, evening.result, *(file.read_text(encoding="utf-8") for file in evening.files)])


def test_what_the_options_do_for_a_commander(counsel: Any, play: Any) -> None:
    service = counsel(Answer([thought(), text("{")], events=4, then="pings"), anything)
    evening = play(service, "--profile", "commander", "--eyes", "3", "--effort", "high", "--turn-timeout", "1")
    assert evening.code == 0 and "after 1 s. The match stands still, so the model gets 3 seconds from now on." in evening.terminal
    asked = service.requests[1:]                # The first question came twice
    assert pictures(asked[0]) == 1
    assert all(request["output_config"]["effort"] == "high" and request["max_tokens"] == 32_000 for request in asked)


def test_without_eyes_nobody_speaks_of_a_picture(counsel: Any, play: Any) -> None:
    service = counsel(anything)
    assert play(service, "--profile", "commander", "--eyes", "off").code == 0
    assert not any(map(pictures, service.requests)) and "picture" not in "".join(map(Table.words, service.requests))


def test_when_the_money_is_spent_the_rules_play_on(counsel: Any, play: Any) -> None:
    service = counsel(anything)
    evening = play(service, "--profile", "commander", "--max-cost", "0.06")
    assert evening.code == 0 and evening.result.startswith("Claude won: ") and len(service.requests) == 2
    assert "the budget of $0.06 is used up ($0.05 so far" in evening.terminal and "The autopilot plays the rest of the match." in evening.terminal


def test_claude_plays_with_all_tools_unless_he_is_made_commander(counsel: Any, play: Any) -> None:
    service = counsel(Refusal(401, "authentication_error"))
    claude = Claude(MODEL, Secret("no-key-at-all"), base_url=service.url)
    assert program.profile_of("auto", claude) == ("full", "") and program.profile_of("commander", claude) == ("commander", "")
    evening = play(service, "--no-check")
    assert len(service.requests) == 1 and "strike" in [tool["name"] for tool in service.requests[0]["tools"]] and "plays as the commander" not in evening.terminal


def test_a_gateway_that_garbles_every_answer_does_not_end_the_match(counsel: Any, play: Any) -> None:
    """Whoever hosts would end it for everybody."""
    evening = play(counsel(GARBLED["a text without a text"]), "--profile", "commander")
    assert evening.code == 0 and evening.result.startswith("Claude won: ") and "Anthropic's answer could not be read: TypeError." in evening.terminal


def test_a_match_with_claude_in_command_can_be_played_again(counsel: Any, play: Any) -> None:
    """Out of its transcript, without asking anybody. So a transcript can command, too."""
    service = counsel(anything)
    first = play(service, "--profile", "commander")
    asked = len(service.requests)
    again = play(service, "--profile", "commander", "--provider", "replay", "--transcript", str(first.transcript))
    assert again.code == 0 and len(service.requests) == asked and first.orders == again.orders != []


def test_without_a_model_there_is_nobody_to_command(capsys: pytest.CaptureFixture[str]) -> None:
    """Said at once, before anybody looks for a game."""
    assert program.main(["--host", "--ai", "2", "--api", "127.0.0.1:1", "--no-start", "--no-log", "--profile", "commander", "--autopilot"]) == 2
    said = capsys.readouterr().err
    assert said.startswith("defcon-player: --profile commander")
