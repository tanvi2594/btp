"""Statistics for the M8 campaign, in plain Python (no SciPy).

- ``wilson``: score interval for a proportion.
- ``mcnemar``: exact two-sided McNemar test on paired binary outcomes (a binomial test
  on the discordant pairs), with the paired risk difference and its Wald interval.
- ``holm``: Holm's step-down adjustment of a family of p-values.
- ``wilcoxon``: Wilcoxon signed-rank test on paired differences (zeros dropped, average
  ranks for ties); exact null distribution up to 30 non-zero pairs, normal approximation
  with tie and continuity corrections beyond; rank-biserial correlation as effect size.
"""

from __future__ import annotations

import math
import statistics
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np

Z95 = 1.959963984540054


def wilson(k: int, n: int, z: float = Z95) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


def cluster_interval(counts: Sequence[tuple[int, int]], resamples: int = 10_000, seed: int = 0) -> tuple[float, float]:
    """95% percentile bootstrap interval of sum(k) / sum(n) over clusters (k, n), drawn whole.

    For units that are not independent within a cluster, such as the flights of one bank,
    where an interval that counts units (Wilson) is too narrow."""
    data = np.asarray([c for c in counts if c[1] > 0], dtype=float)
    if not len(data):
        return 0.0, 1.0
    draws = np.random.default_rng(seed).integers(0, len(data), size=(resamples, len(data)))
    k, n = data[draws, 0].sum(axis=1), data[draws, 1].sum(axis=1)
    low, high = np.percentile(k / n, [2.5, 97.5])
    return float(low), float(high)


def seed_counts(seeds: Sequence[int], counts: Sequence[tuple[int, int]]) -> list[tuple[int, int]]:
    """Combine all disruption families that reuse the same underlying bank seed.

    A seed is the experimental cluster: neither its different disruption families
    nor its individual flights are treated as independent resampling units.
    """
    totals: dict[int, list[int]] = defaultdict(lambda: [0, 0])
    for seed, (k, n) in zip(seeds, counts, strict=True):
        totals[seed][0] += k
        totals[seed][1] += n
    return [(totals[seed][0], totals[seed][1]) for seed in sorted(totals)]


def seed_paired_binary(seeds: Sequence[int], a: Sequence[bool], b: Sequence[bool]) -> dict[str, object]:
    """Paired completion difference with seed-cluster bootstrap CI and exact sign-flip p.

    Under the exchangeable-arm null, flip the entire set of paired differences
    in a seed together. Dynamic programming counts all sign assignments; it does
    not assume the ten family outcomes of a seed are independent.
    """
    return seed_sign_flip(seeds, [int(x) - int(y) for x, y in zip(a, b, strict=True)])


def seed_sign_flip(seeds: Sequence[int], diffs: Sequence[int], units: Sequence[int] | None = None) -> dict[str, object]:
    """Paired integer differences (completions, flights in time) with all of a seed's
    differences summed and flipped together: an exact sign-flip test over the seeds and a
    bootstrap interval over the seeds of sum(differences) / sum(units). ``units``: what each
    difference is out of (flights of the bank; 1 per episode by default)."""
    units = [1] * len(diffs) if units is None else units
    grouped = seed_counts(seeds, list(zip(diffs, units, strict=True)))
    if not grouped:
        return {"clusters": 0, "diff": None, "ci": None, "p": None}
    sums = [d for d, _ in grouped]
    n = sum(count for _, count in grouped) or 1
    observed = abs(sum(sums))
    # Count sign flips of integer aggregate differences exactly, without 2^N enumeration.
    distribution = {0: 1}
    for d in sums:
        nxt: dict[int, int] = defaultdict(int)
        for total, weight in distribution.items():
            nxt[total + d] += weight
            nxt[total - d] += weight
        distribution = nxt
    p = sum(weight for total, weight in distribution.items() if abs(total) >= observed) / 2 ** len(sums)
    return {
        "clusters": len(grouped),
        "diff": sum(sums) / n,
        "ci": cluster_interval(grouped),
        "p": p,
    }


