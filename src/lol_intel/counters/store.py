"""Read-only Postgres implementation of the CounterStore protocol.

`counters/serve.py` reads this and nothing else; this reads the agg_*_served
views and knows nothing about ranking, trap badges or rounding. The module
exists to get four things right, and each one is a failure a live database
reports as a *wrong number* rather than as an error:

  * R13. Every row this returns already excluded non-corpus matches, because
    the materialised views filtered on m.is_corpus when they were built. This
    module must never re-derive a baseline from lane_matchup directly: a second
    copy of that predicate is a second place for it to be forgotten, and a
    viewer's own EUW games would slip into the EUW baseline carrying a band
    attribution that is a guess.

  * Patch ordering. Patch labels are not sortable as text -- '16.9' sorts after
    '16.18' -- so serving_patch() orders by match.game_start, which is real
    elapsed time, and uses the parsed numeric components only to break a tie
    deterministically. That ordering lives in the named constant
    SERVING_PATCH_ORDER_BY precisely so the bug has somewhere to be tested.

  * Writes. The store is read-only by construction. It contains no INSERT,
    UPDATE, DELETE or REFRESH, so a request can never touch patch_state or an
    aggregate; the only writer in this package is counters/refresh.py.

  * Bootstrap honesty. patch_state has never been written in production, so
    serving_patch() falls back to the patch the rollover policy would have
    promoted: the newest patch by real elapsed time carrying
    ACTIVE_PATCH_MIN_MATCHES corpus matches in every band, EUW and KR pooled.
    When no patch reaches that bar it returns None rather than serving the
    thinnest slice as though it were a full one.
"""

from __future__ import annotations

from typing import Any, Sequence

from lol_intel.counters.models import (
    ACTIVE_PATCH_MIN_MATCHES,
    BANDS,
    AgreementCounts,
    BandRow,
    ChampionRow,
    MatchupRow,
    SourceBands,
)

# The corpus platforms, in the order section 5.3 names them. Spelled out here
# rather than imported from config because migration 0005 spells the same pair
# out inside its view definitions and the two must agree; the test compares
# that migration literal against this tuple.
CORPUS_PLATFORMS: tuple[str, ...] = ("euw1", "kr")

# Section 9.1. `one_active_patch` is a partial unique index, so at most one row
# can match; the ORDER BY is not needed for correctness and is here so that a
# corrupted table cannot make the served patch depend on physical row order.
ACTIVE_PATCH = """
SELECT patch
FROM patch_state
WHERE status = 'ACTIVE'
ORDER BY promoted_at DESC NULLS LAST, patch DESC
LIMIT 1
"""

# The bootstrap ordering, as its own constant because it is the clause that is
# easiest to get quietly wrong.
#
# game_start first: it is the real ordering, and it is what makes "newest
# patch" mean the patch players are actually playing. Under a lexical ordering
# '16.9' sorts above '16.18', so a text sort would serve the older patch the
# moment the minor version crossed a digit boundary -- a mistake this project
# has already made once (see db/stores.py CLAIM_PENDING_CORPUS).
#
# The two substring casts are the deterministic tie-break. They are written as
# substring(...) rather than split_part(...)::int on purpose: substring returns
# NULL when the pattern does not match, and NULL::int is NULL, so a patch label
# that is not `digits.digits` (a preseason tag, a hotfix suffix) sorts last
# instead of raising on every request.
SERVING_PATCH_ORDER_BY = (
    "n.game_start DESC NULLS LAST, "
    "substring(n.patch from '^([0-9]+)')::int DESC NULLS LAST, "
    "substring(n.patch from '^[0-9]+[.]([0-9]+)')::int DESC NULLS LAST, "
    "n.patch DESC"
)

_PLATFORM_LITERALS = ", ".join(
    f"'{platform}'" for platform in CORPUS_PLATFORMS
)

# Section 9.1's fallback, for a patch_state that has never been written.
#
# One row per patch, kept only if every band cleared ACTIVE_PATCH_MIN_MATCHES
# with EUW and KR pooled -- the same bar the rollover policy promotes on, so
# the patch served here is the patch promotion would have selected.
SERVING_PATCH_BOOTSTRAP = f"""
WITH band_counts AS (
    SELECT patch, band, count(*) AS matches
    FROM match
    WHERE is_corpus
      AND platform IN ({_PLATFORM_LITERALS})
    GROUP BY patch, band
),
qualified AS (
    SELECT patch
    FROM band_counts
    GROUP BY patch
    HAVING count(*) = {len(BANDS)}
       AND min(matches) >= {ACTIVE_PATCH_MIN_MATCHES}
),
newest AS (
    SELECT m.patch, max(m.game_start) AS game_start
    FROM match m
    JOIN qualified q ON q.patch = m.patch
    WHERE m.is_corpus
    GROUP BY m.patch
)
SELECT n.patch
FROM newest n
ORDER BY {SERVING_PATCH_ORDER_BY}
LIMIT 1
"""

