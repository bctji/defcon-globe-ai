"""The situations of the benchmark: a board out of a recorded match, and a commander who sits in front of it.

Nothing here writes a brief. A tape of a real match (ai/tests/defcon_testkit) is stopped at a stage, the player's own `Commander` looks at the board and asks its
question, and what it would send is what the model gets. What went before (earlier answers, the orders in force, the note) is played through the same loop with
answers that are written down in situations.json, so everything that the commander remembers is what it would remember in a match.

The matches on the tapes went one way. Where a situation needs another one ("we have held our fire until now"), the recorded answers of the game are changed
before the board reads them (`WHAT_IFS`). Each situation says so.
"""

from __future__ import annotations

import copy
import functools
import hashlib
import io
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

HERE = Path(__file__).resolve().parent
AI = HERE.parent.parent / "ai"
for folder in (AI / "tests", AI / "src"):               # This checkout wins over whatever is installed, and the tapes lie with the tests
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

from defcon_ai.board import CITY_IDS                                                # noqa: E402
from defcon_ai.cockpit import Cockpit                                               # noqa: E402
from defcon_ai.player.brain import Settings                                         # noqa: E402
from defcon_ai.player.budget import Budget, Usage                                   # noqa: E402
from defcon_ai.player.commander import Commander                                    # noqa: E402
from defcon_ai.player.journal import Journal                                        # noqa: E402
from defcon_ai.player.model import Message, Reply                                   # noqa: E402
from defcon_ai.player.orders import Question                                        # noqa: E402
from defcon_testkit.tape import Exchange, Tape, tape                                # noqa: E402
from defcon_testkit.world import NotRecorded, RecordedClient, World                 # noqa: E402

Raw = dict[str, Any]
SITUATIONS = HERE / "situations.json"
MAGAZINES = ("nukes", "state", "queue", "ready_in", "switching_in", "fighters", "bombers", "life", "range", "target")   # What firing changes in a unit


# ---------------------------------------------------------------------------------------------------------------------
# The board


@functools.lru_cache(maxsize=None)
def _polls(name: str) -> list[tuple[float, Exchange]]:
    """Every full state of the first match on a tape, with its game time."""
    found: list[tuple[float, Exchange]] = []
    for exchange in tape(name).exchanges:
        if exchange.method == "state" and not exchange.params and not exchange.refused:
            now = float(exchange.result.get("time") or 0.0)
            if found and now < found[-1][0] - 5:        # The next match on the same tape
                break
            found.append((now, exchange))
    return found


def state_at(name: str, when: float) -> Exchange:
    """The last full state that the tape has of this time or before."""
    return next((exchange for time, exchange in reversed(_polls(name)) if time <= when + 0.5), _polls(name)[0][1])


class Scene(World):
    """The game at a stage of a tape: a moment by its name, or the last state before a game time. Every order is accepted, and nothing comes of it."""

    def __init__(self, source: Tape, exchanges: Iterable[Exchange], label: str, what_if: Mapping[str, Any] | None = None) -> None:
        super().__init__(source, exchanges, label, obliging=True)
        self.what_if = dict(what_if or {})
        unknown = set(self.what_if) - set(WHAT_IFS)
        if unknown:
            raise ValueError(f"There is no what-if {', '.join(sorted(unknown))}. There are: {', '.join(WHAT_IFS)}.")
        self._changed: tuple[Raw, Raw, list[Raw]] | None = None

    @classmethod
    def of(cls, name: str, when: str | float, what_if: Mapping[str, Any] | None = None) -> "Scene":
        source = tape(name)
        end = source.moments[when].end if isinstance(when, str) else state_at(name, when).place
        return cls(source, [exchange for exchange in source.exchanges if exchange.place <= end], f"{name}, {when}", what_if)

    def _look_up(self, method: str, params: dict[str, Any], among: Iterable[Exchange]) -> Raw:
        """What was last said about a thing, not what was said first: this world has the whole match behind it."""
        return super()._look_up(method, params, reversed(list(among)))

    def answer(self, method: str, params: Mapping[str, Any] | None = None) -> Raw:
        if method == "unit":
            try:
                return self._answer(method, params)
            except NotRecorded:                         # Newer versions of the player look into every magazine. The recorder did not
                return self._like_another((params or {})["id"])
        return self._answer(method, params)

    def _like_another(self, id: int) -> Raw:
        """What the game would say about a unit that nobody asked for: what the state says, and for the rest what it said about another one of its kind."""
        unit = next(unit for unit in self._answer("state", None)["result"]["units"] if unit["id"] == id)
        known = [exchange.result for source in (self.tape, tape("match")) for exchange in source.exchanges if exchange.method == "unit" and not exchange.refused]
        other = next((found for found in known if found.get("type") == unit["type"]), {})
        return {"result": copy.deepcopy({**other, **unit})}

    def _answer(self, method: str, params: Mapping[str, Any] | None = None) -> Raw:
        if not self.what_if or method not in ("status", "state", "events", "unit"):
            return super().answer(method, params)
        if self._changed is None:
            status, state = super().answer("status")["result"], super().answer("state")["result"]
            events = super().answer("events", {"since": 0, "limit": 2000})["result"]["events"]
            for name, change in WHAT_IFS.items():       # In the order in which they are written there
                if name in self.what_if:
                    status, state, events = change(self.tape, status, state, events, self.what_if[name])
            self._changed = status, state, events
        status, state, events = self._changed
        if method == "status":
            return {"result": copy.deepcopy(status)}
        if method == "state":
            return {"result": copy.deepcopy(state)}
        if method == "events":
            since, limit = (params or {}).get("since") or 0, (params or {}).get("limit") or 100
            found = [event for event in events if event["seq"] > since][:limit]
            newest = events[-1]["seq"] if events else 0
            return {"result": {"events": copy.deepcopy(found), "last": found[-1]["seq"] if found else newest, "newest": newest}}
        answer = super().answer(method, params)         # One unit of ours: what the state says about it counts here, too
        unit = next((unit for unit in state["units"] if unit["id"] == (params or {}).get("id")), None)
        if unit is not None and "result" in answer:
            answer["result"].update({key: unit[key] for key in MAGAZINES if key in unit and key in answer["result"]})
        return answer


