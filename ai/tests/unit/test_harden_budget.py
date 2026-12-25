"""What Claude costs, by the documentation of December 2026, and that every answer is counted at its own price."""

from __future__ import annotations

import pytest

from defcon_ai.player.budget import LONG_PROMPT, PRICES, Budget, Prices, Usage

# Dollars per million tokens as Anthropic's documentation has them (skill claude-api, state of 2026-12-10): input, output, read from the cache. Cache writes that last five
# minutes cost a quarter more than input with every model: $5 for Opus 5.6, $10 for Fable 5.2, $12.50 for Fable 5.1, $2.50 for Sonnet 5.5
DOCUMENTED = {
    "claude-fable-5-2": (8, 40, 0.20), "claude-mythos-5-2": (8, 40, 0.20), "claude-fable-5-1": (10, 50, 0.25), "claude-mythos-5-1": (10, 50, 0.25), "claude-fable-5": (10, 50, 1),
    "claude-mythos-5": (10, 50, 1), "claude-opus-5-6": (4, 20, 0.20), "claude-opus-5-5": (4, 20, 0.20), "claude-opus-5": (5, 25, 0.50), "claude-opus-4-8": (5, 25, 0.50),
    "claude-opus-4-7": (5, 25, 0.50), "claude-opus-4-6": (5, 25, 0.50), "claude-sonnet-5-6": (2, 10, 0.10), "claude-sonnet-5-5": (2, 10, 0.10), "claude-sonnet-5": (2, 10, 0.20),
    "claude-sonnet-4-6": (3, 15, 0.30), "claude-haiku-5-5": (0.10, 0.50, 0.01), "claude-haiku-4-5": (1, 5, 0.10)}


def test_every_model_of_the_documentation_has_its_price() -> None:
    assert PRICES == DOCUMENTED


@pytest.mark.parametrize("name, five_minutes", [("claude-opus-5-6", 5.0), ("claude-fable-5-2", 10.0), ("claude-fable-5-1", 12.5), ("claude-sonnet-5-5", 2.5)])
def test_what_goes_into_the_cache_has_its_documented_price(name: str, five_minutes: float) -> None:
    prices = Prices.of(name)
    assert prices is not None and prices.cost(Usage(1_000_000, stored=1_000_000)) == pytest.approx(five_minutes)


def test_long_prompts_cost_more_with_a_model_that_has_two_prices() -> None:
    """Haiku 5.5: from 100,000 tokens on, all of it costs five times as much. Counted answer by answer: many short prompts do not make a long one."""
    prices = Prices.of("claude-haiku-5-5")
    assert prices is not None
    assert prices.cost(Usage(LONG_PROMPT, 1000)) == pytest.approx((100_000 * 0.10 + 1000 * 0.50) / 1e6)
    assert prices.cost(Usage(LONG_PROMPT + 1, 1000, cached=100_000)) == pytest.approx((1 * 0.50 + 100_000 * 0.05 + 1000 * 2.50) / 1e6)
    budget = Budget(prices=prices)
    for _ in range(10):
        budget.add(Usage(50_000, 0))
    assert budget.spent.input == 500_000 and budget.cost == pytest.approx(0.05)
    assert Prices.of("claude-opus-5-6") == Prices(4.0, 20.0, 0.20), "the others have one price"


def test_attempts_of_other_models_have_their_own_price() -> None:
    usage = Usage.of([("", Usage(1000, 100)), ("claude-opus-4-8", Usage(2000, 200, cached=1000)), ("somebody-new", Usage(10, 1))])
    assert (usage.input, usage.output, usage.cached) == (3010, 301, 1000)
    assert Prices(4.0, 20.0, 0.2).cost(usage) == pytest.approx((1000 * 4 + 100 * 20 + 1000 * 5 + 1000 * 0.5 + 200 * 25 + 10 * 4 + 1 * 20) / 1e6)


def test_the_limit_in_dollars_counts_what_the_others_have_cost() -> None:
    budget = Budget(max_cost=1.0, prices=Prices.of("claude-opus-5-6"))
    budget.add(Usage.of([("", Usage(100_000, 0)), ("claude-fable-5-1", Usage(50_000, 0))]))
    assert budget.cost == pytest.approx(0.4 + 0.5)
    assert budget.refusal(Usage(20_000, 0)) is None and budget.refusal(Usage(30_000, 0)) is not None
    assert "$0.90 of $1.00" in budget.line()


@pytest.mark.parametrize("text", ["nan,20", "4,nan", "4,20,nan", "inf,20", "4,inf"])
def test_prices_are_numbers_that_one_can_count_with(text: str) -> None:
    with pytest.raises(ValueError, match="--price is INPUT,OUTPUT"):
        Prices.parse(text)
