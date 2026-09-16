"""Phase 5 counter aggregates: bands, region agreement, and served views.

Revision ID: 0005
Revises: 0004

Everything the Counter Finder reads is defined here, in the order it has to be
built. Two things about this migration are load bearing and easy to miss:

  * Both materialised views are created **WITH DATA**. Section 5.1 asks for
    nightly `REFRESH MATERIALIZED VIEW CONCURRENTLY`, and Postgres refuses
    CONCURRENTLY on a materialised view that has never been populated. Creating
    these WITH NO DATA -- which is what a plain "create the view, populate it
    later" migration would do -- leaves the endpoint either empty or, worse,
    forces whoever deploys it to discover a hidden first-refresh step. Creating
    them populated means the views are queryable the moment this migration
    commits, and the first nightly CONCURRENTLY refresh is legal.

  * Each materialised view carries a unique index over its full grouping key.
    CONCURRENTLY is not merely slow without one, it is rejected: it needs a
    unique index (on column names, not expressions) to diff against while the
    refresh runs.

The band floors live in the views, not in Python. `HAVING count(*) >= 150`
(section 5.2) is applied once, here, so no caller can relax it by accident.
Viewer matches are excluded by the `m.is_corpus` filter (R13): their platform
would be wrong for the corpus and, more importantly, their band attribution is
fabricated -- a viewer's match is tagged from one seeded player of known rank
while the other nine players' ranks are unknown. Platform alone is not enough of
a guard, because a EUW viewer's own games would otherwise carry a plausible
platform and an implausible band straight into the EUW baseline. Viewer rows
have no `is_corpus`, and never reach any aggregate here.
"""

from __future__ import annotations

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


# The corpus regions section 5.3 pools. Written as a constant because the
# agreement test is exactly a two-region test and generalising it to more
# regions is a change to `count(*) = 2` below, not a scatter of literals.
CORPUS_REGIONS: tuple[str, ...] = ("euw1", "kr")

# Mirrors lol_intel.counters.models.ACTIVE_PATCH_MIN_MATCHES (section 9.1: a
# patch is promoted INCOMING -> ACTIVE at 25k matches in every band). Inlined
# rather than imported: a migration that imports application code breaks the day
# the application changes, and this value has to keep meaning what it meant when
# the migration was written.
ACTIVE_PATCH_MIN_MATCHES = 25_000

# Section 5.2's per-band floor. Inlined for the same reason as above.
MIN_BAND_SAMPLE = 150

_REGIONS_SQL = ", ".join(f"'{region}'" for region in CORPUS_REGIONS)


