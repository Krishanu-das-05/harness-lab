"""Small-sample statistics for pass rates (no SciPy needed).

- Wilson score interval for one pass rate.
- Newcombe's hybrid score interval (method 10) for a difference of two pass rates.
- Two-sided Fisher exact test for a 2x2 table.

A comparison is only called "better"/"worse" when the difference interval excludes zero;
otherwise it is "inconclusive" (the expected verdict at N=3).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

Z95 = 1.959963984540054


def wilson(k: int, n: int, z: float = Z95) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


def newcombe_diff(k1: int, n1: int, k2: int, n2: int, z: float = Z95) -> tuple[float, float]:
    """95% interval for p1 - p2."""
    p1, p2 = (k1 / n1 if n1 else 0.0), (k2 / n2 if n2 else 0.0)
    l1, u1 = wilson(k1, n1, z)
    l2, u2 = wilson(k2, n2, z)
    d = p1 - p2
    lower = d - math.sqrt((p1 - l1) ** 2 + (u2 - p2) ** 2)
    upper = d + math.sqrt((u1 - p1) ** 2 + (p2 - l2) ** 2)
    return (max(-1.0, lower), min(1.0, upper))


def fisher_exact(k1: int, n1: int, k2: int, n2: int) -> float:
    """Two-sided p-value: sum of hypergeometric probabilities no larger than the observed."""
    total, passes = n1 + n2, k1 + k2

    def prob(a: int) -> float:
        return math.comb(passes, a) * math.comb(total - passes, n1 - a) / math.comb(total, n1)

    lo, hi = max(0, passes - n2), min(passes, n1)
    observed = prob(k1)
    return min(1.0, sum(p for a in range(lo, hi + 1) if (p := prob(a)) <= observed * (1 + 1e-9)))


Verdict = Literal["better", "worse", "inconclusive"]


@dataclass(frozen=True)
class Comparison:
    diff: float
    ci: tuple[float, float]
    p_value: float
    verdict: Verdict


def compare(k_variant: int, n_variant: int, k_base: int, n_base: int) -> Comparison:
    lo, hi = newcombe_diff(k_variant, n_variant, k_base, n_base)
    diff = (k_variant / n_variant if n_variant else 0.0) - (k_base / n_base if n_base else 0.0)
    verdict: Verdict = "better" if lo > 0 else "worse" if hi < 0 else "inconclusive"
    return Comparison(diff, (lo, hi), fisher_exact(k_variant, n_variant, k_base, n_base),
                      verdict)


def holm_adjust(p_values: list[float]) -> list[float]:
    """Holm family-wise adjustment, preserving the input order."""
    adjusted = [1.0] * len(p_values)
    previous = 0.0
    for rank, index in enumerate(sorted(range(len(p_values)), key=p_values.__getitem__)):
        previous = max(previous, min(1.0, (len(p_values) - rank) * p_values[index]))
        adjusted[index] = previous
    return adjusted
