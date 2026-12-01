from __future__ import annotations

import sys
import types
from contextlib import contextmanager
from typing import Any, Iterator

import pytest

pytest.importorskip("fastapi")
# The installed Starlette/AnyIO pair emits this deprecation while importing
# TestClient, and this repository treats all warnings as errors.
import warnings

warnings.filterwarnings(
    "ignore",
    message=r"The anyio\.abc\.BlockingPortal alias is deprecated.*",
    category=DeprecationWarning,
)
warnings.filterwarnings(
    "ignore",
    message=r"'asyncio\.iscoroutinefunction' is deprecated.*",
    category=DeprecationWarning,
)
from fastapi.testclient import TestClient

from lol_intel.api.__main__ import build_viewer_client
from lol_intel.api.app import create_app
from lol_intel.api.deps import ApiDeps, in_memory_store_provider
from lol_intel.config import Settings
from lol_intel.riot.client import RiotNotFound, RiotUnavailable
from lol_intel.riot.clock import FakeClock
from lol_intel.viewer.account import InMemoryPuuidCache
from lol_intel.viewer.jobs import InlineJobRunner
from lol_intel.viewer.region import InMemoryRouteCache


pytestmark = pytest.mark.filterwarnings(
    "ignore:'asyncio.iscoroutinefunction' is deprecated.*:DeprecationWarning"
)


class ScriptedRiotClient:
    """A call-counting, offline stand-in for the four viewer Riot calls."""

    def __init__(
        self,
        *,
        puuid: str = "p-viewer",
        ranked_ids: list[str] | None = None,
        queue_ids: dict[int, list[str]] | None = None,
        league_entries: Any = None,
        probe_routes: dict[str, list[str]] | None = None,
        summaries: dict[str, Any] | None = None,
        account_result: Any = None,
    ) -> None:
        self.puuid = puuid
        self.ranked_ids = ranked_ids if ranked_ids is not None else []
        self.queue_ids = queue_ids or {}
        self.league_entries = league_entries if league_entries is not None else []
        self.probe_routes = (
            probe_routes if probe_routes is not None else {"europe": ["probe"]}
        )
        self.summaries = summaries or {}
        self.account_result = account_result
        self.calls: list[tuple[str, str, str]] = []
        self.account_calls = 0

    def get(self, *, region: str, method: str, url: str) -> Any:
        self.calls.append((region, method, url))
        if method == "account-v1.getByRiotId":
            self.account_calls += 1
            if isinstance(self.account_result, BaseException):
                raise self.account_result
            return self.account_result or {"puuid": self.puuid}

        if method == "match-v5.getMatchIdsByPUUID":
            if "?count=1" in url:
                return self.probe_routes.get(region, [])
            if "queue=" in url:
                queue = int(url.split("queue=", 1)[1].split("&", 1)[0])
                return self.ranked_ids if queue == 420 else self.queue_ids.get(queue, [])
            if "start=" in url:  # history collection: every queue at once
                return [
                    *self.ranked_ids,
                    *(i for ids in self.queue_ids.values() for i in ids),
                ]
            raise AssertionError(f"unexpected match-id URL: {url}")

        if method == "league-v4.getLeagueEntriesByPUUID":
            if isinstance(self.league_entries, BaseException):
                raise self.league_entries
            return self.league_entries

        if method == "match-v5.getMatch":
            match_id = url.rsplit("/", 1)[-1]
            result = self.summaries[match_id]
            if isinstance(result, BaseException):
                raise result
            return result

        raise AssertionError(f"unexpected Riot method: {method}")


