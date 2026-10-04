"""Keep aggregate refreshes off the match heap.

Revision ID: 0019
Revises: 0018

Every aggregate joins ``lane_matchup`` to ``match`` only to enforce
``match.is_corpus``.  The primary-key index can find each match id, but it does
not contain that flag, so a cold refresh performs millions of random heap
lookups.  This partial index contains exactly the eligible ids and therefore
lets PostgreSQL satisfy the join with an index-only scan.  ``CONCURRENTLY``
keeps crawler inserts available while the production-sized index is built.
"""

from __future__ import annotations

from alembic import op


revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute(
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_match_corpus_id "
            "ON match (match_id) WHERE is_corpus"
        )


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS idx_match_corpus_id")
