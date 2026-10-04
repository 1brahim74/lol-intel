"""Remove raw timeline tables from the serving database.

Revision ID: 0020
Revises: 0019

Production auditing found that ``lane_event`` and ``timeline_frame`` occupied
about 71 GB while no API, aggregate, worker, or page read either table. The
crawler now derives the lane boundary in memory and retains only item purchase
events, which are consumed by build cards.

This migration is intentionally separate from the crawler change. Deploy the
new crawler first so the tables stop growing, then apply this migration only
after a physical backup has passed restore verification.
"""

from __future__ import annotations

from alembic import op


revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DROP TABLE IF EXISTS lane_event")
    op.execute("DROP TABLE IF EXISTS timeline_frame")


def downgrade() -> None:
    # A downgrade restores compatibility for an older crawler, but historical
    # rows remain in the verified physical backup rather than being fabricated.
    op.execute(
        """
        CREATE TABLE timeline_frame (
            match_id       TEXT     NOT NULL,
            participant_id SMALLINT NOT NULL,
            minute         SMALLINT NOT NULL,
            total_gold     INT      NOT NULL,
            current_gold   INT      NOT NULL,
            xp             INT      NOT NULL,
            minions_killed SMALLINT NOT NULL,
            level          SMALLINT NOT NULL,
            pos_x          INT,
            pos_y          INT,
            PRIMARY KEY (match_id, participant_id, minute)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE lane_event (
            match_id   TEXT     NOT NULL,
            ts_ms      INT      NOT NULL,
            event_type TEXT     NOT NULL,
            actor_id   SMALLINT,
            victim_id  SMALLINT,
            pos_x      INT,
            pos_y      INT,
            payload    JSONB
        )
        """
    )
    op.execute("CREATE INDEX idx_lane_event ON lane_event (match_id, event_type)")
