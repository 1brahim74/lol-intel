from __future__ import annotations

from lol_intel.viewer.caches import RedisPuuidCache, RedisRouteCache


class FakeRedis:
    def __init__(self) -> None:
        self.values: dict[str, bytes] = {}
        self.set_calls: list[tuple[str, object, int]] = []

    def set(self, key: str, value: object, *, ex: int) -> None:
        self.set_calls.append((key, value, ex))
        self.values[key] = str(value).encode()

    def get(self, key: str) -> bytes | None:
        return self.values.get(key)


def test_redis_puuid_cache_uses_its_namespace_and_ttl_and_decodes_bytes():
    redis = FakeRedis()
    cache = RedisPuuidCache(redis)

    cache.set("faker#kr1", "puuid-1", 123)

    assert redis.set_calls == [("viewer:puuid:faker#kr1", "puuid-1", 123)]
    assert redis.set_calls[0][0].startswith("rl:") is False
    assert cache.get("faker#kr1") == "puuid-1"
    assert cache.get("missing") is None


def test_redis_route_cache_uses_its_namespace_and_ttl_and_decodes_bytes():
    redis = FakeRedis()
    cache = RedisRouteCache(redis)

    cache.set("puuid-1", "europe", 456)

    assert redis.set_calls == [("viewer:route:puuid-1", "europe", 456)]
    assert redis.set_calls[0][0].startswith("rl:") is False
    assert cache.get("puuid-1") == "europe"
    assert cache.get("missing") is None


def test_cache_key_prefixes_are_exactly_the_viewer_prefixes():
    redis = FakeRedis()
    RedisPuuidCache(redis).set("id", "p", 1)
    RedisRouteCache(redis).set("p", "asia", 2)

    assert [call[0] for call in redis.set_calls] == [
        "viewer:puuid:id",
        "viewer:route:p",
    ]
    assert all(not key.startswith("rl:") for key, _, _ in redis.set_calls)
