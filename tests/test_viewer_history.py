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
    match_detail_from_summary,
    rows_from_summary,
)
from lol_intel.viewer.region import InMemoryRouteCache


class HistoryClient:
    """Answers id requests per queue: `ids` are Ranked Solo/Duo games, and
    `by_queue` maps other queue ids to their own ids. Unfiltered probes (no
    `queue=` parameter) see `ids`."""

    def __init__(self, ids, summaries=None, by_queue=None):
        self.ids = ids
        self.summaries = summaries or {}
        self.by_queue = by_queue or {}
        self.calls = []

    def ids_for(self, url):
        if "queue=" not in url:
            return self.ids
        queue = int(url.split("queue=", 1)[1].split("&", 1)[0])
        return self.ids if queue == 420 else self.by_queue.get(queue, [])

    def get(self, *, region, method, url):
        self.calls.append((region, method, url))
        if method == "match-v5.getMatchIdsByPUUID":
            ids = self.ids_for(url)
            if "start=0" in url or "start=" not in url:
                return ids[:100]
            return ids[100:]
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


@pytest.mark.parametrize("body", [summary(queue=400), summary(queue=480), summary(duration=200)])
def test_untracked_queues_and_remakes_are_empty(body):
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
            self.counts = {}

        def get(self, *, region, method, url):
            if method == "match-v5.getMatchIdsByPUUID":
                queue = int(url.split("queue=", 1)[1].split("&", 1)[0])
                count = int(url.split("count=", 1)[1])
                self.counts.setdefault(queue, []).append(count)
                if queue != 420:
                    return []
                return [f"m-{len(self.counts[queue])}-{i}" for i in range(count)]
            return summary("unused", puuids=["p-viewer"] + [f"x-{i}" for i in range(9)])

    clock = FakeClock()
    for full, expected in ((False, 40), (True, 100)):
        client = CappedClient()
        result = collect_history(
            client, route_cache(clock), InMemoryViewerMatchStore(), "p-viewer", "EUW",
            full_history=full,
        )
        assert result.total == expected
        assert client.counts[420] == [expected]


def test_collection_asks_every_tracked_queue_once_and_merges_newest_first():
    by_queue = {
        440: ["EUW1_250"],
        450: ["EUW1_400", "EUW1_50"],
        2400: [],
        1700: ["EUW1_350"],
        1710: [],
    }
    client = HistoryClient(["EUW1_300", "EUW1_100"], by_queue=by_queue)

    from lol_intel.viewer.history import _collect_match_ids

    merged = _collect_match_ids(client, "europe", "p-viewer", 5)

    asked = sorted(
        int(call[2].split("queue=", 1)[1].split("&", 1)[0])
        for call in client.calls
    )
    assert asked == [420, 440, 450, 1700, 1710, 2400]
    assert merged == ["EUW1_400", "EUW1_350", "EUW1_300", "EUW1_250", "EUW1_100"]
    assert _collect_match_ids(client, "europe", "p-viewer", 2) == ["EUW1_400", "EUW1_350"]


def test_every_tracked_mode_produces_a_viewer_row_with_its_queue():
    for queue in (420, 440, 450, 2400, 1700, 1710):
        rows = rows_from_summary(summary(queue=queue), "p-0")
        assert [row.queue_id for row in rows] == [queue]


def test_account_with_only_untracked_queue_games_is_reported_as_other_queue_games():
    class NormalsOnlyClient(HistoryClient):
        def ids_for(self, url):
            return [] if "queue=" in url else ["normal-1"]

    clock = FakeClock()
    client = NormalsOnlyClient([])

    result = collect_history(
        client, InMemoryRouteCache(clock), InMemoryViewerMatchStore(),
        "p-viewer", "EUW",
    )

    # The account does have games, so a route resolves; none are tracked.
    assert result == CollectResult("europe", 0, 0, 0, True)
    assert all(
        "normal-1" in call[2] for call in client.calls if call[1] == "match-v5.getMatch"
    )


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
        if call[1] == "match-v5.getMatchIdsByPUUID" and "queue=420" in call[2]
        and "start=" in call[2]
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


def _arena_summary():
    participants = []
    # Eight duos finishing in reverse order of their duo number.
    for duo in range(1, 9):
        for member in range(2):
            participants.append({
                "puuid": "p-viewer" if (duo, member) == (3, 0) else f"p-{duo}-{member}",
                "championId": duo * 10 + member + 1,
                "teamId": 100,
                "playerSubteamId": duo,
                "subteamPlacement": 9 - duo,
                "win": duo >= 5,
            })
    return {
        "metadata": {"matchId": "EUW1_900"},
        "info": {
            "platformId": "EUW1",
            "queueId": 1700,
            "gameStartTimestamp": 1_700_000_000_000,
            "gameDuration": 1500,
            "participants": participants,
        },
    }


def test_arena_scoreboard_groups_duos_and_orders_them_by_placement():
    detail = match_detail_from_summary(
        _arena_summary(), expected_match_id="EUW1_900", viewer_puuid="p-viewer"
    )

    assert (detail["queue_id"], detail["mode"]) == (1700, "arena")
    assert len(detail["teams"]) == 8
    assert [team["placement"] for team in detail["teams"]] == [1, 2, 3, 4, 5, 6, 7, 8]
    assert all(len(team["participants"]) == 2 for team in detail["teams"])
    assert detail["teams"][0]["team_id"] == 8  # duo 8 finished first
    assert sum(
        participant["is_viewer"]
        for team in detail["teams"]
        for participant in team["participants"]
    ) == 1


def test_a_two_sided_scoreboard_keeps_its_sides_and_has_no_placement():
    body = summary("EUW1_5", queue=450)
    for index, participant in enumerate(body["info"]["participants"]):
        participant["teamId"] = 100 if index < 5 else 200
        participant["puuid"] = "p-viewer" if index == 0 else f"o-{index}"

    detail = match_detail_from_summary(
        body, expected_match_id="EUW1_5", viewer_puuid="p-viewer"
    )

    assert (detail["queue_id"], detail["mode"]) == (450, "aram")
    assert [team["team_id"] for team in detail["teams"]] == [100, 200]
    assert [team["placement"] for team in detail["teams"]] == [None, None]