# The section 5.3 pass rate. The denominator is deliberately the verdict view,
# not the candidate list: a champion with no verdict never sat the test, and
# counting it would report the crawl's progress as if it were the regions
# disagreeing.
AGREEMENT_COUNTS = """
SELECT count(*)                         AS compared,
       count(*) FILTER (WHERE poolable) AS poolable
FROM agg_region_agreement
WHERE patch = %s AND role = %s
"""

# Both served views have the same shape -- source, patch, role, champion, [the
# pairing], band, n, winrate, ci95, poolable -- so the two queries differ only
# in which view they read and whether the enemy is part of the key.
CHAMPION_SERVED = """
SELECT champion_id, band, n, winrate, ci95, poolable, source
FROM agg_champion_served
WHERE patch = %s AND role = %s
"""

# The requested champion is the OPPONENT here; the rows returned are the
# candidates that lane against it. Getting this backwards returns the enemies
# of the enemy, which reads as a plausible list of champions.
MATCHUP_SERVED = """
SELECT champion_id, band, n, winrate, ci95, poolable, source
FROM agg_matchup_served
WHERE patch = %s AND role = %s AND opponent_id = %s
"""


def _served_by_champion(rows: Sequence[Any]) -> list[tuple[int, bool | None, SourceBands]]:
    """Fold one row per band into one entry per champion, keeping its basis.

    A champion is served wholly from MAJOR or wholly from EUW -- the two
    served views are disjoint by construction -- so the last source seen is
    the only source there is, and taking it rather than asserting it keeps this
    a mapping step instead of a validation one.
    """
    sources: dict[int, str] = {}
    verdicts: dict[int, bool | None] = {}
    bands: dict[int, list[BandRow]] = {}
    for champion_id, band, n, winrate, ci95, poolable, source in rows:
        bands.setdefault(champion_id, []).append(
            BandRow(
                band=band,
                n=int(n),
                win_rate=float(winrate),
                ci95=float(ci95),
            )
        )
        sources[champion_id] = source
        verdicts[champion_id] = poolable
    return [
        (
            champion_id,
            verdicts[champion_id],
            SourceBands(source=sources[champion_id], bands=tuple(rows_)),
        )
        for champion_id, rows_ in bands.items()
    ]


class PgCounterStore:
    """counters.models.CounterStore over the agg_*_served views."""

    def __init__(self, conn: Any) -> None:
        self._conn = conn

    def serving_patch(self) -> str | None:
        """Prefer a promoted patch; otherwise the newest qualifying one.

        A patch an operator has explicitly promoted is taken at face value,
        with no data check of our own -- second-guessing the promotion here
        would make the rollover policy unreachable.
        """
        with self._conn.cursor() as cur:
            cur.execute(ACTIVE_PATCH)
            promoted = cur.fetchone()
        if promoted is not None:
            return promoted[0]
        with self._conn.cursor() as cur:
            cur.execute(SERVING_PATCH_BOOTSTRAP)
            fallback = cur.fetchone()
        return None if fallback is None else fallback[0]

    def agreement_counts(self, patch: str, role: str) -> AgreementCounts:
        with self._conn.cursor() as cur:
            cur.execute(AGREEMENT_COUNTS, (patch, role))
            row = cur.fetchone()
        if row is None:
            # count(*) with no GROUP BY always returns a row, so this is
            # defensive rather than reachable; zero is the honest default
            # because there were no verdicts to count.
            return AgreementCounts(compared=0, poolable=0)
        return AgreementCounts(compared=int(row[0]), poolable=int(row[1]))

    def champion_rows(self, patch: str, role: str) -> Sequence[ChampionRow]:
        with self._conn.cursor() as cur:
            cur.execute(CHAMPION_SERVED, (patch, role))
            rows = cur.fetchall()
        return [
            ChampionRow(champion_id=champion_id, poolable=poolable, served=served)
            for champion_id, poolable, served in _served_by_champion(rows)
        ]

    def matchup_rows(
        self, patch: str, role: str, enemy_champion_id: int
    ) -> Sequence[MatchupRow]:
        with self._conn.cursor() as cur:
            cur.execute(MATCHUP_SERVED, (patch, role, enemy_champion_id))
            rows = cur.fetchall()
        return [
            MatchupRow(champion_id=champion_id, poolable=poolable, served=served)
            for champion_id, poolable, served in _served_by_champion(rows)
        ]

