"""Offline checks on migration 0013, the item purchase timeline view.

Read as source text like the other migration tests. Three properties carry the
whole feature, and each fails silently rather than loudly if it is ever removed:

  * the FIRST purchase per game is what gets a percentile, so five potions in
    one game are one timing and cannot drag the build path earlier;
  * the scope is read from `counter_patch_window` and `agg_serving_patch`
    instead of being written out again, so the view follows the High policy if
    that policy ever changes;
  * High band only -- the single-patch, two-region band -- which is what makes a
    build path describe one patch's meta.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = (
    ROOT / "migrations/versions/0013_matchup_item_timeline.py"
).read_text(encoding="utf-8")

_BODY = MIGRATION.split("def upgrade()")[1].split("def downgrade()")[0]
_STATEMENTS_ONLY = "\n".join(
    line for line in _BODY.splitlines() if not line.strip().startswith("#")
)
UPGRADE = re.sub(r"\s+", " ", _STATEMENTS_ONLY)


def test_it_follows_0012_and_is_additive():
    assert 'revision = "0013"' in MIGRATION
    assert 'down_revision = "0012"' in MIGRATION
    assert "DROP MATERIALIZED VIEW IF EXISTS agg_matchup_item_timeline" in MIGRATION


def test_timing_is_the_first_purchase_within_a_game():
    # Without the inner min(ts_ms) per (match, item), every consumable's median
    # collapses toward the early game and takes the build path with it.
    assert "min(ie.ts_ms)" in UPGRADE
    assert "percentile_cont(0.5)" in UPGRADE
    assert "percentile_cont(0.25)" in UPGRADE
    assert "percentile_cont(0.75)" in UPGRADE


def test_scope_is_read_from_the_policy_rather_than_restated():
    assert "counter_patch_window" in UPGRADE
    assert "agg_serving_patch" in UPGRADE
    assert "w.band = 'HIGH'" in UPGRADE
    assert "lm.band = 'HIGH'" in UPGRADE
    assert "ANY(scope.member_patches)" in UPGRADE
    assert "ANY(scope.platforms)" in UPGRADE


def test_only_corpus_matches_feed_it():
    assert "m.is_corpus" in UPGRADE


def test_it_is_created_populated_with_the_index_a_concurrent_refresh_needs():
    assert "WITH DATA" in UPGRADE
    assert "WITH NO DATA" not in UPGRADE
    assert "CREATE UNIQUE INDEX uq_agg_matchup_item_timeline" in UPGRADE
    assert "(patch, role, champion_id, opponent_id, item_id)" in UPGRADE
    assert "REFRESH" not in UPGRADE.upper()