def summary(
    match_id: str,
    puuid: str = "p-viewer",
    *,
    start_ms: int = 1_700_000_000_000,
    champion_id: int = 1,
    win: bool = True,
    role: str = "MIDDLE",
    queue: int = 420,
) -> dict[str, Any]:
    participants = [
        {
            "puuid": puuid if index == 0 else f"other-{index}",
            "championId": champion_id if index == 0 else index + 10,
            "teamPosition": role if index == 0 else "",
            "teamId": 100 if index < 5 else 200,
            "win": win if index < 5 else not win,
            "riotIdGameName": "Faker" if index == 0 else f"Player {index}",
            "riotIdTagline": "EUW" if index == 0 else "TEST",
            "kills": index + 1,
            "deaths": index % 4,
            "assists": index + 3,
            "totalDamageDealtToChampions": 10_000 + index * 1_000,
            "goldEarned": 9_000 + index * 500,
            "totalMinionsKilled": 150 + index,
            "neutralMinionsKilled": index,
            "visionScore": 10 + index,
            "champLevel": 14 + (index % 4),
            "item0": 3006,
            "item1": 3071,
            "summoner1Id": 4,
            "summoner2Id": 14,
        }
        for index in range(10)
    ]
    return {
        "metadata": {"matchId": match_id},
        "info": {
            "platformId": "EUW1",
            "queueId": queue,
            "gameStartTimestamp": start_ms,
            "gameDuration": 1800,
            "gameEndTimestamp": start_ms + 1_800_000,
            "participants": participants,
        },
    }


def make_app(
    client: ScriptedRiotClient,
    *,
    clock: FakeClock | None = None,
    stores=None,
):
    clock = clock or FakeClock(1_700_000_000)
    return create_app(
        ApiDeps(
            client=client,
            puuid_cache=InMemoryPuuidCache(clock),
            route_cache=InMemoryRouteCache(clock),
            stores=stores or in_memory_store_provider(clock),
            runner=InlineJobRunner(),
            clock=clock,
            cors_origins=("http://localhost:3000",),
        )
    )


@contextmanager
def running_client(
    client: ScriptedRiotClient,
    *,
    clock: FakeClock | None = None,
    stores=None,
) -> Iterator[TestClient]:
    app = make_app(client, clock=clock, stores=stores)
    with TestClient(app, raise_server_exceptions=False) as http:
        yield http


def assert_error(response, status: int, code: str) -> None:
    assert response.status_code == status
    assert set(response.json()) == {"error", "message"}
    assert response.json()["error"] == code
    assert isinstance(response.json()["message"], str)


