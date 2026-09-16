"""Serve Counter Finder statistics from two adjacent patches.

Direct lane pairs are inherently sparse: even a healthy crawler records only a
handful of games for most champion-vs-champion, role and band cells in a single
patch.  This migration keeps the original per-patch aggregates intact and adds
a second, explicitly named set for a rolling two-patch window.  The API serves
only these window aggregates, so a value labelled ``16.17–16.18`` never
pretends to be a single-patch result.

The window requires adjacent minor versions in the same major version.  It
therefore cannot silently combine 16.18 with an old 16.16 corpus when 16.17 is
missing.  Builds and runes are not read by these aggregates and retain their
existing High-rank, current-patch policy.
"""

from __future__ import annotations

from alembic import op


revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


MIN_BAND_SAMPLE = 150
ACTIVE_WINDOW_MIN_MATCHES = 25_000
CORPUS_REGIONS = ("euw1", "kr")
REGIONS_SQL = ", ".join(f"'{region}'" for region in CORPUS_REGIONS)


def upgrade() -> None:
    # This view is the sole definition of a window.  The label is part of the
    # grouping key and is returned to the client, which makes the two included
    # patches visible rather than an implementation detail.
    op.execute(
        """
        CREATE VIEW counter_patch_window AS
        WITH patches AS (
            SELECT
                m.patch,
                max(m.game_start) AS last_game_start,
                NULLIF(regexp_replace(split_part(m.patch, '.', 1), '[^0-9]', '', 'g'), '')::int AS major,
                NULLIF(regexp_replace(split_part(m.patch, '.', 2), '[^0-9]', '', 'g'), '')::int AS minor
            FROM match m
            WHERE m.is_corpus
            GROUP BY m.patch
        )
        SELECT
            previous.patch AS start_patch,
            current.patch AS end_patch,
            previous.patch || '–' || current.patch AS patch,
            current.last_game_start
        FROM patches current
        JOIN patches previous
          ON previous.major = current.major
         AND previous.minor = current.minor - 1
        """
    )

    op.execute(
        f"""
        CREATE MATERIALIZED VIEW agg_counter_window_champion_band AS
        SELECT
            lm.platform, w.patch, lm.role, lm.champion_id, lm.band,
            count(*)::bigint AS n,
            count(*) FILTER (WHERE lm.win)::bigint AS wins,
            avg(lm.win::int)::float8 AS winrate,
            1.96::float8 * sqrt(avg(lm.win::int)::float8 * (1 - avg(lm.win::int)::float8) / count(*)) AS ci95
        FROM counter_patch_window w
        JOIN lane_matchup lm ON lm.patch IN (w.start_patch, w.end_patch)
        JOIN match m USING (match_id)
        WHERE m.is_corpus
        GROUP BY 1, 2, 3, 4, 5
        HAVING count(*) >= {MIN_BAND_SAMPLE}
        WITH DATA
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_agg_counter_window_champion_band "
        "ON agg_counter_window_champion_band (platform, patch, role, champion_id, band)"
    )

    op.execute(
        f"""
        CREATE MATERIALIZED VIEW agg_counter_window_matchup_band AS
        SELECT
            lm.platform, w.patch, lm.role, lm.champion_id, lm.opponent_id, lm.band,
            count(*)::bigint AS n,
            count(*) FILTER (WHERE lm.win)::bigint AS wins,
            avg(lm.win::int)::float8 AS winrate,
            1.96::float8 * sqrt(avg(lm.win::int)::float8 * (1 - avg(lm.win::int)::float8) / count(*)) AS ci95
        FROM counter_patch_window w
        JOIN lane_matchup lm ON lm.patch IN (w.start_patch, w.end_patch)
        JOIN match m USING (match_id)
        WHERE m.is_corpus
        GROUP BY 1, 2, 3, 4, 5, 6
        HAVING count(*) >= {MIN_BAND_SAMPLE}
        WITH DATA
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_agg_counter_window_matchup_band "
        "ON agg_counter_window_matchup_band (platform, patch, role, champion_id, opponent_id, band)"
    )
    op.execute(
        "CREATE INDEX idx_agg_counter_window_matchup_lookup "
        "ON agg_counter_window_matchup_band (patch, role, opponent_id, platform, champion_id, band)"
    )

    op.execute(
        """
        CREATE MATERIALIZED VIEW agg_counter_window_matchup_sample AS
        SELECT
            lm.platform, w.patch, lm.role, lm.champion_id, lm.opponent_id, lm.band,
            count(*)::bigint AS n
        FROM counter_patch_window w
        JOIN lane_matchup lm ON lm.patch IN (w.start_patch, w.end_patch)
        JOIN match m USING (match_id)
        WHERE m.is_corpus
        GROUP BY 1, 2, 3, 4, 5, 6
        WITH DATA
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_agg_counter_window_matchup_sample "
        "ON agg_counter_window_matchup_sample (platform, patch, role, champion_id, opponent_id, band)"
    )
    op.execute(
        "CREATE INDEX idx_agg_counter_window_matchup_sample_lookup "
        "ON agg_counter_window_matchup_sample (patch, role, opponent_id)"
    )

    op.execute(
        f"""
        CREATE VIEW agg_counter_window_region_agreement AS
        WITH per_band AS (
            SELECT patch, role, champion_id, band,
                max(winrate) FILTER (WHERE platform = 'euw1') AS p_euw,
                max(n) FILTER (WHERE platform = 'euw1') AS n_euw,
                max(winrate) FILTER (WHERE platform = 'kr') AS p_kr,
                max(n) FILTER (WHERE platform = 'kr') AS n_kr
            FROM agg_counter_window_champion_band
            WHERE platform IN ({REGIONS_SQL})
            GROUP BY 1, 2, 3, 4
            HAVING count(*) = 2
        )
        SELECT patch, role, champion_id,
            bool_and(abs(p_euw - p_kr) + 1.96::float8 * sqrt(
                p_euw * (1 - p_euw) / n_euw + p_kr * (1 - p_kr) / n_kr
            ) <= 0.05::float8) AS poolable,
            count(*) AS bands_compared
        FROM per_band
        GROUP BY 1, 2, 3
        HAVING count(*) = 3
        """
    )
    for subject, keys in (("champion", "champion_id"), ("matchup", "champion_id, opponent_id")):
        op.execute(
            f"""
            CREATE VIEW agg_counter_window_{subject}_pooled AS
            SELECT patch, role, {keys}, band,
                sum(n)::bigint AS n, sum(wins)::bigint AS wins,
                sum(wins)::float8 / sum(n) AS winrate,
                1.96::float8 * sqrt((sum(wins)::float8 / sum(n)) * (1 - sum(wins)::float8 / sum(n)) / sum(n)) AS ci95
            FROM agg_counter_window_{subject}_band
            WHERE platform IN ({REGIONS_SQL})
            GROUP BY patch, role, {keys}, band
            HAVING count(DISTINCT platform) = 2
            """
        )

    op.execute(
        """
        CREATE VIEW agg_counter_window_champion_served AS
        SELECT patch, role, champion_id, source, band, n, winrate, ci95, poolable
        FROM (
            SELECT r.*, count(*) OVER (PARTITION BY patch, role, champion_id) AS bands_on_basis
            FROM (
                SELECT p.patch, p.role, p.champion_id, 'MAJOR'::text AS source,
                    p.band, p.n, p.winrate, p.ci95, v.poolable
                FROM agg_counter_window_champion_pooled p
                JOIN agg_counter_window_region_agreement v USING (patch, role, champion_id)
                WHERE v.poolable IS TRUE
                UNION ALL
                SELECT b.patch, b.role, b.champion_id, 'EUW'::text AS source,
                    b.band, b.n, b.winrate, b.ci95, v.poolable
                FROM agg_counter_window_champion_band b
                LEFT JOIN agg_counter_window_region_agreement v USING (patch, role, champion_id)
                WHERE b.platform = 'euw1' AND v.poolable IS NOT TRUE
            ) r
        ) g
        WHERE bands_on_basis = 3
        """
    )
    op.execute(
        """
        CREATE VIEW agg_counter_window_matchup_served AS
        SELECT patch, role, champion_id, opponent_id, source, band, n, winrate, ci95, poolable
        FROM (
            SELECT r.*, count(*) OVER (PARTITION BY patch, role, champion_id, opponent_id) AS bands_on_basis
            FROM (
                SELECT p.patch, p.role, p.champion_id, p.opponent_id, 'MAJOR'::text AS source,
                    p.band, p.n, p.winrate, p.ci95, v.poolable
                FROM agg_counter_window_matchup_pooled p
                JOIN agg_counter_window_region_agreement v USING (patch, role, champion_id)
                WHERE v.poolable IS TRUE
                UNION ALL
                SELECT b.patch, b.role, b.champion_id, b.opponent_id, 'EUW'::text AS source,
                    b.band, b.n, b.winrate, b.ci95, v.poolable
                FROM agg_counter_window_matchup_band b
                LEFT JOIN agg_counter_window_region_agreement v USING (patch, role, champion_id)
                WHERE b.platform = 'euw1' AND v.poolable IS NOT TRUE
            ) r
        ) g
        WHERE bands_on_basis = 3
        """
    )
    op.execute(
        f"""
        CREATE VIEW agg_counter_window_serving_patch AS
        WITH qualifying AS (
            SELECT w.patch, max(w.last_game_start) AS last_game_start
            FROM counter_patch_window w
            JOIN match m ON m.patch IN (w.start_patch, w.end_patch)
            WHERE m.is_corpus AND m.platform IN ({REGIONS_SQL})
            GROUP BY w.patch
            HAVING count(*) FILTER (WHERE m.band = 'LOW') >= {ACTIVE_WINDOW_MIN_MATCHES}
               AND count(*) FILTER (WHERE m.band = 'MID') >= {ACTIVE_WINDOW_MIN_MATCHES}
               AND count(*) FILTER (WHERE m.band = 'HIGH') >= {ACTIVE_WINDOW_MIN_MATCHES}
        )
        SELECT patch FROM qualifying
        ORDER BY last_game_start DESC, patch DESC
        LIMIT 1
        """
    )


def downgrade() -> None:
    for view in (
        "agg_counter_window_serving_patch", "agg_counter_window_matchup_served",
        "agg_counter_window_champion_served", "agg_counter_window_matchup_pooled",
        "agg_counter_window_champion_pooled", "agg_counter_window_region_agreement",
    ):
        op.execute(f"DROP VIEW IF EXISTS {view}")
    op.execute("DROP MATERIALIZED VIEW IF EXISTS agg_counter_window_matchup_sample")
    op.execute("DROP MATERIALIZED VIEW IF EXISTS agg_counter_window_matchup_band")
    op.execute("DROP MATERIALIZED VIEW IF EXISTS agg_counter_window_champion_band")
    op.execute("DROP VIEW IF EXISTS counter_patch_window")
