"""Best supports for each ADC, from pooled bot-lane duo games.

Ranked by the lower end of the 95% interval, not the raw rate, so a pair that
won 60% of 510 games does not outrank one that won 56% of 9,000: the page only
claims what the sample can carry. Every pair needs `MIN_DUO_GAMES` games over
the pooled patches; an ADC is listed once at least one support clears that.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Iterable, NamedTuple

from lol_intel.counters.stats import ci95, round3, win_rate

MIN_DUO_GAMES = 500
DUO_PATCHES = 3
SUPPORTS_SHOWN = 5


class DuoRow(NamedTuple):
    adc_id: int
    support_id: int
    n: int
    wins: int


def _lower_bound(wins: int, games: int) -> float:
    return round3(win_rate(wins, games) - ci95(wins, games))


def build_bot_duos(rows: Iterable[DuoRow]) -> list[dict[str, Any]]:
    by_adc: dict[int, list[DuoRow]] = defaultdict(list)
    for row in rows:
        by_adc[row.adc_id].append(row)

    adcs: list[dict[str, Any]] = []
    for adc_id, pairs in by_adc.items():
        games = sum(pair.n for pair in pairs)
        wins = sum(pair.wins for pair in pairs)
        qualified = [pair for pair in pairs if pair.n >= MIN_DUO_GAMES]
        if not qualified:
            continue
        qualified.sort(key=lambda pair: (-_lower_bound(pair.wins, pair.n), -pair.n, pair.support_id))
        adcs.append({
            "adc_id": adc_id,
            "games": games,
            "win_rate": win_rate(wins, games),
            "supports": [
                {
                    "support_id": pair.support_id,
                    "n": pair.n,
                    "win_rate": win_rate(pair.wins, pair.n),
                    "ci95": ci95(pair.wins, pair.n),
                    # Against this ADC's rate with every support, so the page can
                    # say how much a support lifts them, not just a raw number.
                    "delta": round3(win_rate(pair.wins, pair.n) - win_rate(wins, games)),
                }
                for pair in qualified[:SUPPORTS_SHOWN]
            ],
        })
    adcs.sort(key=lambda adc: (-adc["games"], adc["adc_id"]))
    return adcs


def build_bot_duos_response(store: Any) -> dict[str, Any]:
    patches, rows = store.bot_duo_rows(DUO_PATCHES)
    return {
        "patches": list(patches),
        "minimum_games": MIN_DUO_GAMES,
        "adcs": build_bot_duos(rows),
    }
