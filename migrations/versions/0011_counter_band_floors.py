"""Set the serving floors to Low 150, Mid 75, and High 25 games."""

from __future__ import annotations

from alembic import op


revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


LOW_REGIONS = "'euw1', 'kr', 'na1', 'eun1', 'sg2'"
CORE_REGIONS = "'euw1', 'kr'"


def _replace_window_view(mid_floor: int, high_floor: int) -> None:
    op.execute(
        f"""
        CREATE OR REPLACE VIEW counter_patch_window AS
        WITH patches AS (
            SELECT m.patch, max(m.game_start) AS last_game_start,
                NULLIF(regexp_replace(split_part(m.patch, '.', 1), '[^0-9]', '', 'g'), '')::int AS major,
                NULLIF(regexp_replace(split_part(m.patch, '.', 2), '[^0-9]', '', 'g'), '')::int AS minor
            FROM match m WHERE m.is_corpus GROUP BY m.patch
        ), policy AS (
            SELECT 'LOW'::tier_band AS band, 5 AS patch_count, 150 AS min_sample, ARRAY[{LOW_REGIONS}]::text[] AS platforms
            UNION ALL SELECT 'MID'::tier_band, 3, {mid_floor}, ARRAY[{CORE_REGIONS}]::text[]
            UNION ALL SELECT 'HIGH'::tier_band, 1, {high_floor}, ARRAY[{CORE_REGIONS}]::text[]
        )
        SELECT current.patch, current.last_game_start, policy.band, policy.min_sample,
               policy.platforms, array_agg(member.patch ORDER BY member.minor) AS member_patches
        FROM patches current CROSS JOIN policy
        JOIN patches member ON member.major = current.major
          AND member.minor BETWEEN current.minor - policy.patch_count + 1 AND current.minor
        GROUP BY current.patch, current.last_game_start, current.major, current.minor,
                 policy.band, policy.min_sample, policy.platforms
        """
    )


def upgrade() -> None:
    _replace_window_view(75, 25)


def downgrade() -> None:
    _replace_window_view(100, 20)
