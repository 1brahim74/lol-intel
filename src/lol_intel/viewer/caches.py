"""Redis-backed caches for the viewer service.

The Redis client is deliberately injected.  Keeping the dependency at the
boundary means the viewer domain modules remain usable without redis installed,
and keeps these keys separate from the rate limiter's ``rl:`` namespace.
"""

from __future__ import annotations

from typing import Any

from lol_intel.viewer.account import PuuidCache
from lol_intel.viewer.region import RouteCache


class RedisPuuidCache(PuuidCache):
    """Persist Riot ID to puuid mappings in Redis."""

    def __init__(self, redis_client: Any) -> None:
        self._redis = redis_client

    def get(self, key: str) -> str | None:
        value = self._redis.get(f"viewer:puuid:{key}")
        if value is None:
            return None
        if isinstance(value, bytes):
            return value.decode()
        return str(value)

    def set(self, key: str, puuid: str, ttl_seconds: int) -> None:
        self._redis.set(f"viewer:puuid:{key}", puuid, ex=ttl_seconds)


class RedisRouteCache(RouteCache):
    """Persist puuid to regional-route mappings in Redis."""

    def __init__(self, redis_client: Any) -> None:
        self._redis = redis_client

    def get(self, puuid: str) -> str | None:
        value = self._redis.get(f"viewer:route:{puuid}")
        if value is None:
            return None
        if isinstance(value, bytes):
            return value.decode()
        return str(value)

    def set(self, puuid: str, route: str, ttl_seconds: int) -> None:
        self._redis.set(f"viewer:route:{puuid}", route, ex=ttl_seconds)
