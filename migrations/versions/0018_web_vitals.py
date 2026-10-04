"""Store short-retention anonymous Core Web Vitals samples.

Revision ID: 0018
Revises: 0017
"""

from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE web_vital_sample (
            id BIGSERIAL PRIMARY KEY,
            metric TEXT NOT NULL CHECK (metric IN ('LCP', 'INP', 'CLS')),
            value DOUBLE PRECISION NOT NULL CHECK (value >= 0),
            rating TEXT NOT NULL CHECK (rating IN ('good', 'needs-improvement', 'poor')),
            path TEXT NOT NULL CHECK (length(path) BETWEEN 1 AND 200),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_web_vital_metric_created "
        "ON web_vital_sample (metric, created_at DESC)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS web_vital_sample")
