"""What a match may cost, and what it has cost so far."""

from __future__ import annotations

import math
import threading
from dataclasses import dataclass, field
from typing import Any

# Dollars per million tokens: input, output, input read from the cache. A snapshot of December 2026: prices change, `--price` overrides them.
# Writing to the cache costs a quarter more than plain input.
PRICES: dict[str, tuple[float, float, float]] = {
    "claude-fable-5-2": (8.0, 40.0, 0.20), "claude-mythos-5-2": (8.0, 40.0, 0.20),
    "claude-fable-5-1": (10.0, 50.0, 0.25), "claude-mythos-5-1": (10.0, 50.0, 0.25),
    "claude-fable-5": (10.0, 50.0, 1.00), "claude-mythos-5": (10.0, 50.0, 1.00),
    "claude-opus-5-6": (4.0, 20.0, 0.20), "claude-opus-5-5": (4.0, 20.0, 0.20),
    "claude-opus-5": (5.0, 25.0, 0.50), "claude-opus-4-8": (5.0, 25.0, 0.50), "claude-opus-4-7": (5.0, 25.0, 0.50), "claude-opus-4-6": (5.0, 25.0, 0.50),
    "claude-sonnet-5-6": (2.0, 10.0, 0.10), "claude-sonnet-5-5": (2.0, 10.0, 0.10), "claude-sonnet-5": (2.0, 10.0, 0.20), "claude-sonnet-4-6": (3.0, 15.0, 0.30),
    "claude-haiku-5-5": (0.10, 0.50, 0.01), "claude-haiku-4-5": (1.0, 5.0, 0.10),
}
# The same for models that cost more, all of it, as soon as a prompt is longer than LONG_PROMPT
LONG_PRICES: dict[str, tuple[float, float, float]] = {"claude-haiku-5-5": (0.50, 2.50, 0.05)}
LONG_PROMPT = 100_000
CACHE_WRITE = 1.25


def estimate_tokens(text: str) -> int:
    """A guess at how many tokens a text has, for planning ahead. Reports are dense with numbers and short names, which take more tokens than
    prose, so this counts three characters per token. What was really used comes back from the model with every answer."""
    return (len(text) + 2) // 3


@dataclass
class Usage:
    """Tokens of one answer, or of many. `input` is everything that the model read, `cached` the part of it that came from the cache and
    `stored` the part that was written to it.

    `attempts`: what each model used that was at work on one answer, by name, "" for the one that was asked. A model that declines may have to be paid for, and so has
    the one that answers in its place, at its own price. The numbers above are their sum. Without it, everything was used by the model that was asked."""

    input: int = 0
    output: int = 0
    cached: int = 0
    stored: int = 0
    estimated: bool = False             # The endpoint did not say, so this is a guess
    attempts: list[tuple[str, "Usage"]] = field(default_factory=list)

    @classmethod
    def of(cls, attempts: list[tuple[str, "Usage"]]) -> "Usage":
        """One answer that took these attempts."""
        total = sum((usage for _, usage in attempts), cls())
        if any(model for model, _ in attempts):
            total.attempts = attempts
        return total

    def by(self, model: str) -> "Usage":
        """The same, with the name of the model that was asked, for a budget whose prices are those of another one."""
        return Usage.of([(name or model, attempt) for name, attempt in self.attempts] or [(model, self)])

    def __add__(self, other: "Usage") -> "Usage":
        """The tokens of both. Which model used them is not kept, so what they cost is added up answer by answer (see `Budget.add`)."""
        return Usage(self.input + other.input, self.output + other.output, self.cached + other.cached, self.stored + other.stored, self.estimated or other.estimated)

    @property
    def total(self) -> int:
        return self.input + self.output


