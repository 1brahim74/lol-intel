"""Offline tests for viewer regional-route resolution."""

from __future__ import annotations

import pytest

from lol_intel.riot.client import (
    RiotClient,
    RiotKeyError,
    RiotResponse,
    RiotUnavailable,
)
from lol_intel.riot.clock import FakeClock
from lol_intel.riot.rate_limiter import (
    DualWindowLimiter,
    InMemoryWindowStore,
    RateLimitWindow,
)
from lol_intel.viewer.region import (
    ROUTE_CACHE_TTL_SECONDS,
    InMemoryRouteCache,
    resolve_route,
)


class RouteTransport:
    """Scripted match-v5 responses keyed by regional route."""

    def __init__(self, scripts: dict[str, list[object]] | None = None) -> None:
        self.scripts = scripts or {}
        self.calls: list[str] = []
        self.urls: list[str] = []

    def send(self, url: str, headers: dict[str, str]) -> RiotResponse:
        route = url.split("//", 1)[1].split(".", 1)[0]
        self.calls.append(route)
        self.urls.append(url)
        script = self.scripts.get(route, [])
        item = script.pop(0) if script else []
        if isinstance(item, tuple):
            status, body = item
            return RiotResponse(status=status, body=body)
        return RiotResponse(status=200, body=item)


def make_client(transport: RouteTransport, clock: FakeClock, **kwargs) -> RiotClient:
    limiter = DualWindowLimiter(
        clock=clock,
        store=InMemoryWindowStore(),
        short=RateLimitWindow(20, 1),
        long=RateLimitWindow(100, 120),
    )
    return RiotClient(
        api_key="RGAPI-test",
        limiter=limiter,
        transport=transport,
        clock=clock,
        **kwargs,
    )


def resolve(client, cache, tag_line="unknown"):
    return resolve_route(client, cache, "puuid-1", tag_line)


