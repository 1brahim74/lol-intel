"""Frequent refresh of the Phase 5 counter materialised views.

Two properties this module exists to guarantee, both of which are cheap to
forget and expensive to discover at 04:00:

  * **Two refreshes cannot overlap.** REFRESH ... CONCURRENTLY takes a SHARE
    UPDATE EXCLUSIVE-style lock and is safe to read through, but two concurrent
    refreshes of the same view still fight, and a five-minute cron that overlaps a
    manual run should not do that. A session-level advisory lock makes the
    second caller a no-op instead of a queue.

  * **CONCURRENTLY is only used when it is legal.** Postgres rejects
    `REFRESH MATERIALIZED VIEW CONCURRENTLY` on a view that has never been
    populated. Migration 0005 creates both views WITH DATA, so the first
    deployment is already in the legal state; the `relispopulated` check here
    is what keeps that true if anyone ever rebuilds a view WITHOUT DATA.

The order matters: `agg_champion_band` feeds the agreement view that gates
pooling, so it is refreshed before `agg_matchup_band` for the same reason the
plain views were created after both.

CONCURRENTLY cannot run inside a transaction block, so this function requires
an autocommit connection and sets it if the caller's connection is not already
there. The advisory lock is session-scoped, not transaction-scoped, so it
survives that mode change and is released explicitly in a `finally`.
"""

from __future__ import annotations

from typing import Any, Sequence

# Any fixed bigint will do; what matters is that it is *this* feature's key and
# cannot collide with a lock the crawler takes.
REFRESH_LOCK_KEY: int = int.from_bytes(b"counters", "big")

# Refreshed in dependency order. The plain views (agg_region_agreement,
# agg_*_pooled, agg_*_served, agg_serving_patch) read these and are always
# current, so they need no refresh of their own.
MATERIALIZED_VIEWS: Sequence[str] = (
    "agg_champion_band",
    "agg_matchup_band",
    # Counts only, and nothing reads it but the response builder, so unlike the
    # two above its position in this order is free.
    "agg_matchup_sample",
    "agg_counter_window_champion_band",
    "agg_counter_window_matchup_band",
    "agg_counter_window_matchup_sample",
)

# Measured on the live corpus 2026-09-18: the six views above refresh in ~20s
# together, while the item timeline alone takes ~45s -- it reads item_event
# (17.6M rows) rather than the 1.5M-row lane_matchup. Riding the five-minute
# cadence would make every win-rate refresh pay that, for medians that move on
# the scale of a patch rather than a minute. So it gets its own list and its own
# cron, and `include_slow` is opt-in rather than the default.
SLOW_MATERIALIZED_VIEWS: Sequence[str] = ("agg_matchup_item_timeline",)

SQL_TRY_LOCK = "SELECT pg_try_advisory_lock(%s)"
SQL_UNLOCK = "SELECT pg_advisory_unlock(%s)"
SQL_RECORD_REFRESH = """
UPDATE counter_refresh_state
SET refreshed_at = clock_timestamp()
WHERE singleton
"""
SQL_IS_POPULATED = """
SELECT c.relispopulated
FROM pg_class c
WHERE c.oid = to_regclass(%s::text)
"""


def _is_populated(conn: Any, view: str) -> bool:
    with conn.cursor() as cur:
        cur.execute(SQL_IS_POPULATED, (view,))
        row = cur.fetchone()
    if row is None:
        raise RuntimeError(
            f"materialized view {view!r} does not exist; run alembic upgrade head"
        )
    return bool(row[0])


def refresh_counters(conn: Any, *, include_slow: bool = False) -> dict[str, Any]:
    """Refresh the counter views, or decline if another refresh is running.

    Returns a summary dict rather than raising on contention: a cron job that
    overlapped a manual run is not a failure, and a non-zero exit there would
    train whoever reads the logs to ignore them.
    """
    # psycopg raises if autocommit is switched while a transaction is open, so
    # only touch it when there is something to change.
    if not getattr(conn, "autocommit", True):
        conn.autocommit = True

    with conn.cursor() as cur:
        cur.execute(SQL_TRY_LOCK, (REFRESH_LOCK_KEY,))
        row = cur.fetchone()
    if row is None or not row[0]:
        return {
            "skipped": True,
            "reason": "another refresh already holds the advisory lock",
            "refreshed": [],
        }

    refreshed: list[dict[str, Any]] = []
    try:
        views = tuple(MATERIALIZED_VIEWS)
        if include_slow:
            views += tuple(SLOW_MATERIALIZED_VIEWS)
        for view in views:
            concurrently = _is_populated(conn, view)
            statement = "REFRESH MATERIALIZED VIEW "
            if concurrently:
                statement += "CONCURRENTLY "
            statement += view
            with conn.cursor() as cur:
                cur.execute(statement)
            refreshed.append({"view": view, "concurrently": concurrently})
        # Only a fully completed pass earns a timestamp. A partial refresh must
        # leave the previous time visible rather than claim fresh data.
        with conn.cursor() as cur:
            cur.execute(SQL_RECORD_REFRESH)
    finally:
        # Released even when a refresh raised: a lock leaked here would make
        # every later night's run silently skip, which looks exactly like "the
        # data never changed" from the outside.
        with conn.cursor() as cur:
            cur.execute(SQL_UNLOCK, (REFRESH_LOCK_KEY,))

    return {"skipped": False, "reason": None, "refreshed": refreshed}
