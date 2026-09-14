"""Viewer match history table (Sprint 3, S3-B)."""

from __future__ import annotations

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE viewer_match (
            match_id        TEXT        NOT NULL,
            puuid           TEXT        NOT NULL,
            platform        TEXT        NOT NULL,
            champion_id     INT         NOT NULL,
            role            TEXT,
            win             BOOLEAN     NOT NULL,
            game_start      TIMESTAMPTZ NOT NULL,
            game_duration_s INT         NOT NULL,
            fetched_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (match_id, puuid)
        )
        """
    )
    op.execute("CREATE INDEX idx_viewer_match_puuid ON viewer_match (puuid, game_start)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS idx_viewer_match_puuid")
    op.execute("DROP TABLE IF EXISTS viewer_match")
