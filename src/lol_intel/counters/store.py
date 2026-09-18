"""Postgres reads for the Phase 5 counter aggregates.

This half of Phase 5 only reads. Every policy decision -- how rows are ranked,
when a trap badge is warranted, how the pass rate is rounded -- lives in
serve.py; every *sampling* decision lives in the views (see migration 0005).
The split is deliberate: the policies here are the sentences a viewer can check
against a table of hand-written numbers, and the views are the ones a database
has to confirm.

Two filters are applied in SQL and only in SQL, because they are the two that
fail silently when a caller forgets them:

  * `m.is_corpus` -- viewer matches carry a fabricated band (their platform is
    plausible, their band is not) and must never enter a baseline (R13).
  * `HAVING count(*) >= 150` per band -- section 5.2's floor. Nothing here
    re-checks it in Python and nothing here is allowed to relax it.

The queries are module-level constants rather than inline strings so that the
offline tests can assert invariants on the SQL that a live database would take
from us: that the corpus filter is present, that the agreement test is the
documented proportion-difference test, and that the serving patch is ordered by
`max(game_start)` and not by patch text.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Iterable, Sequence

from lol_intel.counters.models import (
    BANDS,
    AgreementCounts,
    BandRow,
    ChampionRow,
    MatchupRow,
    BuildExemplar,
    BuildPurchase,
    ItemTimelineRow,
    MatchupSampleRow,
    SourceBands,
)

# The two corpus regions section 5.3 compares. Duplicated from the migration's
# own constant on purpose: the views decide the basis, and this tuple exists to
# document which rows that basis is built from. It is never used to decide a
# second time. Migration 0006 scopes `agg_region_agreement` to exactly these two
# before it counts platforms, so a third corpus platform cannot change (or
# erase) a verdict.
CORPUS_REGIONS: tuple[str, ...] = ("euw1", "kr")


# ------------------------------------------------------------------ queries --
# The serving patch, as decided by the view. `agg_serving_patch` prefers
# patch_state.status = 'ACTIVE' and otherwise falls back to the newest patch by
# max(match.game_start) that clears 25k corpus matches in every band. The
# ordering has to live in the view rather than here: patch strings are not
# sortable as text ('16.9' > '16.18'), and a lexical ORDER BY would quietly
# serve a patch several minor versions stale.
SQL_SERVING_PATCH = """
SELECT patch
FROM agg_counter_window_serving_patch
"""

SQL_LAST_REFRESH_AT = """
SELECT refreshed_at
FROM counter_refresh_state
WHERE singleton
"""

# Section 5.3's pass rate: the share of *compared* champions that cleared the
# pooling test. Champions with no verdict are not in agg_region_agreement at
# all, so they neither help nor hurt the rate -- they never sat the test.
SQL_AGREEMENT_COUNTS = """
SELECT
    count(*)::int AS compared_champions,
    count(*) FILTER (WHERE poolable)::int AS poolable_champions
