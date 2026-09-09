"""RedisWindowStore tests.

The point of these is differential: RedisWindowStore and InMemoryWindowStore
must answer every query identically. Tests run against the in-memory store and
production runs against Redis, so any disagreement between them is a bug that
tests are structurally incapable of catching.

A minimal fake Redis is used rather than a real one so the suite needs no
infrastructure. It implements only the four sorted-set commands the store uses,
including the "(" exclusive-bound syntax -- which is exactly the detail most
likely to be wrong.
"""

from __future__ import annotations

import pytest

from lol_intel.riot.rate_limiter import InMemoryWindowStore, RedisWindowStore


def _bound(raw, default_inf: float):
    """Parse a Redis score bound: '-inf', '+inf', '(1.5', '1.5'."""
    if isinstance(raw, (int, float)):
        return float(raw), True
    text = str(raw)
    if text in ("-inf", "+inf", "inf"):
        return (float("-inf") if text == "-inf" else float("inf")), True
    if text.startswith("("):
        return float(text[1:]), False  # exclusive
    return float(text), True  # inclusive


class FakeRedis:
    """Just enough Redis: zadd, zcount, zrangebyscore, zremrangebyscore, expire."""

    def __init__(self) -> None:
        self.sets: dict[str, dict[str, float]] = {}
        self.ttls: dict[str, int] = {}

    def zadd(self, key: str, mapping: dict[str, float]) -> None:
        self.sets.setdefault(key, {}).update(mapping)

    def expire(self, key: str, ttl: int) -> None:
        self.ttls[key] = ttl

    def _matching(self, key: str, lo, hi):
        lo_v, lo_inc = _bound(lo, float("-inf"))
        hi_v, hi_inc = _bound(hi, float("inf"))
        out = []
        for member, score in self.sets.get(key, {}).items():
            if (score >= lo_v if lo_inc else score > lo_v) and (
                score <= hi_v if hi_inc else score < hi_v
            ):
                out.append((member, score))
        out.sort(key=lambda kv: kv[1])
        return out

    def zcount(self, key: str, lo, hi) -> int:
        return len(self._matching(key, lo, hi))

    def zrangebyscore(self, key, lo, hi, start=0, num=None, withscores=False):
        rows = self._matching(key, lo, hi)[start:]
        if num is not None:
            rows = rows[:num]
        return rows if withscores else [m for m, _ in rows]

    def zremrangebyscore(self, key: str, lo, hi) -> int:
        doomed = self._matching(key, lo, hi)
        bucket = self.sets.get(key, {})
        for member, _ in doomed:
            bucket.pop(member, None)
        return len(doomed)


KEY = "rl:europe:app"


@pytest.fixture
def stores():
    return InMemoryWindowStore(), RedisWindowStore(FakeRedis())


class TestEquivalence:
    def test_counts_agree(self, stores):
        mem, red = stores
        for ts in (1.0, 2.0, 3.0, 4.0, 5.0):
            mem.record(KEY, ts)
            red.record(KEY, ts)

        for cutoff in (0.0, 1.0, 2.5, 5.0, 10.0):
            assert mem.count_since(KEY, cutoff) == red.count_since(KEY, cutoff), (
                f"stores disagree at cutoff {cutoff}"
            )

    def test_cutoff_is_exclusive_in_both(self, stores):
        """bisect_right vs '(' -- the detail most likely to be wrong."""
        mem, red = stores
        mem.record(KEY, 5.0)
        red.record(KEY, 5.0)

        assert mem.count_since(KEY, 5.0) == 0
        assert red.count_since(KEY, 5.0) == 0
        assert mem.count_since(KEY, 4.999) == 1
        assert red.count_since(KEY, 4.999) == 1

    def test_oldest_agrees(self, stores):
        mem, red = stores
        for ts in (10.0, 20.0, 30.0):
            mem.record(KEY, ts)
            red.record(KEY, ts)

        assert mem.oldest_since(KEY, 0.0) == red.oldest_since(KEY, 0.0) == 10.0
        assert mem.oldest_since(KEY, 15.0) == red.oldest_since(KEY, 15.0) == 20.0
        assert mem.oldest_since(KEY, 99.0) is None
        assert red.oldest_since(KEY, 99.0) is None

    def test_prune_agrees(self, stores):
        mem, red = stores
        for ts in (1.0, 2.0, 3.0, 4.0):
            mem.record(KEY, ts)
            red.record(KEY, ts)

        mem.prune(KEY, 2.0)
        red.prune(KEY, 2.0)

        assert mem.count_since(KEY, 0.0) == red.count_since(KEY, 0.0) == 2

    def test_duplicate_timestamps_both_retained(self, stores):
        """Reconciliation records several entries sharing a timestamp.

        In Redis a sorted-set member must be unique or ZADD overwrites the
        score -- collapsing padding into a single entry and silently
        under-counting. The store appends a nonce for exactly this.
        """
        mem, red = stores
        for _ in range(5):
            mem.record(KEY, 7.0)
            red.record(KEY, 7.0)

        assert mem.count_since(KEY, 0.0) == 5
        assert red.count_since(KEY, 0.0) == 5

    def test_empty_key_agrees(self, stores):
        mem, red = stores
        assert mem.count_since("nothing", 0.0) == red.count_since("nothing", 0.0) == 0
        assert mem.oldest_since("nothing", 0.0) is None
        assert red.oldest_since("nothing", 0.0) is None
        mem.prune("nothing", 1.0)
        red.prune("nothing", 1.0)  # must not raise


class TestRedisSpecifics:
    def test_sets_a_ttl_so_idle_regions_do_not_leak(self):
        fake = FakeRedis()
        RedisWindowStore(fake, ttl_seconds=3600).record(KEY, 1.0)
        assert fake.ttls[KEY] == 3600

    def test_members_are_unique_per_record(self):
        fake = FakeRedis()
        store = RedisWindowStore(fake)
        for _ in range(3):
            store.record(KEY, 1.0)
        assert len(fake.sets[KEY]) == 3
