from __future__ import annotations

from pathlib import Path

from lol_intel.viewer.queues import (
    ALL_MODES,
    MODE_KEYS,
    OTHER_MODE,
    ROLE_MODES,
    VALID_FILTERS,
    mode_for_queue,
)

SRC = Path(__file__).resolve().parents[1] / "src" / "lol_intel"


def test_each_known_queue_maps_to_its_mode():
    assert mode_for_queue(420) == "ranked_solo"
    assert mode_for_queue(440) == "ranked_flex"
    assert mode_for_queue(450) == "aram"
    assert mode_for_queue(2400) == "aram_mayhem"
    assert mode_for_queue(1700) == mode_for_queue(1710) == "arena"


def test_every_normal_queue_is_one_normal_mode():
    # Draft Pick, Blind Pick, Swiftplay, Quickplay.
    for queue in (400, 430, 480, 490):
        assert mode_for_queue(queue) == "normal"


def test_an_unknown_queue_is_other_and_never_dropped():
    # URF, Clash, Swarm, bots, custom games (queue 0), and any future mode.
    for queue in (900, 700, 1810, 830, 0, 99999):
        assert mode_for_queue(queue) == OTHER_MODE


def test_filters_are_all_plus_every_mode():
    assert VALID_FILTERS == {ALL_MODES, *MODE_KEYS}
    assert OTHER_MODE in MODE_KEYS
    assert ROLE_MODES <= set(MODE_KEYS)
    assert {"aram", "aram_mayhem", "arena", OTHER_MODE}.isdisjoint(ROLE_MODES)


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
