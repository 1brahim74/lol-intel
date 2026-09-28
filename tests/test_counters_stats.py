"""Offline tests for the shared proportion arithmetic.

These pin the exact formulas both `builds.py` and `tierlist.py` now rely on, so
a change here is a change either caller would feel.
"""

from __future__ import annotations

from lol_intel.counters.stats import ci95, round3, separates, win_rate


def test_round3_rounds_to_three_places():
    assert round3(0.1236) == 0.124
    assert round3(0.1234) == 0.123


def test_win_rate_is_wins_over_games():
    assert win_rate(15, 16) == 0.938
    assert win_rate(0, 0) == 0.0


def test_ci95_is_the_normal_approximation_half_width():
    # p=0.5, n=100 -> 1.96 * sqrt(0.25/100) = 0.098
    assert ci95(50, 100) == 0.098
    assert ci95(0, 0) == 0.0


def test_separates_is_false_for_two_small_samples_that_overlap():
    # ~13 games a side, textbook example from builds.py's own docstring:
    # nowhere near enough to separate a coin flip from a coin flip.
    assert separates(7, 13, 7, 13) is False


def test_separates_is_true_for_a_landslide():
    assert separates(36, 40, 8, 40) is True


def test_separates_is_false_when_either_side_has_no_games():
    assert separates(0, 0, 10, 20) is False
    assert separates(10, 20, 0, 0) is False
