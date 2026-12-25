"""How well does a model command? Asks it the questions of situations.json, as the player would, and holds its answers against the keys.

    python dev/bench/bench.py run --base-url http://127.0.0.1:8811/v1 --model local             5 answers to every situation, without thinking first
    python dev/bench/bench.py run ... --effort high --runs 2 --by-turns                          with it. --by-turns: once through all of them, then once more
    python dev/bench/bench.py run ... --kit                                                      the 26 situations of qwen_kit.json instead, which somebody else has written (kit.py)
    python dev/bench/bench.py table dev/bench/results/*.json --out dev/bench/RESULTS.md          what came of it
    python dev/bench/bench.py show dead_hand_europe                                              what the model gets, word by word
    python dev/bench/bench.py check                                                              the keys against the orders in force and against chance. Needs no model

Every answer goes through the player's own code (`Commander._converse`): the request, the schema, the second try after an answer that nobody can read, and what is
put into force. A run that was broken off goes on where it stopped when it is started again with the same --out.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path
from typing import Any, Callable, Iterator, Sequence

sys.path.insert(0, str(Path(__file__).resolve().parent))

import kit                                                                          # noqa: E402
import tables                                                                       # noqa: E402
from judge import by_chance, flat, order_fields, valid, verdict                     # noqa: E402
from stage import HERE, Desk, Raw, edition, key_of, load, set_up                    # noqa: E402

from defcon_ai.player.chat_completions import ChatCompletions                       # noqa: E402  (stage has found the package)
from defcon_ai.player.model import Message, ModelFailure, Reply                     # noqa: E402
from defcon_ai.player.orders import find_object                                     # noqa: E402

PATIENCE = 3600.0                   # Real seconds for one answer. Nothing is lost by waiting here
Item = list[Raw]                    # One situation, or a chain of them that one commander goes through


class Listening(ChatCompletions):
    """The player's own way to a server. It keeps what went over the line."""

    def __init__(self, *arguments: Any, **options: Any) -> None:
        super().__init__(*arguments, **options)
        self.heard: list[Raw] = []
        self._times: Raw = {}

    def ask(self, system: str, message: Message, timeout: float, schema: Raw | None = None, most: int | None = None) -> Reply:
        reply = super().ask(system, message, timeout, schema, most)
        self.heard.append({"text": reply.text, "thoughts": reply.thoughts, "stop": reply.stop, "in": reply.usage.input, "cached": reply.usage.cached, "out": reply.usage.output,
                           "seconds": round(reply.seconds, 2), "valid": _validity(reply.text, schema or {}), **self._times})
        return reply

    def _call(self, path: str, body: Raw | None, timeout: float) -> Any:
        answer = super()._call(path, body, timeout)
        told = answer.get("timings") if isinstance(answer, dict) else None              # llama.cpp's server says it, Ollama does not
        self._times = {name: round(told[f"{what}_n"] / told[f"{what}_per_second"], 2) for name, what in (("read_s", "prompt"), ("write_s", "predicted"))} if told else {}
        return answer


def _validity(text: str, schema: Raw) -> str:
    """"" for an answer that is one JSON object within the schema and nothing else, or what is wrong with it."""
    try:
        return valid(json.loads(text), schema)
    except ValueError:
        return "no answer at all" if not text.strip() else "not JSON" if find_object(text) is None else "JSON with something around it, or with mistakes in it"


# ---------------------------------------------------------------------------------------------------------------------
# Asking


def items(situations: Sequence[Raw], only: Sequence[str] = ()) -> list[Item]:
    """What is asked one after the other: each situation for itself, and a chain as a whole."""
    chain = [entry for entry in situations if entry.get("chain")]
    chosen = [[entry] for entry in situations if not entry.get("chain")] + ([chain] if chain else [])
    return [item for item in chosen if not only or any(entry["id"] in only for entry in item)]


