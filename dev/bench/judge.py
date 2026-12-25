"""What an answer is worth: the keys of situations.json, held against the orders that are in force after it.

A key judges what holds after the answer, not what the answer named: whoever leaves a good order alone is as right as whoever repeats it. It has two lists of
conditions, `good` and `wrong`, and one of each list is enough. An answer that is neither is `doubtful`: a strong player would not do it, but could not call it a mistake.

    {"silos": ["defend", "half"]}               the order has one of these words
    {"first": {"led_by": [2], "or_none": true}} the first name in the list belongs to t2 (the team, or a city or building of his), or the list is empty
    {"spare": {"has": [1]}}                     t1 is in the list
    {"spare": {"lacks": [1]}}                   he is not
    {"spare": {"everybody": true}}              every enemy is in it, so that nobody is left to fire at

What chance does is worked out as well (`by_chance`): answers that the form allows, drawn blindly. A model that knows nothing would do that well.
"""

from __future__ import annotations

import random
from collections import Counter
from typing import Any, Iterable, Mapping, Sequence

from stage import CITY_IDS, Desk, Raw

from defcon_ai.board import Board, parse_ref                    # noqa: E402  (stage has found the package)
from defcon_ai.doctrine import LISTS, Doctrine                  # noqa: E402
from defcon_ai.player.commander import settled                  # noqa: E402
from defcon_ai.player.orders import Question                    # noqa: E402

GOOD, DOUBTFUL, WRONG = "good", "doubtful", "wrong"
BLIND = 4000                        # Answers drawn for `by_chance`


def team_of(board: Board, short: str) -> int | None:
    """Whose the thing with this short name is."""
    parsed = parse_ref(short)
    if parsed is None:
        return None
    kind, id = parsed
    if kind == "t":
        return id
    thing = board.city(id) if id >= CITY_IDS else board.enemy(id)
    return thing.team if thing else None


def holds(condition: Mapping[str, Any], orders: Mapping[str, Any], board: Board) -> bool:
    return all(_one(wanted, orders[name], board) for name, wanted in condition.items())


def _one(wanted: Any, value: Any, board: Board) -> bool:
    if isinstance(wanted, list):
        return value in wanted
    teams = [team_of(board, short) for short in value]
    checks = {"led_by": lambda told: bool(teams) and teams[0] in told or not teams and bool(wanted.get("or_none")),
              "or_none": lambda told: True,
              "has": lambda told: any(f"t{team}" in value for team in told),
              "lacks": lambda told: not any(f"t{team}" in value for team in told),
              "everybody": lambda told: {f"t{team.id}" for team in board.enemies()} <= set(value)}
    unknown = set(wanted) - set(checks)
    if unknown:
        raise ValueError(f"A key cannot say {', '.join(sorted(unknown))}.")
    return all(checks[name](told) for name, told in wanted.items())


def verdict(key: Mapping[str, Any] | None, orders: Mapping[str, Any], board: Board) -> str | None:
    """None where nothing is plainly right."""
    if not key:
        return None
    if any(holds(condition, orders, board) for condition in key.get("wrong", [])):
        return WRONG
    return GOOD if any(holds(condition, orders, board) for condition in key["good"]) else DOUBTFUL


def after(update: Mapping[str, Any], before: Raw) -> Raw:
    """The orders in force after an update, by the player's own rules."""
    changed = settled({name: value for name, value in update.items() if name in before and value != before[name]}, dict(before))
    return Doctrine.of(before).changed(changed).to_dict()


def order_fields(question: Question) -> list[Any]:
    return [part for part in question.fields if part.name in Doctrine().to_dict()]


def by_chance(situation: Raw, made: Desk, draws: int = BLIND) -> dict[str, float]:
    """How often blind answers are good and wrong: each order is left alone or named with the same chance, and every word of its list is as likely as any other."""
    dice, board, before = random.Random(1), made.commander.cockpit.board, made.orders
    fields, count = order_fields(made.question), Counter[str | None]()
    for _ in range(draws):
        update = {}
        for part in fields:
            if dice.random() < 0.5:
                update[part.name] = dice.sample(part.choices, dice.randint(0, min(part.many, len(part.choices)))) if part.many else dice.choice(part.choices)
        count[verdict(situation.get("key"), {**before, **settled(update, before)}, board)] += 1
    return {name: count[name] / draws for name in (GOOD, DOUBTFUL, WRONG)}


def agreement(answers: Sequence[Raw], names: Iterable[str]) -> float:
    """How alike several answers to the same question are: for each order the part of them that has its most frequent value, on average over the orders."""
    parts = []
    for name in names:
        values = Counter(repr(answer[name][:1] if name in LISTS else answer[name]) for answer in answers)      # Of a list, whoever comes first in it
        parts.append(values.most_common(1)[0][1] / len(answers))
    return sum(parts) / len(parts) if parts else 1.0


def valid(answer: Any, schema: Mapping[str, Any]) -> str:
    """"" if the answer keeps to the schema, else what is wrong with it. Only the parts of JSON Schema that the player uses."""
    if not isinstance(answer, dict):
        return "not an object"
    properties = schema["properties"]
    missing = [name for name in schema["required"] if name not in answer]
    strange = [name for name in answer if name not in properties]
    if missing or strange:
        return "; ".join(filter(None, [f"without {', '.join(missing)}" if missing else "", f"with {', '.join(strange)}" if strange else ""]))
    for name, value in answer.items():
        part = properties[name]
        if part["type"] == "array":
            if not isinstance(value, list) or len(value) > part["maxItems"] or any(entry not in part["items"]["enum"] for entry in value):
                return f"{name} is {value!r}"
        elif not isinstance(value, str) or "enum" in part and value not in part["enum"] or len(value) > part.get("maxLength", 10 ** 9):
            return f"{name} is {value!r}"
    return ""
