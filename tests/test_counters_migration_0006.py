"""Offline checks on migration 0006, the Phase 5 audit fixes.

The migration is checked as source text rather than by running it, so the
assertions are on whitespace-collapsed SQL: the file is Python that builds
strings, and a fragment split across two adjacent string literals is one
statement to Postgres and two lines to a reader. The upgrade and downgrade
bodies are isolated before collapsing so an assertion about the *new* view
cannot be satisfied by the 0005 definition kept for the downgrade.

These four fixes all fail silently in production -- a wider test that pools
regions that only look alike, a third platform that quietly strips verdicts, an
ACTIVE patch with no data behind it, and a hot endpoint with no read index --
so each gets an assertion that would fail if the corresponding clause were
removed.
"""

from __future__ import annotations

import math
from pathlib import Path

from lol_intel.counters.models import BANDS, POOLING_EQUIVALENCE_MARGIN
from lol_intel.counters.store import CORPUS_REGIONS

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = (
    ROOT / "migrations/versions/0006_phase5_audit_fixes.py"
).read_text(encoding="utf-8")


def _collapse(source: str) -> str:
    """Strip comment lines and whitespace-collapse the rest.

    Comments carry the reasoning and often name the very words the assertions
    search for, so a match only means the SQL says it if they are removed.
    """
    lines = [
        line for line in source.splitlines() if not line.strip().startswith("#")
    ]
    return " ".join(" ".join(lines).split())


UPGRADE_SQL = _collapse(
    MIGRATION.split("def upgrade() -> None:", 1)[1].split(
        "def downgrade() -> None:", 1
    )[0]
)
DOWNGRADE_SQL = _collapse(MIGRATION.split("def downgrade() -> None:", 1)[1])


def _restore_body(marker: str) -> str:
    """The collapsed body of one 0005 restore constant.

    The downgrade *executes* these constants rather than repeating their SQL, so
    checking the downgrade alone would only prove it calls something. Reading
    the constants themselves is what proves the restore is 0005's semantics.
    """
    body = MIGRATION.split(marker, 1)[1].split('"""', 1)[0]
    return _collapse(body)


RESTORED_AGREEMENT = _restore_body('_AGREEMENT_0005 = f"""')
RESTORED_SERVING_PATCH = _restore_body('_SERVING_PATCH_0005 = f"""')


# ------------------------------------------------------------- identity --


def test_it_is_a_forward_migration_from_0005():
    # 0005 is applied in production; editing it would desync the servers that
    # already ran it, so every fix has to arrive as 0006.
    assert 'revision = "0006"' in MIGRATION
    assert 'down_revision = "0005"' in MIGRATION


# ------------------------------------------------- pooling is practical --


def test_pooling_requires_a_documented_five_point_margin():
    # The audit's conservative default. No other contract names a margin, so if
    # this number moves it has to move deliberately in both places.
    assert POOLING_EQUIVALENCE_MARGIN == 0.05
    assert "POOLING_EQUIVALENCE_MARGIN = 0.05" in MIGRATION


def test_pooling_requires_the_whole_difference_interval_inside_the_margin():
    # `point + half-width <= margin` is the equivalence test: the CI on the
    # difference must sit entirely inside the margin, not merely exclude zero.
    # The 0.05 test from 0005 (`|d| < 1.96 * SE`) is exactly what this replaces.
    assert "abs(p_euw - p_kr) + 1.96::float8 * sqrt(" in UPGRADE_SQL
    assert ") <= {POOLING_EQUIVALENCE_MARGIN}" in UPGRADE_SQL
    assert "p_euw * (1 - p_euw) / n_euw + p_kr * (1 - p_kr) / n_kr" in UPGRADE_SQL
    # And the old, weaker test is not what the upgraded view runs.
    assert "abs(p_euw - p_kr) < 1.96::float8 * sqrt(" not in UPGRADE_SQL


# ------------------------------------------ exactly EUW and KR, always --


def test_agreement_scopes_to_euw_and_kr_before_counting_regions():
    # 0005 counted every platform and required count(*) = 2. A third corpus
    # platform makes that 3, drops the band, and strips the verdict from every
    # champion in it -- a config-only widening turning into a regression. The
    # WHERE has to run before the count for the verdict to stay a deliberate
    # two-region test.
    assert CORPUS_REGIONS == ("euw1", "kr")
    assert 'CORPUS_REGIONS: tuple[str, ...] = ("euw1", "kr")' in MIGRATION
    # The view is an f-string, so the source-level SQL retains the interpolation
    # token; Alembic expands it to ('euw1', 'kr') when the migration runs.
    assert "WHERE platform IN ({_REGIONS_SQL})" in UPGRADE_SQL
    assert UPGRADE_SQL.index("WHERE platform IN ({_REGIONS_SQL})") < UPGRADE_SQL.index(
        "HAVING count(*) = 2"
    )
    # Still both regions in the band, and then all three bands: scoping the
    # WHERE must not turn "both regions present" into "at least one".
    assert "HAVING count(*) = 2" in UPGRADE_SQL
    assert "HAVING count(*) = 3" in UPGRADE_SQL
    assert UPGRADE_SQL.index("WHERE platform IN ({_REGIONS_SQL})") < UPGRADE_SQL.index(
        "HAVING count(*) = 3"
    )


