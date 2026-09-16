"""Per-band pair sample counts, so a withheld pair can explain itself.

`agg_matchup_band` applies section 5.2's `HAVING count(*) >= 150` floor, which
is correct for anything that serves a win rate and useless for explaining an
absence: a pair below the floor is not in that view at all, so the page can only
say "withheld", and a viewer reads that as a broken site. Measured on the live
corpus (2026-09-16): 203,508 EUW lane rows on patch 16.18 split across ~19,000
pairings and three bands average 5.7 games per pair-band bucket, so nearly every
pair is withheld and the page looked empty everywhere.

This view therefore carries the buckets the floor rejects, with one deliberate
restriction: **counts only, never win rates**. A win rate over 98 games is
exactly the noise the floor exists to suppress (section 5.2: the standard error
near n=200 makes a "4% advantage" indistinguishable from zero), while the count
is a plain fact that explains why nothing is shown. Keeping the win rate out of
the view means no later caller can accidentally serve one.

Population matches `agg_matchup_band` exactly -- same join, same `m.is_corpus`
filter, same grouping keys -- because the counts here are compared against that
view's floor. A different population would put a progress number and a
threshold on two different scales.
"""

from __future__ import annotations

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE MATERIALIZED VIEW agg_matchup_sample AS
        SELECT
            lm.platform,
            lm.patch,
            lm.role,
            lm.champion_id,
            lm.opponent_id,
            lm.band,
            count(*)::bigint AS n
        FROM lane_matchup lm
        JOIN match m USING (match_id)
        WHERE m.is_corpus
        GROUP BY 1, 2, 3, 4, 5, 6
        WITH DATA
        """
    )
    # REFRESH ... CONCURRENTLY requires a unique index, same as 0005's two
    # views. Without it the nightly refresh would have to take an exclusive
    # lock and the endpoint would read an empty view while it ran.
    op.execute(
        "CREATE UNIQUE INDEX uq_agg_matchup_sample "
        "ON agg_matchup_sample "
        "(platform, patch, role, champion_id, opponent_id, band)"
    )
    # The response builder asks for one enemy at a time: (patch, role,
    # opponent_id). The unique index above leads with platform and cannot serve
    # that predicate, which is the same reason 0006 added a second index to
    # agg_matchup_band.
    op.execute(
        "CREATE INDEX idx_agg_matchup_sample_lookup "
        "ON agg_matchup_sample (patch, role, opponent_id)"
    )


def downgrade() -> None:
    op.execute("DROP MATERIALIZED VIEW IF EXISTS agg_matchup_sample")
