"""Small bounded per-client limiter for the public HTTP API."""

from __future__ import annotations

import threading
from dataclasses import dataclass

from lol_intel.riot.clock import Clock


@dataclass(slots=True)
class _Bucket:
    tokens: float
    updated_at: float


class PerClientTokenBucket:
    def __init__(
        self,
        *,
        clock: Clock,
        capacity: int,
        refill_per_second: float,
        max_clients: int = 10_000,
    ) -> None:
        if capacity < 1 or refill_per_second <= 0 or max_clients < 1:
            raise ValueError("rate-limit bounds must be positive")
        self._clock = clock
        self._capacity = float(capacity)
        self._refill = refill_per_second
        self._max_clients = max_clients
        self._buckets: dict[str, _Bucket] = {}
        self._lock = threading.Lock()

    def allow(self, client: str) -> bool:
        now = self._clock.now()
        with self._lock:
            bucket = self._buckets.get(client)
            if bucket is None:
                if len(self._buckets) >= self._max_clients:
                    oldest = min(
                        self._buckets,
                        key=lambda key: self._buckets[key].updated_at,
                    )
                    del self._buckets[oldest]
                bucket = _Bucket(tokens=self._capacity, updated_at=now)
                self._buckets[client] = bucket
            else:
                bucket.tokens = min(
                    self._capacity,
                    bucket.tokens + max(0.0, now - bucket.updated_at) * self._refill,
                )
                bucket.updated_at = now
            if bucket.tokens < 1.0:
                return False
            bucket.tokens -= 1.0
            return True
