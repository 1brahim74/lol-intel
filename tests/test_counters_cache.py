"""Offline checks on the counters endpoint's bounded response cache.

The cache is the endpoint's protection against a trivial script driving the same
expensive nested-query read hundreds of times a second, so the two properties
that matter are that it is *bounded* (a ceiling on entries, an expiry on
entries) and that it is *actually a cache* (a repeat within the TTL is a hit).
Both are checked with the fake clock the rest of the suite uses, so the tests
spend no wall time on a TTL.
"""

from __future__ import annotations

import pytest

from lol_intel.counters.cache import BoundedResponseCache
from lol_intel.riot.clock import FakeClock


def make(**overrides) -> tuple[BoundedResponseCache, FakeClock]:
    clock = FakeClock(1_700_000_000)
    cache = BoundedResponseCache(
        clock=clock,
        max_entries=overrides.get("max_entries", 4),
        ttl_seconds=overrides.get("ttl_seconds", 30.0),
    )
    return cache, clock


def test_a_stored_value_is_returned_and_a_miss_is_none():
    cache, _ = make()
    cache.set(("TOP", "LOW", 58), {"patch": "16.17"})
    assert cache.get(("TOP", "LOW", 58)) == {"patch": "16.17"}
    assert cache.get(("TOP", "HIGH", 58)) is None


def test_an_entry_expires_at_the_ttl_boundary():
    cache, clock = make(ttl_seconds=30.0)
    cache.set(("TOP", "LOW", 58), {"patch": "16.17"})
    clock.advance(29.0)
    assert cache.get(("TOP", "LOW", 58)) is not None
    clock.advance(1.5)
    assert cache.get(("TOP", "LOW", 58)) is None
    # An expired entry is dropped, not merely hidden, so it cannot be revived.
    assert len(cache) == 0


def test_the_cache_never_grows_past_max_entries():
    cache, _ = make(max_entries=2)
    for enemy in (1, 2, 3):
        cache.set(("TOP", "LOW", enemy), {"enemy": enemy})
    assert len(cache) == 2


def test_eviction_is_least_recently_used_not_first_in():
    # Reading a key makes it hot: the entry a burst keeps asking for must not be
    # the one evicted by a wave of one-off champions.
    cache, _ = make(max_entries=2)
    cache.set(("TOP", "LOW", 1), "hot")
    cache.set(("TOP", "LOW", 2), "old")
    assert cache.get(("TOP", "LOW", 1)) == "hot"  # refresh #1
    cache.set(("TOP", "LOW", 3), "new")
    assert cache.get(("TOP", "LOW", 1)) == "hot"
    assert cache.get(("TOP", "LOW", 2)) is None
    assert cache.get(("TOP", "LOW", 3)) == "new"


def test_the_bounds_are_exposed_so_the_entrypoint_can_report_them():
    cache, _ = make(max_entries=7, ttl_seconds=12.5)
    assert cache.max_entries == 7
    assert cache.ttl_seconds == 12.5


@pytest.mark.parametrize("max_entries", [0, -1])
def test_a_cache_with_no_room_is_rejected(max_entries):
    with pytest.raises(ValueError, match="max_entries"):
        BoundedResponseCache(clock=FakeClock(), max_entries=max_entries)


@pytest.mark.parametrize("ttl_seconds", [0, -5.0])
def test_a_cache_that_never_hits_is_rejected(ttl_seconds):
    with pytest.raises(ValueError, match="ttl_seconds"):
        BoundedResponseCache(clock=FakeClock(), ttl_seconds=ttl_seconds)
