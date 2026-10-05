"""Game modes Deep History tracks, keyed by Riot match-v5 queue id.

This is the viewer's list only. The crawler, aggregates, tier list, and counter
pages stay on Ranked Solo/Duo (`Settings.queue_id`): ARAM or Arena games mixed
into a champion's lane win rate would corrupt it, so nothing here may be
imported by that pipeline.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class GameMode:
    key: str
    label: str
    queue_ids: tuple[int, ...]


MODES: tuple[GameMode, ...] = (
    GameMode("ranked_solo", "Ranked Solo/Duo", (420,)),
    GameMode("ranked_flex", "Ranked Flex", (440,)),
    GameMode("aram", "ARAM", (450,)),
    GameMode("aram_mayhem", "ARAM Mayhem", (2400,)),
    # 1710 is the 16-player Arena lobby; both ids are the same game mode.
    GameMode("arena", "Arena", (1700, 1710)),
)

ALL_MODES = "all"
MODE_KEYS: tuple[str, ...] = tuple(mode.key for mode in MODES)
VALID_FILTERS: frozenset[str] = frozenset((ALL_MODES, *MODE_KEYS))
TRACKED_QUEUE_IDS: tuple[int, ...] = tuple(
    queue_id for mode in MODES for queue_id in mode.queue_ids
)
_MODE_BY_QUEUE = {
    queue_id: mode.key for mode in MODES for queue_id in mode.queue_ids
}
ROLELESS_MODES: frozenset[str] = frozenset(("aram", "aram_mayhem", "arena"))


def mode_for_queue(queue_id: int) -> str | None:
    """The mode key for a queue id, or None when Deep History skips it."""
    return _MODE_BY_QUEUE.get(queue_id)