def _binom_two_sided(k: int, n: int) -> float:
    """Exact two-sided binomial test of k successes in n trials at p = 1/2."""
    if n == 0:
        return 1.0
    lo = min(k, n - k)
    tail = sum(math.comb(n, i) for i in range(lo + 1)) / 2**n
    return min(1.0, 2 * tail)


@dataclass(frozen=True)
class PairedBinary:
    n: int  # pairs
    a_only: int  # pairs where only A succeeded (b)
    b_only: int  # pairs where only B succeeded (c)
    both: int
    neither: int
    p: float  # exact McNemar, two-sided
    diff: float  # P(A) - P(B)
    diff_ci: tuple[float, float]


def mcnemar(a: Sequence[bool], b: Sequence[bool], z: float = Z95) -> PairedBinary:
    if len(a) != len(b):
        raise ValueError("paired samples differ in length")
    n = len(a)
    a_only = sum(1 for x, y in zip(a, b, strict=True) if x and not y)
    b_only = sum(1 for x, y in zip(a, b, strict=True) if y and not x)
    both = sum(1 for x, y in zip(a, b, strict=True) if x and y)
    neither = n - a_only - b_only - both
    diff = (a_only - b_only) / n if n else 0.0
    se = math.sqrt(max(0.0, a_only + b_only - (a_only - b_only) ** 2 / n)) / n if n else 0.0
    return PairedBinary(
        n,
        a_only,
        b_only,
        both,
        neither,
        _binom_two_sided(a_only, a_only + b_only),
        diff,
        (diff - z * se, diff + z * se),
    )


def holm(pvalues: Mapping[str, float]) -> dict[str, float]:
    """Holm-adjusted p-values (monotone, capped at 1)."""
    order = sorted(pvalues, key=lambda k: pvalues[k])
    m, running, out = len(order), 0.0, {}
    for i, key in enumerate(order):
        running = max(running, min(1.0, (m - i) * pvalues[key]))
        out[key] = running
    return out


@dataclass(frozen=True)
class SignedRank:
    n: int  # non-zero pairs used
    zeros: int
    w_plus: float
    w_minus: float
    p: float
    exact: bool
    r_rb: float  # rank-biserial correlation: (W+ - W-) / (W+ + W-)
    median_diff: float


def _ranks(values: Sequence[float]) -> list[float]:
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return ranks


def wilcoxon(diffs: Sequence[float], exact_limit: int = 30) -> SignedRank:
    nonzero = [d for d in diffs if d != 0]
    zeros = len(diffs) - len(nonzero)
    n = len(nonzero)
    median = statistics.median(diffs) if diffs else 0.0
    if n == 0:
        return SignedRank(0, zeros, 0.0, 0.0, 1.0, True, 0.0, median)
    ranks = _ranks([abs(d) for d in nonzero])
    w_plus = sum(r for r, d in zip(ranks, nonzero, strict=True) if d > 0)
    w_minus = sum(r for r, d in zip(ranks, nonzero, strict=True) if d < 0)
    total = w_plus + w_minus
    r_rb = (w_plus - w_minus) / total if total else 0.0
    if n <= exact_limit:
        # exact null distribution over sign flips, on doubled ranks (ties give halves)
        doubled = [round(2 * r) for r in ranks]
        counts = {0: 1}
        for r in doubled:
            nxt: dict[int, int] = {}
            for s, c in counts.items():
                nxt[s] = nxt.get(s, 0) + c
                nxt[s + r] = nxt.get(s + r, 0) + c
            counts = nxt
        observed = round(2 * min(w_plus, w_minus))
        tail = sum(c for s, c in counts.items() if s <= observed) / 2**n
        return SignedRank(n, zeros, w_plus, w_minus, min(1.0, 2 * tail), True, r_rb, median)
    mean = n * (n + 1) / 4
    ties: dict[float, int] = {}
    for rank in ranks:
        ties[rank] = ties.get(rank, 0) + 1
    var = n * (n + 1) * (2 * n + 1) / 24 - sum(t**3 - t for t in ties.values()) / 48
    z = (abs(w_plus - mean) - 0.5) / math.sqrt(var) if var > 0 else 0.0
    p = math.erfc(max(z, 0.0) / math.sqrt(2))
    return SignedRank(n, zeros, w_plus, w_minus, min(1.0, p), False, r_rb, median)
