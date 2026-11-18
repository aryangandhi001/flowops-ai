"""Benchmark statistics against values computed by hand (06 §4.8, §4.9, §8)."""

import math

import pytest

from app.evaluation.stats import (
    bootstrap_mean_diff,
    mcnemar_exact,
    pass_at_1,
    pass_hat_k,
    percentile,
    wilson,
)


def test_wilson_matches_the_published_interval_for_80_of_100() -> None:
    # centre = (0.8 + z²/200) / (1 + z²/100); half = z·sqrt(0.0016 + z²/40000) / (1 + z²/100)
    w = wilson(80, 100)
    assert (round(w.low, 4), round(w.high, 4)) == (0.7112, 0.8666)
    assert w.fmt() == "80.0% [71.1, 86.7] (80/100)"


def test_wilson_stays_inside_zero_and_one_at_the_edges() -> None:
    zero, full = wilson(0, 10), wilson(10, 10)
    assert zero.low == 0.0 and round(zero.high, 4) == 0.2775
    assert full.high == 1.0 and round(full.low, 4) == 0.7225
    assert math.isnan(wilson(0, 0).value) and wilson(0, 0).fmt() == "n/a (n = 0)"
    with pytest.raises(ValueError):
        wilson(11, 10)


def test_the_06_claim_about_121_held_out_scenarios() -> None:
    # 06 §8: "an 80% success rate has an interval of roughly ±7 percentage points"
    w = wilson(97, 121)
    assert 0.06 < (w.high - w.low) / 2 < 0.08


@pytest.mark.parametrize(("b", "c", "p"), [
    (5, 0, 0.0625),            # 2 · (1/2)^5
    (3, 3, 1.0),               # balanced discordance: no evidence
    (1, 9, 0.021484375),       # 2 · (C(10,0) + C(10,1)) / 2^10
    (0, 0, 1.0),
])
def test_exact_mcnemar(b: int, c: int, p: float) -> None:
    first = [True] * b + [False] * c + [True] * 4          # 4 concordant passes: ignored
    second = [False] * b + [True] * c + [True] * 4
    result = mcnemar_exact(first, second)
    assert (result.b, result.c) == (b, c)
    assert result.p_value == pytest.approx(p)


def test_mcnemar_needs_paired_samples() -> None:
    with pytest.raises(ValueError):
        mcnemar_exact([True], [True, False])


def test_bootstrap_is_reproducible_and_brackets_the_mean() -> None:
    a = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0]
    b = [0.5, 1.5, 3.5, 3.0, 4.0, 5.5]
    mean, lo, hi = bootstrap_mean_diff(a, b)
    assert mean == pytest.approx(sum(x - y for x, y in zip(a, b, strict=True)) / 6)
    assert lo <= mean <= hi
    assert bootstrap_mean_diff(a, b) == (mean, lo, hi)       # fixed seed


def test_nearest_rank_percentiles() -> None:
    values = [float(v) for v in range(10, 0, -1)]           # order must not matter
    assert percentile(values, 0.5) == 5.0                  # t_(ceil(5))
    assert percentile(values, 0.95) == 10.0                # t_(ceil(9.5)) = t_(10)
    assert percentile(values, 0.1) == 1.0
    assert math.isnan(percentile([], 0.5))


def test_pass_at_1_and_pass_hat_k() -> None:
    counts = [3, 2, 0, 3]                                   # successes out of k = 3
    assert pass_at_1(counts, 3) == pytest.approx((1 + 2 / 3 + 0 + 1) / 4)
    assert pass_hat_k(counts, 3) == 0.5


def test_heldout_declarations_select_rows_by_config() -> None:
    from app.evaluation.cli import declarations_for
    text = """# Held-out declarations

| Date | Git | Configs | Change |
|---|---|---|---|
| 2026-11-18 | abc1234 | A | parser rules from held-out failures |
| 2026-11-19 | def5678 | B, C | prompt wording |
| 2026-11-20 | 9999999 | all | grader fix |
"""
    assert [d.split(" ")[0] for d in declarations_for("A", text)] == ["2026-11-18", "2026-11-20"]
    assert len(declarations_for("c", text)) == 2
    assert declarations_for("A", "") == []
