"""Visitor feedback ("Wrong? Tell me").

Revision ID: 0028
Revises: 0027

A short anonymous message about a mistake on a page. Deleted after 180 days by
the daily privacy prune.
"""

from alembic import op


revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE feedback (
            id BIGSERIAL PRIMARY KEY,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            path TEXT NOT NULL CHECK (length(path) BETWEEN 1 AND 200),
            context TEXT CHECK (context IS NULL OR length(context) <= 120),
            message TEXT NOT NULL CHECK (length(message) BETWEEN 3 AND 1000),
            contact TEXT CHECK (contact IS NULL OR length(contact) <= 100)
        )
        """
    )
    op.execute("CREATE INDEX ix_feedback_created ON feedback (created_at DESC)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS feedback")
