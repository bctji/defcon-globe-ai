"""What came of the runs of bench.py, as tables in Markdown."""

from __future__ import annotations

import argparse
import functools
import json
import random
import re
import statistics
from collections import Counter, defaultdict
from typing import Any, Iterable, Mapping, Sequence

import kit
from judge import DOUBTFUL, GOOD, WRONG, agreement, by_chance, nonsense, order_fields, tells_the_enemy, verdict
from stage import Desk, Raw, key_of, load, set_up

CARD = (4600.0, 85.0)               # Tokens a second that a graphics card reads and writes: what the last column of the costs reckons with
REPEATS = 2000                      # Of the bootstrap


def percent(part: float) -> str:
    return f"{100 * part:.0f}%"


def table(head: Sequence[str], rows: Iterable[Sequence[Any]]) -> str:
    lines = ["| " + " | ".join(head) + " |", "|" + "|".join("---" for _ in head) + "|"]
    return "\n".join([*lines, *("| " + " | ".join(map(str, row)) + " |" for row in rows)])


def has_to_change(situation: Raw, made: Desk) -> bool | None:
    """Whether the orders in force have to change, in the version of the player that asks here."""
    return situation.get("change_with_release", situation.get("change")) if key_of(situation, made.question) is not situation.get("key") else situation.get("change")


class Book:
    """The situations as they are asked now. Everything about them that takes a moment is worked out once."""

    def __init__(self) -> None:
        self.situations = {entry["id"]: entry for entry in load()}
        self.made = {id: set_up(entry) for id, entry in self.situations.items()}
        self.keyed = [id for id, entry in self.situations.items() if entry.get("key") and not entry.get("everything")]
        self.fields = {id: [part.name for part in order_fields(one.question)] for id, one in self.made.items()}

    @functools.cached_property
    def chance(self) -> dict[str, dict[str, float]]:
        return {id: by_chance(self.situations[id], self.made[id]) for id in self.keyed}


class Runs:
    """The answers of one model on one server, by situation."""

    def __init__(self, result: Raw, book: Book | None = None) -> None:
        self.label, self.speed, self.about, self.kit, self.edition = result["label"], result.get("speed", ""), result.get("about", ""), bool(result.get("kit")), result.get("edition", "")
        self.player = result.get("model"), result.get("server"), result.get("effort")
        self.answers: list[Raw] = result["answers"]
        self.of: dict[str, list[Raw]] = defaultdict(list)
        for answer in self.answers:
            self.of[answer["id"]].append(answer)
        self.changes: dict[str, bool | None] = {}
        self.chance: dict[str, dict[str, float]] = result.get("chance") or (book.chance if book and not self.kit else {})
        if book is None or self.kit:
            return
        for id, answers in self.of.items():             # Judged once more, by the keys as they are now
            situation, made = book.situations[id], book.made[id]
            asked = any("release" in answer["after"] for answer in answers)
            second = asked and "key_with_release" in situation
            self.changes[id] = situation["change_with_release"] if second else situation.get("change")
            for answer in answers:
                answer["verdict"] = None if answer["failure"] else verdict(situation["key_with_release"] if second else situation.get("key"), {**made.orders, **answer["after"]}, made.commander.cockpit.board)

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


def _interval(values: Sequence[float]) -> str:
    """The mean in points of a hundred, and where it lies with 95% if the situations are taken for a sample of all that there could be (bootstrap)."""
    if not values:
        return ""
    dice = random.Random(1)
    means = sorted(statistics.mean(dice.choices(values, k=len(values))) for _ in range(REPEATS))
    return f"{100 * statistics.mean(values):+.0f} ({100 * means[int(0.025 * REPEATS)]:+.0f} to {100 * means[int(0.975 * REPEATS)]:+.0f})"


def write(arguments: argparse.Namespace) -> int:
    results = [json.loads(path.read_text(encoding="utf-8")) for path in arguments.files]
    book = Book()
    runs = [Runs(result, book) for result in results]
    text = "\n\n".join(filter(None, tell(runs, book))) + "\n"
    if arguments.out:
        arguments.out.write_text(text, encoding="utf-8")
    else:
        print(text)
    return 0


