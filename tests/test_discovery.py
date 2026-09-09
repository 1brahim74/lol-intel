"""Discovery tests (S1-F).

The sprint acceptance for this task is one sentence -- "running discovery twice
over the same puuid set adds zero rows the second time" -- and it is the whole
restart-safety guarantee of Sprint 1, so it gets tested from several angles
rather than once.

The other thing worth guarding here is routing. Seeding and discovery touch the
same players on *different hosts*: league-v4 lives on the platform id (euw1),
match-v5 on the regional route (europe). Passing one where the other belongs is
the most common 404 in this API and it fails quietly -- an empty id list looks
exactly like an inactive player.
"""

from __future__ import annotations

from lol_intel.config import CorpusRegion
from lol_intel.crawler.discovery import (
    MAX_IDS_PER_PUUID,
    PAGE_SIZE,
    InMemoryMatchQueue,
    QueuedMatch,
    discover,
    discover_for_player,
    match_ids_for_puuid,
)
from lol_intel.crawler.seeders import SeededPlayer
from lol_intel.riot.client import RiotClient, RiotResponse
from lol_intel.riot.clock import FakeClock
from lol_intel.riot.rate_limiter import (
    DualWindowLimiter,
    InMemoryWindowStore,
    RateLimitWindow,
)

EUW = CorpusRegion(platform="euw1", route="europe")
KR = CorpusRegion(platform="kr", route="asia")
REGIONS = {"euw1": EUW, "kr": KR}

# The reference patch epoch. Its exact value does not matter to these tests --
# only that it reaches the query string, because omitting it would pull in
# pre-patch matches that no aggregate may ever mix with current ones.
PATCH_EPOCH = 1_757_000_000
QUEUE_ID = 420


class PagingTransport:
    """Serves match-id pages, and records every URL requested.

    Pages are keyed by the `start=` value in the URL, which is how the real
    endpoint is addressed. Anything not listed comes back as an empty page --
    the same way Riot signals exhaustion.
    """

    def __init__(self, pages: dict[int, list[str]] | None = None) -> None:
        self._pages = pages or {}
        self.urls: list[str] = []

    def send(self, url: str, headers: dict[str, str]) -> RiotResponse:
        self.urls.append(url)
        return RiotResponse(status=200, body=self._pages.get(_start_of(url), []))

    def starts_requested(self) -> list[int]:
        return [_start_of(url) for url in self.urls]


class StatusTransport:
    """Returns a fixed status for every request."""

    def __init__(self, status: int, body: object = None) -> None:
        self._status = status
        self._body = body
        self.calls = 0

    def send(self, url: str, headers: dict[str, str]) -> RiotResponse:
        self.calls += 1
        return RiotResponse(status=self._status, body=self._body)


def _start_of(url: str) -> int:
    for part in url.split("&"):
        if part.startswith("start="):
            return int(part[len("start=") :])
    return 0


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


def full_page(prefix: str, start: int, count: int = PAGE_SIZE) -> list[str]:
    return [f"EUW1_{prefix}{start + i}" for i in range(count)]


def player(puuid: str = "p-1", platform: str = "euw1", band: str = "LOW"):
    return SeededPlayer(puuid=puuid, platform=platform, band=band)


def ids_for(client, region, puuid, **kwargs):
    return list(
        match_ids_for_puuid(
            client,
            region,
            puuid,
            queue_id=QUEUE_ID,
            start_time_epoch=PATCH_EPOCH,
            **kwargs,
        )
    )


def run_discovery(client, players, queue, regions=None):
    return discover(
        client,
        regions if regions is not None else REGIONS,
        players,
        queue,
        queue_id=QUEUE_ID,
        start_time_epoch=PATCH_EPOCH,
    )


# ----------------------------------------------------------------- routing --
class TestRouting:
    def test_discovery_uses_the_regional_route_not_the_platform_id(self):
        """match-v5 lives on europe/asia. The seeders' euw1 host 404s here."""
        transport = PagingTransport({0: ["EUW1_1"]})
        client = make_client(transport)

        ids_for(client, EUW, "p-1")

        assert transport.urls
        for url in transport.urls:
            assert url.startswith("https://europe.api.riotgames.com")
            assert "euw1.api" not in url

    def test_kr_players_are_discovered_on_the_asia_route(self):
        transport = PagingTransport({0: ["KR_1"]})
        client = make_client(transport)

        ids_for(client, KR, "p-1")

        assert all(
            url.startswith("https://asia.api.riotgames.com") for url in transport.urls
        )

    def test_query_pins_the_queue_and_the_reference_patch_epoch(self):
        """A missing startTime pulls in pre-patch matches that may never be
        pooled with current ones; a missing queue pulls in flex and normals."""
        transport = PagingTransport({0: ["EUW1_1"]})
        client = make_client(transport)

        ids_for(client, EUW, "p-1")

        url = transport.urls[0]
        assert f"queue={QUEUE_ID}" in url
        assert f"startTime={PATCH_EPOCH}" in url
        assert f"count={PAGE_SIZE}" in url
        assert "/by-puuid/p-1/ids" in url


