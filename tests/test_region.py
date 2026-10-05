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
    NO_RANKED_TTL_SECONDS,
    ROUTE_CACHE_TTL_SECONDS,
    ROUTES,
    InMemoryRouteCache,
    RouteResolution,
    resolve_route,
    resolve_route_detail,
)


class RouteTransport:
    """Scripted match-v5 responses keyed by route and match id."""

    def __init__(
        self,
        scripts: dict[str, list[object]] | None = None,
        summary_scripts: dict[str, list[object]] | None = None,
        any_queue_scripts: dict[str, list[object]] | None = None,
    ) -> None:
        self.scripts = scripts or {}
        self.summary_scripts = summary_scripts or {}
        self.any_queue_scripts = any_queue_scripts or {}
        self.calls: list[str] = []
        self.probe_calls: list[str] = []
        self.any_queue_calls: list[str] = []
        self.summary_calls: list[str] = []
        self.urls: list[str] = []

    @property
    def call_count(self) -> int:
        return len(self.calls)

    def send(self, url: str, headers: dict[str, str]) -> RiotResponse:
        route = url.split("//", 1)[1].split(".", 1)[0]
        self.calls.append(route)
        self.urls.append(url)

        if "?count=1" in url:
            self.any_queue_calls.append(url)
            script = self.any_queue_scripts.get(route, [])
        elif "queue=420" in url:
            self.probe_calls.append(url)
            script = self.scripts.get(route, [])
        else:
            self.summary_calls.append(url)
            match_id = url.rsplit("/", 1)[-1]
            script = self.summary_scripts.get(match_id, [])

        item = script.pop(0) if script else []
        if isinstance(item, tuple):
            status, body = item
            return RiotResponse(status=status, body=body)
        return RiotResponse(status=200, body=item)


