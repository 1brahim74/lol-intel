"""High-elo item purchase timings per lane matchup.

The matchup guide shipped with a curated item list and no timing at all: a
reviewed workbook, with rune samples as small as eight games, that could say
*what* high-elo players buy but never *when*. `item_event` already holds the
answer -- 17.6M `ITEM_PURCHASED` rows across 217k matches, with `ITEM_UNDO`
already rolled back by the timeline parser, and only for the four laners the
corpus tracks.

Two decisions are baked into this view rather than left to callers:

**Timing is the first purchase of an item within a game.** The inner
aggregation takes `min(ts_ms)` per (match, item) before any percentile is
computed, so a player who buys five potions contributes one timing instead of
five. Without that step the median for every consumable collapses toward the
early game and drags the build path with it.

**Scope is the High band's own policy, read from `counter_patch_window`.** High
is the band served from a single patch and the two core regions (migration
0011), which is what makes a build path describe one patch's meta rather than an
average across five patches and five regions. The scope is joined from that view
instead of being written out again here, so if the policy ever widens this
follows it. The serving patch comes from `agg_serving_patch` for the same
reason: the timeline must describe the same slice the win rates above it do.

Percentiles, not just a median: a step shown as "19.4 min" reads as a schedule,
while "19.4 (25-75%: 16.8-22.1)" reads as the distribution it actually is.
"""

from __future__ import annotations

from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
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
            patch,
            role,
            champion_id,
            opponent_id,
            item_id,
            count(*)::bigint AS games,
            (percentile_cont(0.5) WITHIN GROUP (ORDER BY ts_ms))::bigint AS median_ms,
            (percentile_cont(0.25) WITHIN GROUP (ORDER BY ts_ms))::bigint AS p25_ms,
            (percentile_cont(0.75) WITHIN GROUP (ORDER BY ts_ms))::bigint AS p75_ms
        FROM first_buys
        GROUP BY 1, 2, 3, 4, 5
        WITH DATA
        """
    )
    # REFRESH ... CONCURRENTLY requires a unique index, as in 0005 and 0007.
    op.execute(
        "CREATE UNIQUE INDEX uq_agg_matchup_item_timeline "
        "ON agg_matchup_item_timeline "
        "(patch, role, champion_id, opponent_id, item_id)"
    )
    # The endpoint asks for one pair at a time. The unique index above leads with
    # patch and role, so it already serves that predicate, but the pair columns
    # come last; this index puts the pair first for the common lookup.
    op.execute(
        "CREATE INDEX idx_agg_matchup_item_timeline_pair "
        "ON agg_matchup_item_timeline (patch, role, opponent_id, champion_id)"
    )


def downgrade() -> None:
    op.execute("DROP MATERIALIZED VIEW IF EXISTS agg_matchup_item_timeline")
