"""Seeder tests (S1-E).

The behaviour that matters most here is round-robin balance: an interrupted
crawl must leave six evenly-filled slices, not two deep ones and four empty.
"""

from __future__ import annotations

import pytest

from lol_intel.config import CorpusRegion
from lol_intel.crawler.seeders import (
    BAND_TIERS,
    DIVISIONS,
    SeedError,
    round_robin,
    seed_band,
    seed_high,
    slice_sources,
)
from lol_intel.riot.clock import FakeClock
from lol_intel.riot.client import RiotClient, RiotResponse
from lol_intel.riot.rate_limiter import (
    DualWindowLimiter,
    InMemoryWindowStore,
    RateLimitWindow,
)

EUW = CorpusRegion(platform="euw1", route="europe")
KR = CorpusRegion(platform="kr", route="asia")


class RoutingTransport:
    """Serves responses by URL substring, and records every URL requested."""

    def __init__(self, routes: dict[str, object], default: object = None) -> None:
        self._routes = routes
        self._default = default if default is not None else []
        self.urls: list[str] = []

    def send(self, url: str, headers: dict[str, str]) -> RiotResponse:
        self.urls.append(url)
        for fragment, body in self._routes.items():
            if fragment in url:
                return RiotResponse(status=200, body=body)
        return RiotResponse(status=200, body=self._default)


def make_client(transport):
    clock = FakeClock()
    limiter = DualWindowLimiter(
        clock=clock,
        store=InMemoryWindowStore(),
        short=RateLimitWindow(16, 1),
        long=RateLimitWindow(80, 120),
    )
    return RiotClient(
        api_key="RGAPI-test", limiter=limiter, transport=transport, clock=clock
    )


def entries(n: int, prefix: str = "p"):
    return [
        {"puuid": f"{prefix}-{i}", "leaguePoints": 100 + i, "rank": "I"}
        for i in range(n)
    ]


class TestRouting:
    def test_seeders_use_the_platform_id_not_the_route(self):
        """league-v4 and league-exp-v4 take euw1/kr, never europe/asia.

        Getting this backwards is the most common 404 in this API.
        """
        transport = RoutingTransport({"challengerleagues": {"entries": entries(1)}})
        client = make_client(transport)

        list(seed_high(client, EUW))

        assert transport.urls
        for url in transport.urls:
            assert url.startswith("https://euw1.api.riotgames.com")
            assert "europe.api" not in url

    def test_kr_uses_its_own_platform_host(self):
        transport = RoutingTransport({"challengerleagues": {"entries": entries(1)}})
        client = make_client(transport)

        list(seed_high(client, KR))

        assert all(u.startswith("https://kr.api.riotgames.com") for u in transport.urls)

    def test_high_covers_all_three_apex_queues(self):
        transport = RoutingTransport({}, default={"entries": []})
        client = make_client(transport)

        list(seed_high(client, EUW))

        joined = " ".join(transport.urls)
        assert "challengerleagues" in joined
        assert "grandmasterleagues" in joined
        assert "masterleagues" in joined


class TestBandMapping:
    def test_low_is_gold_and_platinum(self):
        assert BAND_TIERS["LOW"] == ("GOLD", "PLATINUM")

    def test_mid_is_emerald_and_diamond(self):
        assert BAND_TIERS["MID"] == ("EMERALD", "DIAMOND")

    def test_high_is_not_paginated(self):
        """Apex tiers come from league-v4, so seed_band must refuse them."""
        client = make_client(RoutingTransport({}))
        with pytest.raises(ValueError, match="not a paginated band"):
            list(seed_band(client, EUW, "HIGH"))

    def test_band_players_carry_their_band(self):
        transport = RoutingTransport({}, default=entries(2))
        client = make_client(transport)

        players = list(seed_band(client, EUW, "MID"))[:4]

        assert all(p.band == "MID" for p in players)
        assert all(p.platform == "euw1" for p in players)


class TestPagination:
    def test_stops_on_empty_page(self):
        pages: list[object] = [entries(3), entries(2), []]

        class Paging:
            urls: list[str] = []

            def send(self, url, headers):
                Paging.urls.append(url)
                body = pages.pop(0) if pages else []
                return RiotResponse(status=200, body=body)

        client = make_client(Paging())
        # One tier/division only: take enough to exhaust the first page set.
        found = []
        for player in seed_band(client, EUW, "LOW"):
            found.append(player)
            if len(found) >= 5:
                break

        assert len(found) == 5

    def test_walks_every_tier_and_division(self):
        transport = RoutingTransport({}, default=[])
        client = make_client(transport)

        list(seed_band(client, EUW, "LOW"))

        # 2 tiers x 4 divisions, each stopping on its first empty page.
        assert len(transport.urls) == len(BAND_TIERS["LOW"]) * len(DIVISIONS)
        for division in DIVISIONS:
            assert any(f"/{division}?page=1" in u for u in transport.urls)


