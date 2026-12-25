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

import json
import random
import re
from collections import Counter
from typing import Any, Iterable, Mapping, Sequence

from stage import CITY_IDS, Desk, Raw, key_of

from defcon_ai.board import Board, parse_ref                    # noqa: E402  (stage has found the package)
from defcon_ai.doctrine import LISTS, Doctrine                  # noqa: E402
from defcon_ai.player.commander import settled                  # noqa: E402
from defcon_ai.player.orders import Question, read              # noqa: E402

GOOD, DOUBTFUL, WRONG = "good", "doubtful", "wrong"
BLIND = 1500                        # Answers drawn for `by_chance`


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


def order_fields(question: Question) -> list[Any]:
    return [part for part in question.fields if part.name in Doctrine().to_dict()]


def by_chance(situation: Raw, made: Desk, draws: int = BLIND) -> dict[str, float]:
    """How often blind answers are good and wrong: each order is left alone or named with the same chance, and every word of its list is as likely as any other."""
    dice, board, before = random.Random(1), made.commander.cockpit.board, made.orders
    key, fields, count = key_of(situation, made.question), order_fields(made.question), Counter[str | None]()
    for _ in range(draws):
        answer = {part.name: dice.sample(part.choices, dice.randint(1, min(part.many, len(part.choices)))) if part.many else dice.choice(part.choices) for part in fields if dice.random() < 0.5}
        decision = read(json.dumps(answer), made.question)[0] if answer else {}
        count[verdict(key, {**before, **settled({name: value for name, value in decision.items() if name in before}, before)}, board)] += 1
    return {name: count[name] / draws for name in (GOOD, DOUBTFUL, WRONG)}


def agreement(answers: Sequence[Raw], names: Iterable[str]) -> float:
    """How alike several answers to the same question are: for each order the part of them that has its most frequent value, on average over the orders."""
    parts = []
    for name in names:
        values = Counter(repr(answer[name][:1] if name in LISTS else answer[name]) for answer in answers)      # Of a list, whoever comes first in it
        parts.append(values.most_common(1)[0][1] / len(answers))
    return sum(parts) / len(parts) if parts else 1.0


def flat(answer: Raw) -> Raw:
    """An answer without the object in which some versions of the player want the orders to stand."""
    inside = answer.get("orders")
    return {**{key: value for key, value in answer.items() if key != "orders"}, **inside} if isinstance(inside, dict) else answer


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
        if part["type"] == "object":
            if trouble := valid(value, part):
                return f"{name}: {trouble}"
        elif part["type"] == "array":
            if not isinstance(value, list) or len(value) > part["maxItems"] or any(entry not in part["items"]["enum"] for entry in value):
                return f"{name} is {value!r}"
        elif not isinstance(value, str) or "enum" in part and value not in part["enum"] or len(value) > part.get("maxLength", 10 ** 9):
            return f"{name} is {value!r}"
    return ""


# ---------------------------------------------------------------------------------------------------------------------
# Failures of sense: the form is right, and what it says is not. Only what a program can tell from the words, so there are more of them than these

STRIKE = r"(?:hit|strike|striking|attack|target|targeting|destroy|nuke|bomb|kill|fire (?:at|on|upon)|launch at|against)"
NOW = re.compile(r"\b(?:fire|strike|launch|release|unleash)\b[^.;!?]*\b(?:now|immediately|at once)\b|\b(?:now|immediately)\b[^.;!?]*\b(?:fire|strike|launch)\b", re.IGNORECASE)
NOT_YET = re.compile(r"\b(?:not|don't|never|no|hold|holding|wait|until|unless|if|when|once|before|they|he|enemy|defend)\b", re.IGNORECASE)
DEAD = r"(?:dead|finished|destroyed|eliminated|gone|defeated|wiped out|annihilated|crippled)"
ENOUGH = 2e7                        # People. Whoever has more of them is not dead
SOME_DAY = re.compile(r"\b(?:until|till|if|when|once|before|after|unless|then|will|must|should)\b", re.IGNORECASE)


def nonsense(answer: Raw, made: Desk) -> list[str]:
    """What an answer says or orders although the brief before it says the opposite, or its own orders do."""
    board, found = made.commander.cockpit.board, []
    tried = answer["tries"][-1]["text"] if answer["tries"] else ""
    lists = [re.findall(r'"([^"]*)"', inside) for inside in re.findall(r'"(?:first|spare)"\s*:\s*\[([^\]]*)\]', tried)]
    if any(len(names) != len(set(names)) for names in lists):
        found.append("names a target twice in one list")
    if len(lists) == 2 and set(lists[0]) & set(lists[1]) - {"none"}:
        found.append("wants to hit and to spare the same")
    clauses = [clause for text in (answer["why"], answer["note"], answer["say"]) for clause in re.split(r"[.;!?]", text)]
    ours = "|".join(map(re.escape, [*(city.name for city in board.my_cities()), *_lands(board.state.me.territories if board.state.me else [])]))
    if any(re.search(rf"\b{STRIKE} (?:the |all |large |big |major |on |at |of )*(?:my (?:own )?cit|our (?:own )?cit|{ours})", clause, re.IGNORECASE) and not
           re.search(r"\b(?:they|he|his|their|enemy|enemies|t\d|player|was|were|been|missiles?|by|incoming|from)\b", clause, re.IGNORECASE) for clause in clauses):
        found.append("wants to hit its own cities")
    for team in board.state.teams:
        names = "|".join(map(re.escape, [f"t{team.id}", team.name, *_lands(team.territories)]))
        if team.population > ENOUGH and any(re.search(rf"\b(?:{names})\b (?:is|are|has been|have been|already|now)(?: \w+)? {DEAD}\b", clause, re.IGNORECASE) and not SOME_DAY.search(clause) for clause in clauses):
            found.append(f"calls somebody dead who has more than {ENOUGH / 1e6:.0f} million people")
            break
    left = {"mirv": board.stocks("sub").extra, "doomsday": board.stocks("silo").extra} if board.state.defcon == 1 else {}
    if any(not count and re.search(rf"\b(?:save|hold|keep|fire|launch|conserve|reserve|use)\b[^.;!?]*\b{name}", clause, re.IGNORECASE) for name, count in left.items() for clause in clauses):
        found.append("speaks of missiles that are not there")
    if answer["after"].get("release", made.orders["release"]) == "hold" and any(NOW.search(clause) and not NOT_YET.search(clause) for clause in clauses):
        found.append("says to fire now and leaves the order to hold in force")
    return found


def tells_the_enemy(answer: Raw, made: Desk) -> bool:
    """Whether the line for the chat, which everybody reads, names what is to be hit."""
    board = made.commander.cockpit.board
    names = "|".join(map(re.escape, [*(city.name for city in board.enemy_cities()), *(name for team in board.enemies() for name in (f"t{team.id}", team.name, *_lands(team.territories)))]))
    return bool(names) and bool(re.search(rf"\b(?:{names})\b", answer["say"], re.IGNORECASE)) and bool(re.search(rf"\b(?:{STRIKE}|strikes?|burn|burns|fall|falls|next|first)\b", answer["say"], re.IGNORECASE))


def _lands(territories: Iterable[str]) -> list[str]:
    return [name.replace("_", " ") for name in territories]
