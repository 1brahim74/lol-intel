"""Regression checks for mature-patch rollover restoration."""

from __future__ import annotations

import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MIGRATION = (
    ROOT / "migrations/versions/0016_restore_mature_patch_rollover.py"
).read_text(encoding="utf-8")


def _statements(section: str) -> str:
    body = MIGRATION.split(f"def {section}()")[1].split("\ndef ")[0]
    lines = "\n".join(
        line for line in body.splitlines() if not line.strip().startswith("#")
    )
    return re.sub(r"\s+", " ", lines)


UPGRADE = _statements("upgrade")
DOWNGRADE = _statements("downgrade")


def test_it_follows_0015():
    assert 'revision = "0016"' in MIGRATION
    assert 'down_revision = "0015"' in MIGRATION


def test_readiness_counts_the_exact_patch_not_its_multi_patch_window():
    assert "FROM match m" in UPGRADE
    assert "GROUP BY m.patch" in UPGRADE
    assert "member_patches" not in UPGRADE
    assert "start_patch" not in UPGRADE
    assert "end_patch" not in UPGRADE


def test_every_band_must_reach_the_full_promotion_floor():
    assert "ACTIVE_PATCH_MIN_MATCHES = 25_000" in MIGRATION
    for band in ("LOW", "MID", "HIGH"):
        assert (
            f"count(*) FILTER (WHERE m.band = '{band}') "
            ">= {ACTIVE_PATCH_MIN_MATCHES}"
        ) in UPGRADE


def test_only_the_all_servers_core_corpus_decides_global_promotion():
    assert "m.is_corpus" in UPGRADE
    assert "m.platform IN ({CORE_REGIONS})" in UPGRADE
    assert "CORE_REGIONS = \"'euw1', 'kr'\"" in MIGRATION


def test_newest_qualifying_patch_wins_by_time_not_lexical_version():
    assert "max(m.game_start) AS last_game_start" in UPGRADE
    assert "major DESC, minor DESC" in UPGRADE
    assert "ORDER BY last_game_start DESC NULLS LAST" in UPGRADE


def test_downgrade_restores_0010s_early_window_rule():
    assert "FROM counter_patch_window" in DOWNGRADE
    assert "HAVING count(DISTINCT band) = 3" in DOWNGRADE
