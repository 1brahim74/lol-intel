"""Corpus B timeline worker."""

from __future__ import annotations

from typing import Any, Mapping, Protocol, Sequence

from lol_intel.crawler.discovery import QueuedMatch
from lol_intel.crawler.timeline import TimelineRows, parse_timeline
from lol_intel.riot.client import RiotClient, RiotNotFound, RiotUnavailable

CORPUS_B = "B"
DONE = "DONE"
FAILED = "FAILED"
SKIPPED_QUEUE = "SKIPPED_QUEUE"


class CorpusBQueue(Protocol):
    def claim_pending_corpus(self, corpus: str, limit: int) -> Sequence[QueuedMatch]: ...
    def mark(self, match_id: str, status: str) -> None: ...


class TimelineStore(Protocol):
    def laners(self, match_id: str) -> Mapping[int, str]: ...
    def save_timeline(self, rows: TimelineRows) -> None: ...


class TimelineFetcher(Protocol):
    def get(self, *, region: str, method: str, url: str) -> Any: ...


def timeline_url(match_id: str) -> str:
    return f"https://{{route}}.api.riotgames.com/lol/match/v5/matches/{match_id}/timeline"


def fetch_timeline(client: TimelineFetcher, route: str, match_id: str) -> Mapping[str, Any]:
    return client.get(
        region=route,
        method="match-v5.timeline",
        url=timeline_url(match_id).format(route=route),
    )


def process_batch(
    client: TimelineFetcher,
    queue: CorpusBQueue,
    store: TimelineStore,
    routes: Mapping[str, str],
    limit: int = 20,
) -> int:
    """Fetch, parse, persist, and mark one round-robin Corpus B batch."""
    completed = 0
    for queued in queue.claim_pending_corpus(CORPUS_B, limit):
        try:
            timeline = fetch_timeline(client, routes[queued.platform], queued.match_id)
            laners = store.laners(queued.match_id)
            if len(laners) != 4:
                queue.mark(queued.match_id, SKIPPED_QUEUE)
                continue
            store.save_timeline(parse_timeline(timeline, laners))
            queue.mark(queued.match_id, DONE)
            completed += 1
        except RiotNotFound:
            queue.mark(queued.match_id, SKIPPED_QUEUE)
        except RiotUnavailable:
            queue.mark(queued.match_id, FAILED)
    return completed
