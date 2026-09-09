"""Match discovery (S1-F / P1-6).

Turns seeded puuids into rows in `crawl_queue`.

The routing distinction matters here more than anywhere else in the crawler:
seeding uses the **platform id** (`euw1`, `kr`) because league-v4 lives there,
but discovery uses the **regional route** (`europe`, `asia`) because match-v5
lives there. Same player, same crawl, different host. Passing the platform where
the route belongs is the single most common 404 in this API.

Riot caps `by-puuid/ids` at roughly 1000 ids per player -- `start=1000` returns
an empty list -- served 100 at a time. Both limits are honoured here rather than
discovered in production.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Iterator, Protocol

from lol_intel.config import CorpusRegion
from lol_intel.crawler.seeders import SeededPlayer
from lol_intel.riot.client import RiotClient, RiotNotFound

PAGE_SIZE = 100
# start=1000 returns []. Requesting beyond it spends budget for nothing.
MAX_IDS_PER_PUUID = 1000


@dataclass(frozen=True, slots=True)
class QueuedMatch:
    match_id: str
    platform: str
    band: str
    corpus: str = "A"


class MatchQueue(Protocol):
    """Persistence for discovered match ids.

    `add_many` must be idempotent -- ON CONFLICT DO NOTHING. That one clause
    carries the whole restart-safety guarantee of Sprint 1: discovery re-run
    over the same puuids must add zero rows the second time.
    """

    def add_many(self, matches: Iterable[QueuedMatch]) -> int:
        """Insert, ignoring duplicates. Returns the number newly added."""


class InMemoryMatchQueue:
    """Test double, and a faithful one: it enforces the same uniqueness the
    `crawl_queue` primary key does."""

    def __init__(self) -> None:
        self.rows: dict[str, QueuedMatch] = {}

    def add_many(self, matches: Iterable[QueuedMatch]) -> int:
        added = 0
        for match in matches:
            if match.match_id not in self.rows:
                self.rows[match.match_id] = match
                added += 1
        return added

    def __len__(self) -> int:
        return len(self.rows)


def match_ids_for_puuid(
    client: RiotClient,
    region: CorpusRegion,
    puuid: str,
    *,
    queue_id: int,
    start_time_epoch: int,
    max_ids: int = MAX_IDS_PER_PUUID,
) -> Iterator[str]:
    """Page through one player's match ids on the *regional route*.

    `start_time_epoch` is the reference patch's release time: matches older than
    the pinned patch are not wanted, and not requesting them is cheaper than
    fetching and discarding them.
    """
    for start in range(0, max_ids, PAGE_SIZE):
        url = (
            f"{region.route_host()}/lol/match/v5/matches/by-puuid/{puuid}/ids"
            f"?queue={queue_id}&count={PAGE_SIZE}&start={start}"
            f"&startTime={start_time_epoch}"
        )
        try:
            body = client.get(
                region=region.route,
                method="match-v5.getMatchIdsByPUUID",
                url=url,
            )
        except RiotNotFound:
            # An unranked or inactive puuid is normal, not an error.
            return
        if not body:
            return
        yield from body
        if len(body) < PAGE_SIZE:
            # A short page means the list is exhausted; asking for the next one
            # would spend a request to learn nothing.
            return


def discover_for_player(
    client: RiotClient,
    region: CorpusRegion,
    player: SeededPlayer,
    queue: MatchQueue,
    *,
    queue_id: int,
    start_time_epoch: int,
) -> int:
    """Discover and enqueue one player's matches. Returns rows newly added."""
    ids = match_ids_for_puuid(
        client,
        region,
        player.puuid,
        queue_id=queue_id,
        start_time_epoch=start_time_epoch,
    )
    return queue.add_many(
        QueuedMatch(match_id=mid, platform=player.platform, band=player.band)
        for mid in ids
    )


def discover(
    client: RiotClient,
    regions: dict[str, CorpusRegion],
    players: Iterable[SeededPlayer],
    queue: MatchQueue,
    *,
    queue_id: int,
    start_time_epoch: int,
) -> int:
    """Discover for a stream of seeded players.

    `regions` maps platform id -> CorpusRegion so each player's matches are
    fetched from the right regional route. A player whose platform is not in the
    corpus is skipped rather than guessed at: seeding a region we do not crawl
    would put un-poolable rows into the baselines.
    """
    total = 0
    for player in players:
        region = regions.get(player.platform)
        if region is None:
            continue
        total += discover_for_player(
            client,
            region,
            player,
            queue,
            queue_id=queue_id,
            start_time_epoch=start_time_epoch,
        )
    return total