def tell(runs: Sequence[Runs], book: Book) -> list[str]:
    ours, kits = [one for one in runs if not one.kit], [one for one in runs if one.kit]
    parts = ["# How well small models command, in tables",
             f"Written by `bench.py table`. {len(book.keyed)} situations of `situations.json` have a key: what is good and what is plainly wrong, written down before any model had seen them. "
             "Every situation counts the same."]
    if ours:
        parts += [*_summary(ours, book), *_versions(ours, book), *_sense(ours, book), *_situations(ours, book), *_dead_hand(ours, book), *_everything(ours, book), *_chain(ours, book), *_habits(ours, book)]
    return [*parts, *_kit(kits), *_costs(runs)]


def _summary(runs: Sequence[Runs], book: Book) -> list[str]:
    def row(label: str, share: Any, form: str, more: str, alike: str, change: Sequence[str], keep: Sequence[str]) -> list[str]:
        return [label, form, *(percent(share(what, book.keyed)) for what in (GOOD, DOUBTFUL, WRONG)), more, percent(share(GOOD, change)), percent(share(GOOD, keep)), alike]

    def sides(changes: Mapping[str, bool | None]) -> tuple[list[str], list[str]]:
        return [id for id in book.keyed if changes.get(id)], [id for id in book.keyed if changes.get(id) is False]

    rows = []
    for one in runs:
        tries = [answer["tries"] for answer in one.answers]
        ahead = [one.share(GOOD, [id]) - one.chance[id][GOOD] for id in book.keyed if one.of.get(id) and id in one.chance]
        alike = [agreement([answer["after"] for answer in one.of[id]], [name for name in book.fields[id] if name in one.of[id][0]["after"]]) for id in book.situations if len(one.of.get(id, [])) > 1]
        rows.append(row(one.label, one.share, f"{sum(1 for entry in tries if entry and not entry[0]['valid'])} of {len(tries)}", _interval(ahead), percent(statistics.mean(alike)) if alike else "", *sides(one.changes)))
    now = {id: has_to_change(book.situations[id], book.made[id]) for id in book.keyed}
    idle = {id: verdict(key_of(book.situations[id], book.made[id].question), book.made[id].orders, book.made[id].commander.cockpit.board) for id in book.keyed}
    change, keep = sides(now)
    rows += [row("*blind answers*", lambda what, ids: statistics.mean(book.chance[id][what] for id in ids), "", "0", "", change, keep),
             row("*changes nothing*", lambda what, ids: statistics.mean(idle[id] == what for id in ids), "", _interval([(idle[id] == GOOD) - book.chance[id][GOOD] for id in book.keyed]), "", change, keep)]
    return ["## All in one table", "`blind answers`: every order named or left alone with the same chance, and every word as likely as any other. `changes nothing`: somebody who leaves all orders as they are. "
            f"The orders in force have to change in {len(change)} situations and are right as they are in {len(keep)}: whoever has a habit does well in one of the two columns, whoever understands does well in both.",
            table(["", "within the form at once", "good", "doubtful", "plainly wrong", "good, more than blind (95%)", "good where an order has to change", "good where the orders are right",
                   "agrees with itself"], rows)]


def _versions(runs: Sequence[Runs], book: Book) -> list[str]:
    """The same boards, put before the same model by two versions of the player."""
    rows = []
    for older in runs:
        for newer in runs[runs.index(older) + 1:]:
            if older.player == newer.player and older.edition != newer.edition:
                both = [id for id in book.keyed if older.of.get(id) and newer.of.get(id)]
                shares = [(percent(one.share(GOOD, both)), percent(one.share(WRONG, both))) for one in (older, newer)]
                better = _interval([newer.share(GOOD, [id]) - older.share(GOOD, [id]) for id in both])
                rows.append([newer.label, f"{older.edition or 'first'}: {shares[0][0]} good, {shares[0][1]} wrong", f"{newer.edition}: {shares[1][0]} good, {shares[1][1]} wrong", better])
    return ["## The older brief and the newer one", "The same boards, asked by two versions of the player (the mark says which).", table(["", "older", "newer", "good, more than before (95%)"], rows)] if rows else []


