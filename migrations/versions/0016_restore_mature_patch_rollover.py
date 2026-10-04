"""Keep serving the previous patch while a new patch is still collecting.

Migration 0010 accidentally weakened ``agg_counter_window_serving_patch`` from
the corpus maturity rule to "the newest patch with a window row for all three
bands".  A window row exists as soon as the first games from a new patch are
ingested.  High uses a one-patch window, so this made the whole site switch to
an almost-empty High slice on patch day even though the previous patch was
still complete and available.

Serving and collection are separate concerns.  The crawler may ingest and the
materialised views may refresh the newest patch immediately, but it becomes the
served patch only after that *exact patch* has at least 25,000 EUW+KR corpus
matches in LOW, MID and HIGH.  Until then the newest older qualifying patch
continues to be served.  No patches are pooled by this readiness test; the
band-specific multi-patch windows are applied only after a mature end patch has
been selected.
"""

from __future__ import annotations

from alembic import op


revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


ACTIVE_PATCH_MIN_MATCHES = 25_000
CORE_REGIONS = "'euw1', 'kr'"


def upgrade() -> None:
    op.execute(
        f"""
        CREATE OR REPLACE VIEW agg_counter_window_serving_patch AS
        WITH qualifying AS (
            SELECT
                m.patch,
                max(m.game_start) AS last_game_start,
                COALESCE(NULLIF(regexp_replace(split_part(m.patch, '.', 1), '[^0-9]', '', 'g'), ''), '0')::int AS major,
                COALESCE(NULLIF(regexp_replace(split_part(m.patch, '.', 2), '[^0-9]', '', 'g'), ''), '0')::int AS minor
            FROM match m
            WHERE m.is_corpus
              AND m.platform IN ({CORE_REGIONS})
            GROUP BY m.patch
            HAVING count(*) FILTER (WHERE m.band = 'LOW')  >= {ACTIVE_PATCH_MIN_MATCHES}
               AND count(*) FILTER (WHERE m.band = 'MID')  >= {ACTIVE_PATCH_MIN_MATCHES}
               AND count(*) FILTER (WHERE m.band = 'HIGH') >= {ACTIVE_PATCH_MIN_MATCHES}
        )
        SELECT patch
        FROM qualifying
        ORDER BY last_game_start DESC NULLS LAST, major DESC, minor DESC, patch DESC
        LIMIT 1
        """
    )


def downgrade() -> None:
    # Restore migration 0010's definition exactly.  This is intentionally the
    # too-early rule fixed above, but a downgrade must reconstruct its parent's
    # schema rather than invent another state.
    op.execute(
        """
        CREATE OR REPLACE VIEW agg_counter_window_serving_patch AS
        SELECT patch
        FROM counter_patch_window
        GROUP BY patch, last_game_start
        HAVING count(DISTINCT band) = 3
        ORDER BY last_game_start DESC, patch DESC
        LIMIT 1
        """
    )
