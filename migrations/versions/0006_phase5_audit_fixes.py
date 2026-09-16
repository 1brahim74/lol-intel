"""Phase 5 audit fixes: practical pooling, scoped agreement, gated ACTIVE, index.

Revision ID: 0006
Revises: 0005

0005 is already applied in production, so its semantics are frozen and every
change here is a forward `CREATE OR REPLACE VIEW` (plus one index). Four fixes,
each of which changes what the Counter Finder serves:

  * **Pooling becomes a practical equivalence test.** 0005 pooled when the two
    regions' win rates were *statistically distinguishable*, i.e. when
    `|p_euw - p_kr| < 1.96 * SE_diff`. That is an absence-of-evidence test: with
    enough games two regions differing by a fraction of a point are declared to
    disagree, while a thin sample can hide a real gap. The test now requires the
    whole 95% interval on the difference to sit inside a documented practical
    margin (`POOLING_EQUIVALENCE_MARGIN`, 5 percentage points), so pooling means
    "practically the same", not "not proven different".

  * **The agreement test names its two regions explicitly.** 0005's `per_band`
    CTE counted *all* platforms and required `count(*) = 2`. Adding a third
    corpus platform (`eun1`, say) would make the count 3, drop the band, and
    silently strip the verdict from every champion in it -- turning a
    config-only widening into a regression of the EUW/KR comparison. Scoping
    the CTE to `('euw1', 'kr')` before the count keeps the verdict a deliberate
    two-region test that a third platform cannot break.

  * **An ACTIVE patch must also clear the corpus threshold.** 0005 preferred
    `patch_state.status = 'ACTIVE'` unconditionally, so a freshly promoted
    patch with an empty slice would be served as a page of nothing. The ACTIVE
    branch is now restricted to patches that also clear the 25k-per-band
    `qualifying` CTE, which is what section 9.1's promotion rule already
    promised.

  * **A serving index for the matchup lookup.** The endpoint reads
    `agg_matchup_served` by `(patch, role, opponent_id)`; 0005's unique index
    leads with `platform`, so the filter could not use it. The new index leads
    with the serving predicate.

`agg_matchup_served` and `agg_champion_served` are plain views over
`agg_region_agreement`, so replacing that view in place makes both of them pick
up the scoped, practical test without being replaced themselves. `CREATE OR
REPLACE VIEW` is legal here because the column list is unchanged.
"""

from __future__ import annotations

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


# The two corpus regions section 5.3 compares. Written as a constant because the
# agreement test is exactly a two-region test: the WHERE that scopes the CTE to
# these two is what makes a third platform additive rather than a regression.
CORPUS_REGIONS: tuple[str, ...] = ("euw1", "kr")

# Mirrors lol_intel.counters.models.ACTIVE_PATCH_MIN_MATCHES (section 9.1).
# Inlined for the same reason 0005 inlined it: a migration that imports
# application code breaks when the application changes.
ACTIVE_PATCH_MIN_MATCHES = 25_000

# Mirrors lol_intel.counters.models.POOLING_EQUIVALENCE_MARGIN. 5 percentage
# points: wide enough that noise at the n=150 floor cannot fail the test alone,
# narrow enough that a difference a player would notice does. No other contract
# in the repo names a margin, so this is the conservative default.
POOLING_EQUIVALENCE_MARGIN = 0.05

_REGIONS_SQL = ", ".join(f"'{region}'" for region in CORPUS_REGIONS)

