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

from lol_intel.counters.builds import PurchaseRow
from lol_intel.counters.level_duels import LaneKillRow
from lol_intel.counters.models import (
    ACTIVE_PATCH_MIN_MATCHES,
    BANDS,
    JUNGLE,
    JUNGLE_MIN_SAMPLE,
    REGION_PLATFORMS,
    AgreementCounts,
    BandRow,
    ChampionPatchBandRow,
    ChampionRow,
    MatchupRow,
    MatchupSampleRow,
    RawMatchupSampleRow,
    RuneRow,
    SourceBands,
)
from lol_intel.counters.stats import ci95, win_rate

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

# Written by the refresh job (counters/refresh.py::record_patch_state).
SQL_STORED_SERVING_PATCH = """
SELECT serving_patch
FROM counter_patch_state
WHERE singleton AND serving_patch IS NOT NULL
"""

SQL_STORED_PREVIOUS_PATCH = """
SELECT previous_patch
FROM counter_patch_state
WHERE singleton AND serving_patch = %s
"""

SQL_PUBLISHED_COUNTERS = """
SELECT champion_id, published
FROM counter_published
WHERE role = %s AND patch = %s
ORDER BY champion_id
"""

SQL_PRECOMPUTED_RESPONSE = """
SELECT body FROM precomputed_response
WHERE key = %s AND computed_at > now() - make_interval(hours => %s)
"""

SQL_LAST_REFRESH_AT = """
SELECT refreshed_at
FROM counter_refresh_state
WHERE singleton
"""

# "Mature" for a second, older patch, mirroring agg_serving_patch's own data-
# driven fallback rule (migration 0005): 25,000 corpus matches
# in every band, EUW and KR only. Real version order, not lexical, for the same
# reason that view's comment gives ('16.9' sorts after '16.18' as text) -- the
# regexp pulls the leading digits of each dot-separated part so ('16', '18')
# compares as (16, 18), not as strings.
#
# `%s` appears three times on purpose: once to parse the given patch's own
# version, once more for the same reason, and once to exclude it from
# consideration. Unlike `agg_serving_patch`, there is no `patch_state`
# override branch -- "previous" is never something an operator needs to
# force, only something the data says.
SQL_PREVIOUS_SERVING_PATCH = f"""
WITH current_version AS (
    SELECT
        COALESCE(NULLIF(regexp_replace(split_part(%s, '.', 1), '[^0-9]', '', 'g'), ''), '0')::int AS major,
        COALESCE(NULLIF(regexp_replace(split_part(%s, '.', 2), '[^0-9]', '', 'g'), ''), '0')::int AS minor
),
qualifying AS (
    SELECT
        m.patch,
        max(m.game_start) AS last_game_start,
        COALESCE(NULLIF(regexp_replace(split_part(m.patch, '.', 1), '[^0-9]', '', 'g'), ''), '0')::int AS major,
        COALESCE(NULLIF(regexp_replace(split_part(m.patch, '.', 2), '[^0-9]', '', 'g'), ''), '0')::int AS minor
    FROM match m
    WHERE m.is_corpus
      AND m.platform IN ('euw1', 'kr')
      AND m.patch <> %s
    GROUP BY m.patch
    HAVING count(*) FILTER (WHERE m.band = 'LOW')  >= 25000
       AND count(*) FILTER (WHERE m.band = 'MID')  >= 25000
       AND count(*) FILTER (WHERE m.band = 'HIGH') >= 25000
)
SELECT q.patch
FROM qualifying q, current_version c
WHERE (q.major, q.minor) < (c.major, c.minor)
ORDER BY q.last_game_start DESC NULLS LAST, q.major DESC, q.minor DESC, q.patch DESC
LIMIT 1
"""

# One band, every champion who cleared it, on the same served basis
# `SQL_CHAMPION_ROWS` uses -- see migration 0015 for why this reads a
# different view than that query does.
SQL_CHAMPION_BAND_ROWS = """
SELECT champion_id, source, poolable, n, wins, winrate, ci95
FROM agg_champion_served_band
WHERE patch = %s AND role = %s AND band = %s
ORDER BY champion_id
"""

