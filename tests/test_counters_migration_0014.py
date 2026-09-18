"""Offline checks on migration 0014, which drops the item timeline view.

Read as source text like the other migration tests. What matters about a
deletion is not that it deletes -- it is that it can be undone and that nothing
still depends on what went away:

  * `downgrade()` recreates the view 0013 built, unique index and all, so the
    step is reversible rather than one-way;
  * the application no longer refreshes it, because a view that nothing reads
    still costs ~45 seconds of every refresh cycle;
  * builds are clustered per request instead (`counters/builds.py`), which is
    what makes the aggregate unnecessary rather than merely unused.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = (
    ROOT / "migrations/versions/0014_drop_item_timeline_view.py"
).read_text(encoding="utf-8")


def _statements(section: str) -> str:
    body = MIGRATION.split(f"def {section}()")[1].split("\ndef ")[0]
    lines = "\n".join(
        line for line in body.splitlines() if not line.strip().startswith("#")
    )
    return re.sub(r"\s+", " ", lines)


UPGRADE = _statements("upgrade")
DOWNGRADE = _statements("downgrade")


def test_it_follows_0013():
    assert 'revision = "0014"' in MIGRATION
    assert 'down_revision = "0013"' in MIGRATION


def test_it_drops_the_view_and_tolerates_it_being_gone():
    # IF EXISTS because a database restored from before 0013, or one where the
    # view was dropped by hand, must still migrate rather than abort.
    assert "DROP MATERIALIZED VIEW IF EXISTS agg_matchup_item_timeline" in UPGRADE


def test_the_drop_is_reversible():
    # A migration that cannot go back is a decision that cannot be revisited.
    assert "CREATE MATERIALIZED VIEW agg_matchup_item_timeline" in DOWNGRADE
    assert "CREATE UNIQUE INDEX uq_agg_matchup_item_timeline" in DOWNGRADE
    # The unique index is what CONCURRENTLY refreshes require; recreating the
    # view without it would restore something the refresh job cannot use.
    assert "(patch, role, champion_id, opponent_id, item_id)" in DOWNGRADE


def test_the_restored_view_still_measures_first_purchases():
    # The property 0013 existed for: five potions in one game are one timing.
    assert "min(ie.ts_ms)" in DOWNGRADE
    assert "percentile_cont(0.5)" in DOWNGRADE


def test_nothing_refreshes_it_any_more():
    from lol_intel.counters.refresh import (
        MATERIALIZED_VIEWS,
        SLOW_MATERIALIZED_VIEWS,
    )

    assert "agg_matchup_item_timeline" not in MATERIALIZED_VIEWS
    assert list(SLOW_MATERIALIZED_VIEWS) == []


def test_what_replaced_it_is_a_pure_function():
    # The view was dropped because clustering moved into Python, where it can be
    # tested against hand-written games. If that stops being true, this drop
    # stops being justified.
    from lol_intel.counters.builds import cluster_builds

    assert cluster_builds([])["builds"] == []
