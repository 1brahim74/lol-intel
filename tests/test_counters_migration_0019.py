"""The refresh-serving index must stay online-buildable and corpus-scoped."""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MIGRATION = (
    ROOT / "migrations" / "versions" / "0019_corpus_match_covering_index.py"
).read_text(encoding="utf-8")


def test_corpus_match_index_is_partial_and_built_concurrently():
    assert 'revision = "0019"' in MIGRATION
    assert 'down_revision = "0018"' in MIGRATION
    assert (
        "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_match_corpus_id" in MIGRATION
    )
    assert "ON match (match_id) WHERE is_corpus" in MIGRATION
    assert "autocommit_block" in MIGRATION


def test_corpus_match_index_downgrade_is_also_online():
    assert (
        "DROP INDEX CONCURRENTLY IF EXISTS idx_match_corpus_id" in MIGRATION
    )
