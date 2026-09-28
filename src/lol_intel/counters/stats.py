"""Shared, pure statistics for anything that reports a win rate over a sample.

Extracted from `counters/builds.py` when a second feature (`counters/tierlist.py`)
needed the same "did we measure a difference" test. A formula written twice is
a formula that can drift, and the whole point of writing it down once in
`builds.py` was so nothing else had to guess at it again -- so when a second
caller needed it, the fix was to move it here rather than paste it.

Every function is pure: no database, no Riot data, testable against
hand-written numbers. `separates` is deliberately not the practical-equivalence
test the pooling views use (`models.POOLING_EQUIVALENCE_MARGIN`) -- that test
asks "are these two interchangeable"; this one asks only "did we measure a
difference at all", which is the weaker and more honest question when the
answer is going to be read as "X got better" or "X got worse".
"""

from __future__ import annotations

import math
from decimal import ROUND_HALF_UP, Decimal


def round3(value: float) -> float:
    return float(Decimal(value).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP))


def win_rate(wins: int, games: int) -> float:
    return 0.0 if games <= 0 else round3(wins / games)


def ci95(wins: int, games: int) -> float:
    """Half-width of the 95% interval on a proportion."""
    if games <= 0:
        return 0.0
    p = wins / games
    return round3(1.96 * math.sqrt(p * (1 - p) / games))


def separates(wins_a: int, games_a: int, wins_b: int, games_b: int) -> bool:
    """True when the 95% interval on the difference excludes zero.

    Deliberately a significance test and not the practical-equivalence test used
    for pooling: the question here is "did we measure a difference at all", not
    "are these two interchangeable".
    """
    if games_a <= 0 or games_b <= 0:
        return False
    p_a, p_b = wins_a / games_a, wins_b / games_b
    se = math.sqrt(p_a * (1 - p_a) / games_a + p_b * (1 - p_b) / games_b)
    if se <= 0:
        return p_a != p_b
    return abs(p_a - p_b) - 1.96 * se > 0
