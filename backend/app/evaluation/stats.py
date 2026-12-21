"""Statistics for benchmark reports (docs/architecture/06-benchmark-design.md §4.8, §4.9, §8).

Pure Python on purpose: each formula is a few lines that can be read and checked by hand, and the
benchmark needs no numerical dependency for them.

* **Wilson score interval** for a proportion. Unlike the textbook ``p ± 1.96·sqrt(p(1-p)/n)``
  (the Wald interval), it never leaves [0, 1] and behaves sensibly at p = 0 or 1 and small n,
  which is exactly where benchmark slices live.
* **Exact McNemar test** for paired pass/fail outcomes (same scenarios, two configurations).
  Only discordant pairs carry information: b = A passed and B failed, c = the reverse. Under
  "no difference", b ~ Binomial(b + c, 1/2); the two-sided p-value is twice the smaller tail.
* **Paired bootstrap** interval for a difference of means (latency, cost) with a fixed seed, so
  a report is reproducible.
* **Nearest-rank percentile**: p_q = t_(ceil(q·N)), as pre-registered.
"""

import math
import random
from collections.abc import Sequence
from dataclasses import dataclass

Z95 = 1.959963984540054


@dataclass(frozen=True)
class Proportion:
    successes: int
    n: int
    low: float
    high: float

    @property
    def value(self) -> float:
        return self.successes / self.n if self.n else float("nan")

    def fmt(self) -> str:
        if not self.n:
            return "n/a (n = 0)"
        return (f"{100 * self.value:.1f}% [{100 * self.low:.1f}, {100 * self.high:.1f}] "
                f"({self.successes}/{self.n})")


def wilson(successes: int, n: int, z: float = Z95) -> Proportion:
    if n == 0:
        return Proportion(0, 0, float("nan"), float("nan"))
    if not 0 <= successes <= n:
        raise ValueError("successes must be within [0, n]")
    p = successes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    low = 0.0 if successes == 0 else max(0.0, centre - half)     # exact at the edges
    high = 1.0 if successes == n else min(1.0, centre + half)
    return Proportion(successes, n, low, high)


@dataclass(frozen=True)
class McNemar:
    b: int          # first passed, second failed
    c: int          # first failed, second passed
    p_value: float


def mcnemar_exact(first: Sequence[bool], second: Sequence[bool]) -> McNemar:
    if len(first) != len(second):
        raise ValueError("paired outcomes must have the same length")
    b = sum(1 for x, y in zip(first, second, strict=True) if x and not y)
    c = sum(1 for x, y in zip(first, second, strict=True) if y and not x)
    n = b + c
    if n == 0:
        return McNemar(0, 0, 1.0)
    tail = sum(math.comb(n, i) for i in range(min(b, c) + 1)) / 2 ** n
    return McNemar(b, c, min(1.0, 2 * tail))


def bootstrap_mean_diff(first: Sequence[float], second: Sequence[float], *,
                        resamples: int = 2000, seed: int = 20261115,
                        level: float = 0.95) -> tuple[float, float, float]:
    """Paired difference mean(first - second) and its percentile bootstrap interval."""
    if len(first) != len(second) or not first:
        raise ValueError("need two non-empty paired samples of equal length")
    diffs = [a - b for a, b in zip(first, second, strict=True)]
    rng = random.Random(seed)  # nosec B311 # a seeded bootstrap must be repeatable
    n = len(diffs)
    means = sorted(sum(rng.choice(diffs) for _ in range(n)) / n for _ in range(resamples))
    lo_i = int(((1 - level) / 2) * resamples)
    hi_i = min(resamples - 1, int((1 - (1 - level) / 2) * resamples))
    return sum(diffs) / n, means[lo_i], means[hi_i]


def percentile(values: Sequence[float], q: float) -> float:
    if not values:
        return float("nan")
    if not 0 < q <= 1:
        raise ValueError("q must be in (0, 1]")
    ordered = sorted(values)
    return ordered[math.ceil(q * len(ordered)) - 1]


def pass_at_1(successes_per_scenario: Sequence[int], k: int) -> float:
    return sum(c / k for c in successes_per_scenario) / len(successes_per_scenario)


def pass_hat_k(successes_per_scenario: Sequence[int], k: int) -> float:
    return sum(1 for c in successes_per_scenario if c == k) / len(successes_per_scenario)
