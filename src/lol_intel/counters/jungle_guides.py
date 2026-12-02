"""Jungle champion pages: measured matchups plus the hand-written tips.

Matchups pool the newest patches, servers and rank bands. A pair is listed
only when it has `MIN_MATCHUP_GAMES` games and its 95% interval sits entirely
below (hardest) or above (best) the champion's own win rate, so the page never
presents noise as a counter. Tips live in `guide_text/jungle.json`.
"""

from __future__ import annotations

import json
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, NamedTuple

from lol_intel.counters.stats import ci95, round3, win_rate

MIN_MATCHUP_GAMES = 500
MATCHUP_PATCHES = 3
MATCHUPS_SHOWN = 3
TIPS_PATH = Path(__file__).with_name("guide_text") / "jungle.json"
TIP_SECTIONS = ("strengths", "weaknesses", "wants", "struggles")


class JungleMatchupRow(NamedTuple):
    champion_id: int
    enemy_id: int
    n: int
    wins: int


@lru_cache(maxsize=1)
def _tips_file() -> dict[str, Any]:
    if not TIPS_PATH.exists():
        return {"champions": {}}
    return json.loads(TIPS_PATH.read_text(encoding="utf-8"))


def jungle_tips(champion_id: int) -> dict[str, Any] | None:
    entry = _tips_file()["champions"].get(str(int(champion_id)))
    if entry is None:
        return None
    return {section: list(entry.get(section, [])) for section in TIP_SECTIONS}


def build_jungle_matchups(rows: Iterable[JungleMatchupRow], champion_id: int) -> dict[str, Any]:
    mine = [row for row in rows if row.champion_id == champion_id]
    games = sum(row.n for row in mine)
    wins = sum(row.wins for row in mine)
    average = win_rate(wins, games)
    hardest: list[tuple[float, dict[str, Any]]] = []
    best: list[tuple[float, dict[str, Any]]] = []
    for row in mine:
        if row.n < MIN_MATCHUP_GAMES or row.enemy_id == champion_id:
            continue
        rate, half = win_rate(row.wins, row.n), ci95(row.wins, row.n)
        entry = {
            "enemy_champion_id": row.enemy_id,
            "n": row.n,
            "win_rate": rate,
            "ci95": half,
            "delta": round3(rate - average),
        }
        if rate + half < average:
            hardest.append((rate + half, entry))
        elif rate - half > average:
            best.append((-(rate - half), entry))
    hardest.sort(key=lambda item: (item[0], -item[1]["n"]))
    best.sort(key=lambda item: (item[0], -item[1]["n"]))
    return {
        "games": games,
        "win_rate": average,
        "hardest": [entry for _, entry in hardest[:MATCHUPS_SHOWN]],
        "best": [entry for _, entry in best[:MATCHUPS_SHOWN]],
    }


def build_jungle_guide_response(store: Any, champion_id: int, rows: Any = None) -> dict[str, Any]:
    patches, matchup_rows = rows if rows is not None else store.jungle_matchup_rows(MATCHUP_PATCHES)
    tips = _tips_file()
    return {
        "champion_id": int(champion_id),
        "patches": list(patches),
        "minimum_games": MIN_MATCHUP_GAMES,
        **build_jungle_matchups(matchup_rows, int(champion_id)),
        "tips": jungle_tips(champion_id),
        "tips_checked_against_patch": tips.get("checked_against_patch"),
    }
