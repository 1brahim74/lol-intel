"""Jungle champion win rates per server, patch and rank band (the jungle tier list).

Revision ID: 0032
Revises: 0031

One row per (platform, patch, champion, band) from `jungle_game`, each team's
jungler counted once per game. No sample floor here: the store sums servers
and bands first and applies the floor to the totals, the same "sum first,
divide once" rule as the lane tier list. Refreshed with the other views.
"""

from alembic import op


revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE MATERIALIZED VIEW agg_jungle_champion_band AS
        SELECT
            jg.platform,
            jg.patch,
            jg.champion_id,
            jg.band,
            count(*)                        AS n,
            count(*) FILTER (WHERE jg.win)  AS wins
        FROM jungle_game jg
        JOIN match m USING (match_id)
        WHERE m.is_corpus
        GROUP BY 1, 2, 3, 4
        WITH DATA
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_agg_jungle_champion_band "
        "ON agg_jungle_champion_band (platform, patch, champion_id, band)"
    )


def downgrade() -> None:
    op.execute("DROP MATERIALIZED VIEW IF EXISTS agg_jungle_champion_band")
