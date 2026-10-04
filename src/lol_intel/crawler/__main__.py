"""Crawler entrypoint (S1-I / P1-9).

This is not a step you complete, it is a state you enter and never leave. From
here the process seeds the ladder, discovers matches, ingests them, and repeats
until something stops it.

The cycle is deliberately recover -> seed -> discover -> drain, in that order,
in a bounded batch:

  * **Recovery runs first (S2-A).** A row that FAILED transiently -- a 5xx, a
    malformed body -- gets swept back to PENDING here, up to `MAX_ATTEMPTS`
    tries, before anything else happens this cycle. Doing it first rather than
    last means a row recovered this cycle can still be claimed by this same
    cycle's drain, instead of waiting a full cycle to be picked up.
  * **Seeding is demand-driven per `platform x band` slice.** Each slice keeps
    its own long-lived iterator, so an interrupted run resumes mid-ladder rather
    than restarting at Gold I page 1, and a slice is topped up only when its
    queue runs shallow.

    Seeding every slice *equally* is not enough, and this was measured rather
    than assumed: ten players per slice yields roughly 300 HIGH matches against
    60 LOW ones, because a Challenger plays about five times the ranked games of
    a Gold player. Equal players is not equal matches. Left uncorrected the LOW
    and MID queues drain to nothing, and a round-robin drain cannot claim from
    an empty slice -- so HIGH silently takes the whole crawl back.
  * **The batch is small** because a cycle that seeds ten thousand players
    before ingesting anything spends hours building a queue while writing no
    matches -- and if it dies in that window, the whole pass is lost.
  * **Draining is capped per cycle** so seeding never starves, and the claim
    itself round-robins across slices (see `CLAIM_PENDING`). Both halves are
    needed: balanced supply through a FIFO drain comes out unbalanced, and a
    balanced drain over starved slices has nothing to be fair about.
  * **Corpus B runs last each cycle (S2-C/D).** Matches Corpus A finished are
    promoted (`corpus = 'B'`, `status = 'PENDING'`) and drained in their own
    smaller batch -- a timeline is a second request per match on top of the
    summary Corpus A already paid for, so it halves throughput at the same
    rate ceiling. It never blocks Corpus A's own drain from getting its share
    of the cycle first.

Exit codes carry meaning, because a crawler that dies quietly is the failure
mode section 1.1 says is unrecoverable:

  0  never, in normal operation -- this loop does not end on its own
  2  the API key is dead (403). Loud, immediate, and non-zero so a restart
     policy and a human both notice.
  1  anything else unexpected.
"""

from __future__ import annotations

import signal
import sys
import time
from itertools import islice
from pathlib import Path
from types import FrameType

from lol_intel.config import Settings, get_settings
from lol_intel.crawler.corpus_b import process_batch as process_corpus_b_batch
from lol_intel.crawler.discovery import discover
from lol_intel.crawler.seeders import seed_band, seed_high, slice_sources
from lol_intel.crawler.worker import MAX_ATTEMPTS, run_once
from lol_intel.db import (
    PgMatchQueue,
    PgMatchStore,
    PgPlayerStore,
    PgQueueStore,
    PgTimelineStore,
    connect,
)
from lol_intel.riot.client import HttpxTransport, RiotClient, RiotKeyError
from lol_intel.riot.clock import RealClock
from lol_intel.riot.rate_limiter import (
    DualWindowLimiter,
    RateLimitWindow,
    RedisWindowStore,
)

# Players pulled from ONE slice when that slice needs topping up. Small enough
# that a crash costs seconds of work, large enough to be worth the request.
SEED_BATCH = 20

# Top a slice up when its undrained queue falls below this. Seeding is
# demand-driven rather than uniform because the slices are not equally
# productive: a Challenger plays roughly five times the ranked games of a Gold
# player, so ten players each yields ~300 HIGH matches against ~60 LOW ones.
# Seeding every slice equally therefore starves LOW and MID no matter how fairly
# the queue is drained -- round-robin cannot claim from a slice that is empty.
#
# Watching depth instead means the bands that drain fastest get seeded hardest,
# which is what keeps all six slices alive. There are vastly more Gold and
# Emerald players than Challengers, so the supply is there; it just has to be
# asked for.
MIN_SLICE_DEPTH = 150

# Matches ingested per cycle, and the per-call claim size. The cap is what stops
# a deep queue starving the seeders.
#
# Corpus A and Corpus B share one budget 1:1 per cycle. Every match costs exactly
# one Corpus A request (summary) and one Corpus B request (timeline), so this is
# the only split under which full timeline coverage -- SPRINT_2_PLAN.md S3.2's
# recorded decision -- is even reachable.
#
# It was 300:100 until 2026-09-14. Measured on the live droplet that gave Corpus A
# ~3x the requests: ~50k matches/day discovered against ~18k timelines/day, 32%
# coverage and falling, backlog 168k and growing. A laning report cannot be built
# from a match with no timeline, so that split was quietly shrinking the usable
# corpus while the match count looked healthy.
WORK_BATCH = 150
CLAIM_SIZE = 50

