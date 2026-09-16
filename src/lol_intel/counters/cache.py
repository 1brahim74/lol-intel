"""A bounded, TTL-limited response cache for the counter endpoint.

The counters endpoint reads a chain of nested SQL views over the Phase 5
materialised aggregates. That is cheap per query but not free, and the endpoint
is publicly reachable with three small integers -- champion id, role and band --
so a trivial script can ask for the same page hundreds of times a second. Two
explicit bounds keep that from becoming a database problem:

  * a **maximum entry count**, so the cache cannot grow without limit. The
    request space is finite (champions x roles x bands) but not small, and a
    cache with no ceiling is one config change away from being a leak; and
  * a **time to live**, so a served patch is never stale for longer than the
    TTL after a rollover promotes a new slice. The cache key deliberately omits
    the patch: asking the store which patch is serving on every request would
    defeat the point, and the TTL is what bounds the resulting staleness.

Eviction is least-recently-used, so the popular champions stay resident and the
long tail cycles. The cache stores the finished response body, so a hit costs
no database access at all. `get` returns `None` for both a miss and an expired
entry, which is unambiguous because no caller stores `None`.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from typing import Any, Hashable

from lol_intel.riot.clock import Clock

# Production defaults. Small enough that a redeploy or a patch rollover is felt
# within half a minute, large enough to absorb a burst of repeated page views.
DEFAULT_MAX_ENTRIES = 256
DEFAULT_TTL_SECONDS = 30.0


class BoundedResponseCache:
    """A thread-safe LRU cache with a per-entry time to live.

    FastAPI runs sync endpoints in a thread pool, so two requests can touch the
    cache at once; a plain dict is not safe there and would be the kind of bug
    that shows up as a rare KeyError under load. The lock is held only while the
    bookkeeping happens, never while a value is produced, so it cannot serialise
    request handling.
    """

    def __init__(
        self,
        *,
        clock: Clock,
        max_entries: int = DEFAULT_MAX_ENTRIES,
        ttl_seconds: float = DEFAULT_TTL_SECONDS,
    ) -> None:
        if max_entries < 1:
            raise ValueError("max_entries must be at least 1")
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be greater than zero")
        self._clock = clock
        self._max_entries = int(max_entries)
        self._ttl_seconds = float(ttl_seconds)
        self._lock = threading.Lock()
        self._entries: OrderedDict[Hashable, tuple[float, Any]] = OrderedDict()

    @property
    def max_entries(self) -> int:
        return self._max_entries

    @property
    def ttl_seconds(self) -> float:
        return self._ttl_seconds

    def get(self, key: Hashable) -> Any | None:
        """Return a live entry, or None when it is absent or expired.

        Expiry is `>=` rather than `>`, so a TTL of 0 would mean "expires
        immediately" -- which the constructor forbids anyway, because a cache
        that never serves a hit is not protection.
        """
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            stored_at, value = entry
            if self._clock.now() - stored_at >= self._ttl_seconds:
                del self._entries[key]
                return None
            self._entries.move_to_end(key)
            return value

    def set(self, key: Hashable, value: Any) -> None:
        """Store a value, evicting the least recently used entry if needed."""
        with self._lock:
            self._entries[key] = (self._clock.now(), value)
            self._entries.move_to_end(key)
            while len(self._entries) > self._max_entries:
                self._entries.popitem(last=False)

    def __len__(self) -> int:
        return len(self._entries)