# The tier list's per-server read (contract 4.2, region != "ALL"): one
# platform's own rows, unpooled. There is no agreement test for a single
# region, so `poolable` has no meaning here -- the caller sets `source` to the
# region name and `poolable` to None itself rather than this query inventing a
# verdict that was never computed.
SQL_CHAMPION_BAND_ROWS_BY_PLATFORM = """
SELECT champion_id, n, wins, winrate, ci95
FROM agg_champion_band
WHERE platform = %s AND patch = %s AND role = %s AND band = %s
ORDER BY champion_id
"""

# The tier list's "All ranks" read (contract 4.2, band="ALL"): every band's
# games and wins for a champion, summed. `source` and `poolable` do not vary
# by band for a given (patch, role, champion) -- section 5.3's agreement
# verdict already requires all three bands to agree before it returns True or
# False at all (migration 0005's agg_region_agreement) -- so any aggregate
# over the three identical values returns that one value back.
# The jungle tier list (migration 0032): one champion's games summed over the
# chosen servers and bands. With several bands, every one of them must be
# present, the same completeness rule as the lane "All ranks" read.
SQL_JUNGLE_BAND_ROWS = """
SELECT champion_id, sum(n)::bigint AS n, sum(wins)::bigint AS wins
FROM agg_jungle_champion_band
WHERE patch = %s AND platform = ANY(%s) AND band = ANY(%s)
GROUP BY champion_id
HAVING count(DISTINCT band) = %s
ORDER BY champion_id
"""

# The bot-lane duo page (migration 0033): the newest patches by version
# number, then every (ADC, support) pair summed over them.
SQL_BOT_DUO_PATCHES = """
SELECT patch FROM (SELECT DISTINCT patch FROM agg_bot_duo) p
ORDER BY string_to_array(patch, '.')::int[] DESC
LIMIT %s
"""

SQL_BOT_DUO_ROWS = """
SELECT adc_id, support_id, sum(n)::bigint AS n, sum(wins)::bigint AS wins
FROM agg_bot_duo
WHERE patch = ANY(%s)
GROUP BY adc_id, support_id
"""

# Jungle champion pages (migration 0034): newest patches, then every
# (jungler, enemy jungler) pair summed over them.
SQL_JUNGLE_MATCHUP_PATCHES = """
SELECT patch FROM (SELECT DISTINCT patch FROM agg_jungle_matchup) p
ORDER BY string_to_array(patch, '.')::int[] DESC
LIMIT %s
"""

SQL_JUNGLE_MATCHUP_ROWS = """
SELECT champion_id, enemy_champion_id, sum(n)::bigint AS n, sum(wins)::bigint AS wins
FROM agg_jungle_matchup
WHERE patch = ANY(%s)
GROUP BY champion_id, enemy_champion_id
"""

# Support champion pages (migration 0035): newest patches, then every
# (support, enemy support) pair summed over them.
SQL_SUPPORT_MATCHUP_PATCHES = """
SELECT patch FROM (SELECT DISTINCT patch FROM agg_support_matchup) p
ORDER BY string_to_array(patch, '.')::int[] DESC
LIMIT %s
"""

SQL_SUPPORT_MATCHUP_ROWS = """
SELECT champion_id, enemy_champion_id, sum(n)::bigint AS n, sum(wins)::bigint AS wins
FROM agg_support_matchup
WHERE patch = ANY(%s)
GROUP BY champion_id, enemy_champion_id
"""

SQL_CHAMPION_ALL_BANDS_ROWS = """
SELECT champion_id, max(source) AS source, bool_and(poolable) AS poolable,
       sum(n)::bigint AS n, sum(wins)::bigint AS wins
FROM agg_champion_served_band
WHERE patch = %s AND role = %s
GROUP BY champion_id
HAVING count(DISTINCT band) = 3
ORDER BY champion_id
"""

