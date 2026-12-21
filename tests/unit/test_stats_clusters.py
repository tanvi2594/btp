"""The interval for units that come in clusters (flights of one bank)."""

from __future__ import annotations

import pytest

from nshtn.analysis.stats import cluster_interval, wilson


def test_it_is_wider_than_wilson_when_clusters_stand_or_fall_together() -> None:
    banks = [(12, 12)] * 15 + [(0, 12)] * 5  # whole banks on time or not
    low, high = cluster_interval(banks)
    w_low, w_high = wilson(180, 240)
    assert low < w_low < 0.75 < w_high < high
    # 20 independent banks carry the information of 20 observations, not of 240
    b_low, b_high = wilson(15, 20)
    assert low == pytest.approx(b_low, abs=0.06) and high == pytest.approx(b_high, abs=0.06)


def test_it_repeats_exactly_and_ignores_empty_clusters() -> None:
    banks = [(3, 5), (5, 5), (0, 4), (2, 6)]
    assert cluster_interval(banks) == cluster_interval([*banks, (0, 0)])
    assert cluster_interval([]) == (0.0, 1.0)


def test_equal_shares_in_every_cluster_leave_no_spread() -> None:
    assert cluster_interval([(1, 2), (2, 4), (3, 6)]) == (0.5, 0.5)


def test_seed_level_permutation_accounts_for_reused_bank() -> None:
    from nshtn.analysis.stats import mcnemar, seed_paired_binary

    # All ten families of each seed move together. There are two independent
    # clusters, not 20 independent discordant outcomes.
    a, b = [True] * 20, [False] * 20
    result = seed_paired_binary([20] * 10 + [21] * 10, a, b)
    assert result["clusters"] == 2 and result["diff"] == 1
    assert result["p"] == pytest.approx(0.5)
    assert mcnemar(a, b).p < 0.00001


def test_seed_cluster_difference_preserves_negative_and_unequal_counts() -> None:
    from nshtn.analysis.stats import seed_paired_binary

    result = seed_paired_binary([20, 20, 21], [False, False, True], [True, True, False])
    assert result["diff"] == pytest.approx(-1 / 3)
    assert result["p"] == 1.0


def test_seed_level_flights_sum_each_seed_before_flipping() -> None:
    from nshtn.analysis.stats import seed_sign_flip

    # three seeds, each better by some flights: 1/2^3 of sign patterns are as extreme each way
    result = seed_sign_flip([20, 20, 21, 22], [2, 1, 4, 1], units=[10, 10, 12, 9])
    assert result["clusters"] == 3 and result["p"] == pytest.approx(2 / 8)
    assert result["diff"] == pytest.approx(8 / 41)
    # a seed with no difference carries no evidence either way
    assert seed_sign_flip([20, 21], [0, 0])["p"] == 1.0