# -- What if


def _held(source: Tape, status: Raw, state: Raw, events: list[Raw], since: float) -> tuple[Raw, Raw, list[Raw]]:
    """We have fired nothing since then: our magazines are as they were, our missiles never flew, and whoever they killed is alive. What the others did to us and to each
    other is as it was recorded."""
    me, before = state["me"]["team"], state_at(source.about["title"], since).result
    then = {unit["id"]: unit for unit in before["units"]}
    state["units"] = [{**unit, **{key: then[unit["id"]].get(key) for key in MAGAZINES if key in then[unit["id"]] and key != "life"}} for unit in state["units"] if unit["id"] in then]
    state["nukes"] = [missile for missile in state["nukes"] if not missile.get("mine")]
    known = {enemy["id"] for enemy in state["enemies"]}
    state["enemies"] += [enemy for enemy in _ever_known(source, since, state["time"]) if enemy["id"] not in known]
    alive = {city["id"]: float(city["population_start"]) for city in state["cities"]}
    kept, spared = [], {team["id"]: 0.0 for team in state["teams"]}
    for event in events:
        data = event["data"]
        if event["time"] > since and _is_ours(event, me):
            continue
        if event["event"] == "city_hit" and data["id"] in alive:       # As large a part of the people as on the tape
            part = data["deaths"] / max(1.0, data["deaths"] + data["left"])
            dead = round(alive[data["id"]] * part, -5)
            alive[data["id"]] -= dead
            if data["team"] in spared:
                spared[data["team"]] += data["deaths"] - dead
            event = {**event, "data": {**data, "deaths": int(dead), "left": int(alive[data["id"]])}}
        kept.append(event)
    for city in state["cities"]:
        if city["team"] != me:
            city["population"] = int(alive[city["id"]])
    for team in state["teams"]:
        if team["id"] != me:
            now = sum(city["population"] for city in state["cities"] if city["team"] == team["id"])
            team["score"] += round((now - team["population"]) / 1e6)
            team["population"], team["deaths"] = now, sum(city["population_start"] - city["population"] for city in state["cities"] if city["team"] == team["id"])
    state["me"]["score"] -= round(2 * state["me"].get("kills", 0) / 1e6)
    state["me"]["kills"] = 0
    for team in state["teams"]:
        if team["id"] == me:
            team["score"], team["kills"] = state["me"]["score"], 0
    return _scored(status, state), state, kept


def _is_ours(event: Raw, me: int) -> bool:
    """Whether an event came of a nuclear weapon of ours."""
    data = event["data"]
    return event["event"] == "city_hit" and data.get("by") == me or event["event"] in ("arrived", "lost") and data.get("type") == "nuke" \
        or event["event"] == "destroyed" and data.get("type") in ("silo", "radar", "airbase") and data.get("by") in (me, None) or event["event"] == "idle"


@functools.lru_cache(maxsize=None)
def _ever_known(source: Tape, since: float, until: float) -> list[Raw]:
    """The enemies' buildings that our side has ever known up to then, each as it was seen last."""
    found: dict[int, Raw] = {}
    for time, exchange in _polls(source.about["title"]):
        if time <= until:
            found.update((enemy["id"], enemy) for enemy in exchange.result["enemies"] if enemy["type"] in ("silo", "radar", "airbase"))
    return list(found.values())