# Same "All ranks" sum, for one named server -- no source/poolable columns to
# carry, the caller sets `source` to the region name itself.
SQL_CHAMPION_ALL_BANDS_ROWS_BY_PLATFORM = """
SELECT champion_id, sum(n)::bigint AS n, sum(wins)::bigint AS wins
FROM agg_champion_band
WHERE platform = %s AND patch = %s AND role = %s
GROUP BY champion_id
HAVING count(DISTINCT band) = 3
ORDER BY champion_id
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
# Raw wins are intentionally absent from the normal counter response. This
# query supports the explicit "show match data anyway" action for one pair.
SQL_RAW_MATCHUP_SAMPLE_ROWS = """
SELECT champion_id, platform, band::text, n, wins
FROM agg_counter_window_matchup_band
WHERE patch = %s AND role = %s AND champion_id = %s AND opponent_id = %s
ORDER BY platform, band
"""


SQL_PAIR_READY_OPPONENT_IDS = """
SELECT DISTINCT opponent_id
FROM agg_counter_window_matchup_served
WHERE patch = %s AND role = %s
ORDER BY opponent_id
"""

# The timeline's denominator: one pair's games in one band, summed across that
# band's platforms. Read from the same window sample view the counters page
# uses, so a pick rate is a share of exactly the games behind the win rates
# rather than of some other slice that happens to be larger.
# Every purchase in every High game of one pair, ordered so the clustering
# layer can walk it game by game. Scope comes from `counter_patch_window` for
# the High band, the same policy the aggregates use.
#
# Measured on the live corpus: 606 rows for a 31-game pair, 7,013 for the
# busiest 339-game pair. Small enough to cluster per request, which keeps the
# builds current instead of as stale as their last refresh.
SQL_PAIR_PURCHASES = """
SELECT lm.match_id, lm.win, ie.item_id, ie.ts_ms
FROM counter_patch_window w
JOIN lane_matchup lm
  ON lm.patch = ANY(w.member_patches)
 AND lm.platform = ANY(w.platforms)
 AND lm.band = 'HIGH'
JOIN match m ON m.match_id = lm.match_id AND m.is_corpus
JOIN item_event ie
  ON ie.match_id = lm.match_id
 AND ie.participant_id = lm.participant_id
WHERE w.band = 'HIGH' AND w.patch = %s
  AND lm.role = %s AND lm.champion_id = %s AND lm.opponent_id = %s
ORDER BY lm.match_id, ie.ts_ms, ie.item_id
"""

# Every recorded lane kill between one pair, from both sides, across one
# consistent three-patch window. The MID policy row supplies exactly that
# window and the two core regions; unlike the normal counter policy, we do not
# join on its band because this chart pools every rank. Each kill lives on the
# killer's row, so reading both orientations counts each exactly once.
_PAIR_WINDOW = """
FROM counter_patch_window w
JOIN lane_matchup lm
  ON lm.patch = ANY(w.member_patches)
 AND lm.platform = ANY(w.platforms)
JOIN match m ON m.match_id = lm.match_id AND m.is_corpus
"""

SQL_PAIR_LANE_KILLS = (
    """
SELECT lm.champion_id = %(champion)s, k.killer_level, k.victim_level, k.solo
"""
    + _PAIR_WINDOW
    + """
CROSS JOIN LATERAL unnest(
    lm.lane_kill_levels, lm.lane_kill_opp_levels, lm.lane_kill_solo
) AS k(killer_level, victim_level, solo)
WHERE w.patch = %(patch)s AND w.band = 'MID' AND lm.role = %(role)s
  AND (lm.champion_id, lm.opponent_id) IN ((%(champion)s, %(opponent)s), (%(opponent)s, %(champion)s))
  AND lm.lane_kill_levels IS NOT NULL
