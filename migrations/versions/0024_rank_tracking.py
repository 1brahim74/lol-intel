"""Opt-in rank tracking, for per-game LP change.

Revision ID: 0024
Revises: 0023

Riot reports only the current rank, never LP gained or lost in a game. A
player who presses "Track my rank" gets a row in rank_tracking, and each time
their history is opened the rank is saved to rank_snapshot (only when it
changed). LP change for a game is the difference between the snapshots on
either side of it, shown only when exactly one game separates them.

Nothing is written for a player who has not opted in. Stopping tracking deletes
both tables' rows for that player.
"""

from alembic import op


revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE rank_tracking (
            puuid TEXT PRIMARY KEY,
            started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            last_seen_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        """
        CREATE TABLE rank_snapshot (
            puuid TEXT NOT NULL,
            queue TEXT NOT NULL CHECK (queue IN ('solo', 'flex')),
            captured_at TIMESTAMPTZ NOT NULL,
            tier TEXT NOT NULL,
            division TEXT,
            lp INTEGER NOT NULL,
            wins INTEGER NOT NULL,
            losses INTEGER NOT NULL,
            PRIMARY KEY (puuid, queue, captured_at)
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS rank_snapshot")
    op.execute("DROP TABLE IF EXISTS rank_tracking")
