"""Record requested champion-and-role combinations that are not yet served."""

from __future__ import annotations

from alembic import op


revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE requested_unavailable_champion (
            champion_id        INT NOT NULL,
            role               TEXT NOT NULL CHECK (role IN ('TOP', 'MIDDLE')),
            request_count      INT NOT NULL DEFAULT 0 CHECK (request_count >= 0),
            first_requested_at TIMESTAMPTZ NOT NULL,
            last_requested_at  TIMESTAMPTZ NOT NULL,
            PRIMARY KEY (champion_id, role)
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS requested_unavailable_champion")
