from __future__ import annotations

from scripts.production_status import (
    _configured_ingestion_slices,
    privacy_retention_overdue,
    privacy_retention_query,
)


def test_privacy_retention_query_checks_every_rule_with_grace():
    query = privacy_retention_query()

    assert "FROM viewer_match WHERE fetched_at < now() - INTERVAL '367 days'" in query
    assert "INTERVAL '92 days' AND status IN ('DONE', 'FAILED')) AS jobs" in query
    assert "FROM web_vital_sample WHERE created_at < now() - INTERVAL '32 days'" in query


def test_privacy_retention_overdue_names_only_failing_rules():
    row = {
        "viewer_matches": False,
        "jobs": True,
        "performance_samples": True,
        "feedback": False,
        "rank_snapshots": False,
        "rank_tracking": False,
    }

    assert privacy_retention_overdue(row) == ["jobs", "performance_samples"]


def test_configured_ingestion_slices_only_requires_high_bands_for_core(
    monkeypatch,
):
    monkeypatch.setenv(
        "CORPUS_PLATFORMS",
        "euw1:europe,kr:asia,na1:americas,eun1:europe,sg2:sea",
    )
    monkeypatch.setenv("COUNTER_CORE_PLATFORMS", "euw1,kr,sg2")

    slices = _configured_ingestion_slices()

    assert ("na1", "LOW") in slices
    assert ("na1", "MID") not in slices
    assert ("eun1", "HIGH") not in slices
    assert ("sg2", "LOW") in slices
    assert ("sg2", "MID") in slices
    assert ("sg2", "HIGH") in slices
    assert len(slices) == 11


def test_configured_ingestion_slices_honours_minimal_deployment(monkeypatch):
    monkeypatch.setenv("CORPUS_PLATFORMS", "euw1:europe")
    monkeypatch.setenv("COUNTER_CORE_PLATFORMS", "euw1")

    assert _configured_ingestion_slices() == {
        ("euw1", "LOW"),
        ("euw1", "MID"),
        ("euw1", "HIGH"),
    }
