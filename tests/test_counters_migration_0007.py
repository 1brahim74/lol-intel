"""Offline checks on migration 0007, the pair sample-count view.

Checked as source text, like `test_counters_migration_0006.py`: the file is
Python that builds SQL strings, so the assertions collapse whitespace and read
the upgrade body only.

This view exists to explain an absence, and two properties are what make it safe
for that. It must NOT apply section 5.2's floor -- that is precisely what
distinguishes it from `agg_matchup_band` -- and it must NOT carry a win rate,
because a rate under the floor is the noise the floor exists to suppress. Each
gets an assertion, since either could later be "helpfully" added by someone
making this view look more like its sibling.

Comment lines are stripped before asserting: this migration explains the floor
and CONCURRENTLY in prose right beside the statements, and a test about the SQL
must not be satisfiable by the sentence explaining the SQL.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = (
    ROOT / "migrations/versions/0007_matchup_sample.py"
).read_text(encoding="utf-8")

_BODY = MIGRATION.split("def upgrade()")[1].split("def downgrade()")[0]
_STATEMENTS_ONLY = "\n".join(
    line for line in _BODY.splitlines() if not line.strip().startswith("#")
)
UPGRADE = re.sub(r"\s+", " ", _STATEMENTS_ONLY)


def test_it_follows_0006_and_is_additive():
    assert 'revision = "0007"' in MIGRATION
    assert 'down_revision = "0006"' in MIGRATION
    assert "DROP MATERIALIZED VIEW IF EXISTS agg_matchup_sample" in MIGRATION


def test_the_floor_is_deliberately_absent():
    assert "CREATE MATERIALIZED VIEW agg_matchup_sample AS" in UPGRADE
    assert "HAVING" not in UPGRADE.upper()


def test_no_win_rate_is_computed_so_none_can_be_served():
    for forbidden in ("winrate", "avg(", "ci95", "FILTER (WHERE lm.win)"):
        assert forbidden not in UPGRADE


def test_the_population_matches_the_band_view_it_is_compared_against():
    # A progress number and the threshold it is compared against have to come
    # from one population, or "142 of 150" is measured on two different scales.
    assert "JOIN match m USING (match_id) WHERE m.is_corpus" in UPGRADE
    assert "GROUP BY 1, 2, 3, 4, 5, 6" in UPGRADE


def test_it_is_created_populated_and_refreshes_nothing_itself():
    assert "WITH DATA" in UPGRADE
    assert "WITH NO DATA" not in UPGRADE
    # A migration cannot refresh concurrently (it runs in a transaction) and
    # does not need to: WITH DATA leaves the view already populated.
    assert "REFRESH" not in UPGRADE.upper()


def test_both_indexes_exist_with_the_keys_each_one_serves():
    assert "CREATE UNIQUE INDEX uq_agg_matchup_sample" in UPGRADE
    assert "(platform, patch, role, champion_id, opponent_id, band)" in UPGRADE
    # The response builder asks by (patch, role, opponent_id); the unique index
    # leads with platform and cannot serve that predicate.
    assert "CREATE INDEX idx_agg_matchup_sample_lookup" in UPGRADE
    assert "(patch, role, opponent_id)" in UPGRADE