def _equivalent(p_euw, n_euw, p_kr, n_kr):
    """The upgraded view's per-band test, in Python."""
    se = math.sqrt(p_euw * (1 - p_euw) / n_euw + p_kr * (1 - p_kr) / n_kr)
    return abs(p_euw - p_kr) + 1.96 * se <= POOLING_EQUIVALENCE_MARGIN


def _verdict(per_band, *, scope_to_two):
    """A model of agg_region_agreement: True, False, or None for no verdict.

    `per_band` is `{band: {platform: (winrate, n)}}`. With `scope_to_two` the
    CTE keeps only the compared regions before it counts, which is what the
    migration's WHERE does.
    """
    if len(per_band) != 3:
        return None
    verdict = True
    for entries in per_band.values():
        rows = {
            platform: value
            for platform, value in entries.items()
            if not scope_to_two or platform in CORPUS_REGIONS
        }
        if len(rows) != 2:
            return None  # the band is not comparable, so there is no verdict
        (_, (p_a, n_a)), (_, (p_b, n_b)) = sorted(rows.items())
        if not _equivalent(p_a, n_a, p_b, n_b):
            verdict = False
    return verdict


def test_a_third_platform_cannot_change_or_erase_the_verdict():
    # One champion agreeing in all three bands on EUW and KR, with a third
    # corpus platform added later by config alone.
    two_region = {
        band: {"euw1": (0.50, 2_000), "kr": (0.505, 2_000)} for band in BANDS
    }
    with_third = {
        band: {**entries, "eun1": (0.50, 2_000)}
        for band, entries in two_region.items()
    }

    # Scoped, the verdict is identical with and without the third platform: it
    # is simply not part of the comparison.
    assert _verdict(two_region, scope_to_two=True) is True
    assert _verdict(with_third, scope_to_two=True) is True

    # Unscoped -- 0005's count over every platform -- each band's count becomes
    # 3, the band is dropped, and the champion loses its verdict entirely: not a
    # wrong answer but a missing one, for every champion a widening touched.
    assert _verdict(with_third, scope_to_two=False) is None


def test_the_margin_rejects_a_difference_the_significance_test_would_pool():
    # 4 points apart on 300 games a side. The old test (`|d| < 1.96 * SE`)
    # called this "no significant difference" because the sample is too small to
    # resolve it; the interval on the difference is ~8 points wide, so the
    # regions are plainly not interchangeable and the margin refuses to pool.
    se = math.sqrt(0.50 * 0.50 / 300 + 0.54 * 0.46 / 300)
    assert abs(0.50 - 0.54) < 1.96 * se  # what 0005 accepted
    assert _equivalent(0.50, 300, 0.54, 300) is False  # what 0006 requires


def test_the_margin_pools_a_difference_whose_interval_is_tight():
    # The same 4-point difference on a real sample: the interval around it is
    # under 1 point, so the whole interval sits inside the 5-point margin.
    assert _equivalent(0.48, 25_000, 0.52, 25_000) is True


# ------------------------------------------------ ACTIVE must qualify --


def test_active_patch_must_also_clear_the_corpus_threshold():
    assert "ACTIVE_PATCH_MIN_MATCHES = 25_000" in MIGRATION
    # The ACTIVE branch now has to be in the qualifying set, so status alone is
    # no longer enough to serve a slice with no data behind it.
    assert (
        "WHERE ps.status = 'ACTIVE' AND ps.patch IN (SELECT patch FROM qualifying)"
        in UPGRADE_SQL
    )
    for band in ("LOW", "MID", "HIGH"):
        assert (
            f"count(*) FILTER (WHERE m.band = '{band}') >= {{ACTIVE_PATCH_MIN_MATCHES}}"
            in UPGRADE_SQL
        ), band


# ------------------------------------------------------ serving index --


def test_read_index_leads_with_the_serving_predicate():
    # The endpoint filters (patch, role, opponent_id); the materialised view's
    # unique index leads with platform, so it cannot serve that lookup.
    assert (
        "CREATE INDEX idx_agg_matchup_band_patch_role_opponent "
        "ON agg_matchup_band "
        "(patch, role, opponent_id, platform, champion_id, band)"
        in UPGRADE_SQL
    )


def test_downgrade_restores_0005_semantics_and_drops_the_index():
    assert "DROP INDEX IF EXISTS idx_agg_matchup_band_patch_role_opponent" in DOWNGRADE_SQL
    # The old significance test and the unconditional ACTIVE branch come back,
    # so a downgrade is the inverse of this migration rather than a half-state.
    assert "op.execute(_AGREEMENT_0005)" in DOWNGRADE_SQL
    assert "op.execute(_SERVING_PATCH_0005)" in DOWNGRADE_SQL
    assert "abs(p_euw - p_kr) < 1.96::float8 * sqrt(" in RESTORED_AGREEMENT
    assert "WHERE platform IN ('euw1', 'kr')" not in RESTORED_AGREEMENT
    assert "WHERE ps.status = 'ACTIVE'" in RESTORED_SERVING_PATCH
    assert "ps.patch IN (SELECT patch FROM qualifying)" not in RESTORED_SERVING_PATCH
