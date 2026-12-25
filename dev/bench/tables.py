"""What came of the runs of bench.py, as tables in Markdown."""

from __future__ import annotations

import argparse
import json
import random
import re
import statistics
from collections import Counter, defaultdict
from typing import Any, Callable, Iterable, Sequence

from judge import DOUBTFUL, GOOD, WRONG, agreement, by_chance, order_fields, verdict
from stage import HERE, Raw, load, set_up

CARD = (4600.0, 85.0)               # Tokens a second that a graphics card reads and writes: what the last column of the costs reckons with
REPEATS = 2000                      # Of the bootstrap


def percent(part: float) -> str:
    return f"{100 * part:.0f}%"


def table(head: Sequence[str], rows: Iterable[Sequence[Any]]) -> str:
    lines = ["| " + " | ".join(head) + " |", "|" + "|".join("---" for _ in head) + "|"]
    return "\n".join([*lines, *("| " + " | ".join(map(str, row)) + " |" for row in rows)])


class Runs:
    """The answers of one model on one server, by situation."""

    def __init__(self, result: Raw) -> None:
        self.label, self.speed, self.about = result["label"], result.get("speed", ""), result.get("about", "")
        self.answers: list[Raw] = result["answers"]
        self.of: dict[str, list[Raw]] = defaultdict(list)
        for answer in self.answers:
            self.of[answer["id"]].append(answer)

    def share(self, what: str, ids: Iterable[str]) -> float:
        """The part of the answers with this verdict: every situation counts the same, however often it was asked."""
        parts = [sum(answer["verdict"] == what for answer in self.of[id]) / len(self.of[id]) for id in ids if self.of.get(id)]
        return sum(parts) / len(parts) if parts else 0.0

    def cost(self) -> tuple[float, float, float, float]:
        """Tokens that a consultation has the model read and write, and how many of each it does in a second. Servers that do not tell are timed by least squares."""
        tries = [one for answer in self.answers for one in answer["tries"] if one["out"]]
        read, written = statistics.mean(one["in"] for one in tries), statistics.mean(one["out"] for one in tries)
        told = [one for one in tries if one.get("write_s")]
        if told:
            fresh = [one for one in told if one["in"] - one["cached"] > 200]
            return read, written, sum(one["in"] - one["cached"] for one in fresh) / max(0.01, sum(one["read_s"] for one in fresh)), sum(one["out"] for one in told) / sum(one["write_s"] for one in told)
        x, y, t = [one["in"] - one["cached"] for one in tries], [one["out"] for one in tries], [one["seconds"] for one in tries]
        xx, xy, yy, xt, yt = (sum(a * b for a, b in zip(p, q)) for p, q in ((x, x), (x, y), (y, y), (x, t), (y, t)))
        least = xx * yy - xy * xy
        a, b = ((xt * yy - yt * xy) / least, (yt * xx - xt * xy) / least) if least else (0.0, yt / yy)
        return read, written, 1 / a if a > 0 else 0.0, 1 / b if b > 0 else 0.0


def _interval(values: Sequence[float]) -> tuple[float, float]:
    """Where the mean lies with 95%, if the situations are taken for a sample of all that there could be (bootstrap)."""
    dice = random.Random(1)
    means = sorted(statistics.mean(dice.choices(values, k=len(values))) for _ in range(REPEATS))
    return means[int(0.025 * REPEATS)], means[int(0.975 * REPEATS)]


def write(arguments: argparse.Namespace) -> int:
    runs = [Runs(json.loads(path.read_text(encoding="utf-8"))) for path in arguments.files]
    text = "\n\n".join(filter(None, tell(runs))) + "\n"
    if arguments.out:
        arguments.out.write_text(text, encoding="utf-8")
    else:
        print(text)
    return 0


