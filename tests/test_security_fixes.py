"""Regression tests for the findings of the run-1 security audit.

Each test names the abuse it closes. They run the real FastAPI app against
in-memory fakes and a fake clock, with no network or database.
"""

from __future__ import annotations

import dataclasses
import sys
import types
import warnings
from contextlib import contextmanager

import pytest

warnings.filterwarnings("ignore")

from fastapi.testclient import TestClient

import lol_intel.api.app as app_module
from lol_intel.api.app import create_app
from lol_intel.api.deps import ApiDeps, in_memory_store_provider
from lol_intel.api.rate_limit import PerClientTokenBucket
from lol_intel.counters.cache import BoundedResponseCache, TokenBucket
from lol_intel.counters.roster import CHAMPION_IDS
from lol_intel.metrics import PgWebVitalStore, WebVitalSample
from lol_intel.riot.client import (
    MAX_RETRY_AFTER_SECONDS,
    RiotClient,
    RiotNotFound,
    RiotResponse,
    RiotUnavailable,
)
from lol_intel.riot.clock import FakeClock
from lol_intel.riot.rate_limiter import (
    DualWindowLimiter,
    InMemoryWindowStore,
    RateLimitWindow,
    RateLimitWouldBlock,
)
from lol_intel.viewer.account import InMemoryPuuidCache, NOT_FOUND_TTL_SECONDS
from lol_intel.viewer.jobs import InlineJobRunner
from lol_intel.viewer.rank import InMemoryRankStore
from lol_intel.viewer.region import InMemoryRouteCache
from tests.test_api import ScriptedRiotClient, summary
from tests.test_counters_api import FakeCounterStore, band_row

IDS = sorted(CHAMPION_IDS)


class HoldingRunner:
    """Leaves jobs queued, like the production QueueJobRunner."""

    def __init__(self):
        self.held = []

    def submit(self, work):
        self.held.append(work)


class ManyAccounts(ScriptedRiotClient):
    """Every Riot ID resolves to its own puuid."""

    def get(self, *, region, method, url):
        if method == "account-v1.getByRiotId":
            self.account_calls += 1
            return {"puuid": "p-" + url.rsplit("/", 2)[-2]}
        return super().get(region=region, method=method, url=url)


def ranked_client(cls=ScriptedRiotClient, **kwargs):
    return cls(
        ranked_ids=["EUW1_30"],
        summaries={"EUW1_30": summary("EUW1_30")},
        **kwargs,
    )


def build(client=None, *, runner=None, counter_store=None, clock=None, stores=None, **options):
    clock = clock or FakeClock(1_700_000_000)
    app = create_app(
        ApiDeps(
            client=client or ScriptedRiotClient(),
            puuid_cache=InMemoryPuuidCache(clock),
            route_cache=InMemoryRouteCache(clock),
            stores=stores or in_memory_store_provider(clock, counter_store=counter_store),
            runner=runner or InlineJobRunner(),
            clock=clock,
            cors_origins=("http://localhost:3000",),
        ),
        **options,
    )
    return TestClient(app, raise_server_exceptions=False)


def xff(address):
    return {"X-Forwarded-For": address}


# ----------------------------------------------------------------- lookups
def test_starting_lookups_has_its_own_tight_per_client_limit():
    clock = FakeClock(1_700_000_000)
    limiter = PerClientTokenBucket(clock=clock, capacity=3, refill_per_second=0.1)
    with build(ranked_client(), clock=clock, lookup_limiter=limiter) as http:
        first = [http.post("/api/v1/lookups", json={"riot_id": "a#EUW"}, headers=xff("1.1.1.1")).status_code for _ in range(4)]
        other = http.post("/api/v1/lookups", json={"riot_id": "a#EUW"}, headers=xff("2.2.2.2"))

    assert first == [202, 202, 202, 429]
    assert other.status_code == 202


def test_an_unknown_riot_id_is_remembered_briefly_so_guessing_costs_one_call():
    clock = FakeClock(1_700_000_000)
    client = ScriptedRiotClient(account_result=RiotNotFound("nope"))
    with build(client, clock=clock) as http:
        for _ in range(3):
            response = http.post("/api/v1/lookups", json={"riot_id": "ghost#EUW"})
            assert response.status_code == 404
        assert client.account_calls == 1

        clock.advance(NOT_FOUND_TTL_SECONDS + 1)
        http.post("/api/v1/lookups", json={"riot_id": "ghost#EUW"})

    assert client.account_calls == 2


