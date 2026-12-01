"""The numbers on a player's share card (the link preview image)."""

from __future__ import annotations

from collections import Counter
from typing import Any, Iterable

from lol_intel.viewer.history import ViewerMatchRow

# The card describes the same recent stretch as the match list's summary strip.
CARD_GAMES = 20
TOP_CHAMPIONS = 3


def build_player_card(
    game_name: str,
    tag_line: str,
    rows: Iterable[ViewerMatchRow],
    rank: dict[str, Any] | None,
) -> dict[str, Any]:
    recent = sorted(rows, key=lambda row: (row.game_start, row.match_id), reverse=True)[:CARD_GAMES]
    wins = sum(1 for row in recent if row.win)
    kills = sum(row.kills for row in recent)
    deaths = sum(row.deaths for row in recent)
    assists = sum(row.assists for row in recent)
    played = Counter(row.champion_id for row in recent)
    won = Counter(row.champion_id for row in recent if row.win)
    top = sorted(played, key=lambda champion: (-played[champion], -won[champion], champion))[:TOP_CHAMPIONS]
    roles = Counter(row.role for row in recent if row.role and row.role != "UNKNOWN")
    return {
        "game_name": game_name,
        "tag_line": tag_line,
        "games": len(recent),
        "wins": wins,
        "losses": len(recent) - wins,
        "kda": None if not recent else round((kills + assists) / max(1, deaths), 2),
        "main_role": roles.most_common(1)[0][0] if roles else None,
        "top_champions": [
            {"champion_id": champion, "games": played[champion], "wins": won[champion]}
            for champion in top
        ],
        "solo_rank": (rank or {}).get("solo"),
    }
