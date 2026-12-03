"""Corpus B timeline worker.

Deliberately mirrors worker.py's ingest_match()/run_once() shape -- same
per-status vocabulary (imported, not re-declared), same "claim a batch, try
each row, mark it exactly once" structure -- because this is the second
worker doing the same kind of job (fetch, parse, persist, mark) against the
same queue, and a second, slightly-different vocabulary for the same
underlying conditions is exactly what makes a status column untrustworthy.
"""

from __future__ import annotations

from typing import Any, Mapping, Protocol, Sequence

from lol_intel.config import CorpusRegion
from lol_intel.crawler.discovery import QueuedMatch
from lol_intel.crawler.timeline import TimelineRows, parse_timeline
from lol_intel.crawler.worker import (
    BAD_REQUEST,
    DONE,
    FAILED,
    MALFORMED,
    NOT_FOUND,
    SKIPPED_ROLES,
)
from lol_intel.riot.client import RiotBadRequest, RiotClient, RiotNotFound, RiotUnavailable

CORPUS_B = "B"


class CorpusBQueue(Protocol):
    def claim_pending_corpus(self, corpus: str, limit: int) -> Sequence[QueuedMatch]: ...
    def mark(self, match_id: str, status: str) -> None: ...


class TimelineStore(Protocol):
    def laners(self, match_id: str) -> Mapping[int, str]: ...
    def save_timeline(self, rows: TimelineRows) -> None: ...


class TimelineFetcher(Protocol):
    def get(self, *, region: str, method: str, url: str) -> Any: ...


def fetch_timeline(
    client: TimelineFetcher, region: CorpusRegion, match_id: str
) -> Mapping[str, Any]:
    """match-v5 lives on the regional route, same distinction ingest_match()
    makes for the summary fetch -- reusing CorpusRegion rather than a bare
    platform->route string map is what keeps that distinction load-bearing
    here instead of re-derivable-wrong."""
    return client.get(
        region=region.route,
        method="match-v5.getTimeline",
        url=f"{region.route_host()}/lol/match/v5/matches/{match_id}/timeline",
    )


def process_batch(
    client: TimelineFetcher,
    queue: CorpusBQueue,
    store: TimelineStore,
    regions: Mapping[str, CorpusRegion],
    limit: int = 20,
) -> int:
    """Fetch, parse, persist, and mark one round-robin Corpus B batch.

    Status handling mirrors ingest_match() exactly: NOT_FOUND and BAD_REQUEST
    are permanent and must never be retried, FAILED is the transient bucket
    requeue_failed() (S2-A) already sweeps, and a body that isn't a dict is
    treated the same way -- retryable, not a crash.
    """
    completed = 0
    for queued in queue.claim_pending_corpus(CORPUS_B, limit):
        region = regions.get(queued.platform)
        if region is None:
            # Same condition ingest_match()'s run_once() guards against: a
            # platform no longer in corpus config. Permanent, not FAILED.
            queue.mark(queued.match_id, BAD_REQUEST)
            continue
        try:
            timeline = fetch_timeline(client, region, queued.match_id)
        except RiotNotFound:
            queue.mark(queued.match_id, NOT_FOUND)
            continue
        except RiotUnavailable:
            queue.mark(queued.match_id, FAILED)
            continue
        except RiotBadRequest:
            queue.mark(queued.match_id, BAD_REQUEST)
            continue

        if not isinstance(timeline, Mapping):
            queue.mark(queued.match_id, FAILED)
            continue

        laners = store.laners(queued.match_id)
        if len(laners) != 4:
            # Corpus A's ingest_match() already enforced exactly four laners
            # before this match could reach DONE; landing here means the
            # data disagrees with itself, not that the match is unusable in
            # the ordinary SKIPPED_ROLES sense -- but it is the same failure
            # this project already has a name for, so it gets that name
            # rather than a new one.
            queue.mark(queued.match_id, SKIPPED_ROLES)
            continue

        # Pass the id we actually fetched by, rather than trusting the payload
        # to name itself: crawl_queue/match/lane_matchup all key on this exact
        # string, and a mismatch orphans every row silently (see parse_timeline).
        try:
            # The junglers' purchases too (jungle builds); a store that cannot
            # name them just keeps the laners'.
            junglers = getattr(store, "junglers", None)
            rows = parse_timeline(
                timeline,
                laners,
                match_id=queued.match_id,
                item_participants=junglers(queued.match_id) if junglers else (),
            )
        except (TypeError, ValueError, KeyError, AttributeError, IndexError):
            # Null or oddly shaped frames: this timeline is unusable. Mark it so
            # it is not claimed again, rather than crash the crawler on it.
            queue.mark(queued.match_id, MALFORMED)
            continue
        store.save_timeline(rows)
        queue.mark(queued.match_id, DONE)
        completed += 1
    return completed
