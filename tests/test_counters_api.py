from __future__ import annotations
from datetime import datetime, timezone
import warnings

import pytest

warnings.filterwarnings("ignore", message=r"The anyio\.abc\.BlockingPortal alias is deprecated.*", category=DeprecationWarning)
warnings.filterwarnings("ignore", message=r"'asyncio\.iscoroutinefunction' is deprecated.*", category=DeprecationWarning)

from fastapi.testclient import TestClient

from lol_intel.api.app import create_app
from lol_intel.api.deps import ApiDeps, StoreSession, in_memory_store_provider
from lol_intel.counters.cache import BoundedResponseCache, TokenBucket
from lol_intel.counters.models import AgreementCounts, BandRow, ChampionPatchBandRow, ChampionRow, MatchupRow, RawMatchupSampleRow, SourceBands
from lol_intel.riot.clock import FakeClock
from lol_intel.viewer.account import InMemoryPuuidCache
from lol_intel.viewer.jobs import InlineJobRunner
from lol_intel.viewer.region import InMemoryRouteCache


pytestmark = pytest.mark.filterwarnings(
    "ignore:'asyncio.iscoroutinefunction' is deprecated.*:DeprecationWarning"
)


def bands(low, mid, high, *, n=2_000, ci95=0.02):
    return SourceBands("MAJOR", (BandRow("LOW", n, low, ci95), BandRow("MID", n, mid, ci95), BandRow("HIGH", n, high, ci95)))


class FakeCounterStore:
    def __init__(self, patch="16.17", champions=(), matchups=(), agreement=AgreementCounts(1, 1), popular=(58, 266), samples=(), raw_samples=(), pair_ready=(54, 266), refreshed_at=None, pair_games=0, purchases=(), previous_patch=None, band_rows_by_patch=None, champion_purchases=(), champion_runes=(), champion_games=0):
        self.patch = patch
        self.champions = champions
        self.matchups = matchups
        self.agreement = agreement
        self.popular = popular
        self.samples = samples
        self.raw_samples = raw_samples
        self.pair_ready = pair_ready
        self.refreshed_at = refreshed_at
        self.pair_games = pair_games
        self.purchases = purchases
        self.previous_patch = previous_patch
        self.band_rows_by_patch = band_rows_by_patch or {}
        self.champion_band_reads = 0
        self.last_region = None
        self._champion_purchases = champion_purchases
        self._champion_runes = champion_runes
        self.champion_games = champion_games

    def serving_patch(self):
        return self.patch

    def last_refresh_at(self):
        return self.refreshed_at

    def agreement_counts(self, patch, role):
        return self.agreement

    def champion_rows(self, patch, role):
        return self.champions

    def popular_champion_ids(self, patch, role, band, limit):
        return self.popular[:limit]

    def matchup_rows(self, patch, role, enemy_champion_id):
        return self.matchups

    def matchup_sample_rows(self, patch, role, enemy_champion_id):
        return self.samples

    def raw_matchup_sample_rows(self, patch, role, champion_id, opponent_id):
        return self.raw_samples

    def pair_ready_opponent_ids(self, patch, role):
        return self.pair_ready

    def pair_band_games(self, patch, role, champion_id, opponent_id, band):
        return self.pair_games

    def pair_purchases(self, patch, role, champion_id, opponent_id):
        return self.purchases

    def pair_summoners(self, patch, role, champion_id, opponent_id):
        return getattr(self, "summoners", [])

    def pair_lane_kills(self, patch, role, champion_id, opponent_id):
        self.lane_kill_request = (patch, role, champion_id, opponent_id)
        return (
            getattr(self, "lane_kill_patches", ()),
            getattr(self, "lane_kill_games", 0),
            getattr(self, "lane_kills", ()),
        )

    def champion_purchases(self, patch, role, champion_id):
        return self._champion_purchases

    def champion_runes(self, patch, role, champion_id):
        return self._champion_runes

    def champion_band_games(self, patch, role, champion_id, band):
        return self.champion_games

    def previous_serving_patch(self, patch):
        return self.previous_patch

    def jungle_matchup_rows(self, patch_count):
        return (["16.23", "16.22", "16.21"][:patch_count], list(getattr(self, "jungle_rows", ())))

    def support_matchup_rows(self, patch_count):
        return (["16.23", "16.22", "16.21"][:patch_count], list(getattr(self, "support_rows", ())))

    def bot_duo_rows(self, patch_count):
        return (["16.23", "16.22", "16.21"][:patch_count], list(getattr(self, "duo_rows", ())))

    def champion_band_rows(self, patch, role, band, region="ALL"):
        self.champion_band_reads += 1
        self.last_region = region
        return self.band_rows_by_patch.get(patch, ())


