"""Static invariants for the explicit two-patch Counter Finder window."""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MIGRATION = (ROOT / "migrations/versions/0009_two_patch_counter_window.py").read_text(
    encoding="utf-8"
)


def test_window_requires_adjacent_minor_patches_and_labels_both():
    assert "previous.minor = current.minor - 1" in MIGRATION
    assert "previous.patch || '–' || current.patch" in MIGRATION


def test_window_aggregates_keep_corpus_filter_and_refreshable_indexes():
    for name in (
        "agg_counter_window_champion_band",
        "agg_counter_window_matchup_band",
        "agg_counter_window_matchup_sample",
    ):
        assert f"CREATE MATERIALIZED VIEW {name}" in MIGRATION
        assert "WHERE m.is_corpus" in MIGRATION
        assert "WITH DATA" in MIGRATION
    assert "uq_agg_counter_window_champion_band" in MIGRATION
    assert "uq_agg_counter_window_matchup_band" in MIGRATION
    assert "uq_agg_counter_window_matchup_sample" in MIGRATION


def test_window_downgrade_only_removes_window_objects():
    assert "DROP VIEW IF EXISTS counter_patch_window" in MIGRATION
    assert "DROP MATERIALIZED VIEW IF EXISTS agg_counter_window_matchup_sample" in MIGRATION