def test_healthcheck_is_public_and_does_not_call_riot():
    client = ScriptedRiotClient()

    with running_client(client) as http:
        response = http.get("/api/healthz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert client.calls == []


def test_lookup_job_and_history_end_to_end_have_contract_shapes():
    client = ScriptedRiotClient(
        ranked_ids=["m-1", "m-2"],
        summaries={
            "m-1": summary("m-1", champion_id=157, win=True),
            "m-2": summary(
                "m-2", start_ms=1_700_003_600_000, champion_id=1, win=False
            ),
        },
    )

    with running_client(client) as http:
        started = http.post("/api/v1/lookups", json={"riot_id": "Faker#EUW"})
        assert started.status_code == 202
        assert set(started.json()) == {"job_id", "puuid", "status"}
        assert started.json()["status"] == "QUEUED"

        job = http.get(f"/api/v1/jobs/{started.json()['job_id']}")
        assert job.status_code == 200
        assert set(job.json()) == {
            "job_id",
            "puuid",
            "status",
            "total",
            "completed",
            "error",
        }
        assert job.json()["status"] == "DONE"
        assert job.json()["total"] == job.json()["completed"] == 2
        assert job.json()["error"] is None

        history = http.get("/api/v1/players/p-viewer/history")
        assert history.status_code == 200
        assert set(history.json()) == {
            "puuid",
            "route",
            "generated_at",
            "game_count",
            "mode",
            "mode_counts",
            "no_ranked_games",
            "other_queue_games",
            "tilt_curve",
            "by_champion",
            "by_role",
            "by_hour",
            "recent_matches",
            "rank",
            "rank_tracking",
            "rank_history",
        }
        body = history.json()
        assert body["game_count"] == 2
        assert body["route"] == "europe"
        assert body["other_queue_games"] is False
        assert body["recent_matches"][0]["kills"] >= 1
        for bucket_list in (
            body["tilt_curve"],
            body["by_champion"],
            body["by_role"],
            body["by_hour"],
        ):
            assert bucket_list
            assert all("games" in bucket for bucket in bucket_list)

        scoreboard = http.get(
            f"/api/v1/players/{started.json()['puuid']}/matches/m-1"
        )
        assert scoreboard.status_code == 200
        assert len(scoreboard.json()["teams"]) == 2
        assert sum(len(team["participants"]) for team in scoreboard.json()["teams"]) == 10
        assert sum(
            participant["is_viewer"]
            for team in scoreboard.json()["teams"]
            for participant in team["participants"]
        ) == 1


def test_all_malformed_requests_and_routing_errors_use_the_contract_error_body():
    client = ScriptedRiotClient()
    with running_client(client) as http:
        responses = [
            http.post("/api/v1/lookups", json={"riot_id": "no-tag"}),
            http.post("/api/v1/lookups"),
            http.post("/api/v1/lookups", json={}),
            http.post("/api/v1/lookups", json={"riot_id": 5}),
            http.post(
                "/api/v1/lookups",
                json={"riot_id": "a#b", "full_history": "yes"},
            ),
            http.get("/api/v1/players/p-viewer/history?tz_offset_minutes=841"),
            http.get("/api/v1/players/p-viewer/history?tz_offset_minutes=abc"),
            http.get("/api/v1/nope"),
            http.delete("/api/v1/lookups"),
        ]
        # The invalid Riot ID case is deliberately distinct from other bad input.
        assert_error(responses[0], 400, "invalid_riot_id")
        for response in responses[1:7]:
            assert_error(response, 400, "invalid_request")
        assert_error(responses[7], 404, "invalid_request")
        assert_error(responses[8], 405, "invalid_request")


def test_account_job_player_and_riot_failure_errors_are_stable():
    with running_client(
        ScriptedRiotClient(account_result=RiotNotFound("missing"))
    ) as http:
        assert_error(
            http.post("/api/v1/lookups", json={"riot_id": "a#b"}),
            404,
            "account_not_found",
        )

    client = ScriptedRiotClient(account_result=RiotUnavailable("down"))
    with running_client(client) as http:
        assert_error(
            http.post("/api/v1/lookups", json={"riot_id": "a#b"}),
            503,
            "riot_unavailable",
        )
        for job_id in (
            "00000000-0000-0000-0000-000000000000",
            "not-a-uuid",
        ):
            assert_error(http.get(f"/api/v1/jobs/{job_id}"), 404, "job_not_found")
        assert_error(
            http.get("/api/v1/players/not-yet-looked-up/history"),
            404,
            "player_not_found",
        )


def test_unexpected_account_exception_becomes_a_non_leaking_internal_error():
    client = ScriptedRiotClient(account_result=RuntimeError("secret-internal-detail"))
    with running_client(client) as http:
        response = http.post("/api/v1/lookups", json={"riot_id": "a#b"})

    assert_error(response, 500, "internal_error")
    assert "secret-internal-detail" not in response.text
    assert "Traceback" not in response.text


def test_partway_riot_failure_leaves_a_failed_job_with_a_stable_error():
    client = ScriptedRiotClient(
        ranked_ids=["m-1", "m-2"],
        summaries={
            "m-1": summary("m-1"),
            "m-2": RiotUnavailable("temporarily down"),
        },
    )
    with running_client(client) as http:
        started = http.post("/api/v1/lookups", json={"riot_id": "a#EUW"})
        job = http.get(f"/api/v1/jobs/{started.json()['job_id']}")

    assert job.status_code == 200
    assert job.json()["status"] == "FAILED"
    assert job.json()["error"] == "riot_unavailable"


def test_no_ranked_games_is_a_success_with_empty_history_and_no_route():
    client = ScriptedRiotClient(probe_routes={})
    with running_client(client) as http:
        started = http.post("/api/v1/lookups", json={"riot_id": "a#EUW"})
        job = http.get(f"/api/v1/jobs/{started.json()['job_id']}")
        history = http.get("/api/v1/players/p-viewer/history")

    assert job.json()["status"] == "DONE"
    body = history.json()
    assert history.status_code == 200
    assert body["no_ranked_games"] is True
    assert body["game_count"] == 0
    assert body["route"] is None
    assert body["other_queue_games"] is False
    for key in ("tilt_curve", "by_champion", "by_role", "by_hour", "recent_matches"):
        assert body[key] == []


def test_other_queue_games_are_distinguished_from_no_games():
    client = ScriptedRiotClient(probe_routes={"europe": ["aram-match"]})
    with running_client(client) as http:
        started = http.post("/api/v1/lookups", json={"riot_id": "a#EUW"})
        assert http.get(f"/api/v1/jobs/{started.json()['job_id']}").json()["status"] == "DONE"
        history = http.get("/api/v1/players/p-viewer/history")

    body = history.json()
    assert history.status_code == 200
    assert set(body) == {
        "puuid", "route", "generated_at", "game_count", "mode", "mode_counts",
        "no_ranked_games", "other_queue_games", "tilt_curve", "by_champion",
        "by_role", "by_hour", "recent_matches", "rank", "rank_tracking", "rank_history",
    }
    assert body["no_ranked_games"] is True
    assert body["other_queue_games"] is True
    # The account has games (so a route resolves), just none in a tracked mode.
    assert body["route"] == "europe"
    assert body["game_count"] == 0
    assert all(body[key] == [] for key in ("tilt_curve", "by_champion", "by_role", "by_hour", "recent_matches"))


def _mixed_mode_client():
    return ScriptedRiotClient(
        ranked_ids=["EUW1_30"],
        queue_ids={450: ["EUW1_40", "EUW1_20"], 1700: ["EUW1_10"]},
        summaries={
            "EUW1_30": summary("EUW1_30", queue=420, start_ms=1_700_000_030_000),
            "EUW1_40": summary("EUW1_40", queue=450, start_ms=1_700_000_040_000, role=""),
            "EUW1_20": summary("EUW1_20", queue=450, start_ms=1_700_000_020_000, role="", win=False),
            "EUW1_10": summary("EUW1_10", queue=1700, start_ms=1_700_000_010_000, role=""),
        },
    )


def test_history_includes_every_tracked_mode_by_default_and_counts_each():
    with running_client(_mixed_mode_client()) as http:
        started = http.post("/api/v1/lookups", json={"riot_id": "a#EUW"})
        assert http.get(f"/api/v1/jobs/{started.json()['job_id']}").json()["status"] == "DONE"
        body = http.get("/api/v1/players/p-viewer/history").json()

    assert body["mode"] == "all"
    assert body["game_count"] == 4
    assert body["mode_counts"] == {
        "all": 4, "ranked_solo": 1, "ranked_flex": 0, "normal": 0,
        "aram": 2, "arena": 1, "other": 0,
    }
    assert [m["match_id"] for m in body["recent_matches"]] == [
        "EUW1_40", "EUW1_30", "EUW1_20", "EUW1_10",
    ]
    assert [m["mode"] for m in body["recent_matches"]] == [
        "aram", "ranked_solo", "aram", "arena",
    ]


def _ranked_client(**kwargs):
    return ScriptedRiotClient(
        ranked_ids=["EUW1_30"],
        summaries={"EUW1_30": summary("EUW1_30")},
        **kwargs,
    )


def test_history_includes_current_solo_and_flex_rank():
    entries = [
        {"queueType": "RANKED_FLEX_SR", "tier": "IRON", "rank": "II", "leaguePoints": 81, "wins": 6, "losses": 9, "hotStreak": False},
        {"queueType": "RANKED_SOLO_5x5", "tier": "GOLD", "rank": "IV", "leaguePoints": 0, "wins": 152, "losses": 158, "hotStreak": True},
        {"queueType": "RANKED_TFT", "tier": "SILVER", "rank": "I", "leaguePoints": 5, "wins": 1, "losses": 1},
    ]
    with running_client(_ranked_client(league_entries=entries)) as http:
        started = http.post("/api/v1/lookups", json={"riot_id": "a#EUW"})
        assert http.get(f"/api/v1/jobs/{started.json()['job_id']}").json()["status"] == "DONE"
        body = http.get("/api/v1/players/p-viewer/history").json()

    assert body["rank"] == {
        "solo": {"tier": "GOLD", "division": "IV", "lp": 0, "wins": 152, "losses": 158, "hot_streak": True},
        "flex": {"tier": "IRON", "division": "II", "lp": 81, "wins": 6, "losses": 9, "hot_streak": False},
    }


def test_an_unranked_account_has_empty_rank_entries():
    with running_client(_ranked_client(league_entries=[])) as http:
        started = http.post("/api/v1/lookups", json={"riot_id": "a#EUW"})
        assert http.get(f"/api/v1/jobs/{started.json()['job_id']}").json()["status"] == "DONE"
        body = http.get("/api/v1/players/p-viewer/history").json()

    assert body["rank"] == {"solo": None, "flex": None}


def test_the_history_still_loads_when_riot_cannot_report_rank():
    with running_client(_ranked_client(league_entries=RiotUnavailable("down"))) as http:
        started = http.post("/api/v1/lookups", json={"riot_id": "a#EUW"})
        assert http.get(f"/api/v1/jobs/{started.json()['job_id']}").json()["status"] == "DONE"
        response = http.get("/api/v1/players/p-viewer/history")

    assert response.status_code == 200
    assert response.json()["rank"] is None
    assert response.json()["game_count"] == 1


def test_rank_is_looked_up_once_per_cache_window_not_per_mode_switch():
    client = _ranked_client(league_entries=[])
    with running_client(client) as http:
        started = http.post("/api/v1/lookups", json={"riot_id": "a#EUW"})
        assert http.get(f"/api/v1/jobs/{started.json()['job_id']}").json()["status"] == "DONE"
        for mode in ("all", "ranked_solo", "aram", "normal"):
            assert http.get(f"/api/v1/players/p-viewer/history?mode={mode}").status_code == 200

    assert len([c for c in client.calls if c[1] == "league-v4.getLeagueEntriesByPUUID"]) == 1


def _lookup(http):
    started = http.post("/api/v1/lookups", json={"riot_id": "a#EUW"})
    assert http.get(f"/api/v1/jobs/{started.json()['job_id']}").json()["status"] == "DONE"


def test_rank_is_not_recorded_until_the_player_opts_in():
    client = _ranked_client(league_entries=[])
    with running_client(client) as http:
        _lookup(http)
        body = http.get("/api/v1/players/p-viewer/history").json()

    assert body["rank_tracking"] is False
    assert all("lp_change" not in match for match in body["recent_matches"])


def test_tracking_can_be_started_and_stopped():
    entries = [
        {"queueType": "RANKED_SOLO_5x5", "tier": "GOLD", "rank": "IV", "leaguePoints": 40, "wins": 10, "losses": 10},
    ]
    with running_client(_ranked_client(league_entries=entries)) as http:
        _lookup(http)
        started = http.post("/api/v1/players/p-viewer/rank-tracking").json()
        assert started["rank_tracking"] is True
        token = started["token"]
        tracked = http.get("/api/v1/players/p-viewer/history").json()
        assert tracked["rank_tracking"] is True
        assert tracked["recent_matches"][0]["lp_change"] is None
        assert http.delete("/api/v1/players/p-viewer/rank-tracking", headers={"X-Rank-Token": token}).json() == {"rank_tracking": False}
        assert http.get("/api/v1/players/p-viewer/history").json()["rank_tracking"] is False


def test_only_the_browser_that_started_tracking_can_stop_it():
    with running_client(_ranked_client(league_entries=[])) as http:
        _lookup(http)
        first = http.post("/api/v1/players/p-viewer/rank-tracking").json()
        second = http.post("/api/v1/players/p-viewer/rank-tracking").json()

        assert first["token"] and second["token"] is None
        for headers in ({}, {"X-Rank-Token": "guess"}):
            denied = http.delete("/api/v1/players/p-viewer/rank-tracking", headers=headers)
            assert denied.status_code == 403
            assert denied.json()["error"] == "forbidden"
        assert http.get("/api/v1/players/p-viewer/history").json()["rank_tracking"] is True
        assert http.delete(
            "/api/v1/players/p-viewer/rank-tracking", headers={"X-Rank-Token": first["token"]}
        ).status_code == 200


def test_tracking_an_unknown_player_is_a_404():
    with running_client(_ranked_client()) as http:
        assert http.post("/api/v1/players/nobody/rank-tracking").status_code == 404


def test_normal_and_unknown_queue_games_are_collected_and_filterable():
    client = ScriptedRiotClient(
        ranked_ids=["EUW1_30"],
        queue_ids={400: ["EUW1_50"], 490: ["EUW1_45"], 900: ["EUW1_10"]},
        summaries={
            "EUW1_30": summary("EUW1_30", queue=420, start_ms=1_700_000_030_000),
            "EUW1_50": summary("EUW1_50", queue=400, start_ms=1_700_000_050_000),
            "EUW1_45": summary("EUW1_45", queue=490, start_ms=1_700_000_045_000),
            "EUW1_10": summary("EUW1_10", queue=900, start_ms=1_700_000_010_000, role=""),
        },
    )
    with running_client(client) as http:
        started = http.post("/api/v1/lookups", json={"riot_id": "a#EUW"})
        assert http.get(f"/api/v1/jobs/{started.json()['job_id']}").json()["status"] == "DONE"
        everything = http.get("/api/v1/players/p-viewer/history").json()
        normals = http.get("/api/v1/players/p-viewer/history?mode=normal").json()
        other = http.get("/api/v1/players/p-viewer/history?mode=other").json()

    assert everything["game_count"] == 4
    assert everything["mode_counts"]["normal"] == 2
    assert everything["mode_counts"]["other"] == 1
    assert normals["game_count"] == 2
    assert {m["queue_id"] for m in normals["recent_matches"]} == {400, 490}
    assert [m["queue_id"] for m in other["recent_matches"]] == [900]


def test_history_mode_filter_applies_to_every_statistic_but_not_to_the_counts():
    with running_client(_mixed_mode_client()) as http:
        started = http.post("/api/v1/lookups", json={"riot_id": "a#EUW"})
        assert http.get(f"/api/v1/jobs/{started.json()['job_id']}").json()["status"] == "DONE"
        aram = http.get("/api/v1/players/p-viewer/history?mode=aram").json()
        flex = http.get("/api/v1/players/p-viewer/history?mode=ranked_flex").json()

    assert aram["mode"] == "aram"
    assert aram["game_count"] == 2
    assert {m["queue_id"] for m in aram["recent_matches"]} == {450}
    assert sum(bucket["games"] for bucket in aram["by_champion"]) == 2
    assert aram["mode_counts"]["all"] == 4
    assert flex["game_count"] == 0
    assert flex["no_ranked_games"] is False


def test_history_rejects_an_unknown_mode_with_the_contract_error():
    with running_client(_mixed_mode_client()) as http:
        started = http.post("/api/v1/lookups", json={"riot_id": "a#EUW"})
        assert http.get(f"/api/v1/jobs/{started.json()['job_id']}").json()["status"] == "DONE"
        response = http.get("/api/v1/players/p-viewer/history?mode=quickplay")

    assert response.status_code == 400
    assert response.json()["error"] == "invalid_request"


def test_scoreboard_reports_the_mode_of_a_non_ranked_match():
    with running_client(_mixed_mode_client()) as http:
        started = http.post("/api/v1/lookups", json={"riot_id": "a#EUW"})
        assert http.get(f"/api/v1/jobs/{started.json()['job_id']}").json()["status"] == "DONE"
        detail = http.get("/api/v1/players/p-viewer/matches/EUW1_40").json()

    assert (detail["queue_id"], detail["mode"]) == (450, "aram")
    assert len(detail["teams"]) == 2


def test_timezone_offset_changes_by_hour_without_changing_the_games():
    client = ScriptedRiotClient(
        ranked_ids=["m-1"],
        summaries={
            "m-1": summary("m-1", start_ms=1_700_000_000_000),
        },
    )
    with running_client(client) as http:
        started = http.post("/api/v1/lookups", json={"riot_id": "a#EUW"})
        job_id = started.json()["job_id"]
        assert http.get(f"/api/v1/jobs/{job_id}").json()["status"] == "DONE"
        at_utc = http.get(
            "/api/v1/players/p-viewer/history?tz_offset_minutes=0"
        ).json()
        at_plus_330 = http.get(
            "/api/v1/players/p-viewer/history?tz_offset_minutes=330"
        ).json()

    assert at_utc["game_count"] == at_plus_330["game_count"] == 1
    assert at_utc["by_hour"][0]["hour"] == 22
    assert at_plus_330["by_hour"][0]["hour"] == 3


def test_second_case_insensitive_lookup_uses_the_account_cache():
    client = ScriptedRiotClient(
        ranked_ids=[],
        probe_routes={},
    )
    with running_client(client) as http:
        first = http.post("/api/v1/lookups", json={"riot_id": "Faker#EUW"})
        second = http.post("/api/v1/lookups", json={"riot_id": "fAkEr#eUw"})

    assert first.status_code == second.status_code == 202
    assert client.account_calls == 1


def test_startup_sweep_fails_preexisting_queued_and_running_jobs():
    clock = FakeClock(1_700_000_000)
    stores = in_memory_store_provider(clock)
    with stores() as session:
        queued = session.job_store.create("p-queued")
        running = session.job_store.create("p-running")
        session.job_store.start(running.job_id)

    with running_client(ScriptedRiotClient(), clock=clock, stores=stores) as http:
        queued_response = http.get(f"/api/v1/jobs/{queued.job_id}")
        running_response = http.get(f"/api/v1/jobs/{running.job_id}")

    for response in (queued_response, running_response):
        assert response.status_code == 200
        assert response.json()["status"] == "FAILED"
        assert response.json()["error"] == "internal_error"


def test_cors_allows_configured_origin_and_rejects_another_origin():
    with running_client(ScriptedRiotClient()) as http:
        allowed = http.get(
            "/api/v1/jobs/not-a-job", headers={"Origin": "http://localhost:3000"}
        )
        denied = http.get(
            "/api/v1/jobs/not-a-job", headers={"Origin": "http://evil.example"}
        )

    assert allowed.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert "access-control-allow-origin" not in denied.headers


def test_build_viewer_client_uses_raw_rate_limits_and_configured_redis(
    monkeypatch,
):
    urls: list[str] = []

    class RedisStub:
        def zcount(self, key: str, minimum: str, maximum: str) -> int:
            return 0

    class RedisFactory:
        @classmethod
        def from_url(cls, url: str):
            urls.append(url)
            return RedisStub()

    fake_redis = types.SimpleNamespace(Redis=RedisFactory)
    monkeypatch.setitem(sys.modules, "redis", fake_redis)
    settings = Settings(
        RIOT_API_KEY="k",
        DATABASE_URL="postgresql://x",
        RIOT_RATE_SHORT_REQUESTS=20,
        RIOT_RATE_LONG_REQUESTS=100,
        CRAWLER_UTILISATION=0.5,
        REDIS_URL="redis://example:6379/0",
        _env_file=None,
    )

    client = build_viewer_client(settings)
    limiter = client._limiter

    assert urls == ["redis://example:6379/0"]
    assert limiter.usage("europe")["short_limit"] == 20
    assert limiter.usage("europe")["long_limit"] == 100
    assert settings.crawler_short_limit == 10
    assert settings.crawler_long_limit == 50

    background = build_viewer_client(settings, background=True)._limiter

    # Default LOOKUP_UTILISATION 0.9 leaves the top tenth for scoreboards.
    assert background.usage("europe")["short_limit"] == 18
    assert background.usage("europe")["long_limit"] == 90


def test_settings_parse_cors_origins_and_use_the_documented_default():
    configured = Settings(
        RIOT_API_KEY="k",
        DATABASE_URL="postgresql://x",
        API_CORS_ORIGINS=" http://a.test , ,http://b.test ",
        _env_file=None,
    )
    default = Settings(
        RIOT_API_KEY="k",
        DATABASE_URL="postgresql://x",
        _env_file=None,
    )

    assert configured.api_cors_origins == ("http://a.test", "http://b.test")
    assert default.api_cors_origins == ("http://localhost:3000",)


def test_a_share_card_uses_only_a_player_already_looked_up():
    client = ScriptedRiotClient(ranked_ids=["m-1", "m-2"], summaries={"m-1": summary("m-1"), "m-2": summary("m-2")})
    with running_client(client) as http:
        before = http.get("/api/v1/players/card", params={"riot_id": "a#EUW"})
        calls_before_lookup = len(client.calls)
        http.post("/api/v1/lookups", json={"riot_id": "a#EUW"})
        first = http.get("/api/v1/players/card", params={"riot_id": "a#EUW"})
        card = http.get("/api/v1/players/card", params={"riot_id": "A#euw"})
        unknown = http.get("/api/v1/players/card", params={"riot_id": "stranger#EUW"})
        bad = http.get("/api/v1/players/card", params={"riot_id": "no-tag"})

    assert_error(before, 404, "player_not_found")
    assert calls_before_lookup == 0  # an unknown name never reaches Riot
    assert_error(unknown, 404, "player_not_found")
    assert_error(bad, 400, "invalid_riot_id")
    assert card.status_code == 200
    body = card.json()
    assert body["games"] == 2 and body["wins"] + body["losses"] == 2
    # The cached numbers are shared; each request keeps its own spelling.
    assert body["game_name"] == "A" and body["tag_line"] == "euw"
    assert first.json()["game_name"] == "a" and first.json()["tag_line"] == "EUW"
    assert card.headers["cache-control"] == "public, max-age=300"