"""
)

# Games of the pair whose timeline has been processed since lane kills were
# recorded: the population the fights above come from.
SQL_PAIR_LANE_KILL_GAMES = """
WITH scope AS (
    SELECT member_patches, platforms
    FROM counter_patch_window
    WHERE patch = %(patch)s AND band = 'MID'
)
SELECT count(m.match_id)::bigint, scope.member_patches
FROM scope
LEFT JOIN lane_matchup lm
  ON lm.patch = ANY(scope.member_patches)
 AND lm.platform = ANY(scope.platforms)
 AND lm.role = %(role)s
 AND lm.champion_id = %(champion)s
 AND lm.opponent_id = %(opponent)s
 AND lm.lane_kill_levels IS NOT NULL
LEFT JOIN match m ON m.match_id = lm.match_id AND m.is_corpus
GROUP BY scope.member_patches
"""

SQL_PAIR_BAND_GAMES = """
SELECT coalesce(sum(n), 0)::bigint
FROM agg_counter_window_matchup_sample
WHERE patch = %s AND role = %s AND champion_id = %s AND opponent_id = %s
  AND band::text = %s
"""

# One champion's High-game purchases, any opponent (contract 4.3). Identical
# to SQL_PAIR_PURCHASES minus the opponent_id scope: a champion's build is a
# fact about the champion, not about which lane opponent this game happened
# to seed.
# Summoner spells this champion took into this opponent, every rank in the same
# policy window the build uses. The two spell slots are ordered so the pair has
# one identity whichever slot Flash sat in.
SQL_PAIR_SUMMONERS = """
SELECT LEAST(lm.summoner1_id, lm.summoner2_id) AS spell_a,
       GREATEST(lm.summoner1_id, lm.summoner2_id) AS spell_b,
       count(*) AS games,
       count(*) FILTER (WHERE lm.win) AS wins
FROM counter_patch_window w
JOIN lane_matchup lm
  ON lm.patch = ANY(w.member_patches)
 AND lm.platform = ANY(w.platforms)
JOIN match m ON m.match_id = lm.match_id AND m.is_corpus
WHERE w.band = 'HIGH' AND w.patch = %s
  AND lm.role = %s AND lm.champion_id = %s AND lm.opponent_id = %s
  AND lm.summoner1_id IS NOT NULL AND lm.summoner2_id IS NOT NULL
GROUP BY 1, 2
ORDER BY games DESC
"""

SQL_CHAMPION_PURCHASES = """
SELECT lm.match_id, lm.win, ie.item_id, ie.ts_ms
FROM counter_patch_window w
JOIN lane_matchup lm
  ON lm.patch = ANY(w.member_patches)
 AND lm.platform = ANY(w.platforms)
 AND lm.band = 'HIGH'
JOIN match m ON m.match_id = lm.match_id AND m.is_corpus
JOIN item_event ie
  ON ie.match_id = lm.match_id
 AND ie.participant_id = lm.participant_id
WHERE w.band = 'HIGH' AND w.patch = %s
  AND lm.role = %s AND lm.champion_id = %s
ORDER BY lm.match_id, ie.ts_ms, ie.item_id
"""

# One row per game (not per purchase): the rune page that game's champion ran.
# Read from `lane_matchup` directly rather than `item_event` -- runes are not
# purchases, they never had an ITEM_PURCHASED event to key off of. `perk_ids`
# is the full ordered page (four primary selections, two secondary) so a build
# card can draw every rune, not only the keystone and the two tree headers.
SQL_CHAMPION_RUNES = """
SELECT lm.match_id, lm.keystone_id, lm.primary_style, lm.sub_style, lm.perk_ids
FROM counter_patch_window w
JOIN lane_matchup lm
  ON lm.patch = ANY(w.member_patches)
 AND lm.platform = ANY(w.platforms)
 AND lm.band = 'HIGH'
JOIN match m ON m.match_id = lm.match_id AND m.is_corpus
WHERE w.band = 'HIGH' AND w.patch = %s
  AND lm.role = %s AND lm.champion_id = %s
