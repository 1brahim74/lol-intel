"""Game modes Deep History shows, keyed by Riot match-v5 queue id.

Deep History collects every game the player has, whatever its queue, and this
table only decides which filter button a game belongs to. A queue missing from
the table is not dropped: it lands in "other" so it stays visible instead of
silently disappearing (which is how Normal games were once lost).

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
    # Draft Pick, Blind Pick, Swiftplay, and Quickplay.
    GameMode("normal", "Normal", (400, 430, 480, 490)),
    GameMode("aram", "ARAM", (450,)),
    GameMode("aram_mayhem", "ARAM Mayhem", (2400,)),
    # 1710 is the 16-player Arena lobby; both ids are the same game mode.
    GameMode("arena", "Arena", (1700, 1710)),
)
OTHER_MODE = "other"

ALL_MODES = "all"
MODE_KEYS: tuple[str, ...] = (*(mode.key for mode in MODES), OTHER_MODE)
VALID_FILTERS: frozenset[str] = frozenset((ALL_MODES, *MODE_KEYS))
_MODE_BY_QUEUE = {
    queue_id: mode.key for mode in MODES for queue_id in mode.queue_ids
}
# Modes with lanes, where a role and vision score mean something.
ROLE_MODES: frozenset[str] = frozenset(("ranked_solo", "ranked_flex", "normal"))


def mode_for_queue(queue_id: int) -> str:
    """The mode key for a queue id; unknown queues are "other", never dropped."""
    return _MODE_BY_QUEUE.get(queue_id, OTHER_MODE)