FROM agg_counter_window_region_agreement
WHERE patch = %s AND role = %s
"""

# `band::text` so the enum arrives as a plain string. Row order here is for a
# stable result set only -- ranking is the policy layer's job.
SQL_CHAMPION_ROWS = """
SELECT champion_id, source, poolable, band::text, n, winrate, ci95
FROM agg_counter_window_champion_served
WHERE patch = %s AND role = %s
ORDER BY champion_id, band
"""

# Shortcut choices are popularity, not a recommendation. The selected band's
# served rows already represent the EUW/KR pooling policy, and `n` is its game
# count, so this is the exact lane-and-elo question the shortcut labels make.
SQL_POPULAR_CHAMPION_IDS = """
SELECT champion_id
FROM agg_counter_window_champion_served
WHERE patch = %s AND role = %s AND band = %s
ORDER BY n DESC, champion_id ASC
LIMIT %s
"""

# The pair rows, restricted to one enemy. Kept a separate query rather than a
# join onto the champion rows: the two have different sample gates, and a
# champion with no pair data still belongs in the response with matchup = null.
# The predicate is (patch, role, opponent_id); migration 0006 adds
# `idx_agg_matchup_band_patch_role_opponent` leading with exactly those columns,
# because the materialised view's unique index leads with platform and could not
# serve this lookup.
SQL_MATCHUP_ROWS = """
SELECT champion_id, source, poolable, band::text, n, winrate, ci95
FROM agg_counter_window_matchup_served
WHERE patch = %s AND role = %s AND opponent_id = %s
ORDER BY champion_id, band
"""

# The same pair, counted rather than rated, and WITHOUT the floor: this reads
# `agg_matchup_sample` (migration 0007), which keeps the buckets section 5.2
# rejects. It is what lets the page say how short a withheld pair is instead of
# only that it is withheld. No win rate is selected because none exists in that
# view -- a rate below the floor is noise, and the column's absence is the
# guarantee that nothing downstream can serve one.
SQL_MATCHUP_SAMPLE_ROWS = """
SELECT champion_id, platform, band::text, n
FROM agg_counter_window_matchup_sample
WHERE patch = %s AND role = %s AND opponent_id = %s
ORDER BY champion_id, platform, band
"""

# Which enemies have at least one pair that cleared the floor in all three
# bands. `agg_matchup_served` already enforces exactly that (its
# `bands_on_basis = 3`), so readiness is simply "appears there"; re-deriving the
# rule here would be a second place for it to drift.
SQL_PAIR_READY_OPPONENT_IDS = """
SELECT DISTINCT opponent_id
FROM agg_counter_window_matchup_served
WHERE patch = %s AND role = %s
ORDER BY opponent_id
"""

# One pair's item purchase timings (migration 0013). Ordered by median timing
# because that is the order a build path is read in; the policy layer sorts
# again, so this ORDER BY only makes the result set stable.
SQL_ITEM_TIMELINE_ROWS = """
SELECT item_id, games, median_ms, p25_ms, p75_ms
FROM agg_matchup_item_timeline
WHERE patch = %s AND role = %s AND champion_id = %s AND opponent_id = %s
ORDER BY median_ms, games DESC, item_id
"""

# The timeline's denominator: one pair's games in one band, summed across that
# band's platforms. Read from the same window sample view the counters page
# uses, so a pick rate is a share of exactly the games behind the win rates
# rather than of some other slice that happens to be larger.
# The one game whose build the page shows. Scope comes from
# `counter_patch_window` for the High band, the same policy the aggregates use,
# so the exemplar is drawn from exactly the slice the win rates describe.
#
# The ORDER BY is the whole decision: tier first, because a Challenger's build
# is the one worth copying, then LP, then a win over a loss, then the most
# recent game. `player.tier` is the rank from the ladder seed rather than at
# game time, and about half of High rows have no player row at all -- those sort
# last (rank 0) instead of being dropped, so a pair with games always has a
# build to show.
SQL_BEST_HIGH_BUILD = """
SELECT lm.match_id, lm.participant_id, p.tier, lm.platform, lm.win,
       m.game_duration_s, m.game_start
FROM counter_patch_window w
JOIN lane_matchup lm
  ON lm.patch = ANY(w.member_patches)
 AND lm.platform = ANY(w.platforms)
 AND lm.band = 'HIGH'
JOIN match m ON m.match_id = lm.match_id AND m.is_corpus
LEFT JOIN player p ON p.puuid = lm.puuid
WHERE w.band = 'HIGH' AND w.patch = %s
  AND lm.role = %s AND lm.champion_id = %s AND lm.opponent_id = %s
ORDER BY
    CASE p.tier
        WHEN 'CHALLENGER' THEN 3
        WHEN 'GRANDMASTER' THEN 2
        WHEN 'MASTER' THEN 1
        ELSE 0
    END DESC,
    p.league_points DESC NULLS LAST,
    lm.win DESC,
    m.game_start DESC,
    lm.match_id
LIMIT 1
"""

# That player's purchases in that game, in the order they happened. The
# item_event primary key leads with (match_id, participant_id), so this is an
# index-only walk of a few dozen rows.
SQL_BUILD_PURCHASES = """
SELECT item_id, ts_ms
FROM item_event
WHERE match_id = %s AND participant_id = %s
ORDER BY ts_ms, item_id
"""

SQL_PAIR_BAND_GAMES = """
SELECT coalesce(sum(n), 0)::bigint
FROM agg_counter_window_matchup_sample
WHERE patch = %s AND role = %s AND champion_id = %s AND opponent_id = %s
  AND band::text = %s
