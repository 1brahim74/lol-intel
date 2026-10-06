"""Keep the serving patch and its predecessor in a one-row table.

Revision ID: 0026

Revises: 0025

Both answers come from scans of the whole match table (about 0.5 s and 1.6 s on
a quiet server, several times that under load), and almost every counters
request needs them. They only change when a patch matures, so the refresh job
now writes them here after each pass and readers do a one-row lookup. Readers
fall back to the scans while the table is empty, so this migration is safe to
apply before the first refresh.
"""

from alembic import op


revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE counter_patch_state (
            singleton BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK (singleton),
            serving_patch TEXT,
            previous_patch TEXT,
            computed_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS counter_patch_state")
