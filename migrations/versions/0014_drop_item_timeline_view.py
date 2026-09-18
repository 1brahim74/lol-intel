"""Drop the item timeline aggregate: builds are clustered per request now.

0013 materialised per-item purchase timings for a pair. It worked, and it was
the wrong shape: averaging timings across every game of a matchup blends builds
that never coexisted, so the "path" it produced interleaved the components of a
Trinity build and a Stridebreaker one.

Builds are now grouped by their first completed item and measured inside each
group (`counters/builds.py`), read straight from `lane_matchup` and `item_event`
per request -- 606 rows for a typical pair, 7,013 for the busiest. That is cheap
enough to keep current, and it leaves this view feeding nothing while costing
~45 seconds of every refresh cycle and its own disk.

Kept reversible: `downgrade()` recreates it exactly as 0013 built it.
"""

from __future__ import annotations

from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DROP MATERIALIZED VIEW IF EXISTS agg_matchup_item_timeline")


def downgrade() -> None:
    op.execute(
        """
        CREATE MATERIALIZED VIEW agg_matchup_item_timeline AS
        WITH scope AS (
            SELECT w.patch, w.member_patches, w.platforms
            FROM counter_patch_window w
            JOIN agg_serving_patch s ON s.patch = w.patch
            WHERE w.band = 'HIGH'
        ), first_buys AS (
            SELECT
                scope.patch          AS patch,
                lm.role             AS role,
                lm.champion_id      AS champion_id,
                lm.opponent_id      AS opponent_id,
                ie.item_id          AS item_id,
                ie.match_id         AS match_id,
                min(ie.ts_ms)       AS ts_ms
            FROM scope
            JOIN lane_matchup lm
              ON lm.patch = ANY(scope.member_patches)
             AND lm.platform = ANY(scope.platforms)
             AND lm.band = 'HIGH'
            JOIN match m
              ON m.match_id = lm.match_id
             AND m.is_corpus
            JOIN item_event ie
              ON ie.match_id = lm.match_id
             AND ie.participant_id = lm.participant_id
            GROUP BY 1, 2, 3, 4, 5, 6
        )
        SELECT
            patch, role, champion_id, opponent_id, item_id,
            count(*)::bigint AS games,
            (percentile_cont(0.5) WITHIN GROUP (ORDER BY ts_ms))::bigint AS median_ms,
            (percentile_cont(0.25) WITHIN GROUP (ORDER BY ts_ms))::bigint AS p25_ms,
            (percentile_cont(0.75) WITHIN GROUP (ORDER BY ts_ms))::bigint AS p75_ms
        FROM first_buys
        GROUP BY 1, 2, 3, 4, 5
        WITH DATA
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_agg_matchup_item_timeline "
        "ON agg_matchup_item_timeline "
        "(patch, role, champion_id, opponent_id, item_id)"
    )
    op.execute(
        "CREATE INDEX idx_agg_matchup_item_timeline_pair "
        "ON agg_matchup_item_timeline (patch, role, opponent_id, champion_id)"
    )
