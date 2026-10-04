from __future__ import annotations

from scripts.production_status import _configured_ingestion_slices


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
