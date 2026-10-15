"""Offline tests for viewer background lookup jobs."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from lol_intel.riot.client import RiotKeyError, RiotUnavailable
from lol_intel.riot.clock import FakeClock
from lol_intel.viewer.history import InMemoryViewerMatchStore
from lol_intel.viewer.jobs import (
    DONE,
    ERROR_INTERNAL,
    ERROR_RIOT_UNAVAILABLE,
    FAILED,
    QUEUED,
    RUNNING,
    InMemoryJobStore,
    InlineJobRunner,
    InvalidJobTransition,
    ThreadJobRunner,
    run_lookup_job,
    submit_lookup,
)
from lol_intel.viewer.region import InMemoryRouteCache


class HistoryClient:
    def __init__(self, ids, summaries=None):
        self.ids = ids
        self.summaries = summaries or {}

    def get(self, *, region, method, url):
        if method == "match-v5.getMatchIdsByPUUID":
            return self.ids[:100]
        value = self.summaries[url.rsplit("/", 1)[-1]]
        if isinstance(value, BaseException):
            raise value
        return value


def summary(match_id: str, puuid: str = "p-viewer", queue: int = 420) -> dict:
    return {
        "metadata": {"matchId": match_id},
        "info": {
            "platformId": "EUW1",
            "queueId": queue,
            "gameStartTimestamp": 1_700_000_000_000,
            "gameDuration": 1800,
            "gameEndTimestamp": 1_700_001_800_000,
            "participants": [
                {
                    "puuid": puuid if i == 0 else f"other-{i}",
                    "championId": i + 1,
                    "teamPosition": "MIDDLE" if i == 0 else "",
                    "win": i % 2 == 0,
                }
                for i in range(10)
            ],
        },
    }


def cached_route(clock: FakeClock, puuid: str = "p-viewer") -> InMemoryRouteCache:
    cache = InMemoryRouteCache(clock)
    cache.set(puuid, "europe", 2_592_000)
    return cache


def run_with(
    store: InMemoryJobStore,
    job_id: str,
    client,
    clock: FakeClock,
    *,
    puuid: str = "p-viewer",
) -> None:
    run_lookup_job(
        job_id,
        job_store=store,
        client=client,
        route_cache=cached_route(clock, puuid),
        match_store=InMemoryViewerMatchStore(),
        puuid=puuid,
        tag_line="EUW",
    )


class RecordingJobStore:
    def __init__(self, inner):
        self.inner = inner
        self.progress_calls = []

    def create(self, puuid, tag_line="", full_history=False):
        return self.inner.create(puuid, tag_line, full_history)

    def get(self, job_id):
        return self.inner.get(job_id)

    def start(self, job_id):
        return self.inner.start(job_id)

    def progress(self, job_id, completed, total):
        self.progress_calls.append((completed, total))
        return self.inner.progress(job_id, completed, total)

    def finish(self, job_id, route, other_queue_games=False):
        return self.inner.finish(job_id, route, other_queue_games)

    def fail(self, job_id, error):
        return self.inner.fail(job_id, error)

    def latest_done(self, puuid):
        return self.inner.latest_done(puuid)

    def fail_unfinished(self, error):
        return self.inner.fail_unfinished(error)


def make_store(clock: FakeClock) -> InMemoryJobStore:
    ids = iter(("job-1", "job-2", "job-3", "job-4", "job-5"))
    return InMemoryJobStore(clock, new_id=lambda: next(ids))


def test_inline_lookup_finishes_and_reports_each_summary_progress_step():
    clock = FakeClock()
    inner = make_store(clock)
    recording = RecordingJobStore(inner)
    client = HistoryClient(
        ["m-1", "m-2", "m-3"],
        {f"m-{i}": summary(f"m-{i}") for i in range(1, 4)},
    )
    returned = submit_lookup(
        recording,
        InlineJobRunner(),
        "p-viewer",
        lambda job_id: run_lookup_job(
            job_id,
            job_store=recording,
            client=client,
            route_cache=cached_route(clock),
            match_store=InMemoryViewerMatchStore(),
            puuid="p-viewer",
            tag_line="EUW",
        ),
    )

    assert returned.status == QUEUED
    finished = recording.get(returned.job_id)
    assert finished is not None
    assert finished.status == DONE
    assert (finished.total, finished.completed, finished.route) == (3, 3, "europe")
    assert finished.error is None
    assert finished.other_queue_games is False
    assert recording.progress_calls == [(1, 3), (2, 3), (3, 3)]


def test_an_account_with_no_ranked_games_still_collects_its_other_modes():
    class NoRankedClient(HistoryClient):
        def get(self, *, region, method, url):
            if method == "match-v5.getMatchIdsByPUUID" and "queue=" in url:
                return []  # the ranked probes find nothing
            return super().get(region=region, method=method, url=url)

    clock = FakeClock()
    store = make_store(clock)
    job = store.create("p-viewer")
    matches = InMemoryViewerMatchStore()
    run_lookup_job(
        job.job_id,
        job_store=store,
        client=NoRankedClient(["normal-1"], {"normal-1": summary("normal-1", queue=400)}),
        route_cache=InMemoryRouteCache(clock),
        match_store=matches,
        puuid="p-viewer",
        tag_line="EUW",
    )

    result = store.get(job.job_id)
    assert result is not None
    assert result.status == DONE
    assert result.route == "europe"
    assert result.other_queue_games is False
    assert [row.queue_id for row in matches.rows.values()] == [400]


def test_none_route_is_a_success_with_zero_progress():
    clock = FakeClock()
    store = make_store(clock)
    job = store.create("p-viewer")
    run_lookup_job(
        job.job_id,
        job_store=store,
        client=HistoryClient([]),
        route_cache=InMemoryRouteCache(clock),
        match_store=InMemoryViewerMatchStore(),
        puuid="p-viewer",
        tag_line="EUW",
    )

    result = store.get(job.job_id)
    assert result is not None
    assert result.status == DONE
    assert result.total == result.completed == 0
    assert result.route is None
    assert result.other_queue_games is False
    assert result.error is None


@pytest.mark.parametrize(
    ("raised", "expected"),
    [
        (RiotUnavailable("down"), ERROR_RIOT_UNAVAILABLE),
        (RiotKeyError("bad key"), ERROR_INTERNAL),
        (RuntimeError("bug"), ERROR_INTERNAL),
    ],
)
def test_lookup_failures_are_stored_and_do_not_escape(raised, expected):
    clock = FakeClock()
    store = make_store(clock)
    job = store.create("p-viewer")
    client = HistoryClient(
        ["m-1", "m-2", "m-3"],
        {"m-1": summary("m-1"), "m-2": raised, "m-3": summary("m-3")},
    )

    run_with(store, job.job_id, client, clock)

    result = store.get(job.job_id)
    assert result is not None
    assert result.status == FAILED
    assert result.error == expected
    # Progress is counted as summaries arrive, so how many finished before the
    # failure depends on timing; the failing one itself is always counted.
    assert 1 <= result.completed <= 3
    assert result.total == 3


def test_illegal_in_memory_transitions_are_rejected():
    clock = FakeClock()
    store = make_store(clock)
    job = store.create("p-viewer")

    with pytest.raises(InvalidJobTransition):
        store.progress(job.job_id, 0, 0)
    with pytest.raises(InvalidJobTransition):
        store.finish(job.job_id, "europe")
    with pytest.raises(InvalidJobTransition):
        store.start("unknown")
    with pytest.raises(ValueError):
        store.progress(job.job_id, -1, 0)
    with pytest.raises(ValueError):
        store.progress(job.job_id, 2, 1)
    with pytest.raises(ValueError):
        store.fail(job.job_id, "not-a-contract-code")

    store.start(job.job_id)
    store.progress(job.job_id, 1, 1)
    store.finish(job.job_id, "europe")
    with pytest.raises(InvalidJobTransition):
        store.start(job.job_id)
    with pytest.raises(InvalidJobTransition):
        store.progress(job.job_id, 1, 1)
    with pytest.raises(InvalidJobTransition):
        store.finish(job.job_id, None)
    with pytest.raises(InvalidJobTransition):
        store.fail(job.job_id, ERROR_INTERNAL)


def test_fail_unfinished_only_marks_queued_and_running_jobs():
    clock = FakeClock()
    store = make_store(clock)
    queued = store.create("p-1")
    running = store.create("p-2")
    done = store.create("p-3")
    already_failed = store.create("p-4")
    store.start(running.job_id)
    store.start(done.job_id)
    store.finish(done.job_id, None)
    store.fail(already_failed.job_id, ERROR_INTERNAL)

    assert store.fail_unfinished(ERROR_RIOT_UNAVAILABLE) == 2
    assert store.get(queued.job_id).error == ERROR_RIOT_UNAVAILABLE
    assert store.get(running.job_id).error == ERROR_RIOT_UNAVAILABLE
    assert store.get(done.job_id).status == DONE
    assert store.get(already_failed.job_id).error == ERROR_INTERNAL


def test_latest_done_uses_creation_order_and_ignores_other_statuses():
    clock = FakeClock()
    store = make_store(clock)
    first = store.create("p-viewer")
    store.start(first.job_id)
    store.finish(first.job_id, "europe")
    clock.advance(1)
    second = store.create("p-viewer")
    store.start(second.job_id)
    store.finish(second.job_id, "asia")
    running = store.create("p-viewer")
    other = store.create("other")
    store.start(other.job_id)
    store.finish(other.job_id, "sea")

    latest = store.latest_done("p-viewer")
    assert latest is not None
    assert latest.job_id == second.job_id
    assert store.latest_done("missing") is None
    assert store.get(running.job_id).status == QUEUED


def test_thread_runner_completes_before_shutdown_returns():
    clock = FakeClock()
    store = make_store(clock)
    job = store.create("p-viewer")
    client = HistoryClient(["m-1"], {"m-1": summary("m-1")})
    runner = ThreadJobRunner(max_workers=1)
    runner.submit(
        lambda: run_lookup_job(
            job.job_id,
            job_store=store,
            client=client,
            route_cache=cached_route(clock),
            match_store=InMemoryViewerMatchStore(),
            puuid="p-viewer",
            tag_line="EUW",
        )
    )
    runner.shutdown(wait=True)

    result = store.get(job.job_id)
    assert result is not None
    assert result.status == DONE
    assert result.total == result.completed == 1


def test_job_timestamps_are_aware_utc():
    clock = FakeClock(1_700_000_000)
    store = make_store(clock)
    job = store.create("p-viewer")
    assert job.created_at.tzinfo == timezone.utc
    assert job.updated_at.tzinfo == timezone.utc
    assert isinstance(job.created_at, datetime)