def upgrade() -> None:
    # ------------------------------------------------- materialised views --
    # One row per (platform, patch, role, champion, band). `wins` is carried
    # alongside `n` even though the plan's own definition does not list it:
    # pooling EUW and KR has to recompute the proportion from total wins over
    # total games, and the mean of two proportions is not that number unless the
    # two regions contributed equal samples -- which they never do.
    op.execute(
        f"""
        CREATE MATERIALIZED VIEW agg_champion_band AS
        SELECT
            lm.platform,
            lm.patch,
            lm.role,
            lm.champion_id,
            lm.band,
            count(*)                                        AS n,
            count(*) FILTER (WHERE lm.win)                   AS wins,
            avg(lm.win::int)::float8                        AS winrate,
            1.96::float8 * sqrt(
                avg(lm.win::int)::float8
                * (1 - avg(lm.win::int)::float8)
                / count(*)
            )                                               AS ci95
        FROM lane_matchup lm
        JOIN match m USING (match_id)
        WHERE m.is_corpus
        GROUP BY 1, 2, 3, 4, 5
        HAVING count(*) >= {MIN_BAND_SAMPLE}
        WITH DATA
        """
    )
    # Column names only, and the full grouping key: CONCURRENTLY needs this
    # exact index to exist before it will run at all.
    op.execute(
        "CREATE UNIQUE INDEX uq_agg_champion_band "
        "ON agg_champion_band (platform, patch, role, champion_id, band)"
    )

    # The L2 pair view. Same rule, one more key: the opponent.
    op.execute(
        f"""
        CREATE MATERIALIZED VIEW agg_matchup_band AS
        SELECT
            lm.platform,
            lm.patch,
            lm.role,
            lm.champion_id,
            lm.opponent_id,
            lm.band,
            count(*)                                        AS n,
            count(*) FILTER (WHERE lm.win)                   AS wins,
            avg(lm.win::int)::float8                        AS winrate,
            1.96::float8 * sqrt(
                avg(lm.win::int)::float8
                * (1 - avg(lm.win::int)::float8)
                / count(*)
            )                                               AS ci95
        FROM lane_matchup lm
        JOIN match m USING (match_id)
        WHERE m.is_corpus
        GROUP BY 1, 2, 3, 4, 5, 6
        HAVING count(*) >= {MIN_BAND_SAMPLE}
        WITH DATA
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_agg_matchup_band "
        "ON agg_matchup_band "
        "(platform, patch, role, champion_id, opponent_id, band)"
    )

    # ------------------------------------------------ region agreement 5.3 --
    # The plan's own SQL, verbatim in structure. `HAVING count(*) = 2` in the
    # inner CTE means "both regions cleared n=150 in this band"; `HAVING
    # count(*) = 3` in the outer query means "all three bands were comparable".
    # A champion absent from this view has no verdict at all -- it is not a
    # failure of the test, it never sat it.
    op.execute(
        f"""
        CREATE VIEW agg_region_agreement AS
        WITH per_band AS (
            SELECT
                patch, role, champion_id, band,
                max(winrate) FILTER (WHERE platform = '{CORPUS_REGIONS[0]}') AS p_euw,
                max(n)       FILTER (WHERE platform = '{CORPUS_REGIONS[0]}') AS n_euw,
                max(winrate) FILTER (WHERE platform = '{CORPUS_REGIONS[1]}') AS p_kr,
                max(n)       FILTER (WHERE platform = '{CORPUS_REGIONS[1]}') AS n_kr
            FROM agg_champion_band
            GROUP BY 1, 2, 3, 4
            HAVING count(*) = 2
        )
        SELECT
            patch,
            role,
            champion_id,
            bool_and(
                abs(p_euw - p_kr) <
                1.96::float8 * sqrt(
                    p_euw * (1 - p_euw) / n_euw
                    + p_kr * (1 - p_kr) / n_kr
                )
            ) AS poolable,
            count(*) AS bands_compared
        FROM per_band
        GROUP BY 1, 2, 3
        HAVING count(*) = 3
        """
    )

    # ------------------------------------------------------- pooled bases --
    # Proportions are recomputed from summed wins over summed games, and the CI
    # from the pooled proportion and the pooled n. Averaging the two regions'
    # winrates, or their intervals, would report a number neither region has.
    #
    # `HAVING count(DISTINCT platform) = 2` is what makes a pooled row mean EUW
    # *and* KR rather than "whichever regions happen to have a row". For a
    # champion the agreement verdict already guarantees both regions in every
    # band, so this guard only restates that join -- it is here to keep the two
    # pooled views identical in shape, and to fail closed if the verdict join is
    # ever loosened. For a *pair* there is no such guarantee and the guard is
    # load-bearing: a pair can clear n=150 in one region and not the other, so
    # two EUW bands plus one KR band would otherwise sum to a full three-band
    # pivot and be served as MAJOR with a number that was never pooled.
    op.execute(
        f"""
        CREATE VIEW agg_champion_pooled AS
        SELECT
            patch,
            role,
            champion_id,
            band,
            sum(n)::bigint AS n,
            sum(wins)::bigint AS wins,
            sum(wins)::float8 / sum(n) AS winrate,
            1.96::float8 * sqrt(
                (sum(wins)::float8 / sum(n))
                * (1 - sum(wins)::float8 / sum(n))
                / sum(n)
            ) AS ci95
        FROM agg_champion_band
        WHERE platform IN ({_REGIONS_SQL})
        GROUP BY 1, 2, 3, 4
        HAVING count(DISTINCT platform) = 2
        """
    )

    op.execute(
        f"""
        CREATE VIEW agg_matchup_pooled AS
        SELECT
            patch,
            role,
            champion_id,
            opponent_id,
            band,
            sum(n)::bigint AS n,
            sum(wins)::bigint AS wins,
            sum(wins)::float8 / sum(n) AS winrate,
            1.96::float8 * sqrt(
                (sum(wins)::float8 / sum(n))
                * (1 - sum(wins)::float8 / sum(n))
                / sum(n)
            ) AS ci95
        FROM agg_matchup_band
        WHERE platform IN ({_REGIONS_SQL})
        GROUP BY 1, 2, 3, 4, 5
        HAVING count(DISTINCT platform) = 2
        """
    )

    # ---------------------------------------------------------- served rows --
    # Which basis a champion is served on is decided once, here, and both the
    # endpoint and the store read the same column out of it -- they cannot
    # disagree about whether a number is pooled.
    #
    # Exactly one basis per champion:
    #   verdict TRUE  -> pooled EUW+KR rows, source 'MAJOR'
    #   verdict FALSE -> EUW rows, source 'EUW', flagged region-sensitive
    #   no verdict    -> EUW rows, source 'EUW', NOT flagged
    #
    # The `bands_on_basis = 3` gate is section 5.2's all-or-nothing rule: a
    # champion with two bands is not a smaller claim, it is no claim, so it is
    # dropped rather than shown with a hole in it. Note there is no viewer band
    # anywhere in this view. LOW is an input to the gap, so a MID or HIGH
    # viewer still needs it; a band filter here is the bug section 5.2's P5-2b
    # calls out, because it would silently zero the gap for every champion.
    op.execute(
        """
        CREATE VIEW agg_champion_served AS
        SELECT patch, role, champion_id, source, band, n, winrate, ci95, poolable
        FROM (
            SELECT
                r.patch, r.role, r.champion_id, r.source, r.band,
                r.n, r.winrate, r.ci95, r.poolable,
                count(*) OVER (
                    PARTITION BY r.patch, r.role, r.champion_id
                ) AS bands_on_basis
            FROM (
                SELECT
                    p.patch, p.role, p.champion_id, 'MAJOR'::text AS source,
                    p.band, p.n, p.winrate, p.ci95, v.poolable
                FROM agg_champion_pooled p
                JOIN agg_region_agreement v
                  ON v.patch = p.patch
                 AND v.role = p.role
                 AND v.champion_id = p.champion_id
                WHERE v.poolable IS TRUE

                UNION ALL

                SELECT
                    b.patch, b.role, b.champion_id, 'EUW'::text AS source,
                    b.band, b.n, b.winrate, b.ci95, v.poolable
                FROM agg_champion_band b
                LEFT JOIN agg_region_agreement v
                  ON v.patch = b.patch
                 AND v.role = b.role
                 AND v.champion_id = b.champion_id
                WHERE b.platform = 'euw1'
                  AND v.poolable IS NOT TRUE
            ) r
        ) g
        WHERE bands_on_basis = 3
        """
    )

    # The pair view. Its pooling gate is the *candidate champion's* verdict --
    # there is no pair-level agreement test, and inventing one here would let a
    # pair claim a pooled basis its champion never earned.
    op.execute(
        """
        CREATE VIEW agg_matchup_served AS
        SELECT
            patch, role, champion_id, opponent_id, source, band,
            n, winrate, ci95, poolable
        FROM (
            SELECT
                r.patch, r.role, r.champion_id, r.opponent_id, r.source, r.band,
                r.n, r.winrate, r.ci95, r.poolable,
                count(*) OVER (
                    PARTITION BY r.patch, r.role, r.champion_id, r.opponent_id
                ) AS bands_on_basis
            FROM (
                SELECT
                    p.patch, p.role, p.champion_id, p.opponent_id,
                    'MAJOR'::text AS source,
                    p.band, p.n, p.winrate, p.ci95, v.poolable
                FROM agg_matchup_pooled p
                JOIN agg_region_agreement v
                  ON v.patch = p.patch
                 AND v.role = p.role
                 AND v.champion_id = p.champion_id
                WHERE v.poolable IS TRUE

                UNION ALL

                SELECT
                    b.patch, b.role, b.champion_id, b.opponent_id,
                    'EUW'::text AS source,
                    b.band, b.n, b.winrate, b.ci95, v.poolable
                FROM agg_matchup_band b
                LEFT JOIN agg_region_agreement v
                  ON v.patch = b.patch
                 AND v.role = b.role
                 AND v.champion_id = b.champion_id
                WHERE b.platform = 'euw1'
                  AND v.poolable IS NOT TRUE
            ) r
        ) g
        WHERE bands_on_basis = 3
        """
    )

    # ---------------------------------------------------- serving patch 9.1 --
    # Prefer the ACTIVE patch. Production's `patch_state` is empty and has
    # never been written, so this falls back to the patch section 9.1's rollover
    # policy would have promoted: the newest by *real elapsed time* with 25k
    # corpus matches in every band, EUW and KR pooled.
    #
    # Ordering is the trap. Patch strings are not sortable as text -- '16.9'
    # sorts after '16.18', so an ORDER BY patch DESC serves a patch nine minor
    # versions old and looks perfectly reasonable doing it. The ordering below
    # therefore comes from max(match.game_start), which is monotonic with patch
    # and carries no such trap; the parsed numeric components are only a
    # deterministic tie-breaker for patches that share a last game start, and
    # the patch text is a final, arbitrary-but-stable resort. This mirrors
    # CLAIM_PENDING_CORPUS in db/stores.py, which was written for the same
    # reason after a patch probe made exactly this mistake.
    op.execute(
        f"""
        CREATE VIEW agg_serving_patch AS
        WITH qualifying AS (
            SELECT m.patch
            FROM match m
            WHERE m.is_corpus
              AND m.platform IN ({_REGIONS_SQL})
            GROUP BY m.patch
            HAVING count(*) FILTER (WHERE m.band = 'LOW')  >= {ACTIVE_PATCH_MIN_MATCHES}
               AND count(*) FILTER (WHERE m.band = 'MID')  >= {ACTIVE_PATCH_MIN_MATCHES}
               AND count(*) FILTER (WHERE m.band = 'HIGH') >= {ACTIVE_PATCH_MIN_MATCHES}
        ),
        fallback AS (
            SELECT
                m.patch,
                max(m.game_start) AS last_game_start,
                COALESCE(
                    NULLIF(
                        regexp_replace(split_part(m.patch, '.', 1), '[^0-9]', '', 'g'),
                        ''
                    )::int,
                    0
                ) AS major,
                COALESCE(
                    NULLIF(
                        regexp_replace(split_part(m.patch, '.', 2), '[^0-9]', '', 'g'),
                        ''
                    )::int,
                    0
                ) AS minor
            FROM match m
            WHERE m.is_corpus
              AND m.platform IN ({_REGIONS_SQL})
              AND m.patch IN (SELECT patch FROM qualifying)
            GROUP BY m.patch
        )
        SELECT patch
        FROM (
            SELECT
                ps.patch,
                0 AS basis_rank,
                NULL::timestamptz AS last_game_start,
                0 AS major,
                0 AS minor
            FROM patch_state ps
            WHERE ps.status = 'ACTIVE'

            UNION ALL

            SELECT f.patch, 1, f.last_game_start, f.major, f.minor
            FROM fallback f
        ) candidates
        ORDER BY
            basis_rank,
            last_game_start DESC NULLS LAST,
            major DESC,
            minor DESC,
            patch DESC
        LIMIT 1
        """
    )


def downgrade() -> None:
    # Plain views first: they read the materialised views and the tables, and
    # dropping a dependency out from under another object is how a downgrade
    # fails halfway and leaves a schema nobody can explain.
    op.execute("DROP VIEW IF EXISTS agg_serving_patch")
    op.execute("DROP VIEW IF EXISTS agg_matchup_served")
    op.execute("DROP VIEW IF EXISTS agg_champion_served")
    op.execute("DROP VIEW IF EXISTS agg_matchup_pooled")
    op.execute("DROP VIEW IF EXISTS agg_champion_pooled")
    op.execute("DROP VIEW IF EXISTS agg_region_agreement")
    # The unique indexes go with their materialised views.
    op.execute("DROP MATERIALIZED VIEW IF EXISTS agg_matchup_band")
    op.execute("DROP MATERIALIZED VIEW IF EXISTS agg_champion_band")
