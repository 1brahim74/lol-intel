"""Add privacy-minimised detail rows for the player history dashboard.

Revision ID: 0021
Revises: 0020
"""

from alembic import op


revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE viewer_match ADD COLUMN kills SMALLINT NOT NULL DEFAULT 0")
    op.execute("ALTER TABLE viewer_match ADD COLUMN deaths SMALLINT NOT NULL DEFAULT 0")
    op.execute("ALTER TABLE viewer_match ADD COLUMN assists SMALLINT NOT NULL DEFAULT 0")
    op.execute("ALTER TABLE viewer_match ADD COLUMN total_cs SMALLINT NOT NULL DEFAULT 0")
    op.execute("ALTER TABLE viewer_match ADD COLUMN vision_score SMALLINT NOT NULL DEFAULT 0")
    op.execute("ALTER TABLE viewer_match ADD COLUMN gold_earned INT NOT NULL DEFAULT 0")
    op.execute("ALTER TABLE viewer_match ADD COLUMN champion_level SMALLINT NOT NULL DEFAULT 0")
    op.execute("ALTER TABLE viewer_match ADD COLUMN item_ids INT[] NOT NULL DEFAULT '{}'")
    op.execute("ALTER TABLE viewer_match ADD COLUMN summoner_spell_ids INT[] NOT NULL DEFAULT '{}'")
    op.execute("ALTER TABLE viewer_match ADD COLUMN rune_ids INT[] NOT NULL DEFAULT '{}'")
    op.execute(
        "ALTER TABLE viewer_match ADD COLUMN details_collected BOOLEAN NOT NULL DEFAULT false"
    )

    # Older viewer collection saved all ten participants for cache reuse. Keep
    # only players who directly requested a lookup; future collection writes
    # only the requested player's row.
    op.execute(
        "DELETE FROM viewer_match v WHERE NOT EXISTS "
        "(SELECT 1 FROM job j WHERE j.puuid = v.puuid)"
    )
    op.execute("CREATE INDEX ix_viewer_match_fetched_at ON viewer_match (fetched_at)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_viewer_match_fetched_at")
    for column in (
        "details_collected",
        "rune_ids",
        "summoner_spell_ids",
        "item_ids",
        "champion_level",
        "gold_earned",
        "vision_score",
        "total_cs",
        "assists",
        "deaths",
        "kills",
    ):
        op.execute(f"ALTER TABLE viewer_match DROP COLUMN {column}")
