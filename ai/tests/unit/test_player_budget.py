"""What a match may cost. The numbers decide when a model is stopped, with somebody's money."""

from __future__ import annotations

import random

import pytest

from defcon_ai.player.budget import CACHE_WRITE, PRICES, Budget, Prices, Usage, estimate_tokens


# ---------------------------------------------------------------------------------------------------------------------
# Usage and prices


def test_usage_adds_up() -> None:
    total = Usage(100, 10, 50, 20) + Usage(200, 20, 0, 0, estimated=True)
    assert total == Usage(300, 30, 50, 20, estimated=True), "one guess makes the sum a guess"
    assert total.total == 330, "cached and stored tokens are part of the input"


def test_what_an_answer_costs() -> None:
    """Dollars per million: plain input, what is written to the cache a quarter more, what is read from it a fraction, output."""
    prices = Prices(4.0, 20.0, 0.2)
    assert prices.cost(Usage(1_000_000, 0)) == pytest.approx(4.0)
    assert prices.cost(Usage(0, 1_000_000)) == pytest.approx(20.0)
    assert prices.cost(Usage(1_000_000, 0, cached=1_000_000)) == pytest.approx(0.2)
    assert prices.cost(Usage(1_000_000, 0, stored=1_000_000)) == pytest.approx(4.0 * CACHE_WRITE)
    assert prices.cost(Usage(1000, 100, cached=600, stored=300)) == pytest.approx((100 * 4 + 300 * 5 + 600 * 0.2 + 100 * 20) / 1e6)
    assert prices.cost(Usage()) == 0.0


def test_costs_never_run_backwards() -> None:
    """Also not when an endpoint counts its cache on top of the input."""
    dice = random.Random(2)
    for _ in range(500):
        usage = Usage(*(dice.randrange(100000) for _ in range(4)))
        assert Prices(*(dice.uniform(0, 50) for _ in range(3))).cost(usage) >= 0.0


@pytest.mark.parametrize("name", PRICES)
def test_the_price_list_is_plausible(name: str) -> None:
    given, taken, cached = PRICES[name]
    assert 0 < cached < given < taken


@pytest.mark.parametrize("model, listed", [
    ("claude-opus-5-6", "claude-opus-5-6"), ("claude-opus-5-6-20261101", "claude-opus-5-6"), ("claude-opus-5", "claude-opus-5"), ("claude-opus-5-20260115", "claude-opus-5"),
    ("anthropic/claude-opus-5-6", "claude-opus-5-6"), ("us.anthropic.claude-sonnet-5-6", "claude-sonnet-5-6"), ("claude-haiku-4-5", "claude-haiku-4-5")])
def test_prices_are_found_by_the_name_of_the_model(model: str, listed: str) -> None:
    """The longest name counts: claude-opus-5-6 is not claude-opus-5."""
    assert Prices.of(model) == Prices(*PRICES[listed])


@pytest.mark.parametrize("model", ["", "gpt-9", "claude", "my-claude-opus-5-6x", "claude-opus"])
def test_models_without_a_price(model: str) -> None:
    assert Prices.of(model) is None


@pytest.mark.parametrize("text, expected", [("4,20", (4, 20, 0.4)), ("4,20,0.2", (4, 20, 0.2)), ("4;20;0.2", (4, 20, 0.2)), (" 4 , 20 ", (4, 20, 0.4)), ("0,0", (0, 0, 0)), (".5,1", (0.5, 1, 0.05))])
def test_prices_as_people_write_them(text: str, expected: tuple[float, float, float]) -> None:
    prices = Prices.parse(text)
    assert (prices.input, prices.output, prices.cached) == pytest.approx(expected)


@pytest.mark.parametrize("text", ["", "4", "4,20,1,1", "four,twenty", "-4,20", "4,,20", "4 20"])
def test_prices_that_make_no_sense(text: str) -> None:
    with pytest.raises(ValueError, match="--price is INPUT,OUTPUT"):
        Prices.parse(text)


def test_not_a_number_is_no_price() -> None:
    """Every comparison with it is false, so that the limit in dollars would never hold."""
    with pytest.raises(ValueError):
        Prices.parse("nan,20")


# ---------------------------------------------------------------------------------------------------------------------
# The budget


def test_no_limit_means_no_limit() -> None:
    budget = Budget()
    budget.add(Usage(10**9, 10**9))
    assert budget.refusal(Usage(10**9, 10**9)) is None and budget.cost is None


def test_a_limit_in_tokens() -> None:
    budget = Budget(max_tokens=1000)
    assert budget.refusal(Usage(900, 100)) is None, "exactly all of it"
    refusal = budget.refusal(Usage(901, 100))
    assert refusal == "the budget of 1,000 tokens is used up (0 so far, the next turn needs about 1,001)"
    budget.add(Usage(500, 100))
    assert budget.refusal(Usage(300, 100)) is None and budget.refusal(Usage(301, 100)) is not None


def test_a_limit_in_dollars() -> None:
    budget = Budget(max_cost=1.0, prices=Prices(4.0, 20.0, 0.2))
    budget.add(Usage(200_000, 0))
    assert budget.cost == pytest.approx(0.8)
    assert budget.refusal(Usage(49_000, 0)) is None
    assert budget.refusal(Usage(51_000, 0)) == "the budget of $1.00 is used up ($0.80 so far, the next turn costs about $0.20)"


def test_the_budget_is_never_overspent_by_more_than_the_guess_was_wrong() -> None:
    """Turn after turn, asking before each one: what is spent stays below the limit as long as the guesses are not too low."""
    dice = random.Random(3)
    for _ in range(50):
        budget = Budget(max_cost=dice.uniform(0.01, 3), prices=Prices(4.0, 20.0, 0.2))
        while budget.refusal(guess := Usage(dice.randrange(1, 60_000), dice.randrange(1, 3000))) is None:
            budget.add(Usage(dice.randint(0, guess.input), dice.randint(0, guess.output)))
        assert budget.cost is not None and budget.cost <= budget.max_cost


def test_the_line_for_people() -> None:
    """The one in the README."""
    budget = Budget(max_cost=5.0, prices=Prices(4.0, 20.0, 0.2))
    budget.add(Usage(78_200, 1_000, 65_000, 1_000))
    last = Usage(17_100, 100, 14_100, 0)
    budget.add(last)
    assert budget.line(last) == f"turn: 17.1k in (14.1k cached), 100 out, ${budget.prices.cost(last):.3f} | match: 95.3k in (79.1k cached), 1.1k out, ${budget.cost:.3f} in 2 calls | budget: ${budget.cost:.2f} of $5.00"  # type: ignore[union-attr]


def test_the_line_with_guesses_and_pictures() -> None:
    budget = Budget(max_tokens=3_000_000)
    budget.add(Usage(900, 50, estimated=True))
    budget.pictures, budget.picture_tokens = 2, 2704
    assert budget.line() == "match: about 900 in, 50 out in 1 calls, 2 pictures (about 2.7k tokens) | budget: 950 of 3000.0k tokens"


def test_a_guess_at_tokens() -> None:
    assert [estimate_tokens(text) for text in ("", "a", "abc", "abcd")] == [0, 1, 1, 2]