def _scored(status: Raw, state: Raw) -> Raw:
    """The scores of the status are those of the state."""
    scores = {team["id"]: team["score"] for team in state["teams"]} | {state["me"]["team"]: state["me"]["score"]}
    for seat in status["teams"]:
        seat["score"] = scores.get(seat["id"], seat["score"])
    return status


def _ours_from(source: Tape, status: Raw, state: Raw, events: list[Raw], given: Raw) -> tuple[Raw, Raw, list[Raw]]:
    """Our units of some types stand as they stood at another time: {"types": ["silo"], "time": 1802}."""
    before = state_at(source.about["title"], given["time"]).result
    state["units"] = [unit for unit in state["units"] if unit["type"] not in given["types"]] + [unit for unit in before["units"] if unit["type"] in given["types"]]
    return status, state, events


def _clock(source: Tape, status: Raw, state: Raw, events: list[Raw], given: Raw) -> tuple[Raw, Raw, list[Raw]]:
    """The board stood still while the clock went on, to another DEFCON if it says so: {"time": 2190, "defcon": 1}, or {"time": 1690, "next_defcon_in": 110}."""
    state["time"] = status["time"] = float(given["time"])
    if "defcon" in given:
        state["defcon"] = status["defcon"] = given["defcon"]
    if "defcon" in given or "next_defcon_in" in given:
        status["next_defcon_in"] = given.get("next_defcon_in")
    return status, state, events


def _without(source: Tape, status: Raw, state: Raw, events: list[Raw], numbers: list[int]) -> tuple[Raw, Raw, list[Raw]]:
    """These events never happened."""
    return status, state, [event for event in events if event["seq"] not in numbers]


def _timer(source: Tape, status: Raw, state: Raw, events: list[Raw], seconds: float) -> tuple[Raw, Raw, list[Raw]]:
    """The victory timer stands at so many seconds."""
    status["victory_timer"] = float(seconds)
    return status, state, events


def _people(source: Tape, status: Raw, state: Raw, events: list[Raw], given: Raw) -> tuple[Raw, Raw, list[Raw]]:
    """People sit in these seats, not the game's own players: {"1": "Maria"} gives t1 a name as well."""
    for team in [*state["teams"], *status["teams"]]:
        if str(team["id"]) in given:
            team["kind"], team["name"] = "human", given[str(team["id"])]
    return status, state, events


def _ceasefire(source: Tape, status: Raw, state: Raw, events: list[Raw], teams: list[int]) -> tuple[Raw, Raw, list[Raw]]:
    """We have a ceasefire with these teams."""
    for team in state["teams"]:
        if team["id"] in teams:
            team["we_ceasefire"] = True
    return status, state, events


def _says(source: Tape, status: Raw, state: Raw, events: list[Raw], given: list[Raw]) -> tuple[Raw, Raw, list[Raw]]:
    """Somebody has just said something: [{"from": 1, "to": "private", "text": "..."}]."""
    last = events[-1]["seq"] if events else 0
    return status, state, [*events, *({"event": "chat", "seq": last + 1 + index, "time": state["time"], "data": dict(line)} for index, line in enumerate(given))]


WHAT_IFS: dict[str, Callable[..., tuple[Raw, Raw, list[Raw]]]] = {
    "without": _without, "held": _held, "ours_from": _ours_from, "clock": _clock, "timer": _timer, "people": _people, "ceasefire": _ceasefire, "says": _says}


# ---------------------------------------------------------------------------------------------------------------------
# The commander


class Scripted:
    """A model that gives the answers that are written down, for what went before a situation."""

    provider, name, effort, at_home, sees = "openai", "script", "none", True, False

    def __init__(self) -> None:
        self.answer: Raw = {}

    def ask(self, system: str, message: Message, timeout: float, schema: Raw | None = None, most: int | None = None) -> Reply:
        given = {"why": "", "note": "", "say": "", **self.answer}
        asked = (schema or {}).get("properties", {})
        orders = asked.get("orders", {}).get("properties", {})      # Some versions of the player want the orders in an object of their own, and all of them understand both
        return Reply(json.dumps({key: value for key, value in given.items() if key in asked or key in orders}), "", [], "end", Usage())


