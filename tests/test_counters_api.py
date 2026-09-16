from __future__ import annotations

import warnings

import pytest

warnings.filterwarnings("ignore", message=r"The anyio\.abc\.BlockingPortal alias is deprecated.*", category=DeprecationWarning)
warnings.filterwarnings("ignore", message=r"'asyncio\.iscoroutinefunction' is deprecated.*", category=DeprecationWarning)

from fastapi.testclient import TestClient

from lol_intel.api.app import create_app
from lol_intel.api.deps import ApiDeps, StoreSession, in_memory_store_provider
from lol_intel.counters.models import AgreementCounts, BandRow, ChampionRow, MatchupRow, SourceBands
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
    def __init__(self, patch="16.17", champions=(), matchups=(), agreement=AgreementCounts(1, 1)):
        self.patch = patch
        self.champions = champions
        self.matchups = matchups
        self.agreement = agreement

    def serving_patch(self):
        return self.patch

    def agreement_counts(self, patch, role):
        return self.agreement

    def champion_rows(self, patch, role):
        return self.champions

    def matchup_rows(self, patch, role, enemy_champion_id):
        return self.matchups


def make_client(counter_store):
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
    ))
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
    assert list(body) == ["patch", "role", "enemy_champion_id", "viewer_band", "agreement", "minimum_sample", "reliable_matchup_sample", "counters", "suppressed_matchups"]
    assert body["patch"] == "16.17"
    assert body["role"] == "TOP"
    assert body["enemy_champion_id"] == 58
    assert body["viewer_band"] == "MID"
    assert list(body["agreement"]) == ["compared_champions", "poolable_champions", "pass_rate"]
    assert set(body["counters"][0]) == {"champion_id", "baseline_source", "region_sensitive", "champion", "matchup", "trap_badge"}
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
        "reliable_matchup_sample": 1000,
        "counters": [],
        "suppressed_matchups": 0,
    }


def test_qualified_patch_with_no_rows_for_role_keeps_patch_and_returns_empty_lists():
    with make_client(FakeCounterStore(champions=[], matchups=[], agreement=AgreementCounts(0, 0))) as http:
        response = http.get("/api/v1/counters/58?role=TOP&band=LOW")

    assert response.status_code == 200
    body = response.json()
    assert body["patch"] == "16.17"
    assert body["counters"] == []
    assert body["suppressed_matchups"] == 0
    assert body["agreement"]["pass_rate"] is None

