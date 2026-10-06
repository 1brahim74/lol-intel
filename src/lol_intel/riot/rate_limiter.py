"""Dual-window rate limiter for the Riot API.

This is the component most likely to silently cost weeks of crawl. A crawler
that crashes tells you; a crawler quietly running at 20% of its allowed rate
tells you nothing, and you find out after a month of underfilled data that
cannot be recovered.

Two properties it must have, and both are why this is a sliding-window *log*
rather than fixed-window counters:

  1. No boundary burst. Fixed windows allow 20 requests at t=0.99 and 20 more at
     t=1.01 -- 40 requests in 20ms while both windows report "compliant". That
     is how you eat a 429 believing you obeyed the limit.
  2. Exact wait computation. With timestamps we know precisely when the oldest
     request falls out of the window, so we sleep exactly that long and no more.

Riot enforces two kinds of limit:
  * app limit, per region, across all methods  -- 20/1s and 100/120s on a dev key
  * method limits, per region per endpoint     -- vary, published in headers

The app limit is the binding constraint for a crawler and is what this enforces.
Method keys are recorded alongside it for observability and for future method
limits.
"""

from __future__ import annotations

import bisect
import threading
from typing import Any, Protocol
from uuid import uuid4

from lol_intel.riot.clock import Clock

APP_KEY = "app"


class WindowStore(Protocol):
    """A per-key log of request timestamps."""

    def record(self, key: str, ts: float) -> None: ...

    def count_since(self, key: str, cutoff: float) -> int:
        """Number of entries with ts > cutoff."""

    def oldest_since(self, key: str, cutoff: float) -> float | None:
        """Earliest ts > cutoff, or None when the window is empty."""

    def prune(self, key: str, cutoff: float) -> None:
        """Drop entries at or before cutoff."""


class InMemoryWindowStore:
    """Single-process store. Timestamps are appended in order, so bisect works.

    Correct only within one process -- which is exactly why the crawler
    Deployment is pinned to replicas: 1. Two processes sharing this would each
    believe they had the full budget and together run at double the rate.
    """

    __slots__ = ("_log",)

    def __init__(self) -> None:
        self._log: dict[str, list[float]] = {}

    def record(self, key: str, ts: float) -> None:
        # insort, not append: reconciliation backdates synthetic entries, so
        # timestamps do not always arrive in order. The log must stay sorted or
        # every bisect below silently returns nonsense. Normal in-order appends
        # hit the end of the list and cost the same as append.
        bisect.insort(self._log.setdefault(key, []), ts)

    def count_since(self, key: str, cutoff: float) -> int:
        log = self._log.get(key)
        if not log:
            return 0
        return len(log) - bisect.bisect_right(log, cutoff)

    def oldest_since(self, key: str, cutoff: float) -> float | None:
        log = self._log.get(key)
        if not log:
            return None
        idx = bisect.bisect_right(log, cutoff)
        return log[idx] if idx < len(log) else None

    def prune(self, key: str, cutoff: float) -> None:
        log = self._log.get(key)
        if not log:
            return
        idx = bisect.bisect_right(log, cutoff)
        if idx:
            del log[:idx]


class RedisWindowStore:
    """Redis-backed store: one sorted set per key, score = timestamp.

    Exists for one reason -- surviving a restart. With the in-memory store a
    crawler restart forgets its window entirely and can burst a full window's
    worth of requests before the first response reconciles it back. Harmless
    once, but the crawler restarts on every deploy and every OOM.

    Redis is configured `--maxmemory-policy noeviction` in docker-compose
    precisely so these keys cannot be evicted under pressure: an evicted counter
    is a limiter that has silently lost track.

    Sorted-set members must be unique or ZADD overwrites the score, which is why
    a nonce is appended -- reconciliation legitimately records several entries
    sharing one timestamp.
    """

    __slots__ = ("_redis", "_ttl")

    def __init__(self, redis_client: Any, ttl_seconds: int = 3600) -> None:
        self._redis = redis_client
        # Keys expire so a region that stops being crawled cannot leak forever.
        # Comfortably longer than the longest window.
        self._ttl = ttl_seconds

    def record(self, key: str, ts: float) -> None:
        member = f"{ts:.6f}:{uuid4().hex[:8]}"
        self._redis.zadd(key, {member: ts})
        self._redis.expire(key, self._ttl)

    def count_since(self, key: str, cutoff: float) -> int:
        # "(" makes the bound exclusive, matching InMemoryWindowStore's
        # bisect_right semantics -- the two stores must agree exactly or the
        # limiter behaves differently in test and production.
        return int(self._redis.zcount(key, f"({cutoff}", "+inf"))

    def oldest_since(self, key: str, cutoff: float) -> float | None:
        rows = self._redis.zrangebyscore(
            key, f"({cutoff}", "+inf", start=0, num=1, withscores=True
        )
        if not rows:
            return None
        return float(rows[0][1])

    def prune(self, key: str, cutoff: float) -> None:
        self._redis.zremrangebyscore(key, "-inf", cutoff)