# Disk is no longer the constraint these were once sized around: measured at
# ~92 KB/match with 66 GB free after the droplet resize (SPRINT_2_PLAN.md S3.1).
# The claim itself is newest-game-first (CLAIM_PENDING_CORPUS), so even while a
# backlog exists, the INCOMING patch gets covered before retiring ones.
CORPUS_B_WORK_BATCH = 150
CORPUS_B_CLAIM_SIZE = 25

# Breather when there is genuinely nothing to do -- the ladder is exhausted and
# the queue is empty. Rare; if it happens constantly, seeding is broken.
IDLE_SECONDS = 30

_stopping = False
HEARTBEAT = Path("/tmp/crawler-heartbeat")


def _handle_signal(signum: int, frame: FrameType | None) -> None:
    """Finish the cycle in progress, then stop.

    Dying mid-cycle is safe -- every insert is ON CONFLICT DO NOTHING and an
    unmarked queue row simply stays PENDING -- but finishing the batch keeps the
    logs honest about what was done.
    """
    global _stopping
    _stopping = True
    print(f"[crawler] signal {signum}: finishing cycle, then stopping", flush=True)


def build_client(settings: Settings) -> RiotClient:
    """Wire the client against Redis-backed counters and a real clock."""
    import redis

    limiter = DualWindowLimiter(
        clock=RealClock(),
        store=RedisWindowStore(redis.Redis.from_url(settings.redis_url)),
        # The crawler ceiling, never Riot's true limit -- the reserved fifth is
        # what keeps Phase 3 viewer lookups from queueing behind the crawl.
        short=RateLimitWindow(
            settings.crawler_short_limit, settings.rate_short_seconds
        ),
        long=RateLimitWindow(settings.crawler_long_limit, settings.rate_long_seconds),
    )
    return RiotClient(
        api_key=settings.riot_api_key,
        limiter=limiter,
        transport=HttpxTransport(),
        clock=RealClock(),
    )



