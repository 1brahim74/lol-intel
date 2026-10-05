"""Record which queue each viewer match came from.

Revision ID: 0023
Revises: 0022

Deep History now tracks Ranked Flex, ARAM, ARAM Mayhem, and Arena beside
Ranked Solo/Duo, and lets the visitor filter by mode. Every viewer row stored
before this migration came from Ranked Solo/Duo (queue 420), so that is the
column default and no backfill is needed. A constant default on a NOT NULL
column is a catalog-only change in PostgreSQL 11+, so the table is not rewritten.

Only viewer_match changes. The corpus tables (match, lane_matchup) keep their
ranked-solo-only meaning.
"""

from alembic import op


revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE viewer_match ADD COLUMN queue_id SMALLINT NOT NULL DEFAULT 420"
    )


def downgrade() -> None:
    # Rows from other queues cannot be shown without the column; drop them so
    # the older code does not present ARAM games as ranked ones.
    op.execute("DELETE FROM viewer_match WHERE queue_id <> 420")
    op.execute("ALTER TABLE viewer_match DROP COLUMN queue_id")
