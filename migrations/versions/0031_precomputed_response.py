"""Finished API answers, computed after each counters refresh.

Revision ID: 0031
Revises: 0030

Counters, tier list, shortcut and champion-build answers only change when the
refresh job runs, yet each one took seconds of database work to assemble on
request. The refresh (on the worker host) now builds every common answer once
and stores it here under a request key such as "counters:MIDDLE:MID:103"; the
site reads it through its replica with one primary-key lookup. Rare requests
still fall back to building the answer live.
"""

from alembic import op


revision = "0031"
down_revision = "0030"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE precomputed_response (
            key          TEXT        PRIMARY KEY,
            body         JSONB       NOT NULL,
            computed_at  TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS precomputed_response")
