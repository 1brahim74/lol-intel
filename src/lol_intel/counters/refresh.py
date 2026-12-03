"""Frequent refresh of the Phase 5 counter materialised views.

Two properties this module exists to guarantee, both of which are cheap to
forget and expensive to discover at 04:00:

  * **Two refreshes cannot overlap.** REFRESH ... CONCURRENTLY takes a SHARE
    UPDATE EXCLUSIVE-style lock and is safe to read through, but two concurrent
    refreshes of the same view still fight, and a frequent cron that overlaps a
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
    # The jungle tier list's counts; nothing else depends on it.
    "agg_jungle_champion_band",
    # The bot-lane duo counts; nothing else depends on it either.
    "agg_bot_duo",
    # Jungler-vs-jungler counts for the jungle champion pages.
    "agg_jungle_matchup",
    # Support-vs-support counts for the support champion pages.
    "agg_support_matchup",
)

# Nothing is on a slower cadence any more: the item purchase view this list was
# created for (0013) is dropped in 0014, because builds are now clustered per
# request from the live tables instead of read from a 45-second aggregate.
SLOW_MATERIALIZED_VIEWS: Sequence[str] = ()

SQL_TRY_LOCK = "SELECT pg_try_advisory_lock(%s)"
SQL_UNLOCK = "SELECT pg_advisory_unlock(%s)"
SESSION_SETTINGS: Sequence[str] = (
    # Production has millions of rows.  PostgreSQL's 4 MB defaults make the
    # aggregate hash/sort spill repeatedly to the Lightsail disk, precisely
    # when a cold cache or backup already has that disk busy.  These settings
    # apply only to this one refresh connection; API and crawler sessions keep
    # their conservative defaults.  Two parallel workers plus the leader stay
    # comfortably below the 4 GB instance's memory ceiling.
    "SET work_mem = '64MB'",
    "SET maintenance_work_mem = '64MB'",
)
SQL_RECORD_REFRESH = """
UPDATE counter_refresh_state
SET refreshed_at = clock_timestamp()
WHERE singleton
"""
SQL_UPSERT_PATCH_STATE = """
INSERT INTO counter_patch_state (singleton, serving_patch, previous_patch, computed_at)
VALUES (TRUE, %s, %s, clock_timestamp())
ON CONFLICT (singleton) DO UPDATE
SET serving_patch = EXCLUDED.serving_patch,
    previous_patch = EXCLUDED.previous_patch,
    computed_at = EXCLUDED.computed_at
"""
SQL_PUBLISHED_IS_FRESH = """
SELECT 1 FROM counter_published
WHERE patch = %s AND computed_at > now() - INTERVAL '6 hours'
LIMIT 1
"""
SQL_DELETE_PUBLISHED = "DELETE FROM counter_published"
SQL_INSERT_PUBLISHED = """
INSERT INTO counter_published (role, champion_id, patch, published)
VALUES (%s, %s, %s, %s)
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


def record_patch_state(conn: Any) -> None:
    """Store which patch is serving and which preceded it.

    Both answers scan the whole match table, which is far too slow to repeat on
    every request. They only move when a patch matures, so this pass computes
    them once and readers look them up (see PgCounterStore.serving_patch).
    """
    # Imported here: the store module imports this package's models, and the
    # refresh script should not pull the whole store in just to name two queries.
    from lol_intel.counters.store import (
        SQL_PREVIOUS_SERVING_PATCH,
        SQL_SERVING_PATCH,
    )

    with conn.cursor() as cur:
        cur.execute(SQL_SERVING_PATCH)
        row = cur.fetchone()
    serving = None if row is None else str(row[0])
    previous = None
    if serving is not None:
        with conn.cursor() as cur:
            cur.execute(SQL_PREVIOUS_SERVING_PATCH, (serving, serving, serving))
            row = cur.fetchone()
        previous = None if row is None else str(row[0])
    with conn.cursor() as cur:
        cur.execute(SQL_UPSERT_PATCH_STATE, (serving, previous))


def record_published_counters(conn: Any, store: Any = None, *, force: bool = False) -> int:
    """Store, per enemy champion and lane, whether its counters page lists a pick.

    Runs only when the serving patch changed or the stored answer is over six
    hours old, because it builds every enemy's page (about 0.7 s each). Returns
    the number of rows written, 0 when nothing needed doing.
    """
    from lol_intel.counters.roster import CHAMPION_IDS
    from lol_intel.counters.serve import (
        build_counters_response,
        published_recommendation_count,
    )
    from lol_intel.counters.store import PgCounterStore

    store = store or PgCounterStore(conn)
    patch = store.serving_patch()
    if patch is None:
        return 0
    if not force:
        with conn.cursor() as cur:
            cur.execute(SQL_PUBLISHED_IS_FRESH, (patch,))
            if cur.fetchone() is not None:
                return 0
    rows = []
    for role in ("TOP", "MIDDLE"):
        enemies = {
            *store.popular_champion_ids(patch, role, "HIGH", 6),
            *store.pair_ready_opponent_ids(patch, role),
        } & CHAMPION_IDS
        for champion_id in sorted(enemies):
            body = build_counters_response(
                store, role=role, band="LOW", enemy_champion_id=champion_id, patch=patch
            )
            rows.append(
                (role, champion_id, patch, published_recommendation_count(body["counters"]) > 0)
            )
    if not rows:
        return 0
    # One transaction, so a reader never sees the table half rewritten.
    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute(SQL_DELETE_PUBLISHED)
            cur.executemany(SQL_INSERT_PUBLISHED, rows)
    return len(rows)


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
        with conn.cursor() as cur:
            for statement in SESSION_SETTINGS:
                cur.execute(statement)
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
        record_patch_state(conn)
        try:
            record_published_counters(conn)
        except Exception as exc:  # noqa: BLE001 - secondary; never fail the refresh
            print(f"published-counters step skipped: {type(exc).__name__}")
        # Only a fully completed pass earns a timestamp. A partial refresh must
        # leave the previous time visible rather than claim fresh data.
        with conn.cursor() as cur:
            cur.execute(SQL_RECORD_REFRESH)
        # After the timestamp, so stored answers carry this refresh's time.
        try:
            from lol_intel.counters.precompute import record_precomputed_responses

            written = record_precomputed_responses(conn)
            print(f"precomputed {written} answers")
        except Exception as exc:  # noqa: BLE001 - secondary; the API builds live instead
            print(f"precompute step skipped: {type(exc).__name__}")
    finally:
        # Released even when a refresh raised: a lock leaked here would make
        # every later night's run silently skip, which looks exactly like "the
        # data never changed" from the outside.
        with conn.cursor() as cur:
            cur.execute(SQL_UNLOCK, (REFRESH_LOCK_KEY,))

    return {"skipped": False, "reason": None, "refreshed": refreshed}
