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


# Riot drops a game shorter than this (a remake) without touching wins, losses
# or LP, so it can neither own a rank change nor block one.
_REMAKE_SECONDS = 300
_DIVISION_STEP = {"IV": 0, "III": 100, "II": 200, "I": 300}
# Master, Grandmaster and Challenger share one LP scale, so moving between them
# is a plain LP difference, not a tier change.
_APEX_TIERS = ("MASTER", "GRANDMASTER", "CHALLENGER")
_TIER_ORDER = (
    "IRON", "BRONZE", "SILVER", "GOLD", "PLATINUM", "EMERALD", "DIAMOND", "APEX",
)


def _tier_group(snap: RankSnapshot) -> str:
    return "APEX" if snap.tier in _APEX_TIERS else snap.tier


def _ladder_lp(snap: RankSnapshot) -> int | None:
    """LP counted from the bottom of the snapshot's tier, so a division change
    inside one tier is a plain difference (Gold IV 99 -> Gold III 18 is +19)."""
    if snap.tier in _APEX_TIERS:
        return snap.lp
    step = _DIVISION_STEP.get(snap.division or "")
    return None if step is None else step + snap.lp


def _rank_pairs(
    matches: Iterable[Any], snapshots: list[RankSnapshot]
) -> dict[str, tuple[RankSnapshot, RankSnapshot]]:
    """The (before, after) snapshots that bracket exactly one ranked game.

    `before` is the last snapshot taken before the game ENDED: the result is
    only recorded at the end, and a snapshot is stored only when something
    changed, so in a run of back-to-back games the one taken after the previous
    game is this game's starting point. `after` is the first later snapshot
    whose game count moved. A game is matched only when the count moved by
    exactly one, the win or loss agrees, and no other game of that queue ended
    in between; anything ambiguous gets nothing rather than a guess.
    """
    by_queue: dict[str, list[RankSnapshot]] = {"solo": [], "flex": []}
    for snap in sorted(snapshots, key=lambda s: s.captured_at):
        by_queue[snap.queue].append(snap)

    def ends(match: Any) -> datetime:
        start = match.game_start
        if start.tzinfo is None:
            start = start.replace(tzinfo=timezone.utc)
        return start + timedelta(seconds=match.game_duration_s)

    games = [
        m for m in matches
        if m.queue_id in _QUEUE_FOR_ID and m.game_duration_s >= _REMAKE_SECONDS
    ]
    pairs: dict[str, tuple[RankSnapshot, RankSnapshot]] = {}
    for match in games:
        queue = _QUEUE_FOR_ID[match.queue_id]
        snaps = by_queue[queue]
        end = ends(match)
        before = [s for s in snaps if s.captured_at < end]
        if not before:
            continue
        a = before[-1]
        played = a.wins + a.losses
        b = next(
            (s for s in snaps if s.captured_at >= end and s.wins + s.losses > played),
            None,
        )
        if b is None or b.wins + b.losses != played + 1:
            continue
        if (b.wins - a.wins == 1) != bool(match.win):
            continue
        others = [
            m for m in games
            if m is not match
            and _QUEUE_FOR_ID[m.queue_id] == queue
            and a.captured_at < ends(m) <= b.captured_at
        ]
        if others:
            continue
        pairs[match.match_id] = (a, b)
    return pairs


def lp_changes(
    matches: Iterable[Any], snapshots: list[RankSnapshot]
) -> dict[str, int]:
    """LP change per ranked match id, only where it can be stated honestly.

    Covers division changes inside one tier. A move to another tier gets no
    number (Riot resets LP on promotion, so the difference would mislead);
    `rank_events` reports those instead.
    """
    changes: dict[str, int] = {}
    for match_id, (a, b) in _rank_pairs(matches, snapshots).items():
        if _tier_group(a) != _tier_group(b):
            continue
        before, after = _ladder_lp(a), _ladder_lp(b)
        if before is None or after is None:
            continue
        changes[match_id] = after - before
    return changes


def rank_events(
    matches: Iterable[Any], snapshots: list[RankSnapshot]
) -> dict[str, str]:
    """"promoted" or "demoted" for a game that moved the player to another tier."""
    events: dict[str, str] = {}
    for match_id, (a, b) in _rank_pairs(matches, snapshots).items():
        ga, gb = _tier_group(a), _tier_group(b)
        if ga == gb or ga not in _TIER_ORDER or gb not in _TIER_ORDER:
            continue
        events[match_id] = (
            "promoted" if _TIER_ORDER.index(gb) > _TIER_ORDER.index(ga) else "demoted"
        )
    return events


# A tier spans 400 LP (four divisions of 100); the apex tiers share one ladder.
_TIER_SPAN = 400
RANK_HISTORY_POINTS = 200


def ladder_score(snap: RankSnapshot) -> int | None:
    """One number for the whole ladder (Iron IV 0 LP = 0), so a chart can draw
    a single line through division and tier changes."""
    group = _tier_group(snap)
    lp = _ladder_lp(snap)
    if group not in _TIER_ORDER or lp is None:
        return None
    return _TIER_ORDER.index(group) * _TIER_SPAN + lp


def rank_history(snapshots: Iterable[RankSnapshot], queue: str = "solo") -> list[dict[str, Any]]:
    """Solo/Duo rank over time for a tracked player, oldest first, newest kept."""
    points = []
    for snap in sorted(snapshots, key=lambda s: s.captured_at):
        score = ladder_score(snap) if snap.queue == queue else None
        if score is None:
            continue
        points.append({
            "captured_at": snap.captured_at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "tier": snap.tier,
            "division": None if snap.tier in _APEX_TIERS else snap.division,
            "lp": snap.lp,
            "score": score,
        })
    return points[-RANK_HISTORY_POINTS:]
