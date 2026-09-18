"""Apply the Counter Finder's regional and patch policy per skill band."""

from __future__ import annotations

from alembic import op


revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


LOW_REGIONS = "'euw1', 'kr', 'na1', 'eun1', 'sg2'"
CORE_REGIONS = "'euw1', 'kr'"


def upgrade() -> None:
    for name in (
        "agg_counter_window_serving_patch", "agg_counter_window_matchup_served",
        "agg_counter_window_champion_served", "agg_counter_window_matchup_pooled",
        "agg_counter_window_champion_pooled", "agg_counter_window_region_agreement",
    ):
        op.execute(f"DROP VIEW IF EXISTS {name}")
    for name in (
        "agg_counter_window_matchup_sample", "agg_counter_window_matchup_band",
        "agg_counter_window_champion_band",
    ):
        op.execute(f"DROP MATERIALIZED VIEW IF EXISTS {name}")
    op.execute("DROP VIEW IF EXISTS counter_patch_window")

    op.execute(
        f"""
        CREATE VIEW counter_patch_window AS
        WITH patches AS (
            SELECT m.patch, max(m.game_start) AS last_game_start,
                NULLIF(regexp_replace(split_part(m.patch, '.', 1), '[^0-9]', '', 'g'), '')::int AS major,
                NULLIF(regexp_replace(split_part(m.patch, '.', 2), '[^0-9]', '', 'g'), '')::int AS minor
            FROM match m WHERE m.is_corpus GROUP BY m.patch
        ), policy AS (
            SELECT 'LOW'::tier_band AS band, 5 AS patch_count, 150 AS min_sample, ARRAY[{LOW_REGIONS}]::text[] AS platforms
            UNION ALL SELECT 'MID'::tier_band, 3, 100, ARRAY[{CORE_REGIONS}]::text[]
            UNION ALL SELECT 'HIGH'::tier_band, 1, 20, ARRAY[{CORE_REGIONS}]::text[]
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

    for subject, keys, group_keys, index_columns in (
        ("champion", "lm.champion_id", "1, 2, 3, 4, 5", "platform, patch, role, champion_id, band"),
        ("matchup", "lm.champion_id, lm.opponent_id", "1, 2, 3, 4, 5, 6", "platform, patch, role, champion_id, opponent_id, band"),
    ):
        op.execute(
            f"""
            CREATE MATERIALIZED VIEW agg_counter_window_{subject}_band AS
            SELECT lm.platform, w.patch, lm.role, {keys}, lm.band,
                count(*)::bigint AS n, count(*) FILTER (WHERE lm.win)::bigint AS wins,
                avg(lm.win::int)::float8 AS winrate,
                1.96::float8 * sqrt(avg(lm.win::int)::float8 * (1 - avg(lm.win::int)::float8) / count(*)) AS ci95
            FROM counter_patch_window w
            JOIN lane_matchup lm ON lm.patch = ANY(w.member_patches)
              AND lm.band = w.band AND lm.platform = ANY(w.platforms)
            JOIN match m USING (match_id)
            WHERE m.is_corpus
            GROUP BY {group_keys}
            WITH DATA
            """
        )
        op.execute(
            f"CREATE UNIQUE INDEX uq_agg_counter_window_{subject}_band "
            f"ON agg_counter_window_{subject}_band ({index_columns})"
        )

    op.execute("CREATE INDEX idx_agg_counter_window_matchup_lookup ON agg_counter_window_matchup_band (patch, role, opponent_id, platform, champion_id, band)")
    op.execute(
        """
        CREATE MATERIALIZED VIEW agg_counter_window_matchup_sample AS
        SELECT platform, patch, role, champion_id, opponent_id, band, sum(n)::bigint AS n
        FROM agg_counter_window_matchup_band
        GROUP BY platform, patch, role, champion_id, opponent_id, band
        WITH DATA
        """
    )
    op.execute("CREATE UNIQUE INDEX uq_agg_counter_window_matchup_sample ON agg_counter_window_matchup_sample (platform, patch, role, champion_id, opponent_id, band)")
    op.execute("CREATE INDEX idx_agg_counter_window_matchup_sample_lookup ON agg_counter_window_matchup_sample (patch, role, opponent_id)")

    for subject, keys in (("champion", "champion_id"), ("matchup", "champion_id, opponent_id")):
        op.execute(
            f"""
            CREATE VIEW agg_counter_window_{subject}_pooled AS
            SELECT b.patch, b.role, {keys}, b.band, sum(b.n)::bigint AS n,
                sum(b.wins)::bigint AS wins, sum(b.wins)::float8 / sum(b.n) AS winrate,
                1.96::float8 * sqrt((sum(b.wins)::float8 / sum(b.n)) * (1 - sum(b.wins)::float8 / sum(b.n)) / sum(b.n)) AS ci95
            FROM agg_counter_window_{subject}_band b
            JOIN counter_patch_window w USING (patch, band)
            GROUP BY b.patch, b.role, {keys}, b.band, w.min_sample
            HAVING sum(b.n) >= w.min_sample
            """
        )

    op.execute("CREATE VIEW agg_counter_window_region_agreement AS SELECT NULL::text AS patch, NULL::text AS role, NULL::int AS champion_id, NULL::boolean AS poolable, NULL::bigint AS bands_compared WHERE FALSE")
    for subject, keys in (("champion", "champion_id"), ("matchup", "champion_id, opponent_id")):
        op.execute(f"CREATE VIEW agg_counter_window_{subject}_served AS SELECT patch, role, {keys}, 'POLICY'::text AS source, band, n, winrate, ci95, TRUE AS poolable FROM agg_counter_window_{subject}_pooled")

    op.execute("CREATE VIEW agg_counter_window_serving_patch AS SELECT patch FROM counter_patch_window GROUP BY patch, last_game_start HAVING count(DISTINCT band) = 3 ORDER BY last_game_start DESC, patch DESC LIMIT 1")


def downgrade() -> None:
    for name in (
        "agg_counter_window_serving_patch", "agg_counter_window_matchup_served",
        "agg_counter_window_champion_served", "agg_counter_window_matchup_pooled",
        "agg_counter_window_champion_pooled", "agg_counter_window_region_agreement",
    ):
        op.execute(f"DROP VIEW IF EXISTS {name}")
    for name in (
        "agg_counter_window_matchup_sample", "agg_counter_window_matchup_band",
        "agg_counter_window_champion_band",
    ):
        op.execute(f"DROP MATERIALIZED VIEW IF EXISTS {name}")
    op.execute("DROP VIEW IF EXISTS counter_patch_window")