class TestRouteResolution:
    def test_correct_hint_is_one_probe_and_is_cached(self):
        clock = FakeClock()
        transport = RouteTransport({"europe": [["EUW1_match"]]})
        client = make_client(transport, clock)
        cache = InMemoryRouteCache(clock)

        assert resolve(client, cache, " EUW ") == "europe"
        assert resolve(client, cache, " EUW ") == "europe"
        assert transport.calls == ["europe"]

    def test_wrong_hint_still_finds_the_account_on_another_route(self):
        clock = FakeClock()
        transport = RouteTransport({"europe": [[]], "asia": [["KR1_match"]]})
        client = make_client(transport, clock)
        cache = InMemoryRouteCache(clock)

        assert resolve(client, cache, "EUW") == "asia"
        assert transport.calls == ["europe", "americas", "asia"]

    def test_unknown_tag_uses_fixed_route_order(self):
        clock = FakeClock()
        transport = RouteTransport()
        client = make_client(transport, clock)
        cache = InMemoryRouteCache(clock)

        assert resolve(client, cache, "not-a-region") is None
        assert transport.calls == ["americas", "asia", "europe", "sea"]

    def test_no_route_with_games_returns_none_and_does_not_cache(self):
        clock = FakeClock()
        transport = RouteTransport()
        client = make_client(transport, clock)
        cache = InMemoryRouteCache(clock)

        assert resolve(client, cache) is None
        assert transport.calls == ["americas", "asia", "europe", "sea"]
        assert cache.get("puuid-1") is None

    def test_none_body_is_anomaly_and_stops_without_caching(self):
        clock = FakeClock()
        transport = RouteTransport({"americas": [None]})
        client = make_client(transport, clock)
        cache = InMemoryRouteCache(clock)

        with pytest.raises(RiotUnavailable, match=r"americas.*None"):
            resolve(client, cache)
        assert transport.calls == ["americas"]
        assert cache.get("puuid-1") is None

    def test_dict_body_is_anomaly(self):
        clock = FakeClock()
        transport = RouteTransport({"americas": [{"matches": []}]})
        client = make_client(transport, clock)
        cache = InMemoryRouteCache(clock)

        with pytest.raises(RiotUnavailable, match=r"americas.*dict"):
            resolve(client, cache)
        assert transport.calls == ["americas"]

    def test_later_route_anomaly_stops_without_probing_after_it(self):
        clock = FakeClock()
        transport = RouteTransport({"europe": [[]], "americas": [None]})
        client = make_client(transport, clock)
        cache = InMemoryRouteCache(clock)

        with pytest.raises(RiotUnavailable, match=r"americas.*None"):
            resolve(client, cache, "EUW")
        assert transport.calls == ["europe", "americas"]

    def test_cached_puuid_makes_zero_riot_calls(self):
        clock = FakeClock()
        transport = RouteTransport()
        client = make_client(transport, clock)
        cache = InMemoryRouteCache(clock)
        cache.set("puuid-1", "asia", ROUTE_CACHE_TTL_SECONDS)

        assert resolve(client, cache, "EUW") == "asia"
        assert transport.calls == []

    def test_entry_past_ttl_is_probed_again(self):
        clock = FakeClock()
        transport = RouteTransport({"europe": [["match-1"], ["match-2"]]})
        client = make_client(transport, clock)
        cache = InMemoryRouteCache(clock)

        assert resolve(client, cache, "EUW") == "europe"
        clock.advance(ROUTE_CACHE_TTL_SECONDS + 1)
        assert resolve(client, cache, "EUW") == "europe"
        assert transport.calls == ["europe", "europe"]

    def test_not_found_is_a_miss_and_resolution_continues(self):
        clock = FakeClock()
        transport = RouteTransport({"europe": [(404, None)], "sea": [["match-1"]]})
        client = make_client(transport, clock)
        cache = InMemoryRouteCache(clock)

        assert resolve(client, cache, "EUW") == "sea"
        assert transport.calls == ["europe", "americas", "asia", "sea"]

    def test_unavailable_propagates(self):
        clock = FakeClock()
        transport = RouteTransport({"americas": [(500, None)]})
        client = make_client(transport, clock, max_retries=0)
        cache = InMemoryRouteCache(clock)

        with pytest.raises(RiotUnavailable):
            resolve(client, cache)
        assert transport.calls == ["americas"]

    def test_key_error_propagates(self):
        clock = FakeClock()
        transport = RouteTransport({"americas": [(403, None)]})
        client = make_client(transport, clock)
        cache = InMemoryRouteCache(clock)

        with pytest.raises(RiotKeyError):
            resolve(client, cache)
        assert transport.calls == ["americas"]

    @pytest.mark.parametrize(
        ("tag_line", "expected"),
        [
            ("euw1", "europe"),
            ("#EUW", "europe"),
            ("#euw1", "europe"),
            (" EUW ", "europe"),
            ("Euw", "europe"),
            ("NA1", "americas"),
        ],
    )
    def test_tag_normalisation(self, tag_line, expected):
        clock = FakeClock()
        transport = RouteTransport({expected: [["match-1"]]})
        client = make_client(transport, clock)
        cache = InMemoryRouteCache(clock)

        assert resolve(client, cache, tag_line) == expected
        assert transport.calls == [expected]

    def test_no_route_is_probed_twice(self):
        clock = FakeClock()
        transport = RouteTransport()
        client = make_client(transport, clock)
        cache = InMemoryRouteCache(clock)

        assert resolve(client, cache, "EUW") is None
        assert len(transport.calls) == len(set(transport.calls)) == 4
        assert transport.calls[0] == "europe"

    def test_probe_url_has_only_the_count_query(self):
        clock = FakeClock()
        transport = RouteTransport({"asia": [["match-1"]]})
        client = make_client(transport, clock)
        cache = InMemoryRouteCache(clock)

        resolve(client, cache, "KR")

        assert transport.urls == [
            "https://asia.api.riotgames.com/lol/match/v5/matches/by-puuid/"
            "puuid-1/ids?count=1"
        ]
