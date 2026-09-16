"""Offline checks for the counter-refresh freshness marker."""

from __future__ import annotations

from pathlib import Path


MIGRATION = (
    Path(__file__).resolve().parents[1]
    / "migrations/versions/0008_counter_refresh_state.py"
).read_text(encoding="utf-8")


def test_refresh_state_is_a_singleton_and_starts_unknown():
    assert 'revision = "0008"' in MIGRATION
    assert 'down_revision = "0007"' in MIGRATION
    assert "CREATE TABLE counter_refresh_state" in MIGRATION
    assert "singleton BOOLEAN PRIMARY KEY" in MIGRATION
    assert "refreshed_at TIMESTAMPTZ" in MIGRATION
    assert "INSERT INTO counter_refresh_state (singleton) VALUES (TRUE)" in MIGRATION


def test_downgrade_removes_only_the_freshness_marker():
    assert "DROP TABLE IF EXISTS counter_refresh_state" in MIGRATION