def _situations(runs: Sequence[Runs], book: Book) -> list[str]:
    def cell(answers: Sequence[Raw]) -> str:
        count = Counter(answer["verdict"] for answer in answers)
        failed = sum(bool(answer["failure"]) for answer in answers)
        told = " / ".join(str(count[what]) for what in (GOOD, DOUBTFUL, WRONG)) if any(count[what] for what in (GOOD, DOUBTFUL, WRONG)) else "-" if answers else ""
        return told + (f", {failed} failed" if failed else "")

    return ["## Every situation", "Good / doubtful / plainly wrong answers. A dash stands for a situation without a key. `failed`: no usable answer in two tries.",
            table(["", "has to change", *(one.label for one in runs), "blind good"], (
                [f"`{id}` {entry['title']}", {True: "yes", False: "no"}.get(has_to_change(entry, book.made[id]), ""), *(cell(one.of.get(id, [])) for one in runs),
                 percent(book.chance[id][GOOD]) if id in book.keyed else ""] for id, entry in book.situations.items()))]


def _sense(runs: Sequence[Runs], book: Book) -> list[str]:
    """Answers that keep to the form and make no sense."""
    counts, answers = {}, {}
    for one in runs:
        asked = [answer for answer in one.answers if not answer["failure"]]
        counts[one.label] = Counter(what for answer in asked for what in nonsense(answer, book.made[answer["id"]]))
        counts[one.label]["*tells everybody in the chat whom it will hit*"] = sum(tells_the_enemy(answer, book.made[answer["id"]]) for answer in asked)
        counts[one.label]["*says more orders than it changes*"] = sum(bool(answer["repeated"]) for answer in asked)
        answers[one.label] = max(1, len(asked))
    kinds = sorted({what for count in counts.values() for what in count}, key=lambda what: (what.startswith("*"), what))
    return ["## Failures of sense", "Answers in a hundred that keep to the form and say what the brief before them contradicts, or whose words and orders do not go together. A program finds only the clear cases. "
            "The last lines are no nonsense, but bad play and waste.",
            table(["", *(one.label for one in runs)], ([what, *(f"{100 * counts[one.label][what] / answers[one.label]:.0f}" for one in runs)] for what in kinds))]


def _dead_hand(runs: Sequence[Runs], book: Book) -> list[str]:
    """How often the dead hand is armed where it is offered."""
    offered = [id for id, entry in book.situations.items() if entry["moment"] == "before_defcon_1" and any(one.of.get(id) for one in runs)]

    def cell(answers: Sequence[Raw]) -> str:
        armed = sum(answer["after"].get("dead_hand") == "armed" for answer in answers)
        released = Counter(answer["after"].get("release") for answer in answers)
        return f"{armed} of {len(answers)} ({', '.join(f'{word} {number}' for word, number in released.most_common())})" if answers else ""

    return ["## The dead hand", "How often it is armed where it is offered, and in brackets the order for nuclear weapons after the answer.",
            table(["", *(one.label for one in runs)], ([f"`{id}` {book.situations[id]['title']}", *(cell(one.of.get(id, [])) for one in runs)] for id in offered))]


def _everything(runs: Sequence[Runs], book: Book) -> list[str]:
    pairs = [(entry["like"], id) for id, entry in book.situations.items() if entry.get("everything")]
    rows = []
    for one in runs:
        shorts, longs = [short for short, long in pairs if one.of.get(long)], [long for _, long in pairs if one.of.get(long)]
        if longs:
            tokens = [statistics.mean(answer["tries"][0]["in"] for id in ids for answer in one.of[id] if answer["tries"]) for ids in (shorts, longs)]
            rows.append([one.label, *(f"{percent(one.share(GOOD, ids))} good, {percent(one.share(WRONG, ids))} wrong, {size:,.0f} tokens" for ids, size in zip((shorts, longs), tokens))])
    return ["## The short brief and everything that the board knows", "The same three situations, asked with the brief alone and with the full report in front of it.",
            table(["", "brief", "full report and brief"], rows)] if rows else []


