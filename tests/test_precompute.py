"""Stored answers (counters/precompute.py) are the live answers, built in advance."""

from __future__ import annotations

import json
from contextlib import contextmanager

import pytest

from lol_intel.counters import precompute
from tests.test_counters_api import FakeCounterStore, make_client


class StoredAnswers(FakeCounterStore):
    def __init__(self, stored=None, **kwargs):
        super().__init__(**kwargs)
        self.stored = dict(stored or {})
        self.lookups = []

    def precomputed_response(self, key):
        self.lookups.append(key)
        return self.stored.get(key)


def answers_for(store):
    return dict(precompute.iter_answers(store))


@pytest.mark.parametrize(
    ("path", "key"),
    [
        ("/api/v1/counters/266?role=TOP&band=LOW", precompute.counters_key("TOP", "LOW", 266)),
        ("/api/v1/counters/tier-list?role=MIDDLE&band=ALL&region=EUW", precompute.tier_list_key("MIDDLE", "ALL", "EUW")),
        ("/api/v1/counters/shortcuts?role=TOP&band=HIGH", precompute.shortcuts_key("TOP", "HIGH")),
        ("/api/v1/counters/champion-builds?role=TOP&champion_id=122", precompute.champion_builds_key("TOP", 122)),
    ],
)
def test_a_stored_answer_is_byte_for_byte_the_live_answer(path, key):
    live_store = StoredAnswers(patch="16.17")
    with make_client(live_store) as http:
        live = http.get(path)
    assert live.status_code == 200

    # Compared in the form the site serves: stored as JSON, read back as JSON.
    built = json.loads(json.dumps(answers_for(StoredAnswers(patch="16.17"))[key]))

    assert built == live.json()


def test_a_stored_answer_is_served_without_building_it(monkeypatch):
    def must_not_build(*args, **kwargs):
        raise AssertionError("built live although an answer was stored")

    monkeypatch.setattr("lol_intel.api.app.build_counters_response", must_not_build)
    stored = {"patch": "16.17", "role": "TOP", "band": "LOW", "enemy_champion_id": 266, "counters": [], "refreshed_at": None}
    store = StoredAnswers({precompute.counters_key("TOP", "LOW", 266): stored})

    with make_client(store) as http:
        first = http.get("/api/v1/counters/266?role=TOP&band=LOW")
        second = http.get("/api/v1/counters/266?role=TOP&band=LOW")

    assert first.status_code == 200 and first.json() == stored
    assert second.json() == stored
    # The second request is answered from memory, without another lookup.
    assert store.lookups.count(precompute.counters_key("TOP", "LOW", 266)) == 1


def test_without_a_stored_answer_the_api_builds_live_as_before():
    store = StoredAnswers({}, patch="16.17")
    with make_client(store) as http:
        response = http.get("/api/v1/counters/266?role=TOP&band=LOW")

    assert response.status_code == 200
    assert response.json()["patch"] == "16.17"


def test_a_failing_lookup_falls_back_to_the_live_answer():
    class Broken(StoredAnswers):
        def precomputed_response(self, key):
            raise RuntimeError("replica unavailable")

    with make_client(Broken(patch="16.17")) as http:
        response = http.get("/api/v1/counters/tier-list?role=TOP&band=HIGH&region=ALL")

    assert response.status_code == 200


def test_every_common_request_gets_an_answer():
    answers = answers_for(StoredAnswers(patch="16.17"))
    roster = len(precompute.CHAMPION_IDS)

    assert sum(k.startswith("shortcuts:") for k in answers) == 6
    assert sum(k.startswith("tier-list:") for k in answers) == 48
    assert sum(k.startswith("counters:") for k in answers) == 6 * roster
    assert sum(k.startswith("champion-builds:") for k in answers) == 2 * roster


def test_the_time_budget_stops_early_instead_of_running_forever():
    ticks = iter(range(0, 10_000_000, 600))  # every call to the clock advances 10 minutes

    answers = dict(precompute.iter_answers(StoredAnswers(patch="16.17"), clock=lambda: next(ticks)))

    assert len(answers) < 6 + 48 + 6 * len(precompute.CHAMPION_IDS)


def test_the_whole_set_is_replaced_in_one_transaction(monkeypatch):
    events = []

    class Cursor:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def execute(self, sql, params=None):
            events.append(("execute", sql.split()[0]))

        def executemany(self, sql, rows):
            events.append(("insert", len(list(rows))))

    class Conn:
        def cursor(self):
            return Cursor()

        @contextmanager
        def transaction(self):
            events.append(("begin", None))
            yield
            events.append(("commit", None))

    written = precompute.record_precomputed_responses(Conn(), store=StoredAnswers(patch="16.17"))

    kinds = [kind for kind, _ in events]
    assert kinds == ["begin", "execute", "insert", "commit"]
    assert events[1] == ("execute", "DELETE")
    assert events[2][1] == written > 0


def test_popular_champions_are_built_first():
    answers = list(precompute.iter_answers(StoredAnswers(patch="16.17", popular=(58, 266), pair_ready=(54, 266))))
    first_counters = [key for key, _ in answers if key.startswith("counters:TOP:")][:3]

    assert first_counters == [precompute.counters_key("TOP", band, 58) for band in ("LOW", "MID", "HIGH")]


def test_jungle_builds_are_stored_alongside_the_popular_lane_pages():
    from lol_intel.counters.jungle_guides import JungleMatchupRow

    store = StoredAnswers(patch="16.17")
    # Lee Sin is played often enough to need a builds page; Ivern is not.
    store.jungle_rows = [JungleMatchupRow(64, 121, 6_000, 3_000), JungleMatchupRow(427, 64, 50, 25)]
    keys = [key for key, _ in precompute.iter_answers(store)]
    lane_builds = [i for i, key in enumerate(keys) if key.startswith("champion-builds:TOP:")]

    # Before the lane long tail, so a budget cut can no longer skip it.
    assert keys.index(precompute.champion_builds_key("JUNGLE", 64)) < lane_builds[1]
    assert precompute.champion_builds_key("JUNGLE", 427) not in keys