def run_forever(settings: Settings) -> int:
    regions = settings.corpus_regions
    region_map = {region.platform: region for region in regions}

    conn = connect(settings.database_url)
    players_store = PgPlayerStore(conn)
    match_queue = PgMatchQueue(conn)
    queue_store = PgQueueStore(conn)
    match_store = PgMatchStore(conn)
    timeline_store = PgTimelineStore(conn)

    client = build_client(settings)
    # One independent iterator per slice, so a starved slice can be topped up
    # without pulling players into the slices that are already deep.
    sources = slice_sources(client, regions, settings.counter_core_platforms)

    cycle = 0
    while not _stopping:
        HEARTBEAT.touch()
        cycle += 1

        # -- recover, before doing anything else (S2-A) -----------------------
        # A row that FAILED transiently (a 5xx, a malformed body) gets another
        # attempt here, up to MAX_ATTEMPTS -- Riot itself may have recovered
        # since. NOT_FOUND/BAD_REQUEST/MALFORMED/NO_REGION are permanent by
        # construction and this sweep never touches them; only FAILED rows are
        # eligible. Logged only when it did something, so a healthy crawler's
        # output stays as quiet as it was before this existed.
        recovered = queue_store.requeue_failed(MAX_ATTEMPTS)
        if recovered["requeued"] or recovered["dead"]:
            print(
                f"[crawler] requeue: {recovered['requeued']} back to PENDING, "
                f"{recovered['dead']} given up on as DEAD",
                flush=True,
            )

        # -- seed, where it is actually needed --------------------------------
        depth = queue_store.pending_by_slice()
        starved = sorted(
            key for key in sources if depth.get(key, 0) < MIN_SLICE_DEPTH
        )

        seeded = queued = 0
        for key in starved:
            if _stopping:
                break
            batch = list(islice(sources[key], SEED_BATCH))
            if not batch:
                # This slice's ladder pass is exhausted. Start another: ranks
                # move, and the players in Emerald II today are not the ones who
                # were there last week.
                platform, band = key
                print(f"[crawler] {platform}/{band} ladder exhausted, restarting it",
                      flush=True)
                sources[key] = (
                    seed_high(client, region_map[platform])
                    if band == "HIGH"
                    else seed_band(client, region_map[platform], band)
                )
                batch = list(islice(sources[key], SEED_BATCH))
            seeded += players_store.upsert_many(batch)
            queued += discover(
                client,
                region_map,
                batch,
                match_queue,
                queue_id=settings.queue_id,
                start_time_epoch=settings.reference_patch_epoch,
            )
        if starved:
            print(
                "[crawler] topped up "
                + ", ".join(f"{p}/{b}" for p, b in starved)
                + f" (depths: {', '.join(f'{p}/{b}={depth.get((p, b), 0)}' for p, b in sorted(sources))})",
                flush=True,
            )

        # -- drain -----------------------------------------------------------
        ingested = 0
        report_counts: dict[str, int] = {}
        while ingested < WORK_BATCH and not _stopping:
            started = time.monotonic()
            report = run_once(
                client,
                region_map,
                queue_store,
                match_store,
                limit=CLAIM_SIZE,
                # Discovery already filters ?queue=420 server-side, so this
                # never fires in normal operation. It is the backstop on the one
                # value that defines what the corpus is.
                expected_queue_id=settings.queue_id,
            )
            HEARTBEAT.touch()
            if report.total == 0:
                break
            ingested += report.total
            for status, count in report.counts.items():
                report_counts[status] = report_counts.get(status, 0) + count

            # Per batch, not per cycle. A full cycle is WORK_BATCH matches and
            # takes several minutes at the rate ceiling, which would leave the
            # one component that fails silently with a multi-minute blind spot
            # every time the process starts. The rate printed here is the
            # number to watch on day two.
            elapsed = max(time.monotonic() - started, 1e-6)
            print(
                f"[crawler] batch: {report.total} in {elapsed:.0f}s "
                f"({report.total * 60 / elapsed:.0f}/min) "
                f"skip={report.skip_rate():.0%} "
                + " ".join(f"{k}={v}" for k, v in sorted(report.counts.items())),
                flush=True,
            )

        summary = " ".join(f"{k}={v}" for k, v in sorted(report_counts.items()))
        print(
            f"[crawler] cycle {cycle}: seeded={seeded} queued={queued} "
            f"ingested={ingested} {summary}",
            flush=True,
        )

        # -- corpus B: promote finished Corpus A matches, then drain a batch --
        # (S2-C/D). Promotion is one UPDATE matching only newly-DONE Corpus A
        # rows (ENQUEUE_CORPUS_B flips corpus to 'B' as part of the same
        # statement, so a row is only ever picked up here once). The drain
        # mirrors Corpus A's shape exactly, at a smaller batch size -- each
        # match costs a second request here, so it halves throughput at the
        # same rate ceiling.
        promoted = queue_store.enqueue_corpus_b()
        b_done = 0
        while b_done < CORPUS_B_WORK_BATCH and not _stopping:
            done = process_corpus_b_batch(
                client, queue_store, timeline_store, region_map,
                limit=CORPUS_B_CLAIM_SIZE,
            )
            HEARTBEAT.touch()
            if done == 0:
                break
            b_done += done
        if promoted or b_done:
            print(
                f"[crawler] corpus B: promoted={promoted} done={b_done}",
                flush=True,
            )

        if not starved and ingested == 0 and not promoted and b_done == 0:
            time.sleep(IDLE_SECONDS)

    conn.close()
    return 0


def main() -> int:
    settings = get_settings()

    regions = ", ".join(f"{r.platform}->{r.route}" for r in settings.corpus_regions)
    print(f"[crawler] corpus regions: {regions}", flush=True)
    print(f"[crawler] reference patch: {settings.reference_patch}", flush=True)
    print(
        f"[crawler] rate ceiling: {settings.crawler_short_limit}/"
        f"{settings.rate_short_seconds}s, {settings.crawler_long_limit}/"
        f"{settings.rate_long_seconds}s "
        f"({settings.crawler_utilisation:.0%} of limit)",
        flush=True,
    )

    if settings.reference_patch_epoch <= 0:
        # Refusing here is the cheap failure. Starting without it would discover
        # the entire retention window, fill the queue with pre-patch matches,
        # and spend days of rate limit on rows no aggregate may ever pool.
        print(
            "[crawler] FATAL: REFERENCE_PATCH_EPOCH is unset. Set it to the "
            f"unix-seconds release time of patch {settings.reference_patch} "
            "before starting -- without it discovery has no floor and would "
            "queue the whole retention window.",
            flush=True,
        )
        return 1

    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, _handle_signal)

    try:
        return run_forever(settings)
    except RiotKeyError as exc:
        # Dev keys expire every 24h. This must be loud and non-zero: an
        # overnight stall nobody notices is exactly the unrecoverable failure.
        print(f"[crawler] FATAL: {exc}", flush=True)
        return 2


if __name__ == "__main__":
    sys.exit(main())
