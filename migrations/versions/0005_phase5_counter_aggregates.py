"""Phase 5 counter aggregates: per-region bands, the pooling verdict, served rows.

Five objects, and they ship as one migration because none of them is useful
alone:

  agg_champion_band      materialised; one champion-band cell per platform
  agg_matchup_band       materialised; the same, one level down, per opponent
  agg_region_agreement   the section 5.3 verdict, one row per champion
  agg_champion_served    what the store reads: one basis per champion
  agg_matchup_served     the same, per opponent

PLATFORM STAYS A GROUPING KEY on both materialised views, exactly as section 8
requires of every aggregate in this project. Nothing above them pools across
platforms except the two *_served views, and those pool only where
agg_region_agreement says the regions agree.

R13 IS ENFORCED HERE, NOT IN THE SERVING QUERY. A viewer's own games are
written to match/lane_matchup with is_corpus = FALSE, and a EUW viewer's games
carry platform = 'euw1' -- so filtering on platform alone would let them
straight into the EUW baseline. Their band is worse than wrong: corpus rows are
tagged from a seeded player of known rank, while in a viewer's match the other
nine players' ranks are unknown and the band is a guess. The join to match plus
the m.is_corpus predicate are therefore the whole guard.

WHY THE SQL AND THE POLICY LAYER CANNOT DISAGREE about which basis a champion
is served from: poolable is computed once, in agg_region_agreement, and both
served views apply it by SELECTING rows -- a poolable champion's rows come from
the pooled MAJOR branch, every other champion's from the EUW branch. No served
row carries a re-derivable verdict, so there is no second place for the rule to
drift out of step with serve.py.

TWO DELIBERATE DEVIATIONS FROM THE SECTION 8 SKETCH, both recorded rather than
silent:

  * wins is carried beside n. Section 8 needs only winrate, but the served
    views pool two platforms by summing, and sum(winrate * n) / sum(n)
    recomputes in floating point a count that is known exactly. The pooled
    MAJOR row is the headline number this feature exists to publish, so it is
    summed from integers.

  * both materialised views are created WITH DATA. WITH NO DATA would make the
    first REFRESH CONCURRENTLY legal, but it would also leave the views
    unpopulated, and an unpopulated materialised view raises `materialized
    view has not been populated` on read -- a 500 on exactly the endpoint this
    migration exists to serve. The first populate is paid here, at migration
    time, when the crawler is idle and nothing is paging an operator.

The band floor (150) and the CI z (1.96) are literals because SQL cannot import
lol_intel.counters.models. They are MIN_BAND_SAMPLE and CI_Z there; the tests
compare these literals against those constants so changing one without the
other fails.
"""