def test_asking_again_while_a_lookup_is_queued_reuses_that_job():
    runner = HoldingRunner()
    with build(ranked_client(), runner=runner) as http:
        first = http.post("/api/v1/lookups", json={"riot_id": "a#EUW"}).json()
        second = http.post("/api/v1/lookups", json={"riot_id": "a#EUW"}).json()
        deeper = http.post("/api/v1/lookups", json={"riot_id": "a#EUW", "full_history": True}).json()

    assert first["job_id"] == second["job_id"]
    assert deeper["job_id"] != first["job_id"]
    assert len(runner.held) == 2


def test_the_lookup_queue_is_capped(monkeypatch):
    monkeypatch.setattr(app_module, "MAX_QUEUED_LOOKUPS", 2)
    runner = HoldingRunner()
    with build(ranked_client(ManyAccounts), runner=runner) as http:
        codes = [http.post("/api/v1/lookups", json={"riot_id": f"p{i}#EUW"}).status_code for i in range(4)]

    assert codes == [202, 202, 429, 429]
    assert len(runner.held) == 2


def test_the_limiter_fails_fast_instead_of_parking_a_visitor_behind_the_budget():
    clock = FakeClock(1_700_000_000)
    limiter = DualWindowLimiter(
        clock=clock,
        store=InMemoryWindowStore(),
        short=RateLimitWindow(20, 1),
        long=RateLimitWindow(100, 120),
        max_wait=5.0,
    )
    for _ in range(100):
        limiter.acquire("europe", "match-v5.getMatch")
    before = clock.now()

    with pytest.raises(RateLimitWouldBlock):
        limiter.acquire("europe", "match-v5.getMatch")

    assert clock.now() == before  # it did not sleep


def test_a_blocked_budget_reaches_the_visitor_as_a_riot_unavailable_error():
    class Blocked:
        def acquire(self, region, method):
            raise RateLimitWouldBlock("spent")

        def reconcile(self, region, header):
            raise AssertionError("no request should have been sent")

    class Sent:
        def send(self, url, headers):
            raise AssertionError("no request should have been sent")

    client = RiotClient(api_key="k", limiter=Blocked(), transport=Sent(), clock=FakeClock())

    with pytest.raises(RiotUnavailable):
        client.get(region="europe", method="account-v1.getByRiotId", url="https://x/")


@pytest.mark.parametrize("raw", ["inf", "1e12", "nan", "-5", "abc"])
def test_a_huge_retry_after_cannot_park_a_worker(raw):
    client = RiotClient(api_key="k", limiter=None, transport=None, clock=FakeClock())

    seconds = client._retry_after_seconds(RiotResponse(429, {"Retry-After": raw}))

    assert 0.0 <= seconds <= MAX_RETRY_AFTER_SECONDS


def test_dot_segments_and_oversized_riot_ids_are_rejected():
    with build(ranked_client()) as http:
        dots = http.post("/api/v1/lookups", json={"riot_id": "..#EUW"})
        huge = http.post("/api/v1/lookups", json={"riot_id": "a" * 5000 + "#EUW"})

    assert dots.status_code == 400
    assert dots.json()["error"] == "invalid_riot_id"
    assert huge.status_code == 400


@pytest.mark.parametrize("puuid", ["bad%00id", "a.b", "a%2Fb", "x" * 101])
def test_player_ids_with_unsafe_characters_are_rejected_before_any_query(puuid):
    with build(ScriptedRiotClient()) as http:
        history = http.get(f"/api/v1/players/{puuid}/history")
        detail = http.get(f"/api/v1/players/{puuid}/matches/EUW1_1")

    assert history.status_code in (400, 404)
    assert history.status_code != 500
    assert detail.status_code != 500


def test_ipv6_clients_share_one_bucket_per_64_prefix():
    clock = FakeClock(1_700_000_000)
    limiter = PerClientTokenBucket(clock=clock, capacity=2, refill_per_second=0.001)
    with build(ScriptedRiotClient(), clock=clock, api_limiter=limiter) as http:
        codes = [
            http.get("/api/v1/jobs/none", headers=xff(f"2001:db8:0:1::{n}")).status_code
            for n in (1, 2, 3)
        ]
        elsewhere = http.get("/api/v1/jobs/none", headers=xff("2001:db8:0:2::1")).status_code

    assert codes == [404, 404, 429]
    assert elsewhere == 404


# ------------------------------------------------------------ counters reads
def counters_store():
    return FakeCounterStore(patch="16.19", band_rows_by_patch={"16.19": [band_row(IDS[0], 260, 500)]})


