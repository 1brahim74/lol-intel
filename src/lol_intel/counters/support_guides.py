"""Support champion pages: measured lane matchups, ADC partners and the
hand-written tips.

Same rules as the jungle pages (counters/jungle_guides.py): the newest
patches pooled, `MIN_MATCHUP_GAMES` games per pair, and a pair is listed only
when its 95% interval sits entirely below or above the support's own win
rate. ADC partners use that same test against the same average, so "best
partner" always means a duo that clearly wins more than the support usually
does. Tips live in `guide_text/support.json`.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable

from lol_intel.counters.bot_duos import DuoRow
from lol_intel.counters.jungle_guides import (
    MATCHUP_PATCHES,
    MIN_MATCHUP_GAMES,
    TIP_SECTIONS,
    build_jungle_matchups,
)
from lol_intel.counters.stats import ci95, round3, win_rate

TIPS_PATH = Path(__file__).with_name("guide_text") / "support.json"
PARTNERS_SHOWN = 3


@lru_cache(maxsize=1)
def _tips_file() -> dict[str, Any]:
    if not TIPS_PATH.exists():
        return {"champions": {}}
    return json.loads(TIPS_PATH.read_text(encoding="utf-8"))


def support_tips(champion_id: int) -> dict[str, Any] | None:
    entry = _tips_file()["champions"].get(str(int(champion_id)))
    if entry is None:
        return None
    return {section: list(entry.get(section, [])) for section in TIP_SECTIONS}


def support_tip_champion_ids() -> list[int]:
    return sorted(int(key) for key in _tips_file()["champions"])


def build_support_partners(rows: Iterable[DuoRow], champion_id: int, average: float) -> list[dict[str, Any]]:
    """ADCs whose duo with this support clearly beats the support's own rate."""
    partners: list[tuple[float, dict[str, Any]]] = []
    for row in rows:
        if row.support_id != champion_id or row.n < MIN_MATCHUP_GAMES:
            continue
        rate, half = win_rate(row.wins, row.n), ci95(row.wins, row.n)
        if rate - half <= average:
            continue
        partners.append((
            -(rate - half),
            {
                "adc_id": row.adc_id,
                "n": row.n,
                "win_rate": rate,
                "ci95": half,
                "delta": round3(rate - average),
            },
        ))
    partners.sort(key=lambda item: (item[0], -item[1]["n"]))
    return [entry for _, entry in partners[:PARTNERS_SHOWN]]


def build_support_guide_response(
    store: Any,
    champion_id: int,
    rows: Any = None,
    duo_rows: Any = None,
) -> dict[str, Any]:
    champion_id = int(champion_id)
    patches, matchup_rows = rows if rows is not None else store.support_matchup_rows(MATCHUP_PATCHES)
    _, duos = duo_rows if duo_rows is not None else store.bot_duo_rows(MATCHUP_PATCHES)
    matchups = build_jungle_matchups(matchup_rows, champion_id)
    tips = _tips_file()
    return {
        "champion_id": champion_id,
        "patches": list(patches),
        "minimum_games": MIN_MATCHUP_GAMES,
        **matchups,
        "partners": build_support_partners(duos, champion_id, matchups["win_rate"]),
        "tips": support_tips(champion_id),
        "tips_checked_against_patch": tips.get("checked_against_patch"),
    }
