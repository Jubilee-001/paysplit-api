import random

import pytest

from app.allocation import Rule, allocate


def amounts(allocs):
    return {a.rule_id: a.amount_kobo for a in allocs}


def test_brief_example():
    # 600,000 naira income = 60,000,000 kobo
    rules = [
        Rule(1, "percent", 1000, 1),        # 10%
        Rule(2, "fixed", 10_000_000, 2),    # 100,000 naira to mother
        Rule(3, "fixed", 5_000_000, 3),     # 50,000 naira to brother
        Rule(4, "fixed", 20_000_000, 4),    # 200,000 naira savings
    ]
    allocs, unallocated = allocate(60_000_000, rules)
    assert amounts(allocs) == {1: 6_000_000, 2: 10_000_000, 3: 5_000_000, 4: 20_000_000}
    assert unallocated == 19_000_000


def test_rounding_goes_to_largest_remainder():
    rules = [Rule(1, "percent", 3333, 1), Rule(2, "percent", 3333, 2), Rule(3, "percent", 3334, 3)]
    allocs, unallocated = allocate(100, rules)
    assert amounts(allocs) == {1: 33, 2: 33, 3: 34}
    assert unallocated == 0


def test_rule_that_does_not_fit_is_skipped():
    rules = [Rule(1, "fixed", 80, 1), Rule(2, "fixed", 50, 2), Rule(3, "fixed", 20, 3)]
    allocs, unallocated = allocate(100, rules)
    assert [(a.rule_id, a.amount_kobo, a.skipped) for a in allocs] == [(1, 80, False), (2, 0, True), (3, 20, False)]
    assert unallocated == 0


def test_over_100_percent_is_rejected():
    with pytest.raises(ValueError):
        allocate(100, [Rule(1, "percent", 6000, 1), Rule(2, "percent", 5000, 2)])


def test_money_is_never_created_or_lost():
    rng = random.Random(42)
    for _ in range(500):
        income = rng.randint(0, 10_000_000)
        rules = []
        bps_left = BPS = 10_000
        for i in range(rng.randint(0, 6)):
            if rng.random() < 0.5 and bps_left > 1:
                bps = rng.randint(1, bps_left)
                bps_left -= bps
                rules.append(Rule(i, "percent", bps, rng.randint(1, 5)))
            else:
                rules.append(Rule(i, "fixed", rng.randint(1, 3_000_000), rng.randint(1, 5)))
        allocs, unallocated = allocate(income, rules)
        assert sum(a.amount_kobo for a in allocs) + unallocated == income
        assert unallocated >= 0