def test_one_client_cannot_drain_the_cold_read_budget_for_everyone():
    clock = FakeClock(1_700_000_000)
    store = counters_store()
    with build(
        counter_store=store,
        clock=clock,
        counters_limiter=TokenBucket(clock=clock, capacity=30, refill_per_second=2.0),
        cold_limiter=PerClientTokenBucket(clock=clock, capacity=10, refill_per_second=0.5),
    ) as http:
        attacker = [
            http.get(f"/api/v1/counters/{champion}?role=TOP&band=HIGH", headers=xff("1.1.1.1")).status_code
            for champion in IDS[:40]
        ]
        victim_counters = http.get(f"/api/v1/counters/{IDS[50]}?role=TOP&band=HIGH", headers=xff("2.2.2.2"))
        victim_tier = http.get("/api/v1/counters/tier-list?role=MIDDLE&band=LOW", headers=xff("2.2.2.2"))

    assert attacker.count(200) == 10
    assert attacker.count(429) == 30
    assert victim_counters.status_code == 200
    assert victim_tier.status_code == 200


def test_the_web_apps_own_server_side_calls_are_not_one_throttled_visitor():
    clock = FakeClock(1_700_000_000)
    store = counters_store()
    with build(
        counter_store=store,
        clock=clock,
        counters_limiter=TokenBucket(clock=clock, capacity=30, refill_per_second=2.0),
        cold_limiter=PerClientTokenBucket(clock=clock, capacity=2, refill_per_second=0.001),
    ) as http:
        # No X-Forwarded-For: a render inside the web container, not a visitor.
        internal = [http.get(f"/api/v1/counters/{champion}?role=TOP&band=HIGH").status_code for champion in IDS[:12]]
        visitor = [
            http.get(f"/api/v1/counters/{champion}?role=TOP&band=HIGH", headers=xff("1.1.1.1")).status_code
            for champion in IDS[20:25]
        ]

    assert internal == [200] * 12
    assert visitor.count(200) == 2  # a visitor is still held to the per-client cap


def test_pair_reads_cannot_evict_the_counters_and_tier_list_cache():
    clock = FakeClock(1_700_000_000)
    store = counters_store()
    with build(
        counter_store=store,
        clock=clock,
        counters_cache=BoundedResponseCache(clock=clock, max_entries=5, ttl_seconds=30.0),
    ) as http:
        http.get("/api/v1/counters/tier-list?role=TOP&band=HIGH")
        warm = store.champion_band_reads
        for enemy in IDS[1:13]:
            assert http.get(f"/api/v1/counters/{enemy}/levels?role=TOP&champion_id={IDS[0]}").status_code == 200
        http.get("/api/v1/counters/tier-list?role=TOP&band=HIGH")

    assert store.champion_band_reads == warm  # the tier list was still cached


def test_champion_builds_is_cached_single_flight_and_throttled_per_client():
    class CountingStore(FakeCounterStore):
        reads = 0

        def champion_purchases(self, patch, role, champion_id):
            type(self).reads += 1
            return super().champion_purchases(patch, role, champion_id)

    clock = FakeClock(1_700_000_000)
    store = CountingStore(patch="16.19")
    with build(
        counter_store=store,
        clock=clock,
        cold_limiter=PerClientTokenBucket(clock=clock, capacity=3, refill_per_second=0.01),
    ) as http:
        repeats = [http.get(f"/api/v1/counters/champion-builds?role=TOP&champion_id={IDS[0]}", headers=xff("1.1.1.1")).status_code for _ in range(5)]
        reads_for_one_champion = CountingStore.reads
        distinct = [
            http.get(f"/api/v1/counters/champion-builds?role=TOP&champion_id={champion}", headers=xff("1.1.1.1")).status_code
            for champion in IDS[1:6]
        ]

    assert repeats == [200] * 5
    assert reads_for_one_champion == 1
    assert distinct.count(429) >= 3


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/counters/999999?role=TOP&band=HIGH",
        "/api/v1/counters/999999/levels?role=TOP&champion_id={ok}",
        "/api/v1/counters/{ok}/levels?role=TOP&champion_id=999999",
        "/api/v1/counters/999999/items?role=TOP&champion_id={ok}",
        "/api/v1/counters/999999/provisional?role=TOP&champion_id={ok}",
        "/api/v1/counters/champion-builds?role=TOP&champion_id=999999",
    ],
)
def test_unknown_champion_ids_are_rejected_before_any_read_or_cache_key(path):
    store = counters_store()
    with build(counter_store=store) as http:
        response = http.get(path.format(ok=IDS[0]))

    assert response.status_code == 400
    assert response.json()["error"] == "invalid_request"
    assert store.champion_band_reads == 0