# 0005's definition of the agreement view, kept verbatim so the downgrade
# restores the migration's own semantics rather than a paraphrase of them.
_AGREEMENT_0005 = f"""
CREATE OR REPLACE VIEW agg_region_agreement AS
WITH per_band AS (
    SELECT
        patch, role, champion_id, band,
        max(winrate) FILTER (WHERE platform = '{CORPUS_REGIONS[0]}') AS p_euw,
        max(n)       FILTER (WHERE platform = '{CORPUS_REGIONS[0]}') AS n_euw,
        max(winrate) FILTER (WHERE platform = '{CORPUS_REGIONS[1]}') AS p_kr,
        max(n)       FILTER (WHERE platform = '{CORPUS_REGIONS[1]}') AS n_kr
    FROM agg_champion_band
    GROUP BY 1, 2, 3, 4
    HAVING count(*) = 2
)
SELECT
    patch,
    role,
    champion_id,
    bool_and(
        abs(p_euw - p_kr) <
        1.96::float8 * sqrt(
            p_euw * (1 - p_euw) / n_euw
            + p_kr * (1 - p_kr) / n_kr
        )
    ) AS poolable,
    count(*) AS bands_compared
FROM per_band
GROUP BY 1, 2, 3
HAVING count(*) = 3
"""

# 0005's definition of the serving-patch view, likewise verbatim for the
# downgrade.
_SERVING_PATCH_0005 = f"""
CREATE OR REPLACE VIEW agg_serving_patch AS
WITH qualifying AS (
    SELECT m.patch
    FROM match m
    WHERE m.is_corpus
      AND m.platform IN ({_REGIONS_SQL})
    GROUP BY m.patch
    HAVING count(*) FILTER (WHERE m.band = 'LOW')  >= {ACTIVE_PATCH_MIN_MATCHES}
       AND count(*) FILTER (WHERE m.band = 'MID')  >= {ACTIVE_PATCH_MIN_MATCHES}
       AND count(*) FILTER (WHERE m.band = 'HIGH') >= {ACTIVE_PATCH_MIN_MATCHES}
),
fallback AS (
    SELECT
        m.patch,
        max(m.game_start) AS last_game_start,
        COALESCE(
            NULLIF(
                regexp_replace(split_part(m.patch, '.', 1), '[^0-9]', '', 'g'),
                ''
            )::int,
            0
        ) AS major,
        COALESCE(
            NULLIF(
                regexp_replace(split_part(m.patch, '.', 2), '[^0-9]', '', 'g'),
                ''
            )::int,
            0
        ) AS minor
    FROM match m
    WHERE m.is_corpus
      AND m.platform IN ({_REGIONS_SQL})
      AND m.patch IN (SELECT patch FROM qualifying)
    GROUP BY m.patch
)
SELECT patch
FROM (
    SELECT
        ps.patch,
        0 AS basis_rank,
        NULL::timestamptz AS last_game_start,
        0 AS major,
        0 AS minor
    FROM patch_state ps
    WHERE ps.status = 'ACTIVE'

    UNION ALL

    SELECT f.patch, 1, f.last_game_start, f.major, f.minor
    FROM fallback f
) candidates
ORDER BY
    basis_rank,
    last_game_start DESC NULLS LAST,
    major DESC,
    minor DESC,
    patch DESC
LIMIT 1
"""


