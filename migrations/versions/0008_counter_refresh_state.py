"""Record when the counter materialised views last finished refreshing."""

from __future__ import annotations

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE counter_refresh_state (
            singleton BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK (singleton),
            refreshed_at TIMESTAMPTZ
        )
        """
    )
    # NULL is intentional until the first successful refresh. Claiming the
    # migration time as a refresh time could label old aggregates as current.
    op.execute("INSERT INTO counter_refresh_state (singleton) VALUES (TRUE)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS counter_refresh_state")
