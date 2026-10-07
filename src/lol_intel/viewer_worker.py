"""Dedicated durable worker for on-demand player history lookups."""

from __future__ import annotations

import signal
import sys
import time
from pathlib import Path
from types import FrameType

from lol_intel.api.__main__ import build_viewer_client
from lol_intel.config import get_settings
from lol_intel.db import connect
from lol_intel.db.stores import PgJobStore, PgRankStore, PgViewerMatchStore
from lol_intel.viewer.caches import RedisRouteCache
from lol_intel.viewer.jobs import run_lookup_job
from lol_intel.viewer.rank_poller import POLL_INTERVAL_SECONDS, poll_tracked_ranks

HEARTBEAT = Path("/tmp/viewer-worker-heartbeat")
POLL_SECONDS = 2
_stopping = False


def _handle_signal(signum: int, frame: FrameType | None) -> None:
    del frame
    global _stopping
    _stopping = True
    print(f"[viewer-worker] signal {signum}: stopping after current job", flush=True)


def main() -> int:
    import redis

    settings = get_settings()
    redis_client = redis.Redis.from_url(settings.redis_url)
    route_cache = RedisRouteCache(redis_client)
    client = build_viewer_client(settings, background=True)
    conn = connect(settings.database_url)
    jobs = PgJobStore(conn)
    matches = PgViewerMatchStore(conn)
    ranks = PgRankStore(conn)
    # First pass a minute after start, so a restart does not delay lookups.
    next_rank_poll = time.monotonic() + 60

    recovered = jobs.requeue_running()
    if recovered:
        print(f"[viewer-worker] recovered {recovered} interrupted job(s)", flush=True)

    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, _handle_signal)

    try:
        while not _stopping:
            HEARTBEAT.touch()
            if time.monotonic() >= next_rank_poll:
                next_rank_poll = time.monotonic() + POLL_INTERVAL_SECONDS
                try:
                    counts = poll_tracked_ranks(
                        client=client, rank_store=ranks, match_store=matches
                    )
                    if counts["polled"] or counts["failed"]:
                        print(f"[viewer-worker] rank poll {counts}", flush=True)
                except Exception as exc:  # noqa: BLE001 - never stop the worker
                    print(
                        f"[viewer-worker] rank poll failed: {type(exc).__name__}",
                        flush=True,
                    )
                    try:
                        conn.rollback()
                    except Exception:  # noqa: BLE001
                        pass
                HEARTBEAT.touch()
            job = jobs.claim_next()
            if job is None:
                time.sleep(POLL_SECONDS)
                continue
            print(f"[viewer-worker] running {job.job_id}", flush=True)
            run_lookup_job(
                job.job_id,
                job_store=jobs,
                client=client,
                route_cache=route_cache,
                match_store=matches,
                puuid=job.puuid,
                tag_line=job.tag_line,
                full_history=job.full_history,
                already_started=True,
            )
            HEARTBEAT.touch()
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