def consult(made: Desk, situation: Raw, model: Any) -> Raw:
    """One answer to the question that the commander has just asked, and what is in force after it."""
    commander, board, before = made.commander, made.commander.cockpit.board, made.orders
    commander.model, commander._patience = model, PATIENCE
    model.heard = []
    made.log.truncate(0)
    made.log.seek(0)
    failure, note = "", commander.note
    try:
        commander._converse(made.message)
    except ModelFailure as error:
        failure = error.message
    after, last = made.orders, model.heard[-1] if model.heard else {}
    said = flat(find_object(last.get("text", "")) or {}) if not failure else {}
    asked = [part.name for part in order_fields(made.question)]
    return {
        "id": situation["id"], "moment": commander._now_asked[0], "verdict": verdict(key_of(situation, made.question), after, board) if not failure else None, "failure": failure,
        "changed": {name: after[name] for name in after if after[name] != before[name]}, "after": {name: after[name] for name in after if name in asked or after[name] != before[name]},
        "repeated": [name for name in asked if name in said and said[name] == before[name]],            # Named although it stays as it is
        "why": str(said.get("why", "")), "note": commander.note if commander.note != note else str(said.get("note", "")), "say": str(said.get("say", "")), "deal": said.get("deal"),
        "cut": [part.name for part in made.question.fields if part.limit and len(str(said.get(part.name, ""))) >= part.limit - 1],
        "remarks": re.findall(r"NOTE (.*)", made.log.getvalue()), "tries": model.heard}


def ask(item: Item, model: Any, name: str) -> Iterator[Raw]:
    """Asks a situation, or a chain in which the commander goes on with what he has said himself."""
    made = set_up(item[0], name)
    yield consult(made, item[0], model)
    for situation in item[1:]:
        set_up(situation, name, made)
        yield consult(made, situation, model)


def run(arguments: argparse.Namespace) -> int:
    model = Listening(arguments.model, arguments.base_url, sees=False, effort=arguments.effort)
    print(model.check(), flush=True)
    speed = "" if arguments.no_warm_up else model.warm_up()
    print(speed, flush=True)
    asking: Callable[..., Iterator[Raw]] = kit.ask if arguments.kit else ask
    questions = kit.items(arguments.only, arguments.effort != "none") if arguments.kit else items(load(), arguments.only)
    wanted = [(number, item) for number in range(1, arguments.runs + 1) for item in questions]
    if not arguments.by_turns:                          # The same question again and again, so that the server has read it already
        wanted.sort(key=lambda entry: entry[1][0]["id"])
    out = Path(arguments.out) if arguments.out else HERE / "results" / f"{'kit-' if arguments.kit else ''}{_file_name(arguments.label or f'{arguments.model}-{arguments.effort}')}.json"
    result: Raw = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {}
    result.setdefault("answers", [])
    mark = kit.mark() if arguments.kit else edition()
    if result.get("edition", mark) != mark:
        print(f"{out} has answers to another version of the player's questions ({result['edition']}, now it is {mark}). Give another --out.")
        return 2
    result |= {"label": arguments.label or f"{arguments.model}, {'without thinking' if arguments.effort == 'none' else 'thinking first'}", "model": arguments.model, "effort": arguments.effort,
               "server": model.server.kind, "about": model.server.about(), "speed": result.get("speed") or speed, "edition": mark, "kit": arguments.kit}
    if not arguments.kit and "chance" not in result:
        result["chance"] = tables.Book().chance         # What blind answers to these very questions would do
    done = {(answer["id"], answer["run"]) for answer in result["answers"]}
    out.parent.mkdir(parents=True, exist_ok=True)
    began = time.monotonic()
    for number, item in wanted:
        if all((entry["id"], number) in done for entry in item):
            continue
        if arguments.minutes and time.monotonic() - began > 60 * arguments.minutes:
            print("The time is up. Start it again to go on.")
            return 3
        for answer in asking(item, model, arguments.name):
            if "cannot be reached" in answer["failure"]:    # The server has gone away. That is no answer of the model's
                print(f"{answer['id']}: {answer['failure']}. Start it again to go on.")
                return 4
            answer["run"] = number
            if arguments.thoughts:
                with open(arguments.thoughts, "a", encoding="utf-8") as file:
                    file.write(json.dumps({"label": result["label"], "id": answer["id"], "run": number, "thoughts": [one["thoughts"] for one in answer["tries"]]}, ensure_ascii=False) + "\n")
            for one in answer["tries"]:                 # Long, and nobody needs them to count
                one["thoughts"] = len(one["thoughts"])
            result["answers"] = [other for other in result["answers"] if (other["id"], other["run"]) != (answer["id"], number)] + [answer]
            _save(out, result)
            seconds = sum(one["seconds"] for one in answer["tries"])
            print(f"{number} {answer['id']:36} {answer['verdict'] or '-':8} {seconds:6.1f} s  {json.dumps(answer['changed'])}{'  ' + answer['failure'] if answer['failure'] else ''}", flush=True)
    return 0


