"""The 26 situations of qwen_kit.json, which were written beside the ones here by somebody who had watched a small model command a real match.

Their briefs are texts and no boards, bent until the right answer is obvious, and each has a rule for it. The file has a runner of its own. This module asks the same questions
through the player's own code and by the same rules, so that they can stand in the same tables. A rule knows only right and wrong. For the models that think first the file marks twelve.
"""

from __future__ import annotations

import functools
import json
import zlib
from typing import Any, Iterator, Sequence

from judge import GOOD, WRONG, flat
from stage import HERE, Raw

from defcon_ai.player.commander import ANSWER, THOUGHTS, settled                   # noqa: E402  (stage has found the package)
from defcon_ai.player.model import Message                                          # noqa: E402
from defcon_ai.player.orders import Field, Question, Unreadable, find_object, read  # noqa: E402

KIT = HERE / "qwen_kit.json"
FREE = ("why", "note", "say")


@functools.lru_cache(maxsize=1)
def load() -> Raw:
    found: Raw = json.loads(KIT.read_text(encoding="utf-8"))
    damaged = [entry["name"] for entry in found["situations"] if format(zlib.crc32("".join(_as_written(entry, found).split()).encode()), "08x") != entry["crc"]]
    if damaged:
        raise ValueError(f"{KIT} is damaged: {', '.join(damaged)}.")
    return found


def mark() -> str:
    """Which text the model gets: the file has the words, and the player the form in which they are asked."""
    kit = load()
    return format(zlib.crc32("".join(words(entry, kit) for entry in kit["situations"]).encode()), "08x")


def items(only: Sequence[str] = (), thinks: bool = False) -> list[list[Raw]]:
    chosen = [entry for entry in load()["situations"] if (entry["name"] in only if only else entry.get("thinking") or not thinks)]
    if "orders" in question(chosen[0], load()).schema()["properties"]:      # The three short ones say in their own words where the orders stand, and that is not there
        chosen = [entry for entry in chosen if "question" not in entry]
    return [[{**entry, "id": entry["name"]}] for entry in chosen]


def _as_written(entry: Raw, kit: Raw) -> str:
    """The message as the runner in the file puts it together. The checksums are for this."""
    lines = kit["lines"]
    asked = entry["question"] if "question" in entry else "\n".join([
        lines["head"], *(lines[name] for name in entry["always"]), lines["change"],
        *(lines[name].replace("{}", ", ".join(value) or "none" if isinstance(value, list) else value) for name, value in entry["orders"].items()), *([entry["deal_line"]] if "deal" in entry else [])])
    return f"{entry['brief']}\n\n{asked}"


def words(entry: Raw, kit: Raw) -> str:
    """The whole message, in the form in which the player asks now. The three short ones have a question of their own, which stays as it is."""
    return _as_written(entry, kit) if "question" in entry else f"{entry['brief']}\n\n{question(entry, kit).words()}"


def question(entry: Raw, kit: Raw) -> Question:
    """What may be answered, for the words, the schema and for reading the answer."""
    def text(line: str) -> str:
        return line.partition('": ')[2]

    def field(name: str) -> Field:
        if name in FREE:
            return Field(name, text(kit["lines"][next(line for line in entry["always"] if line.rstrip("*") == name)]), limit=kit["limits"][name])
        if name == "deal":
            return Field(name, text(entry["deal_line"]), tuple(entry["deal"]), usual="none", optional=True)
        value = entry["orders"][name]
        about = text(kit["lines"][name]).replace("{}", ", ".join(value) or "none" if isinstance(value, list) else value)
        if isinstance(value, list):
            return Field(name, about, (*entry["names"], "none"), many=4, optional=True)
        return Field(name, about, tuple(kit["choices"][name]), optional=True)

    return Question([field(name) for name in entry["order"]])


def right(entry: Raw, orders: Raw, deal: str, kit: Raw) -> bool:
    """The rule of the situation, as the file writes it: `o` are the orders after the answer."""
    def team(name: str) -> str | None:
        return name if name.startswith("t") else next((owner for owner, cities in kit["cities"].items() if name in cities), None)

    known = {"o": orders, "aims": lambda: team(orders["first"][0]) if orders["first"] else None, "spares": lambda name: name in orders["spare"], "deal": lambda offer: deal == offer}
    return bool(eval(entry["right"], {"__builtins__": {}}, known))      # noqa: S307 - our own file, and its rules see nothing but these four


def ask(item: list[Raw], model: Any, name: str) -> Iterator[Raw]:
    """One answer. Like the player it asks once more if there was no decision in the first."""
    entry, kit = item[0], load()
    asked, before = question(entry, kit), {**kit["usual"], **entry["orders"]}
    message, model.heard = Message([], words(entry, kit)), []
    decision: Raw = {}
    failure = ""
    for last in (False, True):
        reply = model.ask(kit["system"], message, 3600.0, asked.schema(), ANSWER if model.effort == "none" else ANSWER + THOUGHTS)
        try:
            decision, _ = read(reply.text, asked)
            break
        except Unreadable as error:
            message = Message([], f"{words(entry, kit)}\n\nYour last answer could not be used. {error} Write the JSON object and nothing else.")
            failure = "The model gave no usable answer twice." if last else ""
    changed = settled({key: value for key, value in decision.items() if key in before and value != before[key]}, before)
    after, said = {**before, **changed}, flat(find_object(model.heard[-1]["text"]) or {})
    yield {"id": entry["name"], "moment": entry["moment"], "verdict": None if failure else GOOD if right(entry, after, str(decision.get("deal", "")), kit) else WRONG, "failure": failure, "changed": changed,
           "after": {key: after[key] for key in after if key in entry["orders"] or key in changed}, "repeated": [key for key in entry["orders"] if key in said and said[key] == before[key]],
           "why": str(said.get("why", "")), "note": str(said.get("note", "")), "say": str(said.get("say", "")), "deal": said.get("deal"),
           "cut": [part.name for part in asked.fields if part.limit and len(str(said.get(part.name, ""))) >= part.limit - 1], "remarks": [], "tries": model.heard}


def unchanged() -> dict[str, bool]:
    """Whether somebody who changes nothing would be right."""
    kit = load()
    return {entry["name"]: right(entry, {**kit["usual"], **entry["orders"]}, "", kit) for entry in kit["situations"]}