class CountingCounterStore(FakeCounterStore):
    """Counts champion-row reads, so a cache hit is observable from outside."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.champion_reads = 0

    def champion_rows(self, patch, role):
        self.champion_reads += 1
        return super().champion_rows(patch, role)


def make_client(counter_store, *, counters_cache=None, counters_limiter=None):
    clock = FakeClock(1_700_000_000)
    stores = in_memory_store_provider(clock, counter_store=counter_store)
    app = create_app(ApiDeps(
        client=object(),
        puuid_cache=InMemoryPuuidCache(clock),
        route_cache=InMemoryRouteCache(clock),
        stores=stores,
        runner=InlineJobRunner(),
        clock=clock,
        cors_origins=("http://localhost:3000",),
    ), counters_cache=counters_cache, counters_limiter=counters_limiter)
    return TestClient(app, raise_server_exceptions=False)


def assert_error(response, status=400):
    assert response.status_code == status
    assert response.json() == {"error": "invalid_request", "message": "Invalid request."}


def test_counters_api_has_the_documented_shape_and_key_order():
    champion = ChampionRow(1, True, bands(0.40, 0.50, 0.60))
    matchup = MatchupRow(1, True, bands(0.40, 0.50, 0.65))
    with make_client(FakeCounterStore(champions=[champion], matchups=[matchup])) as http:
        response = http.get("/api/v1/counters/58?role=TOP&band=MID")

    assert response.status_code == 200
    body = response.json()
    assert list(body) == ["patch", "role", "enemy_champion_id", "viewer_band", "agreement", "minimum_sample", "minimum_samples", "reliable_matchup_sample", "counters", "suppressed_matchups", "refreshed_at"]
    assert body["patch"] == "16.17"
    assert body["role"] == "TOP"
    assert body["enemy_champion_id"] == 58
    assert body["refreshed_at"] is None
    assert body["viewer_band"] == "MID"
    assert list(body["agreement"]) == ["compared_champions", "poolable_champions", "pass_rate"]
    assert set(body["counters"][0]) == {"champion_id", "baseline_source", "region_sensitive", "champion", "matchup", "selected_matchup", "matchup_difficulty", "matchup_sample", "trap_badge"}
    assert set(body["counters"][0]["champion"]) == {"wr_low", "wr_mid", "wr_high", "gap", "monotonic", "n_min_band"}
    assert set(body["counters"][0]["matchup"]) == {"wr_low", "wr_mid", "wr_high", "gap", "monotonic", "n_min_band", "reliable"}


def test_counter_validation_uses_the_shared_invalid_request_envelope():
    with make_client(FakeCounterStore()) as http:
        responses = [
            http.get("/api/v1/counters/58?role=JUNGLE&band=LOW"),
            http.get("/api/v1/counters/58?role=TOP&band=MEDIUM"),
            http.get("/api/v1/counters/nope?role=TOP&band=LOW"),
            http.get("/api/v1/counters/0?role=TOP&band=LOW"),
            http.get("/api/v1/counters/-2?role=TOP&band=LOW"),
        ]
    for response in responses:
        assert_error(response)


def test_counter_shortcuts_follow_the_requested_role_and_band():
    with make_client(FakeCounterStore(popular=(266, 58, 54))) as http:
        response = http.get("/api/v1/counters/shortcuts?role=TOP&band=MID")
    assert response.status_code == 200
    assert response.json() == {
        "patch": "16.17",
        "role": "TOP",
        "band": "MID",
        "champion_ids": [266, 58, 54],
        "pair_ready_champion_ids": [54, 266],
    }


def band_row(champion_id, wins, n, *, poolable=True):
    return ChampionPatchBandRow(
        champion_id=champion_id, source="MAJOR" if poolable is True else "EUW",
        poolable=poolable, n=n, wins=wins, win_rate=wins / n, ci95=0.02,
    )


def test_tier_list_validation_uses_the_shared_invalid_request_envelope():
    with make_client(FakeCounterStore()) as http:
        responses = [
            http.get("/api/v1/counters/tier-list?role=BOTTOM&band=HIGH"),
            http.get("/api/v1/counters/tier-list?role=TOP&band=MEDIUM"),
            http.get("/api/v1/counters/tier-list?role=TOP"),
            http.get("/api/v1/counters/tier-list?band=HIGH"),
        ]
    for response in responses:
        assert_error(response)


def test_tier_list_endpoint_has_the_documented_shape():
    store = FakeCounterStore(
        patch="16.19",
        previous_patch="16.18",
        band_rows_by_patch={
            "16.19": [band_row(122, 260, 500), band_row(14, 240, 500)],
            "16.18": [band_row(122, 220, 500)],
        },
    )
    with make_client(store) as http:
        response = http.get("/api/v1/counters/tier-list?role=TOP&band=HIGH")
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {
        "patch", "previous_patch", "role", "band", "region", "minimum_sample",
        "champions", "refreshed_at",
    }
    assert (
        body["patch"], body["previous_patch"], body["role"], body["band"], body["region"]
    ) == ("16.19", "16.18", "TOP", "HIGH", "ALL")
    assert set(body["champions"][0]) == {
        "champion_id", "source", "region_sensitive", "n", "wins", "win_rate",
        "ci95", "previous", "delta", "delta_significant",
    }
    ranked = [entry["champion_id"] for entry in body["champions"]]
    assert ranked == sorted(
        ranked, key=lambda cid: -[e for e in body["champions"] if e["champion_id"] == cid][0]["win_rate"]
    )


def test_tier_list_accepts_all_ranks_without_widening_other_endpoints():
    store = FakeCounterStore(
        patch="16.19",
        band_rows_by_patch={"16.19": [band_row(122, 780, 1500)]},
    )
    with make_client(store) as http:
        response = http.get("/api/v1/counters/tier-list?role=TOP&band=ALL")
        counter_response = http.get("/api/v1/counters/58?role=TOP&band=ALL")

    assert response.status_code == 200
    assert response.json()["band"] == "ALL"
    assert response.json()["champions"][0]["n"] == 1500
    assert_error(counter_response)


def test_tier_list_ranks_junglers_but_counters_stay_lane_only():
    """Counters stay lane-only; jungle builds are served (migration 0036)."""
    store = FakeCounterStore(
        patch="16.19",
        band_rows_by_patch={"16.19": [band_row(64, 780, 1500)]},
    )
    with make_client(store) as http:
        response = http.get("/api/v1/counters/tier-list?role=JUNGLE&band=HIGH&region=KR")
        counter_response = http.get("/api/v1/counters/64?role=JUNGLE&band=HIGH")
        builds_response = http.get("/api/v1/counters/champion-builds?role=JUNGLE&champion_id=64")

    assert response.status_code == 200
    assert response.json()["role"] == "JUNGLE"
    assert response.json()["champions"][0]["champion_id"] == 64
    assert_error(counter_response)
    assert builds_response.status_code == 200
    assert builds_response.json()["role"] == "JUNGLE"


def test_tier_list_is_a_200_with_empty_champions_when_no_patch_is_served():
    with make_client(FakeCounterStore(patch=None)) as http:
        response = http.get("/api/v1/counters/tier-list?role=TOP&band=HIGH")
    assert response.status_code == 200
    body = response.json()
    assert (body["patch"], body["previous_patch"], body["champions"]) == (None, None, [])


def test_repeat_tier_list_requests_are_served_from_the_bounded_cache():
    store = FakeCounterStore(
        patch="16.19",
        band_rows_by_patch={"16.19": [band_row(122, 260, 500)]},
    )
    with make_client(store) as http:
        first = http.get("/api/v1/counters/tier-list?role=TOP&band=HIGH")
        second = http.get("/api/v1/counters/tier-list?role=TOP&band=HIGH")
        # A different band is a different key and must read the store again.
        third = http.get("/api/v1/counters/tier-list?role=TOP&band=LOW")

    assert first.status_code == second.status_code == third.status_code == 200
    assert first.json() == second.json()
    assert store.champion_band_reads == 2


def test_the_whole_table_patch_lookups_are_remembered_across_different_requests():
    class LookupCountingStore(FakeCounterStore):
        serving_calls = 0
        previous_calls = 0

        def serving_patch(self):
            type(self).serving_calls += 1
            return super().serving_patch()

        def previous_serving_patch(self, patch):
            type(self).previous_calls += 1
            return super().previous_serving_patch(patch)

    store = LookupCountingStore(
        patch="16.19",
        band_rows_by_patch={"16.19": [band_row(122, 260, 500)]},
    )
    with make_client(store) as http:
        for band in ("HIGH", "LOW", "MID", "ALL"):
            assert http.get(f"/api/v1/counters/tier-list?role=TOP&band={band}").status_code == 200

    # Four distinct responses were built, but the patch scans ran once.
    assert LookupCountingStore.serving_calls == 1
    assert LookupCountingStore.previous_calls == 1


def test_shared_counter_data_is_cacheable_but_errors_and_personal_data_are_not():
    store = FakeCounterStore(
        patch="16.19",
        band_rows_by_patch={"16.19": [band_row(122, 260, 500)]},
    )
    with make_client(store) as http:
        ok = http.get("/api/v1/counters/tier-list?role=TOP&band=HIGH")
        bad = http.get("/api/v1/counters/tier-list?role=NOPE&band=HIGH")
        history = http.get("/api/v1/players/anyone/history")
        job = http.get("/api/v1/jobs/missing")

    assert ok.status_code == 200
    assert "s-maxage=300" in ok.headers["cache-control"]
    assert "public" in ok.headers["cache-control"]
    # Errors must not be kept by a cache, and nothing about a player ever is.
    assert "cache-control" not in bad.headers
    assert "cache-control" not in history.headers
    assert "cache-control" not in job.headers


def test_tier_list_region_is_validated_and_defaults_to_all():
    with make_client(FakeCounterStore()) as http:
        bad = http.get("/api/v1/counters/tier-list?role=TOP&band=HIGH&region=NA")
        default = http.get("/api/v1/counters/tier-list?role=TOP&band=HIGH")
        explicit = http.get("/api/v1/counters/tier-list?role=TOP&band=HIGH&region=SEA")
    assert_error(bad)
    assert default.json()["region"] == "ALL"
    assert explicit.json()["region"] == "SEA"


def test_a_different_region_is_a_different_cache_key():
    store = FakeCounterStore(
        patch="16.19",
        band_rows_by_patch={"16.19": [band_row(122, 260, 500)]},
    )
    with make_client(store) as http:
        euw = http.get("/api/v1/counters/tier-list?role=TOP&band=HIGH&region=EUW")
        euw_again = http.get("/api/v1/counters/tier-list?role=TOP&band=HIGH&region=EUW")
        kr = http.get("/api/v1/counters/tier-list?role=TOP&band=HIGH&region=KR")

    assert euw.status_code == euw_again.status_code == kr.status_code == 200
    assert euw.json() == euw_again.json()
    assert store.champion_band_reads == 2
    assert store.last_region == "KR"


def test_provisional_matchup_endpoint_requires_an_explicit_request_and_returns_gap():
    champion = ChampionRow(54, True, bands(0.50, 0.52, 0.55))
    raw_samples = [
        RawMatchupSampleRow(54, "euw1", "LOW", 40, 20),
        RawMatchupSampleRow(54, "kr", "LOW", 20, 12),
        RawMatchupSampleRow(54, "euw1", "HIGH", 10, 7),
        RawMatchupSampleRow(54, "kr", "HIGH", 10, 5),
    ]
    with make_client(FakeCounterStore(champions=[champion], raw_samples=raw_samples)) as http:
        response = http.get("/api/v1/counters/126/provisional?role=TOP&champion_id=54")

    assert response.status_code == 200
    assert response.json()["bands"]["low"] == {
        "wins": 32,
        "games": 60,
        "win_rate": 0.533,
        "floor": 150,
    }
    assert response.json()["gap"] == 0.067


def test_no_qualifying_patch_is_a_successful_empty_state():
    with make_client(FakeCounterStore(patch=None, agreement=AgreementCounts(99, 99))) as http:
        response = http.get("/api/v1/counters/58?role=MIDDLE&band=HIGH")

    assert response.status_code == 200
    assert response.json() == {
        "patch": None,
        "role": "MIDDLE",
        "enemy_champion_id": 58,
        "viewer_band": "HIGH",
        "agreement": {"compared_champions": 0, "poolable_champions": 0, "pass_rate": None},
        "minimum_sample": 150,
        "minimum_samples": {"low": 150, "mid": 75, "high": 25},
        "reliable_matchup_sample": 1000,
        "counters": [],
        "suppressed_matchups": 0,
        "refreshed_at": None,
    }


def test_unavailable_champion_requests_are_counted_per_role():
    with make_client(FakeCounterStore()) as http:
        first = http.post("/api/v1/counters/unavailable-requests?champion_id=10&role=MIDDLE")
        second = http.post("/api/v1/counters/unavailable-requests?champion_id=10&role=MIDDLE")
        top = http.post("/api/v1/counters/unavailable-requests?champion_id=10&role=TOP")

    assert first.json() == {"champion_id": 10, "role": "MIDDLE", "request_count": 1}
    assert second.json() == {"champion_id": 10, "role": "MIDDLE", "request_count": 2}
    assert top.json() == {"champion_id": 10, "role": "TOP", "request_count": 1}


def test_unavailable_champion_requests_reject_an_unknown_role():
    with make_client(FakeCounterStore()) as http:
        response = http.post("/api/v1/counters/unavailable-requests?champion_id=10&role=JUNGLE")

    assert_error(response)


def test_counter_response_reports_the_last_completed_refresh_in_utc():
    refreshed_at = datetime(2026, 9, 16, 13, 25, 18, tzinfo=timezone.utc)
    with make_client(FakeCounterStore(refreshed_at=refreshed_at)) as http:
        body = http.get("/api/v1/counters/58?role=TOP&band=LOW").json()
    assert body["refreshed_at"] == "2026-09-16T13:25:18Z"


def test_qualified_patch_with_no_rows_for_role_keeps_patch_and_returns_empty_lists():
    with make_client(FakeCounterStore(champions=[], matchups=[], agreement=AgreementCounts(0, 0))) as http:
        response = http.get("/api/v1/counters/58?role=TOP&band=LOW")

    assert response.status_code == 200
    body = response.json()
    assert body["patch"] == "16.17"
    assert body["counters"] == []
    assert body["suppressed_matchups"] == 0
    assert body["agreement"]["pass_rate"] is None


def test_repeat_requests_are_served_from_the_bounded_cache_not_the_database():
    store = CountingCounterStore(
        champions=[ChampionRow(1, True, bands(0.40, 0.50, 0.60))], matchups=[]
    )
    with make_client(store) as http:
        first = http.get("/api/v1/counters/58?role=TOP&band=MID")
        second = http.get("/api/v1/counters/58?role=TOP&band=MID")
        # A different band is a different key and must read the store again.
        third = http.get("/api/v1/counters/58?role=TOP&band=HIGH")

    assert first.status_code == second.status_code == third.status_code == 200
    assert first.json() == second.json()
    assert store.champion_reads == 2


def test_an_expired_entry_is_read_from_the_store_again():
    clock = FakeClock(1_700_000_000)
    cache = BoundedResponseCache(clock=clock, max_entries=4, ttl_seconds=30.0)
    store = CountingCounterStore(
        champions=[ChampionRow(1, True, bands(0.40, 0.50, 0.60))], matchups=[]
    )
    with make_client(store, counters_cache=cache) as http:
        http.get("/api/v1/counters/58?role=TOP&band=MID")
        http.get("/api/v1/counters/58?role=TOP&band=MID")
        assert store.champion_reads == 1

        clock.advance(30.0)
        http.get("/api/v1/counters/58?role=TOP&band=MID")
    assert store.champion_reads == 2


def test_counter_requests_are_limited_before_distinct_ids_hit_the_store():
    clock = FakeClock(1_700_000_000)
    limiter = TokenBucket(clock=clock, capacity=2, refill_per_second=1.0)
    store = CountingCounterStore(
        champions=[ChampionRow(1, True, bands(0.40, 0.50, 0.60))], matchups=[]
    )
    with make_client(store, counters_limiter=limiter) as http:
        first = http.get("/api/v1/counters/1?role=TOP&band=MID")
        second = http.get("/api/v1/counters/2?role=TOP&band=MID")
        limited = http.get("/api/v1/counters/3?role=TOP&band=MID")
    assert first.status_code == second.status_code == 200
    assert limited.status_code == 429
    assert limited.json()["error"] == "rate_limited"
    assert store.champion_reads == 2



def test_shortcuts_also_name_the_enemies_that_have_pair_data():
    # Popularity alone sends a viewer to matchups whose pairs are all withheld,
    # which is exactly how a working feature reads as broken.
    with make_client(FakeCounterStore(pair_ready=(54, 266))) as http:
        body = http.get("/api/v1/counters/shortcuts?role=TOP&band=LOW").json()
    assert set(body) == {
        "patch",
        "role",
        "band",
        "champion_ids",
        "pair_ready_champion_ids",
    }
    assert body["pair_ready_champion_ids"] == [54, 266]


def test_no_pair_ready_enemies_is_an_empty_list_not_an_error():
    # Routinely true early in a patch. It must not become a 500 or a null.
    with make_client(FakeCounterStore(pair_ready=())) as http:
        response = http.get("/api/v1/counters/shortcuts?role=TOP&band=LOW")
    assert response.status_code == 200
    assert response.json()["pair_ready_champion_ids"] == []


def test_shortcuts_report_no_pair_ready_enemies_when_no_patch_is_served():
    with make_client(FakeCounterStore(patch=None, pair_ready=(54,))) as http:
        body = http.get("/api/v1/counters/shortcuts?role=TOP&band=LOW").json()
    assert body["patch"] is None
    assert body["champion_ids"] == []
    assert body["pair_ready_champion_ids"] == []


def test_the_builds_endpoint_has_the_documented_shape():
    from lol_intel.counters.builds import PurchaseRow

    rows = []
    for index in range(30):
        for item_id, minute in ((1055, 0.2), (6631, 10.8), (3047, 10.0)):
            rows.append(
                PurchaseRow(
                    match_id=f"EUW1_{index}",
                    win=index % 2 == 0,
                    item_id=item_id,
                    ts_ms=int(minute * 60_000),
                )
            )
    store = FakeCounterStore(purchases=rows, pair_games=35)
    with make_client(store) as http:
        response = http.get("/api/v1/counters/14/items?role=TOP&champion_id=122")

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {
        "patch",
        "role",
        "champion_id",
        "enemy_champion_id",
        "band",
        "pair_games",
        "games_with_items",
        "minimum_sample",
        "builds_differ_significantly",
        "builds",
        "boots",
        "names",
        "summoners",
        "refreshed_at",
    }
    # Item art is served by id, so the names travel with the response or the
    # page has nothing to label a purchase with.
    assert body["names"]["6631"] == "Stridebreaker"
    assert body["names"]["3047"] == "Plated Steelcaps"
    assert set(body["builds"][0]) == {
        "core",
        "games",
        "wins",
        "win_rate",
        "ci95",
        "share",
        "preferred",
        "timeline",
    }
    assert set(body["boots"][0]) == {"item_id", "games", "wins", "win_rate", "ci95"}


def test_the_champion_builds_endpoint_has_the_documented_shape():
    from lol_intel.counters.builds import PurchaseRow
    from lol_intel.counters.models import RuneRow

    rows = []
    runes = []
    for index in range(30):
        for item_id, minute in ((1055, 0.2), (6631, 10.8), (3047, 10.0)):
            rows.append(
                PurchaseRow(
                    match_id=f"EUW1_{index}",
                    win=index % 2 == 0,
                    item_id=item_id,
                    ts_ms=int(minute * 60_000),
                )
            )
        runes.append(
            RuneRow(
                match_id=f"EUW1_{index}", keystone_id=8112, primary_style=8100,
                sub_style=8200, rune_ids=(8112, 8126, 8139, 8106, 8234, 8236),
            )
        )
    store = FakeCounterStore(
        champion_purchases=rows, champion_runes=runes, champion_games=35,
    )
    with make_client(store) as http:
        response = http.get(
            "/api/v1/counters/champion-builds?role=TOP&champion_id=122"
        )

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {
        "patch", "role", "champion_id", "band", "champion_games",
        "games_with_items", "minimum_sample", "builds_differ_significantly",
        "builds", "boots", "names", "rune_names", "refreshed_at",
    }
    assert (body["champion_games"], body["games_with_items"]) == (35, 30)
    assert body["names"]["6631"] == "Stridebreaker"
    assert set(body["builds"][0]) == {
        "core", "games", "wins", "win_rate", "ci95", "share", "preferred",
        "timeline", "runes",
    }
    assert set(body["builds"][0]["runes"]) == {
        "keystone_id", "primary_style", "sub_style", "rune_ids", "games", "share",
    }
    assert body["rune_names"]["8112"] == "Electrocute"


def test_the_champion_builds_endpoint_rejects_a_role_the_corpus_cannot_answer():
    with make_client(FakeCounterStore()) as http:
        response = http.get(
            "/api/v1/counters/champion-builds?role=BOTTOM&champion_id=122"
        )
    assert response.status_code == 400
    assert response.json()["error"] == "invalid_request"


def test_the_champion_builds_endpoint_rejects_a_non_positive_champion_id():
    with make_client(FakeCounterStore()) as http:
        response = http.get(
            "/api/v1/counters/champion-builds?role=TOP&champion_id=0"
        )
    assert response.status_code == 400
    assert response.json()["error"] == "invalid_request"


def test_the_item_timeline_rejects_a_role_the_corpus_cannot_answer():
    with make_client(FakeCounterStore()) as http:
        response = http.get("/api/v1/counters/126/items?role=JUNGLE&champion_id=54")
    assert response.status_code == 400
    assert response.json()["error"] == "invalid_request"


def test_the_item_timeline_rejects_a_non_positive_champion_id():
    with make_client(FakeCounterStore()) as http:
        response = http.get("/api/v1/counters/126/items?role=TOP&champion_id=0")
    assert response.status_code == 400
    assert response.json()["error"] == "invalid_request"


def test_level_duels_endpoint_splits_same_level_solo_kills_per_level():
    from lol_intel.counters.level_duels import LaneKillRow

    store = FakeCounterStore()
    store.lane_kill_patches = ("16.15", "16.16", "16.17")
    store.lane_kill_games = 400
    store.lane_kills = (
        [LaneKillRow(True, 3, 3, True)] * 15
        + [LaneKillRow(False, 3, 3, True)] * 6
        + [LaneKillRow(False, 6, 6, True)] * 4
        + [LaneKillRow(True, 6, 5, True)] * 9  # level gap: not a fair 1v1
        + [LaneKillRow(True, 2, 2, False)] * 9  # assisted: a gank
    )
    with make_client(store) as http:
        response = http.get("/api/v1/counters/14/levels?role=TOP&champion_id=122")

    assert response.status_code == 200
    body = response.json()
    assert store.lane_kill_request == ("16.17", "TOP", 122, 14)
    assert body["patches"] == ["16.15", "16.16", "16.17"]
    assert body["games"] == 400
    assert body["minimum_fights"] == 20
    assert body["levels"] == [
        {"level": 3, "wins": 15, "losses": 6, "fights": 21, "enough": True},
        {"level": 6, "wins": 0, "losses": 4, "fights": 4, "enough": False},
    ]


def test_level_duels_endpoint_rejects_unsupported_roles():
    with make_client(FakeCounterStore()) as http:
        response = http.get("/api/v1/counters/14/levels?role=JUNGLE&champion_id=122")

    assert response.status_code == 400