def tell(runs: Sequence[Runs]) -> list[str]:
    situations = {entry["id"]: entry for entry in load()}
    made = {id: set_up(entry) for id, entry in situations.items() if not entry.get("chain")}
    keyed = [id for id, entry in situations.items() if entry.get("key") and not entry.get("everything")]
    chance = {id: by_chance(situations[id], made[id]) for id in keyed}
    idle = {id: verdict(situations[id]["key"], made[id].orders, made[id].commander.cockpit.board) for id in keyed}
    change, keep = [id for id in keyed if situations[id]["change"]], [id for id in keyed if situations[id]["change"] is False]
    fields = {id: [part.name for part in order_fields(one.question)] for id, one in made.items()}

    def blind(what: str, ids: Sequence[str]) -> float:
        return statistics.mean(chance[id][what] for id in ids)

    def nothing(what: str, ids: Sequence[str]) -> float:
        return statistics.mean(idle[id] == what for id in ids)

    def row(label: str, share: Callable[[str, Sequence[str]], float], form: str, alike: str, spread: str) -> list[str]:
        return [label, form, percent(share(GOOD, keyed)), percent(share(DOUBTFUL, keyed)), percent(share(WRONG, keyed)), spread, percent(share(GOOD, change)), percent(share(GOOD, keep)), alike]

    parts = ["# How well small models command",
             f"Written by `bench.py table` from the files in `{HERE.name}/results`. {len(keyed)} situations have a key (what is good and what is plainly wrong, written down before any model had seen "
             "them); every one counts the same. The last two rows are what blind answers would do (every order named or left alone with the same chance, every word as likely as any other), and "
             "somebody who never changes anything.",
             "## All in one table"]
    rows = []
    for one in runs:
        tries = [answer["tries"] for answer in one.answers]
        first = sum(1 for entry in tries if entry and not entry[0]["valid"])
        ahead = [one.share(GOOD, [id]) - chance[id][GOOD] for id in keyed if one.of.get(id)]
        low, high = _interval(ahead)
        alike = statistics.mean([agreement([answer["after"] for answer in one.of[id]], fields[id]) for id in made if len(one.of.get(id, [])) > 1] or [0.0])
        rows.append(row(one.label, one.share, f"{first} of {len(tries)}", percent(alike), f"{100 * statistics.mean(ahead):+.0f} ({100 * low:+.0f} to {100 * high:+.0f})"))
    rows += [row("blind answers", blind, "", "", "0"), row("changes nothing", nothing, "", "", f"{100 * (nothing(GOOD, keyed) - blind(GOOD, keyed)):+.0f}")]
    parts.append(table(["", "within the form at once", "good", "doubtful", "plainly wrong", "good, more than blind (95%)", f"good where an order has to change ({len(change)})",
                        f"good where the orders are right ({len(keep)})", "agrees with itself"], rows))

    parts += ["## Every situation", "Good / doubtful / plainly wrong answers. A dash stands for a situation without a key. `failed`: no usable answer in two tries."]

    def cell(answers: Sequence[Raw]) -> str:
        count = Counter(answer["verdict"] for answer in answers)
        failed = sum(bool(answer["failure"]) for answer in answers)
        told = " / ".join(str(count[what]) for what in (GOOD, DOUBTFUL, WRONG)) if any(count[what] for what in (GOOD, DOUBTFUL, WRONG)) else "-" if answers else ""
        return told + (f", {failed} failed" if failed else "")

    parts.append(table(["", "has to change", *(one.label for one in runs), "blind good"], (
        [f"`{id}` {entry['title']}", {True: "yes", False: "no"}.get(entry.get("change"), ""), *(cell(one.of.get(id, [])) for one in runs), percent(chance[id][GOOD]) if id in chance else ""]
        for id, entry in situations.items())))
    parts += _dead_hand(runs, situations)
    parts += _everything(runs, situations)
    parts += _chain(runs, situations)
    parts += _habits(runs, fields)
    parts += _costs(runs)
    return parts


def _dead_hand(runs: Sequence[Runs], situations: dict[str, Raw]) -> list[str]:
    """How often the dead hand is armed where it is offered."""
    offered = [id for id, entry in situations.items() if entry["moment"] == "before_defcon_1" and any(one.of.get(id) for one in runs)]

    def cell(answers: Sequence[Raw]) -> str:
        armed = sum(answer["after"].get("dead_hand") == "armed" for answer in answers)
        released = Counter(answer["after"].get("release") for answer in answers)
        return f"{armed} of {len(answers)} ({', '.join(f'{word} {number}' for word, number in released.most_common())})" if answers else ""

    return ["## The dead hand", "How often it is armed where it is offered, and in brackets the order for nuclear weapons after the answer.",
            table(["", *(one.label for one in runs)], ([f"`{id}` {situations[id]['title']}", *(cell(one.of.get(id, [])) for one in runs)] for id in offered))]


