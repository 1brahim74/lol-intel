"""Tie rank tracking to the browser that started it.

Revision ID: 0025
Revises: 0024

Starting tracking issues a random token that only the starting browser keeps.
The server stores its SHA-256 hash here, and stopping tracking must present the
token. Rows created before this migration have no hash and can be stopped by
nobody; they lapse under the 90-day retention rule.
"""

from alembic import op


revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE rank_tracking ADD COLUMN token_hash TEXT")


def downgrade() -> None:
    op.execute("ALTER TABLE rank_tracking DROP COLUMN token_hash")
