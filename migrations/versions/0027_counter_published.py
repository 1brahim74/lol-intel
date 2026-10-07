"""Remember which counters pages have something to publish.

Revision ID: 0027
Revises: 0026

A counters page with no pick that clears the publication rules is thin content,
so the sitemap leaves it out. Working that out means building every enemy's
page (about 0.7 s each, 137 pages), far too slow for a sitemap request. The
refresh job computes it when the patch changes or the answer is six hours old
and stores one row per checked enemy; readers only look it up.
"""

from alembic import op


revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE counter_published (
            role TEXT NOT NULL,
            champion_id INTEGER NOT NULL,
            patch TEXT NOT NULL,
            published BOOLEAN NOT NULL,
            computed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (role, champion_id)
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS counter_published")
