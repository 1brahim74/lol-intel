"""Offline tests for viewer match collection."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from lol_intel.riot.client import RiotNotFound, RiotUnavailable
from lol_intel.riot.clock import FakeClock
import lol_intel.viewer.history as history_module
from lol_intel.viewer.history import (
    CollectResult,
    InMemoryViewerMatchStore,
    ViewerMatchRow,
    collect_history,
    rows_from_summary,
)
from lol_intel.viewer.region import InMemoryRouteCache


class HistoryClient:
    def __init__(self, ids, summaries=None):
        self.ids = ids
        self.summaries = summaries or {}
        self.calls = []

    def get(self, *, region, method, url):
        self.calls.append((region, method, url))
        if method == "match-v5.getMatchIdsByPUUID":
            if "start=0" in url:
                return self.ids[:100]
            return self.ids[100:]
        value = self.summaries.get(url.rsplit("/", 1)[-1])
        if isinstance(value, BaseException):
            raise value
        return value


def summary(match_id="EUW1_1", *, queue=420, duration=1800, puuids=None):
    puuids = puuids or [f"p-{i}" for i in range(10)]
    return {
        "metadata": {"matchId": match_id},
        "info": {
            "platformId": "EUW1",
            "queueId": queue,
            "gameStartTimestamp": 1_700_000_000_000,
            "gameDuration": duration,
            "gameEndTimestamp": 1_700_001_800_000,
            "participants": [
                {
                    "puuid": puuid,
                    "championId": i + 1,
                    "teamPosition": "MIDDLE" if i == 0 else "",
                    "win": i % 2 == 0,
                    "kills": 7,
                    "deaths": 2,
                    "assists": 9,
                    "totalMinionsKilled": 180,
                    "neutralMinionsKilled": 12,
                    "visionScore": 20,
                    "goldEarned": 12_000,
                    "champLevel": 16,
                    "item0": 3006,
                    "item1": 3071,
                    "summoner1Id": 4,
                    "summoner2Id": 14,
                }
                for i, puuid in enumerate(puuids)
            ],
        },
    }


def route_cache(clock):
    cache = InMemoryRouteCache(clock)
    cache.set("p-viewer", "europe", 2_592_000)
    return cache


def test_rows_keep_only_requested_player_and_normalize_platform():
    rows = rows_from_summary(summary(), "p-0")
    assert len(rows) == 1
    assert rows[0].platform == "euw1"
    assert rows[0].role == "MIDDLE"
    assert rows[0].game_start.tzinfo == timezone.utc
    assert (rows[0].kills, rows[0].deaths, rows[0].assists) == (7, 2, 9)
    assert rows[0].total_cs == 192
    assert rows[0].item_ids == (3006, 3071)


@pytest.mark.parametrize("body", [summary(queue=400), summary(duration=200)])
def test_non_ranked_and_remake_summaries_are_empty(body):
    assert rows_from_summary(body, "p-0") == []


def test_missing_field_is_anomaly():
    body = summary()
    del body["info"]["gameStartTimestamp"]
    with pytest.raises(RiotUnavailable, match="gameStartTimestamp"):
        rows_from_summary(body, "p-0")


def test_collection_skips_404s_reports_progress_and_does_not_store_bystanders():
    clock = FakeClock()
    first = summary("m-1", puuids=["p-viewer"] + [f"other-{i}" for i in range(9)])
    client = HistoryClient(["m-1", "missing"], {"m-1": first, "missing": RiotNotFound("404")})
    store = InMemoryViewerMatchStore()
    progress = []

    result = collect_history(
        client, route_cache(clock), store, "p-viewer", "EUW",
        progress=lambda completed, total: progress.append((completed, total)),
    )
    assert result == CollectResult("europe", 2, 1, 0)
    assert len(store.rows_for("p-viewer")) == 1
    assert progress == [(1, 2), (2, 2)]

    second_cache = route_cache(clock)
    second_cache.set("other-0", "europe", 2_592_000)
    client.ids = ["m-1"]
    before_summaries = len([c for c in client.calls if c[1] == "match-v5.getMatch"])
    second = collect_history(
        client, second_cache, store, "other-0", "EUW",
    )
    after_summaries = len([c for c in client.calls if c[1] == "match-v5.getMatch"])
    assert second.reused == 0
    assert after_summaries == before_summaries + 1


def test_default_and_full_history_caps():
    class CappedClient:
        def __init__(self):
            self.counts = []

        def get(self, *, region, method, url):
            if method == "match-v5.getMatchIdsByPUUID":
                count = int(url.split("count=", 1)[1])
                self.counts.append(count)
                return [f"m-{len(self.counts)}-{i}" for i in range(count)]
            return summary("unused", puuids=["p-viewer"] + [f"x-{i}" for i in range(9)])

    clock = FakeClock()
    for full, expected in ((False, [40]), (True, [100])):
        client = CappedClient()
        result = collect_history(
            client, route_cache(clock), InMemoryViewerMatchStore(), "p-viewer", "EUW",
            full_history=full,
        )
        assert result.total == (40 if not full else 100)
        assert client.counts == expected


def test_rankless_other_queue_games_are_reported_without_history_pages():
    class OtherQueueClient(HistoryClient):
        def get(self, *, region, method, url):
            if method == "match-v5.getMatchIdsByPUUID":
                self.calls.append((region, method, url))
                return [] if "queue=420" in url else ["aram-1"]
            return super().get(region=region, method=method, url=url)

    clock = FakeClock()
    client = OtherQueueClient([])

    result = collect_history(
        client, InMemoryRouteCache(clock), InMemoryViewerMatchStore(),
        "p-viewer", "EUW",
    )

    assert result == CollectResult(None, 0, 0, 0, True)
    assert [call for call in client.calls if "start=" in call[2]] == []


def test_missing_route_short_circuits_before_history_pages():
    clock = FakeClock()
    client = HistoryClient([])

    result = collect_history(
        client, InMemoryRouteCache(clock), InMemoryViewerMatchStore(),
        "p-viewer", "EUW",
    )

    assert result == CollectResult(None, 0, 0, 0)
    # Route probes now also carry queue=420 (they ask about ranked games), so
    # only the history pages' start= parameter still separates the two.
    assert [
        call for call in client.calls
        if call[1] == "match-v5.getMatchIdsByPUUID" and "start=" in call[2]
    ] == []
    assert [call for call in client.calls if call[1] == "match-v5.getMatch"] == []


@pytest.mark.parametrize(
    ("ids", "expected_pages"),
    [([f"m-{i}" for i in range(130)], 2), ([f"m-{i}" for i in range(40)], 1)],
)
def test_pagination_stops_after_a_short_id_page(ids, expected_pages, monkeypatch):
    # Both production caps fit one page; a larger cap keeps paging covered.
    monkeypatch.setattr(history_module, "DEFAULT_MAX_IDS", 150)
    client = HistoryClient(
        ids,
        {
            match_id: summary(match_id, puuids=["p-viewer"] + [f"p-{i}" for i in range(9)])
            for match_id in ids
        },
    )

    result = collect_history(
        client, route_cache(FakeClock()), InMemoryViewerMatchStore(),
        "p-viewer", "EUW",
    )

    assert result.total == len(ids)
    assert len([
        call for call in client.calls
        if call[1] == "match-v5.getMatchIdsByPUUID"
    ]) == expected_pages


def test_non_list_id_page_body_is_unavailable_without_fetching_summaries():
    class NonListIdsClient(HistoryClient):
        def get(self, *, region, method, url):
            if method == "match-v5.getMatchIdsByPUUID":
                self.calls.append((region, method, url))
                return {}
            return super().get(region=region, method=method, url=url)

    client = NonListIdsClient([])
    with pytest.raises(RiotUnavailable, match="expected list"):
        collect_history(
            client, route_cache(FakeClock()), InMemoryViewerMatchStore(),
            "p-viewer", "EUW",
        )

    assert [call for call in client.calls if call[1] == "match-v5.getMatch"] == []


def test_non_dict_summary_body_is_unavailable():
    client = HistoryClient(["m-1"], {"m-1": []})

    with pytest.raises(RiotUnavailable, match="expected dict"):
        collect_history(
            client, route_cache(FakeClock()), InMemoryViewerMatchStore(),
            "p-viewer", "EUW",
        )


def test_own_known_match_ids_are_reused_and_count_toward_progress():
    known = ViewerMatchRow(
        match_id="m-1", puuid="p-viewer", platform="euw1", champion_id=1,
        role="TOP", win=True,
        game_start=datetime(2025, 1, 1, tzinfo=timezone.utc),
        game_duration_s=1800,
    )
    store = InMemoryViewerMatchStore()
    store.save_many([known])
    client = HistoryClient(
        ["m-1", "m-2"],
        {"m-2": summary("m-2", puuids=["p-viewer"] + [f"p-{i}" for i in range(9)])},
    )
    progress = []

    result = collect_history(
        client, route_cache(FakeClock()), store, "p-viewer", "EUW",
        progress=lambda completed, total: progress.append((completed, total)),
    )

    assert result == CollectResult("europe", 2, 1, 1)
    assert [call[2].rsplit("/", 1)[-1] for call in client.calls
            if call[1] == "match-v5.getMatch"] == ["m-2"]
    assert progress == [(1, 2), (2, 2)]


def test_early_surrender_summary_has_no_rows():
    body = summary("m-1")
    body["info"]["participants"][4]["gameEndedInEarlySurrender"] = True

    assert rows_from_summary(body, "p-0") == []


def test_remake_is_counted_as_fetched_but_saves_no_rows():
    client = HistoryClient(
        ["m-remake"],
        {"m-remake": summary("m-remake", duration=200, puuids=["p-viewer"] + [f"p-{i}" for i in range(9)])},
    )
    store = InMemoryViewerMatchStore()

    result = collect_history(
        client, route_cache(FakeClock()), store, "p-viewer", "EUW",
    )

    assert result.fetched == 1
    assert store.rows_for("p-viewer") == []


def test_non_dict_participant_is_an_anomalous_summary():
    body = summary("m-1")
    body["info"]["participants"][0] = []

    with pytest.raises(RiotUnavailable, match=r"participants\["):
        rows_from_summary(body, "p-0")
