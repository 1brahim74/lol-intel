"""Background lookup jobs for the viewer history service."""

from __future__ import annotations

import logging
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Protocol

from lol_intel.riot.client import RiotKeyError, RiotUnavailable
from lol_intel.riot.clock import Clock
from lol_intel.viewer.history import ViewerMatchStore, collect_history
from lol_intel.viewer.region import RouteCache

QUEUED = "QUEUED"
RUNNING = "RUNNING"
DONE = "DONE"
FAILED = "FAILED"

ERROR_RIOT_UNAVAILABLE = "riot_unavailable"
ERROR_INTERNAL = "internal_error"
_ERROR_CODES = frozenset({ERROR_RIOT_UNAVAILABLE, ERROR_INTERNAL})


@dataclass(frozen=True, slots=True)
class Job:
    job_id: str
    puuid: str
    status: str
    total: int
    completed: int
    error: str | None
    route: str | None
    created_at: datetime
    updated_at: datetime
    other_queue_games: bool = False
    tag_line: str = ""
    full_history: bool = False


class InvalidJobTransition(Exception):
    """Raised when a job mutation is not valid for its current state."""


class JobStore(Protocol):
    def create(
        self, puuid: str, tag_line: str = "", full_history: bool = False
    ) -> Job: ...

    def get(self, job_id: str) -> Job | None: ...

    def start(self, job_id: str) -> None: ...

    def progress(self, job_id: str, completed: int, total: int) -> None: ...

    def finish(
        self, job_id: str, route: str | None, other_queue_games: bool = False
    ) -> None: ...

    def fail(self, job_id: str, error: str) -> None: ...

    def latest_done(self, puuid: str) -> Job | None: ...

    def active_for(self, puuid: str, full_history: bool) -> Job | None:
        """A QUEUED or RUNNING job for the same player and depth, if any."""

    def count_queued(self) -> int: ...

    def fail_unfinished(self, error: str) -> int: ...


def _utc_now(clock: Clock) -> datetime:
    """Turn the injected clock's wall-clock seconds into an aware UTC time."""
    return datetime.fromtimestamp(clock.now(), tz=timezone.utc)


def _check_error(error: str) -> None:
    if error not in _ERROR_CODES:
        raise ValueError(f"unknown job error code: {error}")


class InMemoryJobStore:
    """Thread-safe job store used by the offline service and its tests."""

    def __init__(
        self,
        clock: Clock,
        new_id: Callable[[], str] | None = None,
    ) -> None:
        self._clock = clock
        self._new_id = new_id or (lambda: str(uuid.uuid4()))
        self._jobs: dict[str, Job] = {}
        self._creation_order: dict[str, int] = {}
        self._next_creation_order = 0
        self._lock = threading.Lock()

    def create(
        self, puuid: str, tag_line: str = "", full_history: bool = False
    ) -> Job:
        with self._lock:
            job_id = str(self._new_id())
            now = _utc_now(self._clock)
            job = Job(
                job_id=job_id,
                puuid=puuid,
                status=QUEUED,
                total=0,
                completed=0,
                error=None,
                route=None,
                created_at=now,
                updated_at=now,
                other_queue_games=False,
                tag_line=tag_line,
                full_history=full_history,
            )
            self._jobs[job_id] = job
            self._creation_order[job_id] = self._next_creation_order
            self._next_creation_order += 1
            return job

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def start(self, job_id: str) -> None:
        with self._lock:
            job = self._require(job_id)
            if job.status != QUEUED:
                raise InvalidJobTransition(
                    f"cannot start job {job_id} from {job.status}"
                )
            self._jobs[job_id] = self._with_update(job, status=RUNNING)

    def progress(self, job_id: str, completed: int, total: int) -> None:
        if completed < 0 or total < 0 or completed > total:
            raise ValueError("completed and total must be non-negative and completed <= total")
        with self._lock:
            job = self._require(job_id)
            if job.status != RUNNING:
                raise InvalidJobTransition(
                    f"cannot update progress for job {job_id} from {job.status}"
                )
            self._jobs[job_id] = self._with_update(
                job, completed=completed, total=total
            )

    def finish(
        self,
        job_id: str,
        route: str | None,
        other_queue_games: bool = False,
    ) -> None:
        with self._lock:
            job = self._require(job_id)
            if job.status != RUNNING:
                raise InvalidJobTransition(
                    f"cannot finish job {job_id} from {job.status}"
                )
            self._jobs[job_id] = self._with_update(
                job,
                status=DONE,
                completed=job.total,
                route=route,
                other_queue_games=other_queue_games,
            )

    def fail(self, job_id: str, error: str) -> None:
        _check_error(error)
        with self._lock:
            job = self._require(job_id)
            if job.status not in (QUEUED, RUNNING):
                raise InvalidJobTransition(
                    f"cannot fail job {job_id} from {job.status}"
                )
            self._jobs[job_id] = self._with_update(
                job, status=FAILED, error=error
            )

    def active_for(self, puuid: str, full_history: bool) -> Job | None:
        with self._lock:
            candidates = [
                job for job in self._jobs.values()
                if job.puuid == puuid
                and job.full_history == full_history
                and job.status in (QUEUED, RUNNING)
            ]
            if not candidates:
                return None
            return max(candidates, key=lambda job: self._creation_order[job.job_id])

    def count_queued(self) -> int:
        with self._lock:
            return sum(1 for job in self._jobs.values() if job.status == QUEUED)

    def latest_done(self, puuid: str) -> Job | None:
        with self._lock:
            candidates = [
                job for job in self._jobs.values()
                if job.puuid == puuid and job.status == DONE
            ]
            if not candidates:
                return None
            return max(
                candidates,
                key=lambda job: (
                    job.created_at,
                    self._creation_order[job.job_id],
                ),
            )

    def fail_unfinished(self, error: str) -> int:
        _check_error(error)
        with self._lock:
            count = 0
            for job_id, job in list(self._jobs.items()):
                if job.status in (QUEUED, RUNNING):
                    self._jobs[job_id] = self._with_update(
                        job, status=FAILED, error=error
                    )
                    count += 1
            return count

    def _require(self, job_id: str) -> Job:
        job = self._jobs.get(job_id)
        if job is None:
            raise InvalidJobTransition(f"unknown job id: {job_id}")
        return job

    def _with_update(self, job: Job, **changes: object) -> Job:
        changes["updated_at"] = _utc_now(self._clock)
        return Job(
            job_id=changes.get("job_id", job.job_id),
            puuid=changes.get("puuid", job.puuid),
            status=changes.get("status", job.status),
            total=changes.get("total", job.total),
            completed=changes.get("completed", job.completed),
            error=changes.get("error", job.error),
            route=changes.get("route", job.route),
            created_at=changes.get("created_at", job.created_at),
            updated_at=changes["updated_at"],
            other_queue_games=changes.get(
                "other_queue_games", job.other_queue_games
            ),
            tag_line=changes.get("tag_line", job.tag_line),
            full_history=changes.get("full_history", job.full_history),
        )