def test_only_real_champions_can_be_recorded_as_unavailable():
    with build(counter_store=counters_store()) as http:
        fake = http.post("/api/v1/counters/unavailable-requests?champion_id=100001&role=TOP")
        real = http.post(f"/api/v1/counters/unavailable-requests?champion_id={IDS[0]}&role=TOP")

    assert fake.status_code == 400
    assert real.status_code == 200


# -------------------------------------------------------------- rank tracking
class SpyRankStore(InMemoryRankStore):
    def __init__(self):
        super().__init__()
        self.touches = []

    def touch(self, puuid):
        self.touches.append(puuid)


def spy_provider(clock, spy):
    base = in_memory_store_provider(clock)

    @contextmanager
    def provider():
        with base() as session:
            yield dataclasses.replace(session, rank_store=spy)

    return provider


def test_only_the_token_holders_visit_keeps_rank_tracking_alive():
    clock = FakeClock(1_700_000_000)
    spy = SpyRankStore()
    with build(ranked_client(league_entries=[]), clock=clock, stores=spy_provider(clock, spy)) as http:
        http.post("/api/v1/lookups", json={"riot_id": "a#EUW"})
        token = http.post("/api/v1/players/p-viewer/rank-tracking").json()["token"]
        http.post("/api/v1/players/p-viewer/rank-tracking")  # a second caller

        http.get("/api/v1/players/p-viewer/history")
        http.get("/api/v1/players/p-viewer/history", headers={"X-Rank-Token": "guess"})
        stranger_touches = list(spy.touches)
        http.get("/api/v1/players/p-viewer/history", headers={"X-Rank-Token": token})

    assert stranger_touches == []
    assert spy.touches == ["p-viewer"]


def test_a_second_start_does_not_renew_someone_elses_tracking_in_postgres():
    import inspect

    from lol_intel.db.stores import PgRankStore

    source = inspect.getsource(PgRankStore.start_tracking)

    assert "WHEN rank_tracking.token_hash = EXCLUDED.token_hash THEN now()" in source
    assert "ELSE rank_tracking.last_seen_at" in source


def test_starting_rank_tracking_is_rate_limited_per_client():
    clock = FakeClock(1_700_000_000)
    limiter = PerClientTokenBucket(clock=clock, capacity=2, refill_per_second=0.001)
    with build(ranked_client(), clock=clock, tracking_limiter=limiter) as http:
        http.post("/api/v1/lookups", json={"riot_id": "a#EUW"})
        codes = [
            http.post("/api/v1/players/p-viewer/rank-tracking", headers=xff("1.1.1.1")).status_code
            for _ in range(3)
        ]
        elsewhere = http.post("/api/v1/players/p-viewer/rank-tracking", headers=xff("2.2.2.2")).status_code

    assert codes == [200, 200, 429]
    assert elsewhere == 200


# ------------------------------------------------------------------- storage
def test_a_web_vital_write_is_a_single_insert_with_no_inline_scan():
    statements = []

    class Cursor:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def execute(self, sql, params=None):
            statements.append(sql)

    class Conn:
        def cursor(self):
            return Cursor()

        def commit(self):
            pass

        def rollback(self):
            pass

    PgWebVitalStore(Conn()).record(WebVitalSample(metric="LCP", value=1.0, rating="good", path="/"))

    assert len(statements) == 1
    assert statements[0].lstrip().upper().startswith("INSERT")


def test_the_api_database_connection_carries_a_statement_timeout(monkeypatch):
    seen = {}
    fake = types.ModuleType("psycopg")
    fake.connect = lambda dsn, **kwargs: seen.update(dsn=dsn, **kwargs) or object()
    monkeypatch.setitem(sys.modules, "psycopg", fake)

    from lol_intel.db.stores import connect

    connect("postgresql://u:p@h/db", statement_timeout_ms=1500)
    assert seen["options"] == "-c statement_timeout=1500"

    seen.clear()
    connect("postgresql://u:p@h/db")
    assert "options" not in seen


def test_the_rank_lookup_is_not_starved_by_the_counters_cold_read_budget():
    clock = FakeClock(1_700_000_000)
    drained = TokenBucket(clock=clock, capacity=1, refill_per_second=0.0001)
    drained.allow()  # the counters budget is empty
    entries = [{"queueType": "RANKED_SOLO_5x5", "tier": "BRONZE", "rank": "III", "leaguePoints": 47, "wins": 7, "losses": 6}]
    with build(ranked_client(league_entries=entries), clock=clock, counters_limiter=drained) as http:
        http.post("/api/v1/lookups", json={"riot_id": "a#EUW"})
        history = http.get("/api/v1/players/p-viewer/history").json()

    assert history["rank"]["solo"]["lp"] == 47