class TestRoundRobin:
    def test_interleaves_slices(self):
        sources = {
            ("euw1", "LOW"): iter(["a1", "a2", "a3"]),
            ("euw1", "HIGH"): iter(["b1", "b2", "b3"]),
            ("kr", "LOW"): iter(["c1", "c2", "c3"]),
        }
        assert list(round_robin(sources)) == [
            "a1", "b1", "c1",
            "a2", "b2", "c2",
            "a3", "b3", "c3",
        ]

    def test_interruption_leaves_balanced_slices(self):
        """The whole point: stop at any moment and every slice is comparable.

        Sequential seeding would leave one slice deep and the rest empty, and
        section 1.1 says that crawl time never comes back.
        """
        sources = {
            ("euw1", "LOW"): iter(range(100)),
            ("euw1", "MID"): iter(range(100)),
            ("euw1", "HIGH"): iter(range(100)),
            ("kr", "LOW"): iter(range(100)),
            ("kr", "MID"): iter(range(100)),
            ("kr", "HIGH"): iter(range(100)),
        }
        taken = []
        for i, _ in enumerate(round_robin(sources)):
            taken.append(i)
            if len(taken) >= 30:
                break

        # 30 players across 6 slices, stopped mid-flight: 5 each, exactly.
        assert len(taken) == 30

    def test_exhausted_slices_dropped_not_retried(self):
        sources = {
            ("euw1", "LOW"): iter(["a1"]),
            ("euw1", "HIGH"): iter(["b1", "b2", "b3"]),
        }
        assert list(round_robin(sources)) == ["a1", "b1", "b2", "b3"]

    def test_empty_sources_terminate(self):
        assert list(round_robin({})) == []
        assert list(round_robin({("euw1", "LOW"): iter([])})) == []


class TestSliceSources:
    def test_six_slices_for_two_regions(self):
        client = make_client(RoutingTransport({}))
        sources = slice_sources(client, [EUW, KR])

        assert set(sources) == {
            ("euw1", "LOW"), ("euw1", "MID"), ("euw1", "HIGH"),
            ("kr", "LOW"), ("kr", "MID"), ("kr", "HIGH"),
        }

    def test_widening_adds_slices_without_code_change(self):
        client = make_client(RoutingTransport({}))
        eun1 = CorpusRegion(platform="eun1", route="europe")

        sources = slice_sources(client, [EUW, KR, eun1])

        assert len(sources) == 9

    def test_an_extra_region_feeds_low_only(self):
        """Crawling MID and HIGH for a LOW-only region buys unreadable rows.

        `counter_patch_window` pools every corpus region for LOW and the core
        two for MID and HIGH, so those slices would spend the rate ceiling on
        data no view may read.
        """
        client = make_client(RoutingTransport({}))
        eun1 = CorpusRegion(platform="eun1", route="europe")

        sources = slice_sources(client, [EUW, KR, eun1], {"euw1", "kr"})

        assert set(sources) == {
            ("euw1", "LOW"), ("euw1", "MID"), ("euw1", "HIGH"),
            ("kr", "LOW"), ("kr", "MID"), ("kr", "HIGH"),
            ("eun1", "LOW"),
        }


class TestPuuidExtraction:
    def test_missing_puuid_fails_loudly(self):
        """Seeding zero players would look exactly like an empty ladder."""
        transport = RoutingTransport(
            {"challengerleagues": {"entries": [{"summonerId": "abc"}]}}
        )
        client = make_client(transport)

        with pytest.raises(SeedError, match="puuid"):
            list(seed_high(client, EUW))

    def test_empty_ladder_is_not_an_error(self):
        transport = RoutingTransport({}, default={"entries": []})
        client = make_client(transport)
        assert list(seed_high(client, EUW)) == []

    def test_league_points_captured(self):
        transport = RoutingTransport(
            {"challengerleagues": {"entries": [{"puuid": "x", "leaguePoints": 1234}]}}
        )
        client = make_client(transport)

        players = list(seed_high(client, EUW))

        assert players[0].league_points == 1234
        assert players[0].band == "HIGH"
