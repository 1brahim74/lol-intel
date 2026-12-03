"""Collect what jungle builds need: the jungler's participant id and rune page.

Revision ID: 0036
Revises: 0035

`participant_id` lets the timeline crawler keep the jungler's item purchases
(item_event is keyed by it), and the rune columns mirror lane_matchup's so a
jungle champion page can show builds and runes the same way the lane pages do.
All nullable: rows collected before this migration have none of it, and the
jungle builds read only rows that do. Nothing is backfilled.
"""

from alembic import op


revision = "0036"
down_revision = "0035"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE jungle_game
            ADD COLUMN participant_id SMALLINT,
            ADD COLUMN primary_style  INT,
            ADD COLUMN sub_style      INT,
            ADD COLUMN keystone_id    INT,
            ADD COLUMN perk_ids       INT[]
        """
    )
    op.execute(
        "CREATE INDEX idx_jungle_build ON jungle_game (patch, champion_id) "
        "WHERE participant_id IS NOT NULL"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS idx_jungle_build")
    op.execute(
        """
        ALTER TABLE jungle_game
            DROP COLUMN IF EXISTS participant_id,
            DROP COLUMN IF EXISTS primary_style,
            DROP COLUMN IF EXISTS sub_style,
            DROP COLUMN IF EXISTS keystone_id,
            DROP COLUMN IF EXISTS perk_ids
        """
    )