"""

# Jungle builds (migration 0036): the same High window as the lane builds, read
# from the jungler's own rows. Only rows collected since 0036 carry the
# participant id and rune page, so older games simply drop out.
_JUNGLE_WINDOW = """
FROM counter_patch_window w
JOIN jungle_game jg
  ON jg.patch = ANY(w.member_patches)
 AND jg.platform = ANY(w.platforms)
 AND jg.band = 'HIGH'
 AND jg.participant_id IS NOT NULL
JOIN match m ON m.match_id = jg.match_id AND m.is_corpus
"""

SQL_JUNGLE_PURCHASES = (
    "SELECT jg.match_id, jg.win, ie.item_id, ie.ts_ms"
    + _JUNGLE_WINDOW
    + """JOIN item_event ie
  ON ie.match_id = jg.match_id
 AND ie.participant_id = jg.participant_id
WHERE w.band = 'HIGH' AND w.patch = %s AND jg.champion_id = %s
ORDER BY jg.match_id, ie.ts_ms, ie.item_id
"""
)

SQL_JUNGLE_RUNES = (
    "SELECT jg.match_id, jg.keystone_id, jg.primary_style, jg.sub_style, jg.perk_ids"
    + _JUNGLE_WINDOW
    + "WHERE w.band = 'HIGH' AND w.patch = %s AND jg.champion_id = %s\n"
)

SQL_JUNGLE_GAMES = (
    "SELECT count(*)::bigint"
    + _JUNGLE_WINDOW
    + "WHERE w.band = 'HIGH' AND w.patch = %s AND jg.champion_id = %s\n"
)

# The champion builds' denominator: every High game of this champion, any
# opponent, summed across the band's platforms -- the same windowed basis
# SQL_PAIR_BAND_GAMES uses for a pair, so "games_with_items" and this total
# are always measured on the same footing.
SQL_CHAMPION_BAND_GAMES = """
SELECT coalesce(sum(n), 0)::bigint
FROM agg_counter_window_champion_band
WHERE patch = %s AND role = %s AND champion_id = %s AND band::text = %s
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
        # The refresh job keeps this one-row table current, which spares every
        # request the scan below. The scan remains for a database whose first
        # refresh has not run yet.
        with self._conn.cursor() as cur:
            cur.execute(SQL_STORED_SERVING_PATCH)
            stored = cur.fetchone()
        self._conn.commit()
        if stored is not None:
            return str(stored[0])
        with self._conn.cursor() as cur:
            cur.execute(SQL_SERVING_PATCH)
            row = cur.fetchone()
        self._conn.commit()
        return None if row is None else str(row[0])

    def published_counter_ids(self, patch: str, role: str) -> tuple[list[int], int]:
        """(enemy ids whose page lists a pick, how many enemies were checked)."""
        with self._conn.cursor() as cur:
            cur.execute(SQL_PUBLISHED_COUNTERS, (role, patch))
            rows = cur.fetchall()
        self._conn.commit()
        return [int(r[0]) for r in rows if r[1]], len(rows)

    def precomputed_response(self, key: str) -> dict[str, Any] | None:
        """A finished answer stored by the refresh (counters/precompute.py), or
        None when there is none or it is too old to trust."""
        from lol_intel.counters.precompute import MAX_AGE_HOURS

        with self._conn.cursor() as cur:
            cur.execute(SQL_PRECOMPUTED_RESPONSE, (key, MAX_AGE_HOURS))
            row = cur.fetchone()
        self._conn.commit()
        return None if row is None else row[0]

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

    def previous_serving_patch(self, patch: str) -> str | None:
        # Only trust the stored answer for the patch it was computed for.
        with self._conn.cursor() as cur:
            cur.execute(SQL_STORED_PREVIOUS_PATCH, (patch,))
            stored = cur.fetchone()
        self._conn.commit()
        if stored is not None:
            return None if stored[0] is None else str(stored[0])
        with self._conn.cursor() as cur:
            cur.execute(SQL_PREVIOUS_SERVING_PATCH, (patch, patch, patch))
            row = cur.fetchone()
        self._conn.commit()
        return None if row is None else str(row[0])

    def champion_band_rows(
        self, patch: str, role: str, band: str, region: str = "ALL"
    ) -> Sequence[ChampionPatchBandRow]:
        if role == JUNGLE:
            return self._jungle_band_rows(patch, band, region)
        if band == "ALL":
            return self._champion_all_bands_rows(patch, role, region)

        if region != "ALL":
            platform = REGION_PLATFORMS[region]
            with self._conn.cursor() as cur:
                cur.execute(
                    SQL_CHAMPION_BAND_ROWS_BY_PLATFORM,
                    (platform, patch, role, band),
                )
                rows = cur.fetchall()
            self._conn.commit()
            return [
                ChampionPatchBandRow(
                    champion_id=int(champion_id),
                    source=region,
                    poolable=None,
                    n=int(n),
                    wins=int(wins),
                    win_rate=float(winrate),
                    ci95=float(ci95),
                )
                for champion_id, n, wins, winrate, ci95 in rows
            ]

        with self._conn.cursor() as cur:
            cur.execute(SQL_CHAMPION_BAND_ROWS, (patch, role, band))
            rows = cur.fetchall()
        self._conn.commit()
        return [
            ChampionPatchBandRow(
                champion_id=int(champion_id),
                source=str(source),
                poolable=None if poolable is None else bool(poolable),
                n=int(n),
                wins=int(wins),
                win_rate=float(winrate),
                ci95=float(ci95),
            )
            for champion_id, source, poolable, n, wins, winrate, ci95 in rows
        ]

    def bot_duo_rows(self, patch_count: int) -> tuple[list[str], list[Any]]:
        """(patches, duo rows) for the newest `patch_count` patches, pooled."""
        from lol_intel.counters.bot_duos import DuoRow

        with self._conn.cursor() as cur:
            cur.execute(SQL_BOT_DUO_PATCHES, (patch_count,))
            patches = [str(row[0]) for row in cur.fetchall()]
            rows = []
            if patches:
                cur.execute(SQL_BOT_DUO_ROWS, (patches,))
                rows = [DuoRow(int(a), int(s), int(n), int(w)) for a, s, n, w in cur.fetchall()]
        self._conn.commit()
        return patches, rows

    def jungle_matchup_rows(self, patch_count: int) -> tuple[list[str], list[Any]]:
        """(patches, jungler-vs-jungler rows) for the newest `patch_count` patches."""
        from lol_intel.counters.jungle_guides import JungleMatchupRow

        with self._conn.cursor() as cur:
            cur.execute(SQL_JUNGLE_MATCHUP_PATCHES, (patch_count,))
            patches = [str(row[0]) for row in cur.fetchall()]
            rows = []
            if patches:
                cur.execute(SQL_JUNGLE_MATCHUP_ROWS, (patches,))
                rows = [JungleMatchupRow(int(c), int(e), int(n), int(w)) for c, e, n, w in cur.fetchall()]
        self._conn.commit()
        return patches, rows

    def support_matchup_rows(self, patch_count: int) -> tuple[list[str], list[Any]]:
        """(patches, support-vs-support rows) for the newest `patch_count` patches."""
        from lol_intel.counters.jungle_guides import JungleMatchupRow

        with self._conn.cursor() as cur:
            cur.execute(SQL_SUPPORT_MATCHUP_PATCHES, (patch_count,))
            patches = [str(row[0]) for row in cur.fetchall()]
            rows = []
            if patches:
                cur.execute(SQL_SUPPORT_MATCHUP_ROWS, (patches,))
                rows = [JungleMatchupRow(int(c), int(e), int(n), int(w)) for c, e, n, w in cur.fetchall()]
        self._conn.commit()
        return patches, rows

    def _jungle_band_rows(
        self, patch: str, band: str, region: str
    ) -> Sequence[ChampionPatchBandRow]:
        """The jungle tier list: servers and bands summed first, then the
        jungle sample floor applied to the total (no pooling test: junglers
        have no per-server agreement verdict, so "ALL" is a plain sum)."""
        platforms = list(REGION_PLATFORMS.values()) if region == "ALL" else [REGION_PLATFORMS[region]]
        bands = list(BANDS) if band == "ALL" else [band]
        with self._conn.cursor() as cur:
            cur.execute(SQL_JUNGLE_BAND_ROWS, (patch, platforms, bands, len(bands)))
            rows = cur.fetchall()
        self._conn.commit()
        floor = JUNGLE_MIN_SAMPLE
        return [
            ChampionPatchBandRow(
                champion_id=int(champion_id),
                source=region,
                poolable=None,
                n=int(n),
                wins=int(wins),
                win_rate=win_rate(int(wins), int(n)),
                ci95=ci95(int(wins), int(n)),
            )
            for champion_id, n, wins in rows
            if int(n) >= floor
        ]

    def _champion_all_bands_rows(
        self, patch: str, role: str, region: str
    ) -> Sequence[ChampionPatchBandRow]:
        """band="ALL": every band summed, one row per champion.

        The rate is recomputed from the summed wins over the summed games,
        never averaged from three already-rounded per-band rates -- the same
        rule every pooled number in this app follows (sum first, divide once).
        That one arithmetic step is the reason this reaches into
        `counters/stats.py` rather than only handing back a SQL column, the
        same shared, tested formula `builds.py` uses for its own rates.
        """
        if region != "ALL":
            platform = REGION_PLATFORMS[region]
            with self._conn.cursor() as cur:
                cur.execute(
                    SQL_CHAMPION_ALL_BANDS_ROWS_BY_PLATFORM, (platform, patch, role)
                )
                rows = cur.fetchall()
            self._conn.commit()
            return [
                ChampionPatchBandRow(
                    champion_id=int(champion_id),
                    source=region,
                    poolable=None,
                    n=int(n),
                    wins=int(wins),
                    win_rate=win_rate(int(wins), int(n)),
                    ci95=ci95(int(wins), int(n)),
                )
                for champion_id, n, wins in rows
            ]

        with self._conn.cursor() as cur:
            cur.execute(SQL_CHAMPION_ALL_BANDS_ROWS, (patch, role))
            rows = cur.fetchall()
        self._conn.commit()
        return [
            ChampionPatchBandRow(
                champion_id=int(champion_id),
                source=str(source),
                poolable=None if poolable is None else bool(poolable),
                n=int(n),
                wins=int(wins),
                win_rate=win_rate(int(wins), int(n)),
                ci95=ci95(int(wins), int(n)),
            )
            for champion_id, source, poolable, n, wins in rows
        ]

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

    def raw_matchup_sample_rows(
        self, patch: str, role: str, champion_id: int, opponent_id: int
    ) -> Sequence[RawMatchupSampleRow]:
        with self._conn.cursor() as cur:
            cur.execute(
                SQL_RAW_MATCHUP_SAMPLE_ROWS,
                (patch, role, champion_id, opponent_id),
            )
            rows = cur.fetchall()
        self._conn.commit()
        return [
            RawMatchupSampleRow(
                champion_id=int(champion_id),
                platform=str(platform),
                band=str(band),
                n=int(n),
                wins=int(wins),
            )
            for champion_id, platform, band, n, wins in rows
        ]

    def pair_ready_opponent_ids(self, patch: str, role: str) -> Sequence[int]:
        with self._conn.cursor() as cur:
            cur.execute(SQL_PAIR_READY_OPPONENT_IDS, (patch, role))
            rows = cur.fetchall()
        self._conn.commit()
        return [int(row[0]) for row in rows]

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

    def pair_purchases(
        self, patch: str, role: str, champion_id: int, opponent_id: int
    ) -> Sequence[PurchaseRow]:
        with self._conn.cursor() as cur:
            cur.execute(
                SQL_PAIR_PURCHASES, (patch, role, champion_id, opponent_id)
            )
            rows = cur.fetchall()
        self._conn.commit()
        return [
            PurchaseRow(
                match_id=str(match_id),
                win=bool(win),
                item_id=int(item_id),
                ts_ms=int(ts_ms),
            )
            for match_id, win, item_id, ts_ms in rows
        ]

    def pair_summoners(
        self, patch: str, role: str, champion_id: int, opponent_id: int
    ) -> Sequence[tuple[int, int, int, int]]:
        with self._conn.cursor() as cur:
            cur.execute(SQL_PAIR_SUMMONERS, (patch, role, champion_id, opponent_id))
            rows = cur.fetchall()
        self._conn.commit()
        return [(int(a), int(b), int(g), int(w)) for a, b, g, w in rows]

    def pair_lane_kills(
        self, patch: str, role: str, champion_id: int, opponent_id: int
    ) -> tuple[Sequence[str], int, Sequence[LaneKillRow]]:
        params = {
            "patch": patch,
            "role": role,
            "champion": champion_id,
            "opponent": opponent_id,
        }
        with self._conn.cursor() as cur:
            cur.execute(SQL_PAIR_LANE_KILL_GAMES, params)
            sample = cur.fetchone()
            games = 0 if sample is None else int(sample[0] or 0)
            patches = () if sample is None else tuple(str(value) for value in sample[1])
            cur.execute(SQL_PAIR_LANE_KILLS, params)
            rows = cur.fetchall()
        self._conn.commit()
        return patches, games, [
            LaneKillRow(bool(mine), int(killer), int(victim), bool(solo))
            for mine, killer, victim, solo in rows
        ]

    def champion_purchases(
        self, patch: str, role: str, champion_id: int
    ) -> Sequence[PurchaseRow]:
        with self._conn.cursor() as cur:
            if role == JUNGLE:
                cur.execute(SQL_JUNGLE_PURCHASES, (patch, champion_id))
            else:
                cur.execute(SQL_CHAMPION_PURCHASES, (patch, role, champion_id))
            rows = cur.fetchall()
        self._conn.commit()
        return [
            PurchaseRow(
                match_id=str(match_id),
                win=bool(win),
                item_id=int(item_id),
                ts_ms=int(ts_ms),
            )
            for match_id, win, item_id, ts_ms in rows
        ]

    def champion_runes(
        self, patch: str, role: str, champion_id: int
    ) -> Sequence[RuneRow]:
        with self._conn.cursor() as cur:
            if role == JUNGLE:
                cur.execute(SQL_JUNGLE_RUNES, (patch, champion_id))
            else:
                cur.execute(SQL_CHAMPION_RUNES, (patch, role, champion_id))
            rows = cur.fetchall()
        self._conn.commit()
        return [
            RuneRow(
                match_id=str(match_id),
                keystone_id=None if keystone_id is None else int(keystone_id),
                primary_style=None if primary_style is None else int(primary_style),
                sub_style=None if sub_style is None else int(sub_style),
                rune_ids=None if not rune_ids else tuple(int(i) for i in rune_ids),
            )
            for match_id, keystone_id, primary_style, sub_style, rune_ids in rows
        ]

    def champion_band_games(
        self, patch: str, role: str, champion_id: int, band: str
    ) -> int:
        with self._conn.cursor() as cur:
            if role == JUNGLE:
                cur.execute(SQL_JUNGLE_GAMES, (patch, champion_id))
            else:
                cur.execute(SQL_CHAMPION_BAND_GAMES, (patch, role, champion_id, band))
            row = cur.fetchone()
        self._conn.commit()
        return 0 if row is None else int(row[0] or 0)

    # ------------------------------------------------------------ internals --
    def _group(
        self, sql: str, params: tuple[Any, ...]
    ) -> dict[int, tuple[bool | None, SourceBands]]:
        with self._conn.cursor() as cur:
            cur.execute(sql, params)
            rows = cur.fetchall()
        self._conn.commit()
        return _group_served_rows(rows)