def upgrade() -> None:
    # ---------------------------------------------------- scoped + practical --
    # Two changes in one replace: the WHERE restricts the CTE to exactly the two
    # regions the test compares (so a third corpus platform cannot change the
    # count), and `poolable` now requires the whole 95% difference interval to
    # fit inside the practical margin rather than merely excluding zero.
    op.execute(
        f"""
        CREATE OR REPLACE VIEW agg_region_agreement AS
        WITH per_band AS (
            SELECT
                patch, role, champion_id, band,
                max(winrate) FILTER (WHERE platform = '{CORPUS_REGIONS[0]}') AS p_euw,
                max(n)       FILTER (WHERE platform = '{CORPUS_REGIONS[0]}') AS n_euw,
                max(winrate) FILTER (WHERE platform = '{CORPUS_REGIONS[1]}') AS p_kr,
                max(n)       FILTER (WHERE platform = '{CORPUS_REGIONS[1]}') AS n_kr
            FROM agg_champion_band
            WHERE platform IN ({_REGIONS_SQL})
            GROUP BY 1, 2, 3, 4
            HAVING count(*) = 2
        )
        SELECT
            patch,
            role,
            champion_id,
            bool_and(
                abs(p_euw - p_kr)
                + 1.96::float8 * sqrt(
                    p_euw * (1 - p_euw) / n_euw
                    + p_kr * (1 - p_kr) / n_kr
                ) <= {POOLING_EQUIVALENCE_MARGIN}::float8
            ) AS poolable,
            count(*) AS bands_compared
        FROM per_band
        GROUP BY 1, 2, 3
        HAVING count(*) = 3
        """
    )

    # ------------------------------------------------- gated ACTIVE patch --
    # Only difference from 0005 is the `AND ps.patch IN (SELECT patch FROM
    # qualifying)` on the ACTIVE branch: status alone is no longer enough to be
    # served, the slice has to have the sample behind it too.
    op.execute(
        f"""
        CREATE OR REPLACE VIEW agg_serving_patch AS
        WITH qualifying AS (
            SELECT m.patch
            FROM match m
            WHERE m.is_corpus
              AND m.platform IN ({_REGIONS_SQL})
            GROUP BY m.patch
            HAVING count(*) FILTER (WHERE m.band = 'LOW')  >= {ACTIVE_PATCH_MIN_MATCHES}
               AND count(*) FILTER (WHERE m.band = 'MID')  >= {ACTIVE_PATCH_MIN_MATCHES}
               AND count(*) FILTER (WHERE m.band = 'HIGH') >= {ACTIVE_PATCH_MIN_MATCHES}
        ),
        fallback AS (
            SELECT
                m.patch,
                max(m.game_start) AS last_game_start,
                COALESCE(
                    NULLIF(
                        regexp_replace(split_part(m.patch, '.', 1), '[^0-9]', '', 'g'),
                        ''
                    )::int,
                    0
                ) AS major,
                COALESCE(
                    NULLIF(
                        regexp_replace(split_part(m.patch, '.', 2), '[^0-9]', '', 'g'),
                        ''
                    )::int,
                    0
                ) AS minor
            FROM match m
            WHERE m.is_corpus
              AND m.platform IN ({_REGIONS_SQL})
              AND m.patch IN (SELECT patch FROM qualifying)
            GROUP BY m.patch
        )
        SELECT patch
        FROM (
            SELECT
                ps.patch,
                0 AS basis_rank,
                NULL::timestamptz AS last_game_start,
                0 AS major,
                0 AS minor
            FROM patch_state ps
            WHERE ps.status = 'ACTIVE'
              AND ps.patch IN (SELECT patch FROM qualifying)

            UNION ALL

            SELECT f.patch, 1, f.last_game_start, f.major, f.minor
            FROM fallback f
        ) candidates
        ORDER BY
            basis_rank,
            last_game_start DESC NULLS LAST,
            major DESC,
            minor DESC,
            patch DESC
        LIMIT 1
        """
    )

    # ------------------------------------------------------- serving index --
    # `agg_matchup_served` is filtered by patch, role and opponent for every
    # page. The materialised view's unique index leads with `platform`, so the
    # planner could not use it for that predicate; this one leads with the
    # predicate and carries the grouping columns so the scan can stay in the
    # index. A plain (non-unique) index is all that is needed -- CONCURRENTLY
    # still uses the unique index it was created with.
    op.execute(
        """
        CREATE INDEX idx_agg_matchup_band_patch_role_opponent
        ON agg_matchup_band
        (patch, role, opponent_id, platform, champion_id, band)
        """
    )


def downgrade() -> None:
    # The index is this migration's only object; the two views are restored to
    # 0005's definitions rather than dropped, because 0005 created them and the
    # endpoint depends on them.
    op.execute("DROP INDEX IF EXISTS idx_agg_matchup_band_patch_role_opponent")
    op.execute(_SERVING_PATCH_0005)
    op.execute(_AGREEMENT_0005)
