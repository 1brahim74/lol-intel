"""Offline checks on migration 0015, the per-band champion served view.

Read as source text like the other migration tests. Three properties carry the
whole feature:

  * it reads the *same* pooled/EUW-fallback basis `agg_champion_served`
    already computes for the Executability Gap, so a tier list cannot report a
    different verdict for a champion than the rest of the site does;
  * it drops the all-three-bands gate on purpose, because a tier list answers
    one band at a time;
  * it is a plain view over a materialised one, so it needs no refresh
    schedule of its own.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = (
    ROOT / "migrations/versions/0015_champion_served_by_band.py"
).read_text(encoding="utf-8")


def _statements(section: str) -> str:
    body = MIGRATION.split(f"def {section}()")[1].split("\ndef ")[0]
    lines = "\n".join(
        line for line in body.splitlines() if not line.strip().startswith("#")
    )
    return re.sub(r"\s+", " ", lines)


UPGRADE = _statements("upgrade")
DOWNGRADE = _statements("downgrade")


def test_it_follows_0014():
    assert 'revision = "0015"' in MIGRATION
    assert 'down_revision = "0014"' in MIGRATION


def test_it_is_a_plain_view_not_a_materialised_one():
    assert "CREATE VIEW agg_champion_served_band" in UPGRADE
    assert "MATERIALIZED" not in UPGRADE


def test_it_reads_the_same_two_sources_agg_champion_served_reads():
    assert "FROM agg_champion_pooled p" in UPGRADE
    assert "FROM agg_champion_band b" in UPGRADE
    assert "agg_region_agreement v" in UPGRADE


def test_the_pooled_branch_is_gated_on_the_agreement_verdict():
    assert "v.poolable IS TRUE" in UPGRADE


def test_the_fallback_branch_is_euw_only_and_not_pooled():
    assert "b.platform = 'euw1'" in UPGRADE
    assert "v.poolable IS NOT TRUE" in UPGRADE


def test_it_carries_the_raw_win_count_not_just_the_rate():
    # A patch-to-patch delta's significance test needs wins and n, not a
    # rate that has already been rounded for display.
    assert "p.wins" in UPGRADE and "b.wins" in UPGRADE


def test_it_does_not_require_all_three_bands():
    assert "bands_on_basis" not in UPGRADE


def test_it_is_reversible():
    assert "DROP VIEW IF EXISTS agg_champion_served_band" in DOWNGRADE


def test_nothing_refreshes_it_because_it_is_not_materialised():
    from lol_intel.counters.refresh import MATERIALIZED_VIEWS, SLOW_MATERIALIZED_VIEWS

    assert "agg_champion_served_band" not in MATERIALIZED_VIEWS
    assert "agg_champion_served_band" not in SLOW_MATERIALIZED_VIEWS