class RateLimitWindow:
    """One (limit, seconds) pair."""

    __slots__ = ("limit", "seconds")

    def __init__(self, limit: int, seconds: float) -> None:
        if limit < 1:
            raise ValueError("limit must be >= 1")
        if seconds <= 0:
            raise ValueError("seconds must be > 0")
        self.limit = limit
        self.seconds = seconds

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"{self.limit}/{self.seconds:g}s"


class RateLimitWouldBlock(Exception):
    """The shared budget is spent and waiting would exceed the caller's patience."""


class DualWindowLimiter:
    """Enforces a short and a long window simultaneously, per region.

    Both must permit a request before it goes out; the wait is the longer of the
    two. Windows are enforced at the *crawler ceiling*, not Riot's true limit --
    see `crawler_utilisation` in config. The reserved headroom is what stops the
    24/7 crawler starving on-demand viewer lookups that share the same regional
    bucket from Phase 3 onward.
    """

    def __init__(
        self,
        *,
        clock: Clock,
        store: WindowStore,
        short: RateLimitWindow,
        long: RateLimitWindow,
        max_wait: float | None = None,
    ) -> None:
        if long.seconds <= short.seconds:
            raise ValueError("long window must span more time than the short one")
        self._clock = clock
        self._store = store
        self._short = short
        self._long = long
        # None waits as long as it takes (crawler, background jobs). A request
        # a visitor is waiting on sets a limit instead: past it, the call fails
        # fast so one burst cannot park every server thread behind the budget.
        self._max_wait = max_wait
        # Several threads of one process may fetch at once. Without this, two
        # of them could both see one free slot and both take it.
        self._lock = threading.Lock()

    # ---------------------------------------------------------------- keys --
    @staticmethod
    def app_key(region: str) -> str:
        return f"rl:{region}:{APP_KEY}"

    @staticmethod
    def method_key(region: str, method: str) -> str:
        return f"rl:{region}:{method}"

    # ------------------------------------------------------------- acquire --
    def acquire(self, region: str, method: str) -> float:
        """Block until a slot is free, then consume it.

        Returns the seconds waited (0.0 when the request went out immediately),
        which the caller can log to spot a limiter that is throttling harder
        than expected.
        """
        waited = 0.0
        # Loop rather than sleep-once: after waking, another window may have
        # become the binding constraint.
        while True:
            with self._lock:
                delay = self._wait_needed(region)
                if delay <= 0:
                    self._consume(region, method)
                    return waited
            if self._max_wait is not None and waited + delay > self._max_wait:
                raise RateLimitWouldBlock(
                    f"shared rate budget for {region} would block for {delay:.0f}s"
                )
            # Sleep outside the lock so other threads are not held up by it.
            self._clock.sleep(delay)
            waited += delay

    def _wait_needed(self, region: str) -> float:
        """Seconds until a slot frees up. <= 0 means go now.

        Never returns more than the longest window, no matter what the store
        says. That clamp is load bearing, not defensive dressing: a wait longer
        than the window is *never* correct, because after one full window with
        nothing recorded the window is empty by definition. Anything asking for
        longer is a symptom of timestamps that do not belong to this timebase --
        a different boot, a clock jump, a foreign writer.

        Without it, one corrupt read commits the process to a single
        `sleep()` it cannot be woken from: the value is computed once, then
        slept on, so no later recovery (keys expiring, fresh data arriving,
        the condition clearing) is ever observed. A live crawler sat silent for
        ~2 hours this way on 2026-09-09 -- container up, zero restarts, no
        error, 1 second of CPU burned. `acquire()` loops, so clamping costs
        nothing: a short wait simply re-checks and sleeps again if it must.
        """
        now = self._clock.now()
        key = self.app_key(region)
        delay = 0.0
        for window in (self._short, self._long):
            cutoff = now - window.seconds
            if self._store.count_since(key, cutoff) < window.limit:
                continue
            oldest = self._store.oldest_since(key, cutoff)
            if oldest is None:  # pragma: no cover - count>0 implies an entry
                continue
            # The window frees up the instant the oldest entry ages out of it,
            # bounded by the window itself.
            wait = min(oldest + window.seconds - now, window.seconds)
            delay = max(delay, wait)
        return delay

    def _consume(self, region: str, method: str) -> None:
        now = self._clock.now()
        self._store.record(self.app_key(region), now)
        self._store.record(self.method_key(region, method), now)
        # Nothing older than the long window can ever matter again.
        self._store.prune(self.app_key(region), now - self._long.seconds)

    # ----------------------------------------------------------- reconcile --
    def reconcile(self, region: str, header: str | None) -> None:
        """Trust Riot's count over ours.

        `X-App-Rate-Limit-Count: "3:1,45:120"` == 3 used in the 1s window, 45 in
        the 120s window. Our count can drift below Riot's -- a retried request
        Riot counted but we didn't, a restart that lost in-memory state, another
        process on the same key. Drift in that direction is the dangerous one:
        it makes us think we have budget we don't, and the result is a 429
        storm.

        When Riot says we have used more than we think, we pad with synthetic
        timestamps to close the gap. We never subtract -- being pessimistic
        costs a little throughput; being optimistic costs the crawl.
        """
        if not header:
            return
        counts = _parse_limit_header(header)
        if not counts:
            return
        now = self._clock.now()
        key = self.app_key(region)
        for window in (self._short, self._long):
            riot_count = counts.get(window.seconds)
            if riot_count is None:
                continue
            ours = self._store.count_since(key, now - window.seconds)
            missing = riot_count - ours
            if missing <= 0:
                continue
            # Spread the synthetic entries evenly across the window rather than
            # piling them at either edge. Riot reports a count, not timestamps,
            # so the true times are unknown and uniform is the maximum-entropy
            # assumption.
            #
            # The edges are both wrong in instructive ways. Backdating all of
            # them to (now - window) makes them expire within moments, so
            # reconciliation protects nothing -- it silently does nothing at
            # all. Stamping them at `now` occupies the whole window and
            # self-throttles for a full cycle. Uniform expires them gradually,
            # which is also how they were most likely incurred.
            step = window.seconds / (missing + 1)
            for i in range(missing):
                self._store.record(key, now - window.seconds + step * (i + 1))

    # --------------------------------------------------------- inspection --
    def usage(self, region: str) -> dict[str, int]:
        """Current window occupancy. For the ingest-rate check in P2-2."""
        now = self._clock.now()
        key = self.app_key(region)
        return {
            "short": self._store.count_since(key, now - self._short.seconds),
            "short_limit": self._short.limit,
            "long": self._store.count_since(key, now - self._long.seconds),
            "long_limit": self._long.limit,
        }


def _parse_limit_header(header: str) -> dict[float, int]:
    """'3:1,45:120' -> {1.0: 3, 120.0: 45}. Malformed segments are ignored.

    A header we cannot parse must never crash the crawler: the limiter still
    has its own count, and a Riot format change should degrade to "unreconciled"
    rather than "stopped".
    """
    out: dict[float, int] = {}
    for segment in header.split(","):
        segment = segment.strip()
        if not segment or ":" not in segment:
            continue
        count_s, _, window_s = segment.partition(":")
        try:
            out[float(window_s)] = int(count_s)
        except ValueError:
            continue
    return out
