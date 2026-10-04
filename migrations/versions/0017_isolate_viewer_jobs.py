"""Persist viewer job inputs for the dedicated worker.

Revision ID: 0017
Revises: 0016
"""

from alembic import op
import sqlalchemy as sa

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "job",
        sa.Column("tag_line", sa.Text(), nullable=False, server_default=""),
    )
    op.add_column(
        "job",
        sa.Column(
            "full_history", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
    )
    op.create_index(
        "ix_job_queued_created",
        "job",
        ["created_at"],
        postgresql_where=sa.text("status = 'QUEUED'"),
    )


def downgrade() -> None:
    op.drop_index("ix_job_queued_created", table_name="job")
    op.drop_column("job", "full_history")
    op.drop_column("job", "tag_line")