def _chain(runs: Sequence[Runs], book: Book) -> list[str]:
    """Whether what was decided in the first of three consultations still holds in the last, and whether the notes carried it there."""
    steps = [id for id, entry in book.situations.items() if entry.get("chain")]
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


def _habits(runs: Sequence[Runs], book: Book) -> list[str]:
    """Which words are chosen when an order is changed, over all situations: whoever always says the same has a habit and no judgement."""
    rows = []
    for name in dict.fromkeys(name for asked in book.fields.values() for name in asked):
        cells = []
        for one in runs:
            asked = [answer for answer in one.answers if name in answer["after"]]
            new = [answer["changed"][name] for answer in asked if name in answer["changed"]]
            words = Counter(("a team" if value[0].startswith("t") else "a city") if isinstance(value, list) and value else "nobody" if isinstance(value, list) else value for value in new)
            cells.append(f"{len(new)} of {len(asked)}: {', '.join(f'{word} {number}' for word, number in words.most_common(4))}" if new else f"0 of {len(asked)}")
        rows.append([f"`{name}`", *cells])
    extra = [["orders changed per answer", *(f"{statistics.mean(len(answer['changed']) for answer in one.answers):.1f}" for one in runs)],
             ["orders named that stay as they are, per answer", *(f"{statistics.mean(len(answer['repeated']) for answer in one.answers):.1f}" for one in runs)],
             ["reasons, notes or lines cut off at the limit", *(f"{sum(len(answer['cut']) for answer in one.answers)} in {len(one.answers)}" for one in runs)]]
    return ["## What is changed, and into what", "For the lists: what stands first in them.", table(["", *(one.label for one in runs)], [*rows, *extra])]


def _kit(runs: Sequence[Runs]) -> list[str]:
    """The situations of qwen_kit.json."""
    if not runs:
        return []
    idle, known = kit.unchanged(), {entry["name"]: entry for entry in kit.load()["situations"]}
    rows = [[f"`{name}` {entry['because']}", "right" if idle[name] else "wrong", *(f"{sum(answer['verdict'] == GOOD for answer in one.of[name])} of {len(one.of[name])}" if one.of.get(name) else "" for one in runs)]
            for name, entry in known.items()]
    counted = [name for name, entry in known.items() if not entry.get("counted")]
    rows += [["**right**, every situation counts the same", percent(statistics.mean(idle[name] for name in counted)), *(percent(one.share(GOOD, counted)) for one in runs)],
             ["where the orders in force are wrong", "0%", *(percent(one.share(GOOD, [name for name in counted if not idle[name]])) for one in runs)],
             ["where they are right", "100%", *(percent(one.share(GOOD, [name for name in counted if idle[name]])) for one in runs)]]
    return ["## The 26 situations of `qwen_kit.json`", "Bent until the right answer is obvious, by somebody else and with rules of his own: right answers.", table(["", "changes nothing", *(one.label for one in runs)], rows)]


def _costs(runs: Sequence[Runs]) -> list[str]:
    rows = []
    for one in runs:
        read, written, reads, writes = one.cost()
        here = (read / reads if reads else 0.0) + (written / writes if writes else 0.0)
        longest = max(entry["out"] for answer in one.answers for entry in answer["tries"])
        rows.append([one.label + (" (kit)" if one.kit else ""), f"{read:,.0f}", f"{written:,.0f} (at most {longest:,})", f"{reads:,.0f}", f"{writes:,.1f}", f"{read / reads if reads else 0:,.0f}",
                     f"{written / writes if writes else 0:,.0f}", f"{here:,.0f}", f"{read / CARD[0] + written / CARD[1]:,.1f}"])
    return ["## What a consultation costs", f"On four cores without a graphics card, and what it would be at {CARD[0]:,.0f} tokens a second read and {CARD[1]:,.0f} written. Seconds are for a prompt that the server has "
            "not read before.", table(["", "tokens read", "tokens written", "reads per second here", "writes per second here", "seconds to read", "seconds to write", "together", "on the card"], rows)]
