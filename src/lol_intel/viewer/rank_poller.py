"""Keep rank snapshots coming for players who opted in to tracking.

Riot reports only the current rank, so LP change per game exists only where a
snapshot was taken before the game and another after it. Taking snapshots only
when the player opens the page leaves a gap whenever they play several games
between visits. This poller closes it: every few minutes the worker asks Riot
for the rank of each player who pressed "Track my rank" (one league-v4 call
each) and saves a snapshot when something changed.

Only opted-in players are ever polled. A player stops being polled when they
stop tracking, or when the opt-in lapses (see db/retention.py).
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any, Callable

from lol_intel.riot.client import RiotError, RiotKeyError
from lol_intel.viewer.rank import RankStore, fetch_rank, snapshots_from_rank

POLL_INTERVAL_SECONDS = 600
# One Riot call per tracked player per pass. The cap keeps a pass short and the
# Riot budget predictable; players are taken most recently active first.
MAX_PLAYERS_PER_PASS = 200
# A pass stops early rather than delay picking up lookup jobs for long.
MAX_PASS_SECONDS = 90.0


def poll_tracked_ranks(
    *,
    client: Any,
    rank_store: RankStore,
    match_store: Any,
    limit: int = MAX_PLAYERS_PER_PASS,
    max_seconds: float = MAX_PASS_SECONDS,
    monotonic: Callable[[], float] = time.monotonic,
    now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    log: Callable[[str], None] = print,
) -> dict[str, int]:
    """Fetch and store the rank of each tracked player; return pass counts."""
    started = monotonic()
    polled = saved = failed = skipped = 0
    for puuid in rank_store.tracked_puuids(limit):
        if monotonic() - started > max_seconds:
            skipped += 1
            continue
        platform = match_store.platform_for(puuid)
        if platform is None:
            skipped += 1
            continue
        try:
            rank = fetch_rank(client, platform, puuid)
        except RiotKeyError:
            # A rejected key will not get better for the next player.
            raise
        except RiotError as exc:
            failed += 1
            log(f"[rank-poller] skipped one player: {type(exc).__name__}")
            continue
        polled += 1
        for snapshot in snapshots_from_rank(rank, now()):
            before = len(rank_store.snapshots(puuid))
            rank_store.save_if_changed(puuid, snapshot)
            saved += len(rank_store.snapshots(puuid)) - before
    return {"polled": polled, "saved": saved, "failed": failed, "skipped": skipped}
