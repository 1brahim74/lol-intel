"""Safety checks for removing write-only timeline archives."""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MIGRATION = (
    ROOT / "migrations/versions/0020_remove_unused_timeline_archives.py"
).read_text(encoding="utf-8")
UPGRADE = MIGRATION.split("def upgrade()")[1].split("def downgrade()")[0]
DOWNGRADE = MIGRATION.split("def downgrade()")[1]


def test_it_follows_0019():
    assert 'revision = "0020"' in MIGRATION
    assert 'down_revision = "0019"' in MIGRATION


def test_only_unused_timeline_tables_are_removed():
    assert "DROP TABLE IF EXISTS lane_event" in UPGRADE
    assert "DROP TABLE IF EXISTS timeline_frame" in UPGRADE
    assert "item_event" not in UPGRADE
    assert "lane_matchup" not in UPGRADE
    assert 'match"' not in UPGRADE


def test_downgrade_restores_empty_compatible_tables():
    assert "CREATE TABLE timeline_frame" in DOWNGRADE
    assert "CREATE TABLE lane_event" in DOWNGRADE
    assert "CREATE INDEX idx_lane_event" in DOWNGRADE
