"""Who wins the lane 1v1 at each level, from recorded lane kills.

A "fight" here is a solo kill between the two lane opponents while both were
the same level. Kills with assists measure ganks, and kills across a level gap
measure the gap, so both are left out: what remains answers "if we are both
level N and fight, who usually dies?".
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable

from lol_intel.counters.models import CounterStore

# Below this many fights at a level, the split is noise; the web shows the
# level as "not enough fights yet" instead of a winner.
LEVEL_DUEL_MIN_FIGHTS = 20


@dataclass(frozen=True, slots=True)
class LaneKillRow:
    by_champion: bool  # the requested champion scored the kill
    killer_level: int
    victim_level: int
    solo: bool


def level_duels(rows: Iterable[LaneKillRow]) -> list[dict[str, Any]]:
    counts: dict[int, list[int]] = {}
    for row in rows:
        if not row.solo or row.killer_level != row.victim_level:
            continue
        wins_losses = counts.setdefault(row.killer_level, [0, 0])
        wins_losses[0 if row.by_champion else 1] += 1
    return [
        {
            "level": level,
            "wins": wins,
            "losses": losses,
            "fights": wins + losses,
            "enough": wins + losses >= LEVEL_DUEL_MIN_FIGHTS,
        }
        for level, (wins, losses) in sorted(counts.items())
    ]


def build_level_duel_response(
    store: CounterStore,
    *,
    role: str,
    champion_id: int,
    enemy_champion_id: int,
    patch: str | None = None,
) -> dict[str, Any]:
    selected_patch = patch if patch is not None else store.serving_patch()
    body: dict[str, Any] = {
        "patch": selected_patch,
        "patches": [],
        "role": role,
        "champion_id": int(champion_id),
        "enemy_champion_id": int(enemy_champion_id),
        "games": 0,
        "minimum_fights": LEVEL_DUEL_MIN_FIGHTS,
        "levels": [],
    }
    if selected_patch is None:
        return body
    patches, games, rows = store.pair_lane_kills(
        selected_patch, role, champion_id, enemy_champion_id
    )
    body["patches"] = list(patches)
    body["games"] = int(games)
    body["levels"] = level_duels(rows)
    return body
