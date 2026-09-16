"""Refresh the Phase 5 materialised aggregates.

This is the only writer in the counters package, which is why it is its own
module: counters/store.py is read-only by construction, and a request path that
could reach a REFRESH is a request path that can stall for minutes behind one.

Two properties matter and both are easy to lose:

  * CONCURRENTLY is illegal inside a transaction block, and it is also the only
    refresh that does not lock readers out. So the connection is switched to
    autocommit for the duration; left alone, every refresh would fail with
    `cannot be executed from a function or multi-command string` the first
    time it ran in anger.

  * The refresh must not stack. A slow rebuild overlapping the next tick would
    build the same view twice, and the second REFRESH would sit waiting on the
    first while holding a connection. A session-level advisory lock makes the
    second run a no-op that reports itself as skipped, so the scheduler stays
    green without queueing work nobody asked for.

A view that has never been populated cannot be refreshed CONCURRENTLY -- there
is no populated copy to diff against. Migration 0005 creates both views WITH
DATA, so the branch below is not on the happy path; it exists because a view
rebuilt by hand, or one created WITH NO DATA by a future migration, would
otherwise fail here with a confusing error.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

# Dependency order. The served views read agg_region_agreement, which reads
# agg_champion_band, so refreshing in this order means a reader arriving
# between the two statements sees one stale aggregate rather than an aggregate
# newer than the verdict it was gated on.
AGGREGATES: tuple[str, ...] = ("agg_champion_band", "agg_matchup_band")

# Any fixed key works as long as it is stable across runs and hosts; this one
# is the ASCII of "COUNTERS" as a 64-bit integer, which makes it greppable in
# pg_locks when the lock is held and someone is asking why.
ADVISORY_LOCK_KEY = 0x434F554E54455253

_POPULATED = """
SELECT relispopulated
FROM pg_class
WHERE relname = %s AND relkind = 'm'
"""


@dataclass(frozen=True, slots=True)
class ViewRefresh:
    """One view, and whether it was rebuilt without blocking readers."""

    view: str
    concurrent: bool


@dataclass(frozen=True, slots=True)
class RefreshResult:
    """What a run did, in a shape a scheduler can inspect.

    `skipped` is not an error: it means another run held the advisory lock and
    this one correctly did nothing, which is why the caller exits zero. `views`
    is empty in that case.
    """

    skipped: bool
    views: tuple[ViewRefresh, ...]


def _is_populated(conn: Any, view: str) -> bool:
    with conn.cursor() as cur:
        cur.execute(_POPULATED, (view,))
        row = cur.fetchone()
    return bool(row and row[0])


def refresh_aggregates(conn: Any) -> RefreshResult:
    """Refresh every aggregate, or report that another run beat this one.

    `conn` must be dedicated to this call: the advisory lock is session-level
    and autocommit is left on afterwards.
    """
    conn.autocommit = True

    with conn.cursor() as cur:
        cur.execute("SELECT pg_try_advisory_lock(%s)", (ADVISORY_LOCK_KEY,))
        acquired = cur.fetchone()
    if not acquired or not acquired[0]:
        return RefreshResult(skipped=True, views=())

    try:
        refreshed: list[ViewRefresh] = []
        for view in AGGREGATES:
            concurrent = _is_populated(conn, view)
            if concurrent:
                statement = f"REFRESH MATERIALIZED VIEW CONCURRENTLY {view}"
            else:
                statement = f"REFRESH MATERIALIZED VIEW {view} WITH DATA"
            with conn.cursor() as cur:
                cur.execute(statement)
            refreshed.append(ViewRefresh(view=view, concurrent=concurrent))
        return RefreshResult(skipped=False, views=tuple(refreshed))
    finally:
        # Session-level, so it survives statement boundaries but not a crash;
        # releasing it here rather than at connection close keeps a pooled
        # connection from holding the refresh lock for the rest of its life.
        with conn.cursor() as cur:
            cur.execute("SELECT pg_advisory_unlock(%s)", (ADVISORY_LOCK_KEY,))

