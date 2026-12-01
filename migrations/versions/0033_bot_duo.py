"""Bot-lane duo win rates per patch (the "best supports for each ADC" page).

Revision ID: 0033
Revises: 0032

One row per (patch, ADC, support) from `bot_lane_game`, servers and rank bands
summed: the duo review found pair rates only stable once pooled that widely,
and the page pools the last three patches on top of that. Refreshed with the
other views.
"""

from alembic import op


revision = "0033"
down_revision = "0032"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE MATERIALIZED VIEW agg_bot_duo AS
        SELECT
            bl.patch,
            bl.adc_id,
            bl.support_id,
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
        "CREATE UNIQUE INDEX uq_agg_bot_duo ON agg_bot_duo (patch, adc_id, support_id)"
    )


def downgrade() -> None:
    op.execute("DROP MATERIALIZED VIEW IF EXISTS agg_bot_duo")