@dataclass
class Prices:
    input: float
    output: float
    cached: float
    long: "Prices | None" = None        # For prompts of more than LONG_PROMPT tokens, if they cost more

    @classmethod
    def of(cls, model: str) -> "Prices | None":
        """Known prices of a model. Longer names win, so that claude-opus-5-6 is not taken for claude-opus-5."""
        for name in sorted(PRICES, key=len, reverse=True):
            if model == name or model.startswith(name + "-") or model.endswith("/" + name) or model.endswith("." + name):
                return cls(*PRICES[name], long=cls(*LONG_PRICES[name]) if name in LONG_PRICES else None)
        return None

    @classmethod
    def parse(cls, text: str) -> "Prices":
        """ "4,20" or "4,20,0.2": dollars per million tokens for input, output and cached input."""
        try:
            numbers = [float(part) for part in text.replace(";", ",").split(",")]
        except ValueError:
            numbers = []
        if len(numbers) not in (2, 3) or not all(0 <= number < math.inf for number in numbers):
            raise ValueError("--price is INPUT,OUTPUT or INPUT,OUTPUT,CACHED in dollars per million tokens, for example 4,20 or 0,0 for a model of your own.")
        return cls(numbers[0], numbers[1], numbers[2] if len(numbers) == 3 else numbers[0] / 10)

    def cost(self, usage: Usage) -> float:
        """Dollars for one answer. What another model than the one that was asked has done for it costs what that one costs."""
        if usage.attempts:
            return sum(((Prices.of(model) if model else None) or self).cost(attempt) for model, attempt in usage.attempts)
        prices = self.long if self.long and usage.input > LONG_PROMPT else self
        plain = max(0, usage.input - usage.cached - usage.stored)
        return (plain * prices.input + usage.stored * prices.input * CACHE_WRITE + usage.cached * prices.cached + usage.output * prices.output) / 1e6


@dataclass
class Budget:
    """`max_tokens` and `max_cost` are for one match, 0 means no limit. Costs need `prices`: those of the model that is asked."""

    max_tokens: int = 0
    max_cost: float = 0.0
    prices: Prices | None = None
    spent: Usage = field(default_factory=Usage)
    calls: int = 0
    pictures: int = 0
    picture_tokens: int = 0             # Estimate, they are part of `spent.input` once the model has seen them
    paid: float = 0.0                   # Dollars for what was spent, if there are prices. Added up answer by answer: not all of them have the same price
    _lock: Any = field(default_factory=threading.Lock, repr=False, compare=False)       # The part of the player that talks pays from the same purse, on a thread of its own

    def add(self, usage: Usage) -> float:
        """Counts one answer, and returns what it has cost, 0 if there are no prices."""
        cost = self.prices.cost(usage) if self.prices else 0.0
        with self._lock:
            self.spent = self.spent + usage
            self.calls += 1
            self.paid += cost
        return cost

    @property
    def cost(self) -> float | None:
        return self.paid if self.prices else None

    def refusal(self, coming: Usage) -> str | None:
        """Why the next call must not be made, given a guess at what it will use. None if it may."""
        if self.max_tokens and self.spent.total + coming.total > self.max_tokens:
            return f"the budget of {self.max_tokens:,} tokens is used up ({self.spent.total:,} so far, the next turn needs about {coming.total:,})"
        if self.max_cost and self.prices and self.paid + self.prices.cost(coming) > self.max_cost:
            return f"the budget of ${self.max_cost:.2f} is used up (${self.paid:.2f} so far, the next turn costs about ${self.prices.cost(coming):.2f})"
        return None

    def line(self, last: Usage | None = None) -> str:
        """Usage for people: the last turn if there was one, and the match so far."""
        def tokens(count: int) -> str:
            return f"{count / 1000:.1f}k" if count >= 1000 else str(count)

        def one(usage: Usage, cost: float | None) -> str:
            cached = f" ({tokens(usage.cached)} cached)" if usage.cached else ""
            guess = "about " if usage.estimated else ""
            price = f", ${cost:.3f}" if cost is not None else ""
            return f"{guess}{tokens(usage.input)} in{cached}, {tokens(usage.output)} out{price}"

        limits = []
        if self.max_tokens:
            limits.append(f"{tokens(self.spent.total)} of {tokens(self.max_tokens)} tokens")
        if self.prices and self.max_cost:
            limits.append(f"${self.paid:.2f} of ${self.max_cost:.2f}")
        seen = f", {self.pictures} pictures (about {tokens(self.picture_tokens)} tokens)" if self.pictures else ""
        match = f"match: {one(self.spent, self.cost)} in {self.calls} calls{seen}" + (f" | budget: {', '.join(limits)}" if limits else "")
        return f"turn: {one(last, self.prices.cost(last) if self.prices else None)} | {match}" if last else match
