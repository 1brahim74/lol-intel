"""Jungler-vs-jungler games per patch (the matchups on jungle champion pages).

Revision ID: 0034
Revises: 0033

One row per (patch, jungler, enemy jungler) from `jungle_game`, servers and
rank bands summed. The jungle review found single pairs mostly noise at small
samples, so the page pools the newest three patches, needs 500 games per pair
and only lists a pair whose interval clears the champion's own average.
"""

from alembic import op


revision = "0034"
down_revision = "0033"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE MATERIALIZED VIEW agg_jungle_matchup AS
        SELECT
            jg.patch,
            jg.champion_id,
            jg.enemy_champion_id,
            count(*)                        AS n,
            count(*) FILTER (WHERE jg.win)  AS wins
        FROM jungle_game jg
        JOIN match m USING (match_id)
        WHERE m.is_corpus
        GROUP BY 1, 2, 3
        WITH DATA
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_agg_jungle_matchup "
        "ON agg_jungle_matchup (patch, champion_id, enemy_champion_id)"
    )


def downgrade() -> None:
    op.execute("DROP MATERIALIZED VIEW IF EXISTS agg_jungle_matchup")
