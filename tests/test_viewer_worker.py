from __future__ import annotations

from lol_intel.riot.clock import FakeClock
from lol_intel.viewer.jobs import InMemoryJobStore, QueueJobRunner, submit_lookup


def test_queue_runner_persists_worker_inputs_without_running_callback():
    store = InMemoryJobStore(FakeClock(), new_id=lambda: "job-1")
    called = []

    job = submit_lookup(
        store,
        QueueJobRunner(),
        "puuid-1",
        called.append,
        tag_line="KR1",
        full_history=True,
    )

    assert called == []
    assert job.tag_line == "KR1"
    assert job.full_history is True