_LOG = logging.getLogger(__name__)


def _safe_fail(job_store: JobStore, job_id: str, error: str) -> None:
    try:
        job_store.fail(job_id, error)
    except Exception:
        _LOG.exception("could not mark lookup job %s as failed", job_id)


def run_lookup_job(
    job_id: str,
    *,
    job_store: JobStore,
    client: object,
    route_cache: RouteCache,
    match_store: ViewerMatchStore,
    puuid: str,
    tag_line: str,
    full_history: bool = False,
    already_started: bool = False,
) -> None:
    """Run one lookup without allowing worker exceptions to escape."""
    if not already_started:
        try:
            job_store.start(job_id)
        except Exception:
            _LOG.exception("could not start lookup job %s", job_id)
            _safe_fail(job_store, job_id, ERROR_INTERNAL)
            return

    try:
        result = collect_history(
            client,
            route_cache,
            match_store,
            puuid,
            tag_line,
            full_history=full_history,
            progress=lambda completed, total: job_store.progress(
                job_id, completed, total
            ),
        )
    except RiotUnavailable:
        _safe_fail(job_store, job_id, ERROR_RIOT_UNAVAILABLE)
        return
    except RiotKeyError:
        _LOG.exception("lookup job %s failed", job_id)
        _safe_fail(job_store, job_id, ERROR_INTERNAL)
        return
    except Exception:
        _LOG.exception("lookup job %s failed", job_id)
        _safe_fail(job_store, job_id, ERROR_INTERNAL)
        return

    try:
        job_store.finish(
            job_id, result.route, result.other_queue_games
        )
    except Exception:
        _LOG.exception("could not finish lookup job %s", job_id)
        _safe_fail(job_store, job_id, ERROR_INTERNAL)


class JobRunner(Protocol):
    def submit(self, work: Callable[[], None]) -> None: ...


class InlineJobRunner:
    def submit(self, work: Callable[[], None]) -> None:
        work()


class ThreadJobRunner:
    def __init__(self, max_workers: int = 2) -> None:
        self._executor = ThreadPoolExecutor(max_workers=max_workers)

    def submit(self, work: Callable[[], None]) -> None:
        self._executor.submit(work)

    def shutdown(self, wait: bool = True) -> None:
        self._executor.shutdown(wait=wait)


class QueueJobRunner:
    """Leave work in Postgres for the dedicated viewer worker."""

    def submit(self, work: Callable[[], None]) -> None:
        del work


def submit_lookup(
    job_store: JobStore,
    runner: JobRunner,
    puuid: str,
    work: Callable[[str], None],
    *,
    tag_line: str = "",
    full_history: bool = False,
) -> Job:
    """Create a queued snapshot before submitting the actual lookup."""
    job = job_store.create(puuid, tag_line, full_history)
    runner.submit(lambda: work(job.job_id))
    return job
