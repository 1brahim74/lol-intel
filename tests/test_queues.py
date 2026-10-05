from __future__ import annotations

from pathlib import Path

from lol_intel.viewer.queues import (
    ALL_MODES,
    MODE_KEYS,
    ROLELESS_MODES,
    TRACKED_QUEUE_IDS,
    VALID_FILTERS,
    mode_for_queue,
)

SRC = Path(__file__).resolve().parents[1] / "src" / "lol_intel"


def test_each_tracked_queue_maps_to_one_mode():
    assert mode_for_queue(420) == "ranked_solo"
    assert mode_for_queue(440) == "ranked_flex"
    assert mode_for_queue(450) == "aram"
    assert mode_for_queue(2400) == "aram_mayhem"
    assert mode_for_queue(1700) == mode_for_queue(1710) == "arena"
    assert all(mode_for_queue(queue) in MODE_KEYS for queue in TRACKED_QUEUE_IDS)
    assert len(TRACKED_QUEUE_IDS) == len(set(TRACKED_QUEUE_IDS))


def test_untracked_queues_have_no_mode():
    # Normal Draft, Blind, Quickplay, Swiftplay, URF, Clash, Swarm.
    for queue in (400, 430, 490, 480, 900, 700, 1810):
        assert mode_for_queue(queue) is None


def test_filters_are_all_plus_every_mode_and_rolelss_modes_are_known():
    assert VALID_FILTERS == {ALL_MODES, *MODE_KEYS}
    assert ROLELESS_MODES <= set(MODE_KEYS)
    assert "ranked_solo" not in ROLELESS_MODES and "ranked_flex" not in ROLELESS_MODES


def test_the_corpus_pipeline_never_imports_the_viewer_mode_list():
    """Tier lists and counters are Ranked Solo/Duo only. ARAM or Arena games
    leaking into a lane win rate would corrupt it, so the crawler and the
    counter code must not reach for the viewer's wider queue list."""
    for folder in ("crawler", "counters"):
        for path in (SRC / folder).rglob("*.py"):
            assert "viewer.queues" not in path.read_text(encoding="utf-8"), path.name


def test_the_crawler_still_targets_ranked_solo_only():
    from lol_intel.config import Settings

    settings = Settings(RIOT_API_KEY="k", DATABASE_URL="postgresql://x", _env_file=None)
    assert settings.queue_id == 420