def _save(path: Path, result: Raw) -> None:
    """One line for each answer, so that a difference between two files can be read."""
    head = {key: value for key, value in result.items() if key != "answers"}
    lines = ",\n".join(json.dumps(answer, ensure_ascii=False) for answer in result["answers"])
    half = path.with_suffix(".part")
    half.write_text(f'{json.dumps(head, ensure_ascii=False)[:-1]}, "answers": [\n{lines}\n]}}\n', encoding="utf-8")
    half.replace(path)


def _file_name(text: str) -> str:
    return re.sub(r"[^a-z0-9.]+", "-", text.lower()).strip("-")


# ---------------------------------------------------------------------------------------------------------------------
# Looking


def show(arguments: argparse.Namespace) -> int:
    """What the model gets. The later steps of a chain are shown with an empty note, because the note is the model's own."""
    for situation in load():
        if situation["id"] in arguments.ids or not arguments.ids:
            made = set_up(situation, arguments.name)
            print(f"{'=' * 20} {situation['id']}: {situation['title']}\n")
            if arguments.system:
                print(made.commander.system)
            print(f"{made.message.text}\n")
            print(f"KEY {json.dumps(key_of(situation, made.question))}\nWHY {situation['why']}\n")
    return 0


def check(_: argparse.Namespace) -> int:
    """Whether every situation still asks what it should, and what comes of an answer that changes nothing, and of blind ones."""
    wrong = 0
    print(f"{'':36} {'unchanged':10} {'by chance: good':>16} {'wrong':>6}")
    for situation in load():
        made = set_up(situation)
        key = key_of(situation, made.question)
        unchanged = verdict(key, made.orders, made.commander.cockpit.board)
        fits = unchanged in {True: ("wrong",), False: ("good",)}.get(tables.has_to_change(situation, made), (None, "doubtful"))
        wrong += not fits
        chance = by_chance(situation, made) if key else {}
        print(f"{situation['id']:36} {unchanged or '-':10} {chance.get('good', 0):16.0%} {chance.get('wrong', 0):6.0%}{'' if fits else '  the file says something else'}")
    return 1 if wrong else 0


def main(words: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="bench.py", description="How well does a model command?")
    parser.set_defaults(name="local")
    commands = parser.add_subparsers(required=True)
    asking = commands.add_parser("run", help="ask a model")
    asking.add_argument("--base-url", required=True, metavar="URL")
    asking.add_argument("--model", required=True)
    asking.add_argument("--effort", default="none", help="none (default): the model answers at once. high: it may think first")
    asking.add_argument("--runs", type=int, default=5)
    asking.add_argument("--by-turns", action="store_true", help="once through all situations, then once more, so that a run that is broken off is still a fair one")
    asking.add_argument("--only", nargs="*", default=[], metavar="ID", help="only these situations")
    asking.add_argument("--kit", action="store_true", help="ask the situations of qwen_kit.json. With --effort only the twelve that it marks for models that think")
    asking.add_argument("--name", default="local", help="how the player is called (default: local, as with --model local)")
    asking.add_argument("--label", help="what the tables call this run")
    asking.add_argument("--minutes", type=float, help="stop after so long. The same command goes on from there")
    asking.add_argument("--no-warm-up", action="store_true")
    asking.add_argument("--thoughts", metavar="FILE", help="write down what the model thought, one JSON object for each answer")
    asking.add_argument("--out", metavar="FILE")
    asking.set_defaults(do=run)
    showing = commands.add_parser("show", help="what the model gets")
    showing.add_argument("ids", nargs="*", metavar="ID")
    showing.add_argument("--system", action="store_true", help="with the text that comes before every question")
    showing.set_defaults(do=show)
    commands.add_parser("check", help="the keys, without a model").set_defaults(do=check)
    telling = commands.add_parser("table", help="what came of it")
    telling.add_argument("files", nargs="+", type=Path)
    telling.add_argument("--out", type=Path)
    telling.set_defaults(do=tables.write)
    arguments = parser.parse_args(words)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    return int(arguments.do(arguments))


if __name__ == "__main__":
    sys.exit(main())