# -------------------------------------------------------------- pagination --
class TestPagination:
    def test_a_short_page_ends_the_walk(self):
        """Riot signals exhaustion with a partial page. Asking for the next one
        spends a request to learn nothing."""
        transport = PagingTransport({0: full_page("a", 0), 100: ["EUW1_x"]})
        client = make_client(transport)

        ids = ids_for(client, EUW, "p-1")

        assert len(ids) == PAGE_SIZE + 1
        assert transport.starts_requested() == [0, 100]

    def test_an_empty_page_ends_the_walk(self):
        transport = PagingTransport({0: full_page("a", 0), 100: []})
        client = make_client(transport)

        ids = ids_for(client, EUW, "p-1")

        assert len(ids) == PAGE_SIZE
        assert transport.starts_requested() == [0, 100]

    def test_never_requests_past_the_1000_id_cap(self):
        """start=1000 returns []. Requesting it, or beyond, is spent budget."""
        pages = {start: full_page("a", start) for start in range(0, 2000, PAGE_SIZE)}
        transport = PagingTransport(pages)
        client = make_client(transport)

        ids = ids_for(client, EUW, "p-1")

        assert len(ids) == MAX_IDS_PER_PUUID
        assert max(transport.starts_requested()) == MAX_IDS_PER_PUUID - PAGE_SIZE
        assert MAX_IDS_PER_PUUID not in transport.starts_requested()

    def test_max_ids_is_overridable_for_cheaper_passes(self):
        pages = {start: full_page("a", start) for start in range(0, 1000, PAGE_SIZE)}
        transport = PagingTransport(pages)
        client = make_client(transport)

        ids = ids_for(client, EUW, "p-1", max_ids=200)

        assert len(ids) == 200
        assert transport.starts_requested() == [0, 100]

    def test_404_ends_the_walk_without_raising(self):
        """An unranked or inactive puuid is a normal operating condition."""
        transport = StatusTransport(404)
        client = make_client(transport)

        assert ids_for(client, EUW, "p-1") == []
        assert transport.calls == 1  # never retried


# ------------------------------------------------------------- idempotency --
class TestIdempotency:
    """S1-F acceptance: a second pass over the same puuids adds zero rows."""

    def test_second_discovery_pass_adds_nothing(self):
        transport = PagingTransport({0: ["EUW1_1", "EUW1_2", "EUW1_3"]})
        client = make_client(transport)
        queue = InMemoryMatchQueue()
        players = [player("p-1")]

        first = run_discovery(client, players, queue)
        second = run_discovery(client, players, queue)

        assert first == 3
        assert second == 0
        assert len(queue) == 3

    def test_two_players_sharing_a_match_enqueue_it_once(self):
        """Both laners of one game get seeded. The match is still a single row,
        which is exactly what the crawl_queue primary key enforces."""
        transport = PagingTransport({0: ["EUW1_shared", "EUW1_solo"]})
        client = make_client(transport)
        queue = InMemoryMatchQueue()

        added = run_discovery(client, [player("p-1"), player("p-2")], queue)

        assert added == 2  # p-1 added both; p-2 added neither
        assert len(queue) == 2

    def test_duplicate_ids_inside_one_page_collapse(self):
        transport = PagingTransport({0: ["EUW1_1", "EUW1_1", "EUW1_2"]})
        client = make_client(transport)
        queue = InMemoryMatchQueue()

        added = discover_for_player(
            client,
            EUW,
            player("p-1"),
            queue,
            queue_id=QUEUE_ID,
            start_time_epoch=PATCH_EPOCH,
        )

        assert added == 2
        assert len(queue) == 2


# ------------------------------------------------------------- attribution --
class TestAttribution:
    def test_rows_carry_the_seeding_players_platform_and_band(self):
        """Band comes from the seeded player, not from the match: it is the
        rank slice the crawl is filling, and it is what every aggregate groups
        by."""
        transport = PagingTransport({0: ["EUW1_1"]})
        client = make_client(transport)
        queue = InMemoryMatchQueue()

        discover_for_player(
            client,
            EUW,
            player("p-1", platform="euw1", band="HIGH"),
            queue,
            queue_id=QUEUE_ID,
            start_time_epoch=PATCH_EPOCH,
        )

        assert queue.rows["EUW1_1"] == QueuedMatch(
            match_id="EUW1_1", platform="euw1", band="HIGH", corpus="A"
        )

    def test_rows_default_to_corpus_a(self):
        """Corpus B (timelines) is Phase 2. Nothing here may enqueue it."""
        assert QueuedMatch(match_id="EUW1_1", platform="euw1", band="LOW").corpus == "A"

    def test_players_from_an_uncrawled_platform_are_skipped(self):
        """Guessing a route for an unknown platform would put rows into the
        baselines that no aggregate may pool."""
        transport = PagingTransport({0: ["NA1_1"]})
        client = make_client(transport)
        queue = InMemoryMatchQueue()

        added = run_discovery(client, [player("p-1", platform="na1")], queue)

        assert added == 0
        assert len(queue) == 0
        assert transport.urls == []  # skipped before spending a request

    def test_each_player_is_discovered_on_its_own_regions_route(self):
        transport = PagingTransport({0: ["M_1"]})
        client = make_client(transport)
        queue = InMemoryMatchQueue()

        run_discovery(
            client,
            [player("p-euw", platform="euw1"), player("p-kr", platform="kr")],
            queue,
        )

        hosts = {url.split("/lol/")[0] for url in transport.urls}
        assert hosts == {
            "https://europe.api.riotgames.com",
            "https://asia.api.riotgames.com",
        }
