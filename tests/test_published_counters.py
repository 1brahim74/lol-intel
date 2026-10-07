from __future__ import annotations

import warnings

import pytest

warnings.filterwarnings("ignore")

import lol_intel.api.app as app_module
from lol_intel.counters.serve import published_recommendation_count
from tests.test_counters_api import FakeCounterStore
from tests.test_security_fixes import build


def pick(rate, difficulty="Skill / balanced", *, selected=True):
    stat = {"win_rate": rate}
    return {
        "selected_matchup": stat if selected else None,
        "matchup": None if selected else {"wr_low": stat},
        "matchup_difficulty": difficulty,
    }


def test_the_publication_rule_matches_the_counters_page():
    # The thresholds of isPublishedRecommendation in the counters page.
    assert published_recommendation_count([pick(0.51)]) == 1
    assert published_recommendation_count([pick(0.509)]) == 0
    assert published_recommendation_count([pick(0.475, "Easy")]) == 1
    assert published_recommendation_count([pick(0.474, "Easy")]) == 0
    assert published_recommendation_count([pick(0.60, "Hard")]) == 0  # Hard is never listed
    assert published_recommendation_count([{"selected_matchup": None, "matchup": None, "matchup_difficulty": None}]) == 0


def test_the_low_band_result_is_used_when_no_selected_result_exists():
    assert published_recommendation_count([pick(0.55, selected=False)]) == 1


class StoredPublished(FakeCounterStore):
    def __init__(self, stored, **kwargs):
        super().__init__(**kwargs)
        self.stored = stored  # {(role): [(champion_id, published), ...]}

    def published_counter_ids(self, patch, role):
        rows = self.stored.get(role, [])
        return [cid for cid, ok in rows if ok], len(rows)


def test_the_published_endpoint_reads_what_the_refresh_job_stored():
    store = StoredPublished({"TOP": [(58, False), (266, True), (54, False)]}, patch="16.19")
    with build(counter_store=store) as http:
        top = http.get("/api/v1/counters/published?role=TOP").json()
        middle = http.get("/api/v1/counters/published?role=MIDDLE").json()
        bad = http.get("/api/v1/counters/published?role=SUPPORT")

    assert top == {"patch": "16.19", "role": "TOP", "champion_ids": [266], "checked": 3, "ready": True}
    assert middle["ready"] is False and middle["champion_ids"] == []  # nothing stored yet: unknown, not "none"
    assert bad.status_code == 400


def test_no_serving_patch_means_nothing_is_published():
    with build(counter_store=StoredPublished({}, patch=None)) as http:
        body = http.get("/api/v1/counters/published?role=MIDDLE").json()

    assert body["champion_ids"] == [] and body["ready"] is False


def test_the_refresh_job_stores_one_row_per_checked_enemy_in_a_single_transaction(monkeypatch):
    from contextlib import contextmanager

    from lol_intel.counters import refresh as refresh_module

    def fake_build(store, *, role, band, enemy_champion_id, patch=None):
        return {"counters": [pick(0.55)] if enemy_champion_id == 266 else []}

    monkeypatch.setattr("lol_intel.counters.serve.build_counters_response", fake_build)
    events = []

    class Cursor:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def execute(self, sql, params=None):
            events.append(("execute", sql.strip().split()[0]))

        def executemany(self, sql, rows):
            events.append(("executemany", list(rows)))

        def fetchone(self):
            return None  # nothing stored yet

    class Conn:
        def cursor(self):
            return Cursor()

        @contextmanager
        def transaction(self):
            events.append(("begin", None))
            yield
            events.append(("commit", None))

    store = FakeCounterStore(patch="16.19", popular=(58, 266), pair_ready=(54, 266))
    written = refresh_module.record_published_counters(Conn(), store=store)

    assert written == 6  # three enemies in each of the two lanes
    kinds = [kind for kind, _ in events]
    assert kinds.index("begin") < kinds.index("executemany") < kinds.index("commit")
    rows = next(value for kind, value in events if kind == "executemany")
    assert ("TOP", 266, "16.19", True) in rows and ("TOP", 58, "16.19", False) in rows
