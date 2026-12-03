"""Support-vs-support games per patch (the lane matchups on support champion pages).

Revision ID: 0035
Revises: 0034

One row per (patch, support, enemy support) from `bot_lane_game`, servers and
rank bands summed. Same rules as the jungle pages (0034): the page pools the
newest three patches, needs 500 games per pair and lists a pair only when its
interval clears the support's own average.
"""

from alembic import op


revision = "0035"
down_revision = "0034"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE MATERIALIZED VIEW agg_support_matchup AS
        SELECT
            bl.patch,
            bl.support_id                   AS champion_id,
            bl.enemy_support_id             AS enemy_champion_id,
            count(*)                        AS n,
            count(*) FILTER (WHERE bl.win)  AS wins
        FROM bot_lane_game bl
        JOIN match m USING (match_id)
        WHERE m.is_corpus
        GROUP BY 1, 2, 3
        WITH DATA
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_agg_support_matchup "
        "ON agg_support_matchup (patch, champion_id, enemy_champion_id)"
    )


def downgrade() -> None:
    op.execute("DROP MATERIALIZED VIEW IF EXISTS agg_support_matchup")
