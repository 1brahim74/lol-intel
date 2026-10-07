"""Current ranked standing for a player, from Riot's League-v4 endpoint.

This is the player's rank *now* (tier, division, LP, wins, losses). It is not
LP change per game: Match-v5 has no LP gain or loss, and League-v4 only reports
the present, so per-game LP deltas remain out of reach.

The result is fetched when a history is opened and held only in the API's
short in-memory response cache. Nothing about it is written to the database.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, NamedTuple, Protocol

from lol_intel.riot.client import RiotClient, RiotNotFound

RANK_QUEUES = {"RANKED_SOLO_5x5": "solo", "RANKED_FLEX_SR": "flex"}
_PLATFORM = re.compile(r"^[a-z0-9]{2,6}$")


def platform_of(rows: Iterable[Any]) -> str | None:
    """The platform the player's stored games mostly come from (e.g. "sg2")."""
    counts = Counter(
        row.platform for row in rows if _PLATFORM.match(str(row.platform or ""))
    )
    return counts.most_common(1)[0][0] if counts else None


def _count(value: Any) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def parse_rank(entries: Any) -> dict[str, dict[str, Any] | None]:
    """Solo/Duo and Flex entries from a League-v4 response; None when unranked."""
    ranks: dict[str, dict[str, Any] | None] = {"solo": None, "flex": None}
    if not isinstance(entries, list):
        return ranks
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        key = RANK_QUEUES.get(entry.get("queueType"))
        tier = entry.get("tier")
        if key is None or not isinstance(tier, str) or not tier:
            continue
        division = entry.get("rank")
        ranks[key] = {
            "tier": tier,
            # Master and above have a single ladder; Riot still sends "I".
            "division": division if isinstance(division, str) else None,
            "lp": _count(entry.get("leaguePoints")),
            "wins": _count(entry.get("wins")),
            "losses": _count(entry.get("losses")),
            "hot_streak": bool(entry.get("hotStreak")),
        }
    return ranks


def fetch_rank(
    client: RiotClient, platform: str, puuid: str
) -> dict[str, dict[str, Any] | None]:
    """Current rank on one platform. An account Riot has no entries for is unranked."""
    try:
        entries = client.get(
            region=platform,
            method="league-v4.getLeagueEntriesByPUUID",
            url=(
                f"https://{platform}.api.riotgames.com/lol/league/v4/"
                f"entries/by-puuid/{puuid}"
            ),
        )
    except RiotNotFound:
        return {"solo": None, "flex": None}
    return parse_rank(entries)


# ------------------------------------------------------------ tracking --
# Opt-in only: snapshots exist for a player who pressed "Track my rank".


class RankSnapshot(NamedTuple):
    queue: str  # "solo" | "flex"
    captured_at: datetime
    tier: str
    division: str | None
    lp: int
    wins: int
    losses: int


class RankStore(Protocol):
    def is_tracking(self, puuid: str) -> bool: ...

    def start_tracking(self, puuid: str, token_hash: str) -> bool:
        """Opt in. True when this call owns the opt-in (new, or same token)."""

    def stop_tracking(self, puuid: str, token_hash: str) -> bool:
        """Forget the player if the token matches; False when it does not."""

    def owns(self, puuid: str, token_hash: str) -> bool: ...

    def tracked_puuids(self, limit: int) -> list[str]:
        """Players with an active opt-in, most recently renewed first."""

    def touch(self, puuid: str) -> None: ...

    def save_if_changed(self, puuid: str, snapshot: RankSnapshot) -> None: ...

    def snapshots(self, puuid: str) -> list[RankSnapshot]: ...


class InMemoryRankStore:
    def __init__(self) -> None:
        self.tracking: dict[str, str] = {}
        self.rows: dict[str, list[RankSnapshot]] = {}

    def is_tracking(self, puuid: str) -> bool:
        return puuid in self.tracking

    def start_tracking(self, puuid: str, token_hash: str) -> bool:
        return hmac.compare_digest(self.tracking.setdefault(puuid, token_hash), token_hash)

    def stop_tracking(self, puuid: str, token_hash: str) -> bool:
        stored = self.tracking.get(puuid)
        if stored is not None and not hmac.compare_digest(stored, token_hash):
            return False
        self.tracking.pop(puuid, None)
        self.rows.pop(puuid, None)
        return True

    def owns(self, puuid: str, token_hash: str) -> bool:
        stored = self.tracking.get(puuid)
        return stored is not None and hmac.compare_digest(stored, token_hash)

    def tracked_puuids(self, limit: int) -> list[str]:
        return list(self.tracking)[:limit]

    def touch(self, puuid: str) -> None:
        return None

    def save_if_changed(self, puuid: str, snapshot: RankSnapshot) -> None:
        rows = self.rows.setdefault(puuid, [])
        latest = [r for r in rows if r.queue == snapshot.queue]
        if latest and latest[-1][2:] == snapshot[2:]:
            return
        rows.append(snapshot)

    def snapshots(self, puuid: str) -> list[RankSnapshot]:
        return sorted(self.rows.get(puuid, []), key=lambda r: r.captured_at)


def snapshots_from_rank(
    rank: dict[str, dict[str, Any] | None], captured_at: datetime
) -> list[RankSnapshot]:
    return [
        RankSnapshot(
            queue, captured_at, e["tier"], e["division"], e["lp"], e["wins"], e["losses"]
        )
        for queue, e in rank.items()
        if e is not None
    ]


def new_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


_QUEUE_FOR_ID = {420: "solo", 440: "flex"}


def lp_changes(
    matches: Iterable[Any], snapshots: list[RankSnapshot]
) -> dict[str, int]:
    """LP change per ranked match id, only where it can be stated honestly.

    A game gets a value when a snapshot taken before it started and one taken
    after it ended differ by exactly one game played (wins + losses) in the
    same tier and division. Anything else - several games in the gap, a
    promotion or demotion, or no snapshot on a side - gets no value.
    """
    by_queue: dict[str, list[RankSnapshot]] = {"solo": [], "flex": []}
    for snap in sorted(snapshots, key=lambda s: s.captured_at):
        by_queue[snap.queue].append(snap)
    changes: dict[str, int] = {}
    for match in matches:
        queue = _QUEUE_FOR_ID.get(match.queue_id)
        if queue is None:
            continue
        start = match.game_start
        if start.tzinfo is None:
            start = start.replace(tzinfo=timezone.utc)
        end = start + timedelta(seconds=match.game_duration_s)
        before = [s for s in by_queue[queue] if s.captured_at <= start]
        after = [s for s in by_queue[queue] if s.captured_at >= end]
        if not before or not after:
            continue
        a, b = before[-1], after[0]
        if (a.tier, a.division) != (b.tier, b.division):
            continue
        if (b.wins + b.losses) - (a.wins + a.losses) != 1:
            continue
        if (b.wins - a.wins == 1) != bool(match.win):
            continue
        changes[match.match_id] = b.lp - a.lp
    return changes