"""


def patch_sort_key(patch: str) -> tuple[int, int]:
    """Numeric components of a patch label, for tie-breaks only.

    Mirrors the `major DESC, minor DESC` tail of `agg_serving_patch`'s ORDER
    BY, and exists so that ordering rule is testable without a database. It is
    never the primary key: '16.9' beats '16.18' under any comparison of these
    components alone only because both patches are from the same family, and
    two patches that share a release window are ordered by real elapsed time
    (`max(game_start)`) before this function is consulted at all.
    """
    parts = patch.split(".")

    def component(index: int) -> int:
        if index >= len(parts):
            return 0
        digits = "".join(char for char in parts[index] if char.isdigit())
        return int(digits) if digits else 0

    return (component(0), component(1))


def _group_served_rows(
    rows: Iterable[Sequence[Any]],
) -> dict[int, tuple[bool | None, SourceBands]]:
    """Fold (champion, band) rows into one SourceBands per champion.

    A band the database has nothing for is simply absent. It is never filled in
    with a zero: "no games recorded" and "zero wins" are different statements,
    and a synthesised zero would make the second one out of the first.
    """
    bands_by_champion: dict[int, list[BandRow]] = {}
    basis_by_champion: dict[int, tuple[str, bool | None]] = {}
    for champion_id, source, poolable, band, n, winrate, ci95 in rows:
        key = int(champion_id)
        bands_by_champion.setdefault(key, []).append(
            BandRow(
                band=str(band),
                n=int(n),
                win_rate=float(winrate),
                ci95=float(ci95),
            )
        )
        basis_by_champion[key] = (
            str(source),
            None if poolable is None else bool(poolable),
        )

    grouped: dict[int, tuple[bool | None, SourceBands]] = {}
    for key, bands in bands_by_champion.items():
        ordered = tuple(sorted(bands, key=lambda row: BANDS.index(row.band)))
        source, poolable = basis_by_champion[key]
        grouped[key] = (poolable, SourceBands(source=source, bands=ordered))
    return grouped


class PgCounterStore:
    """models.CounterStore backed by Postgres.

    Read-only by construction: this class holds SELECT statements and nothing
    else. It never writes to `patch_state` -- promotion is the rollover
    policy's job (section 9.1), and an endpoint that promoted a patch as a side
    effect of a page view would make the served patch depend on who happened to
    load the site.
    """

    def __init__(self, conn: Any) -> None:
        self._conn = conn

    # ------------------------------------------------------------- reading --
    def serving_patch(self) -> str | None:
        with self._conn.cursor() as cur:
            cur.execute(SQL_SERVING_PATCH)
            row = cur.fetchone()
        self._conn.commit()
        return None if row is None else str(row[0])

    def last_refresh_at(self) -> datetime | None:
        with self._conn.cursor() as cur:
            cur.execute(SQL_LAST_REFRESH_AT)
            row = cur.fetchone()
        self._conn.commit()
        return None if row is None or row[0] is None else row[0]

    def agreement_counts(self, patch: str, role: str) -> AgreementCounts:
        with self._conn.cursor() as cur:
            cur.execute(SQL_AGREEMENT_COUNTS, (patch, role))
            row = cur.fetchone()
        self._conn.commit()
        if row is None:
            return AgreementCounts(compared=0, poolable=0)
        return AgreementCounts(
            compared=int(row[0] or 0), poolable=int(row[1] or 0)
        )

    def champion_rows(self, patch: str, role: str) -> Sequence[ChampionRow]:
        grouped = self._group(SQL_CHAMPION_ROWS, (patch, role))
        return [
            ChampionRow(champion_id=champion_id, poolable=poolable, served=served)
            for champion_id, (poolable, served) in grouped.items()
        ]

    def popular_champion_ids(
        self, patch: str, role: str, band: str, limit: int
    ) -> Sequence[int]:
        with self._conn.cursor() as cur:
            cur.execute(SQL_POPULAR_CHAMPION_IDS, (patch, role, band, limit))
            rows = cur.fetchall()
        self._conn.commit()
        return [int(row[0]) for row in rows]

    def matchup_rows(
        self, patch: str, role: str, enemy_champion_id: int
    ) -> Sequence[MatchupRow]:
        grouped = self._group(
            SQL_MATCHUP_ROWS, (patch, role, enemy_champion_id)
        )
        return [
            MatchupRow(champion_id=champion_id, poolable=poolable, served=served)
            for champion_id, (poolable, served) in grouped.items()
        ]

    def matchup_sample_rows(
        self, patch: str, role: str, enemy_champion_id: int
    ) -> Sequence[MatchupSampleRow]:
        with self._conn.cursor() as cur:
            cur.execute(
                SQL_MATCHUP_SAMPLE_ROWS, (patch, role, enemy_champion_id)
            )
            rows = cur.fetchall()
        self._conn.commit()
        return [
            MatchupSampleRow(
                champion_id=int(champion_id),
                platform=str(platform),
                band=str(band),
                n=int(n),
            )
            for champion_id, platform, band, n in rows
        ]

    def pair_ready_opponent_ids(self, patch: str, role: str) -> Sequence[int]:
        with self._conn.cursor() as cur:
            cur.execute(SQL_PAIR_READY_OPPONENT_IDS, (patch, role))
            rows = cur.fetchall()
        self._conn.commit()
        return [int(row[0]) for row in rows]

    def item_timeline_rows(
        self, patch: str, role: str, champion_id: int, opponent_id: int
    ) -> Sequence[ItemTimelineRow]:
        with self._conn.cursor() as cur:
            cur.execute(
                SQL_ITEM_TIMELINE_ROWS, (patch, role, champion_id, opponent_id)
            )
            rows = cur.fetchall()
        self._conn.commit()
        return [
            ItemTimelineRow(
                item_id=int(item_id),
                games=int(games),
                median_ms=int(median_ms),
                p25_ms=int(p25_ms),
                p75_ms=int(p75_ms),
            )
            for item_id, games, median_ms, p25_ms, p75_ms in rows
        ]

    def pair_band_games(
        self, patch: str, role: str, champion_id: int, opponent_id: int, band: str
    ) -> int:
        with self._conn.cursor() as cur:
            cur.execute(
                SQL_PAIR_BAND_GAMES,
                (patch, role, champion_id, opponent_id, band),
            )
            row = cur.fetchone()
        self._conn.commit()
        return 0 if row is None else int(row[0] or 0)

    def best_high_build(
        self, patch: str, role: str, champion_id: int, opponent_id: int
    ) -> BuildExemplar | None:
        with self._conn.cursor() as cur:
            cur.execute(
                SQL_BEST_HIGH_BUILD, (patch, role, champion_id, opponent_id)
            )
            row = cur.fetchone()
        self._conn.commit()
        if row is None:
            return None
        match_id, participant_id, tier, platform, win, duration, start = row
        return BuildExemplar(
            match_id=str(match_id),
            participant_id=int(participant_id),
            tier=None if tier is None else str(tier),
            platform=str(platform),
            win=bool(win),
            game_duration_s=int(duration),
            game_start=start,
        )

    def build_purchases(
        self, match_id: str, participant_id: int
    ) -> Sequence[BuildPurchase]:
        with self._conn.cursor() as cur:
            cur.execute(SQL_BUILD_PURCHASES, (match_id, participant_id))
            rows = cur.fetchall()
        self._conn.commit()
        return [
            BuildPurchase(item_id=int(item_id), ts_ms=int(ts_ms))
            for item_id, ts_ms in rows
        ]

    # ------------------------------------------------------------ internals --
    def _group(
        self, sql: str, params: tuple[Any, ...]
    ) -> dict[int, tuple[bool | None, SourceBands]]:
        with self._conn.cursor() as cur:
            cur.execute(sql, params)
            rows = cur.fetchall()
        self._conn.commit()
        return _group_served_rows(rows)
