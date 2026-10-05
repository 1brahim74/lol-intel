"""Current ranked standing for a player, from Riot's League-v4 endpoint.

This is the player's rank *now* (tier, division, LP, wins, losses). It is not
LP change per game: Match-v5 has no LP gain or loss, and League-v4 only reports
the present, so per-game LP deltas remain out of reach.

The result is fetched when a history is opened and held only in the API's
short in-memory response cache. Nothing about it is written to the database.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any, Iterable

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