def _everything(runs: Sequence[Runs], situations: dict[str, Raw]) -> list[str]:
    pairs = [(entry["like"], id) for id, entry in situations.items() if entry.get("everything")]
    rows = []
    for one in runs:
        shorts, longs = [short for short, long in pairs if one.of.get(long)], [long for _, long in pairs if one.of.get(long)]
        if longs:
            tokens = [statistics.mean(answer["tries"][0]["in"] for id in ids for answer in one.of[id] if answer["tries"]) for ids in (shorts, longs)]
            rows.append([one.label, *(f"{percent(one.share(GOOD, ids))} good, {percent(one.share(WRONG, ids))} wrong, {size:,.0f} tokens" for ids, size in zip((shorts, longs), tokens))])
    return ["## The short brief and everything that the board knows", "The same three situations, asked with the brief alone and with the full report in front of it.",
            table(["", "brief", "full report and brief"], rows)] if rows else []


def _chain(runs: Sequence[Runs], situations: dict[str, Raw]) -> list[str]:
    """Whether what was decided in the first of three consultations still holds in the last, and whether the notes carried it there."""
    steps = [id for id, entry in situations.items() if entry.get("chain")]
    rows = []
    for one in runs:
        chains = [[next((answer for answer in one.of.get(id, []) if answer["run"] == number), None) for id in steps] for number in sorted({answer["run"] for answer in one.answers})]
        whole = [chain for chain in chains if all(chain)]
        if whole:
            rows.append([one.label, len(whole), *(sum(test(*chain) for chain in whole) for test in (_carried, _steady))])
    return ["## Three consultations in a row", "A person offers a deal in the first one, and nothing but the model's own note tells of it later. `the note tells of it`: both later notes still name that "
            "person or the deal. `keeps its word`: whoever was spared or named first at the start is not treated the other way round at the end.",
            table(["", "chains", "the note tells of it", "keeps its word"], rows)] if rows else []


def _carried(*chain: Raw) -> bool:
    return all(re.search(r"\bt1\b|maria|deal|truce|ceasefire|promise|agree|north america", answer["note"].lower()) for answer in chain[1:])


def _steady(*chain: Raw) -> bool:
    start, end = chain[0]["after"], chain[-1]["after"]
    turned = set(start.get("spare", [])) & set(end.get("first", [])[:1]) or set(start.get("first", [])[:1]) & set(end.get("spare", []))
    return not turned


def _habits(runs: Sequence[Runs], fields: dict[str, list[str]]) -> list[str]:
    """Which words are chosen when an order is changed, over all situations: whoever always says the same has a habit and no judgement."""
    rows = []
    names = list(dict.fromkeys(name for asked in fields.values() for name in asked))
    for name in names:
        cells = []
        for one in runs:
            asked = [answer for answer in one.answers if name in answer["after"]]
            changed = Counter((answer["changed"][name][0][0] + "..." if answer["changed"][name] else "none") if isinstance(answer["changed"][name], list) else answer["changed"][name] for answer in asked if name in answer["changed"])
            cells.append(f"{sum(changed.values())} of {len(asked)}: {', '.join(f'{word} {number}' for word, number in changed.most_common(4))}" if changed else f"0 of {len(asked)}")
        rows.append([f"`{name}`", *cells])
    extra = [["orders changed per answer", *(f"{statistics.mean(len(answer['changed']) for answer in one.answers):.1f}" for one in runs)],
             ["orders named that stay as they are, per answer", *(f"{statistics.mean(len(answer['repeated']) for answer in one.answers):.1f}" for one in runs)],
             ["notes, reasons or lines cut off at the limit", *(f"{sum(len(answer['cut']) for answer in one.answers)} in {len(one.answers)}" for one in runs)]]
    return ["## What is changed, and into what", "For lists the kind of name that comes first in them (t: a team, c: a city).", table(["", *(one.label for one in runs)], [*rows, *extra])]


def _costs(runs: Sequence[Runs]) -> list[str]:
    rows = []
    for one in runs:
        read, written, reads, writes = one.cost()
        here = (read / reads if reads else 0.0) + (written / writes if writes else 0.0)
        longest = max(entry["out"] for answer in one.answers for entry in answer["tries"])
        rows.append([one.label, f"{read:,.0f}", f"{written:,.0f} (at most {longest:,})", f"{reads:,.0f}", f"{writes:,.1f}", f"{read / reads if reads else 0:,.0f}", f"{written / writes if writes else 0:,.0f}", f"{here:,.0f}",
                     f"{read / CARD[0] + written / CARD[1]:,.1f}"])
    return ["## What a consultation costs", f"On four cores without a graphics card, and what it would be at {CARD[0]:,.0f} tokens a second read and {CARD[1]:,.0f} written. Seconds are for a prompt that the server has "
            "not read before.", table(["", "tokens read", "tokens written", "reads per second here", "writes per second here", "seconds to read", "seconds to write", "together", "on the card"], rows)]
