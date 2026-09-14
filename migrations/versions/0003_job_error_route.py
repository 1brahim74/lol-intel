"""Job error and route fields (Sprint 3, S3-C)."""

from __future__ import annotations

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE job ADD COLUMN error TEXT")
    op.execute("ALTER TABLE job ADD COLUMN route TEXT")
    op.execute(
        "ALTER TABLE job ADD COLUMN updated_at TIMESTAMPTZ NOT NULL DEFAULT now()"
    )
    op.execute(
        "ALTER TABLE job ADD CONSTRAINT job_status_check "
        "CHECK (status IN ('QUEUED', 'RUNNING', 'DONE', 'FAILED'))"
    )
    op.execute("CREATE INDEX idx_job_puuid_created ON job (puuid, created_at)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS idx_job_puuid_created")
    op.execute("ALTER TABLE job DROP CONSTRAINT IF EXISTS job_status_check")
    op.execute("ALTER TABLE job DROP COLUMN IF EXISTS updated_at")
    op.execute("ALTER TABLE job DROP COLUMN IF EXISTS route")
    op.execute("ALTER TABLE job DROP COLUMN IF EXISTS error")