def summary(timestamp: object) -> dict[str, dict[str, object]]:
    return {"info": {"gameStartTimestamp": timestamp}}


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
    def test_correct_hint_is_probed_first_and_is_cached(self):
        clock = FakeClock()
        transport = RouteTransport({"europe": [["EUW1_match"]]})
        client = make_client(transport, clock)
        cache = InMemoryRouteCache(clock)

        assert resolve(client, cache, " EUW ") == "europe"
        assert resolve(client, cache, " EUW ") == "europe"
        assert transport.calls == ["europe", "americas", "asia", "sea"]
        assert transport.summary_calls == []

    def test_wrong_hint_still_finds_the_account_on_another_route(self):
        clock = FakeClock()
        transport = RouteTransport({"europe": [[]], "asia": [["KR1_match"]]})
        client = make_client(transport, clock)
        cache = InMemoryRouteCache(clock)

        assert resolve(client, cache, "EUW") == "asia"
        assert transport.calls == ["europe", "americas", "asia", "sea"]

    def test_measured_quickplay_route_does_not_beat_ranked_route(self):
        clock = FakeClock()
        transport = RouteTransport(
            {"europe": [[]], "sea": [["SG2-ranked"]]},
        )
        client = make_client(transport, clock)
        cache = InMemoryRouteCache(clock)

        assert resolve(client, cache, "6130") == "sea"
        assert transport.calls == ["americas", "asia", "europe", "sea"]
        assert all("queue=420" in url for url in transport.probe_calls)

    def test_non_ranked_games_are_not_candidates(self):
        clock = FakeClock()
        transport = RouteTransport({"europe": [[]], "sea": [["ranked"]]})
        client = make_client(transport, clock)
        cache = InMemoryRouteCache(clock)

        assert resolve(client, cache, "EUW") == "sea"
        europe_probe = next(
            url for url in transport.probe_calls if "europe.api" in url
        )
        assert "queue=420" in europe_probe

    def test_one_candidate_makes_no_summary_call(self):
        clock = FakeClock()
        transport = RouteTransport({"sea": [["ranked-match"]]})
        client = make_client(transport, clock)
        cache = InMemoryRouteCache(clock)

        assert resolve(client, cache) == "sea"
        assert transport.call_count == 4
        assert transport.summary_calls == []

    def test_two_candidates_use_the_newest_summary(self):
        clock = FakeClock()
        transport = RouteTransport(
            {"americas": [["old-match"]], "sea": [["new-match"]]},
            {
                "old-match": [summary(100)],
                "new-match": [summary(200)],
            },
        )
        client = make_client(transport, clock)
        cache = InMemoryRouteCache(clock)

        assert resolve(client, cache) == "sea"
        assert transport.call_count == 6
        assert [url.rsplit("/", 1)[-1] for url in transport.summary_calls] == [
            "old-match", "new-match"
        ]

    @pytest.mark.parametrize(
        "failures",
        [
            ((404, None), []),
            ([], {"info": {}}),
            ({"info": {}}, (404, None)),
        ],
    )
    def test_failed_tie_breaks_fall_back_to_first_candidate_and_cache(
        self, failures
    ):
        clock = FakeClock()
        transport = RouteTransport(
            {"americas": [["first-match"]], "sea": [["second-match"]]},
            {
                "first-match": [failures[0]],
                "second-match": [failures[1]],
            },
        )
        client = make_client(transport, clock)
        cache = InMemoryRouteCache(clock)

        assert resolve(client, cache) == "americas"
        call_count = transport.call_count
        assert cache.get("puuid-1") == "americas"
        assert resolve(client, cache) == "americas"
        assert transport.call_count == call_count

    def test_readable_timestamp_beats_a_failed_tie_break(self):
        clock = FakeClock()
        transport = RouteTransport(
            {"americas": [["failed-match"]], "sea": [["readable-match"]]},
            {
                "failed-match": [(404, None)],
                "readable-match": [summary(1)],
            },
        )
        client = make_client(transport, clock)
        cache = InMemoryRouteCache(clock)

        assert resolve(client, cache) == "sea"
        assert len(transport.summary_calls) == 2

    def test_unavailable_tie_break_propagates(self):
        clock = FakeClock()
        transport = RouteTransport(
            {"americas": [["first-match"]], "sea": [["second-match"]]},
            {"first-match": [(500, None)]},
        )
        client = make_client(transport, clock, max_retries=0)
        cache = InMemoryRouteCache(clock)

        with pytest.raises(RiotUnavailable):
            resolve(client, cache)
        assert cache.get("puuid-1") is None

    def test_unknown_tag_uses_fixed_route_order(self):
        clock = FakeClock()
        transport = RouteTransport()
        client = make_client(transport, clock)
        cache = InMemoryRouteCache(clock)

        assert resolve(client, cache, "not-a-region") is None
        assert transport.calls == [
            "americas", "asia", "europe", "sea",
            "americas", "asia", "europe", "sea",
        ]

    def test_no_route_with_games_returns_none_and_does_not_cache(self):
        clock = FakeClock()
        transport = RouteTransport()
        client = make_client(transport, clock)
        cache = InMemoryRouteCache(clock)

        assert resolve(client, cache) is None
        assert transport.calls == [
            "americas", "asia", "europe", "sea",
            "americas", "asia", "europe", "sea",
        ]
        assert cache.get("puuid-1") == "-empty"

    def test_rankless_account_resolves_the_route_of_its_games_in_any_queue(self):
        """Deep History also tracks Flex, ARAM, Mayhem, and Arena, so an
        account with no ranked games still has a route to collect from."""
        clock = FakeClock()
        transport = RouteTransport(
            any_queue_scripts={"sea": [["aram-match"]]},
        )
        client = make_client(transport, clock)
        cache = InMemoryRouteCache(clock)

        assert resolve_route_detail(client, cache, "puuid-1", "EUW") == RouteResolution(
            "sea", False
        )
        assert all("queue=" not in url for url in transport.any_queue_calls)
        assert cache.get("puuid-1") == "sea"
        calls = transport.call_count
        assert resolve_route_detail(client, cache, "puuid-1", "EUW").route == "sea"
        assert transport.call_count == calls

    def test_rankless_account_with_no_games_is_cached_as_empty(self):
        clock = FakeClock()
        transport = RouteTransport()
        client = make_client(transport, clock)
        cache = InMemoryRouteCache(clock)

        assert resolve_route_detail(client, cache, "puuid-1", "EUW").route is None
        assert cache.get("puuid-1") == "-empty"
        calls = transport.call_count
        assert resolve_route_detail(client, cache, "puuid-1", "EUW").other_queue_games is False
        assert transport.call_count == calls

    def test_rankless_sentinel_expires_after_the_short_ttl(self):
        clock = FakeClock()
        transport = RouteTransport()
        client = make_client(transport, clock)
        cache = InMemoryRouteCache(clock)

        resolve_route_detail(client, cache, "puuid-1", "EUW")
        clock.advance(NO_RANKED_TTL_SECONDS + 1)
        resolve_route_detail(client, cache, "puuid-1", "EUW")

        assert transport.call_count == 16

    def test_non_list_any_queue_body_is_anomaly_and_is_not_cached(self):
        clock = FakeClock()
        transport = RouteTransport(any_queue_scripts={"americas": [{"matches": []}]})
        client = make_client(transport, clock)
        cache = InMemoryRouteCache(clock)

        with pytest.raises(RiotUnavailable, match=r"americas.*dict"):
            resolve_route_detail(client, cache, "puuid-1", "unknown")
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
        assert transport.calls == [
            "europe", "americas", "asia", "sea",
            "europe", "americas", "asia", "sea",
        ]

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
        assert transport.calls == [expected] + [
            route for route in ROUTES if route != expected
        ]

    def test_no_route_is_probed_twice(self):
        clock = FakeClock()
        transport = RouteTransport()
        client = make_client(transport, clock)
        cache = InMemoryRouteCache(clock)

        assert resolve(client, cache, "EUW") is None
        assert transport.calls == [
            "europe", "americas", "asia", "sea",
            "europe", "americas", "asia", "sea",
        ]
        assert resolve(client, cache, "EUW") is None
        assert len(transport.calls) == 8
        assert transport.calls[0] == "europe"

    def test_probe_url_uses_the_ranked_queue_query(self):
        clock = FakeClock()
        transport = RouteTransport({"asia": [["match-1"]]})
        client = make_client(transport, clock)
        cache = InMemoryRouteCache(clock)

        resolve(client, cache, "KR")

        assert transport.call_count == 4
        assert transport.summary_calls == []
        assert all("queue=420" in url for url in transport.probe_calls)
        assert [url for url in transport.probe_calls if "asia.api" in url] == [
            "https://asia.api.riotgames.com/lol/match/v5/matches/by-puuid/"
            "puuid-1/ids?queue=420&count=1"
        ]