from __future__ import annotations

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Per platform, and filtered to corpus rows. Section 5.3 can only be
    # evaluated from per-region aggregates, so pooling cannot be introduced
    # here by accident -- it has to be asked for, in the served views below.
    op.execute(
        """
        CREATE MATERIALIZED VIEW agg_champion_band AS
        SELECT lm.platform, lm.patch, lm.role, lm.champion_id, lm.band,
               count(*)         AS n,
               sum(lm.win::int) AS wins,
               avg(lm.win::int) AS winrate,
               1.96 * sqrt(
                   avg(lm.win::int) * (1 - avg(lm.win::int)) / count(*)
               ) AS ci95
        FROM lane_matchup lm
        JOIN match m USING (match_id)
        WHERE m.is_corpus
        GROUP BY 1, 2, 3, 4, 5
        HAVING count(*) >= 150
        WITH DATA
        """
    )

    # REFRESH ... CONCURRENTLY is only legal when the view carries a unique
    # index. Without this the nightly refresh fails the first time it runs,
    # which is the one moment nobody is watching.
    op.execute(
        "CREATE UNIQUE INDEX uq_agg_champion_band ON agg_champion_band "
        "(platform, patch, role, champion_id, band)"
    )

    # The same aggregate one level down: a candidate against a specific enemy.
    op.execute(
        """
        CREATE MATERIALIZED VIEW agg_matchup_band AS
        SELECT lm.platform, lm.patch, lm.role, lm.champion_id, lm.opponent_id,
               lm.band,
               count(*)         AS n,
               sum(lm.win::int) AS wins,
               avg(lm.win::int) AS winrate,
               1.96 * sqrt(
                   avg(lm.win::int) * (1 - avg(lm.win::int)) / count(*)
               ) AS ci95
        FROM lane_matchup lm
        JOIN match m USING (match_id)
        WHERE m.is_corpus
        GROUP BY 1, 2, 3, 4, 5, 6
        HAVING count(*) >= 150
        WITH DATA
        """
    )

    op.execute(
        "CREATE UNIQUE INDEX uq_agg_matchup_band ON agg_matchup_band "
        "(platform, patch, role, champion_id, opponent_id, band)"
    )

    # Section 5.3, taken from section 8 with one change: bands_compared is
    # typed, so the store reads an int rather than a bigint.
    #
    # per_band keeps a band only where BOTH regions cleared n=150 in it
    # (count(*) = 2), so a band one region never reached cannot be voted on;
    # the outer HAVING count(*) = 3 then drops any champion that did not get
    # all three bands. Both halves are all-or-nothing on purpose: a verdict
    # from two of three bands is not a weaker verdict, it is not a verdict, and
    # a champion absent from this view falls back to EUW.
    op.execute(
        """
        CREATE VIEW agg_region_agreement AS
        WITH per_band AS (
            SELECT patch, role, champion_id, band,
                   max(winrate) FILTER (WHERE platform = 'euw1') AS p_euw,
                   max(n)       FILTER (WHERE platform = 'euw1') AS n_euw,
                   max(winrate) FILTER (WHERE platform = 'kr')   AS p_kr,
                   max(n)       FILTER (WHERE platform = 'kr')   AS n_kr
            FROM agg_champion_band
            GROUP BY 1, 2, 3, 4
            HAVING count(*) = 2
        )
        SELECT patch, role, champion_id,
               bool_and(
                   abs(p_euw - p_kr)
                       < 1.96 * sqrt(
                           p_euw * (1 - p_euw) / n_euw
                           + p_kr * (1 - p_kr) / n_kr
                       )
               ) AS poolable,
               count(*)::int AS bands_compared
        FROM per_band
        GROUP BY 1, 2, 3
        HAVING count(*) = 3
        """
    )

    # Champion-level rows, on their served basis.
    #
    # poolable = TRUE gets the pooled MAJOR rows: EUW and KR summed, with a
    # fresh normal-approximation CI over the pooled n. poolable = FALSE and
    # poolable = NULL both get EUW, which is why the fallback branch tests
    # `IS DISTINCT FROM TRUE` rather than `= FALSE`: a champion with no verdict is
    # an absence of evidence, and the contract says it falls back to EUW like
    # the failures do -- but it is not flagged region-sensitive, because nothing
    # was measured. Collapsing NULL into FALSE would invent a finding;
    # collapsing it into TRUE would serve an unverified pool.
    op.execute(
        """
        CREATE VIEW agg_champion_served AS
        WITH verdict AS (
            SELECT patch, role, champion_id, poolable
            FROM agg_region_agreement
        ),
        pooled AS (
            SELECT b.patch, b.role, b.champion_id, b.band,
                   sum(b.n)             AS n,
                   sum(b.wins)::numeric AS wins
            FROM agg_champion_band b
            JOIN verdict v
              ON v.patch = b.patch
             AND v.role = b.role
             AND v.champion_id = b.champion_id
            WHERE v.poolable
              AND b.platform IN ('euw1', 'kr')
            GROUP BY 1, 2, 3, 4
        )
        SELECT 'MAJOR'::text AS source,
               pooled.patch, pooled.role, pooled.champion_id, pooled.band,
               pooled.n,
               pooled.wins / pooled.n AS winrate,
               1.96 * sqrt(
                   (pooled.wins / pooled.n)
                       * (1 - pooled.wins / pooled.n) / pooled.n
               ) AS ci95,
               TRUE AS poolable
        FROM pooled
        UNION ALL
        SELECT 'EUW'::text AS source,
               b.patch, b.role, b.champion_id, b.band,
               b.n, b.winrate, b.ci95,
               v.poolable
        FROM agg_champion_band b
        LEFT JOIN verdict v
               ON v.patch = b.patch
              AND v.role = b.role
              AND v.champion_id = b.champion_id
        WHERE b.platform = 'euw1'
          AND v.poolable IS DISTINCT FROM TRUE
        """
    )

    # The pair-level rows. The verdict is looked up per CANDIDATE, not per
    # pairing: section 5.3 decides pooling at the champion level, and a
    # champion that agrees in all three bands agrees whether or not it happens
    # to be laning against a particular enemy.
    op.execute(
        """
        CREATE VIEW agg_matchup_served AS
        WITH verdict AS (
            SELECT patch, role, champion_id, poolable
            FROM agg_region_agreement
        ),
        pooled AS (
            SELECT b.patch, b.role, b.champion_id, b.opponent_id, b.band,
                   sum(b.n)             AS n,
                   sum(b.wins)::numeric AS wins
            FROM agg_matchup_band b
            JOIN verdict v
              ON v.patch = b.patch
             AND v.role = b.role
             AND v.champion_id = b.champion_id
            WHERE v.poolable
              AND b.platform IN ('euw1', 'kr')
            GROUP BY 1, 2, 3, 4, 5
        )
        SELECT 'MAJOR'::text AS source,
               pooled.patch, pooled.role, pooled.champion_id, pooled.opponent_id,
               pooled.band,
               pooled.n,
               pooled.wins / pooled.n AS winrate,
               1.96 * sqrt(
                   (pooled.wins / pooled.n)
                       * (1 - pooled.wins / pooled.n) / pooled.n
               ) AS ci95,
               TRUE AS poolable
        FROM pooled
        UNION ALL
        SELECT 'EUW'::text AS source,
               b.patch, b.role, b.champion_id, b.opponent_id, b.band,
               b.n, b.winrate, b.ci95,
               v.poolable
        FROM agg_matchup_band b
        LEFT JOIN verdict v
               ON v.patch = b.patch
              AND v.role = b.role
              AND v.champion_id = b.champion_id
        WHERE b.platform = 'euw1'
          AND v.poolable IS DISTINCT FROM TRUE
        """
    )


def downgrade() -> None:
    # Dependents first. agg_champion_served reads agg_region_agreement, which
    # reads agg_champion_band, so dropping in creation order would fail.
    op.execute("DROP VIEW IF EXISTS agg_matchup_served")
    op.execute("DROP VIEW IF EXISTS agg_champion_served")
    op.execute("DROP VIEW IF EXISTS agg_region_agreement")
    op.execute("DROP MATERIALIZED VIEW IF EXISTS agg_matchup_band")
    op.execute("DROP MATERIALIZED VIEW IF EXISTS agg_champion_band")