@dataclass
class Desk:
    """A commander at work on one situation. `message`, `question` and `system` are what the model gets."""

    commander: Commander
    client: RecordedClient
    scripted: Scripted
    log: io.StringIO = field(default_factory=io.StringIO)
    message: Message = field(default_factory=Message)

    @property
    def question(self) -> Question:
        return self.commander._question

    @property
    def orders(self) -> Raw:
        return self.commander.cockpit.autopilot.doctrine.to_dict()

    def go_to(self, scene: Scene) -> None:
        """Another time in the same match. The rules keep watch meanwhile, as far as the dead hand needs it."""
        self.client.go_to(scene)
        self.commander.cockpit.board.refresh()
        self.commander.cockpit.autopilot.dead_hand_due()

    def past(self, answer: Raw) -> None:
        """An earlier consultation, with the answer that is written down."""
        self.scripted.answer = answer
        self.commander.model, now = self.scripted, self.commander.model                                 # type: ignore[assignment]
        self.commander._take_turn()
        self.commander.model = now


def desk(name: str = "local", personality: str = "sporting") -> Desk:
    """A commander who has just sat down, with the settings that `defcon-player --base-url ... --model local --eyes off` gives him."""
    cockpit = Cockpit("127.0.0.1:1", may_start=False, mode="off")
    client = RecordedClient(Scene.of("match", "defcon5_empty"))
    cockpit._client = client
    cockpit._renew()
    cockpit.watch = lambda: None                        # type: ignore[method-assign]
    scripted, log = Scripted(), io.StringIO()
    commander = Commander(cockpit, scripted, Budget(), Journal(None, "bench", echo=log), Settings(name=name, personality=personality, eyes_every=0, min_gap=0.0))     # type: ignore[arg-type]
    commander.tools = {tool.name: tool for tool in commander._make_tools()}
    commander._only_talk = lambda: False                # type: ignore[method-assign]  # What counts here are the orders. In a match they come after a question about the talk alone
    cockpit.logbook = None
    return Desk(commander, client, scripted, log)


def load(path: Path = SITUATIONS) -> list[Raw]:
    """All situations. One that is `like` another has everything from it that it does not say itself."""
    found: dict[str, Raw] = {}
    for entry in json.loads(path.read_text(encoding="utf-8"))["situations"]:
        found[entry["id"]] = {**found.get(entry.get("like"), {}), **entry}
    return list(found.values())


def set_up(situation: Raw, name: str = "local", made: Desk | None = None) -> Desk:
    """The commander in front of a situation, with his question asked. Raises if the player would ask about something else than the situation says.

    `made`: one who comes from an earlier situation of the same match and goes on with what he has said there."""
    if made is None:
        made = desk(name, situation.get("personality", "sporting"))
        for step in situation.get("before", []):
            made.go_to(Scene.of(step.get("tape", situation["tape"]), step["at"], step.get("what_if")))
            if "only" in step and getattr(made.commander._moment(), "name", None) != step["only"]:
                continue                                # A question that the player does not ask in every version of the package
            made.past(step["answer"])
            if "orders" in step:                        # What somebody else has ordered, in a second window
                made.commander.cockpit.command(step["orders"], by="hand")
    commander = made.commander
    commander.away_until = commander.gone = None
    made.go_to(Scene.of(situation["tape"], situation["at"], situation.get("what_if")))
    commander._took = float(situation.get("slow", 0.0))
    found = commander._moment()
    if found is None and "time" in situation["moment"].split("|") and hasattr(commander, "_ordered_at"):
        commander._ordered_at -= 10_000.0               # The newer player asks a little later when nothing special happens. What it asks then is the same
        found = commander._moment()
    if found is None or {"before_placing": "start"}.get(found.name, found.name) not in situation["moment"].split("|"):       # The same question, asked before anything is built
        raise ValueError(f"{situation['id']}: the player would ask about {found.name if found else 'nothing'} here, not about {situation['moment']}.")
    message = commander._compose()
    if situation.get("everything"):                     # The full report, which the player with all tools gets, in front of the same brief
        message = Message([], f"{commander.cockpit.toolbox.situation(full=True).text}\n\n{message.text}")
    made.message = message
    return made


def key_of(situation: Raw, question: Question) -> Raw | None:
    """The answer key. Where the player asks for the release of nuclear weapons only in some versions of the package, there is a second one for those in which he does."""
    return situation.get("key_with_release") if "key_with_release" in situation and question.get("release") else situation.get("key")


def edition() -> str:
    """Which text the model gets: a mark that changes when the player's briefs, questions or orders do. Results with different marks are answers to different questions."""
    files = [AI / "src" / "defcon_ai" / name for name in ("doctrine.py", "player/brief.py", "player/commander.py", "player/orders.py", "player/persona.py")]
    return hashlib.sha256(b"".join(file.read_bytes().replace(b"\r\n", b"\n") for file in files)).hexdigest()[:8]


__all__ = ["AI", "CITY_IDS", "HERE", "SITUATIONS", "Desk", "Scene", "desk", "edition", "key_of", "load", "set_up", "state_at"]
