"""Dependency and storage wiring for the HTTP API."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Callable, ContextManager, Iterator

from lol_intel.counters.models import CounterStore
from lol_intel.counters.unavailable_requests import (
    InMemoryUnavailableChampionRequestStore,
    PgUnavailableChampionRequestStore,
    UnavailableChampionRequestStore,
)
from lol_intel.db.stores import PgJobStore, PgRankStore, PgViewerMatchStore, connect
from lol_intel.feedback import FeedbackStore, InMemoryFeedbackStore, PgFeedbackStore
from lol_intel.metrics import InMemoryWebVitalStore, PgWebVitalStore, WebVitalStore
from lol_intel.riot.clock import Clock
from lol_intel.viewer.account import PuuidCache
from lol_intel.viewer.history import (
    InMemoryViewerMatchStore,
    ViewerMatchStore,
)
from lol_intel.viewer.jobs import (
    InMemoryJobStore,
    JobRunner,
    JobStore,
)
from lol_intel.viewer.rank import InMemoryRankStore, RankStore
from lol_intel.viewer.region import RouteCache


@dataclass
class StoreSession:
    """The stores which must share one request or job connection."""

    job_store: JobStore
    match_store: ViewerMatchStore
    counter_store: CounterStore | None = None
    unavailable_champion_request_store: UnavailableChampionRequestStore | None = None
    web_vital_store: WebVitalStore | None = None
    rank_store: RankStore | None = None
    feedback_store: FeedbackStore | None = None


StoreProvider = Callable[[], ContextManager[StoreSession]]


def in_memory_store_provider(
    clock: Clock, counter_store: CounterStore | None = None
) -> StoreProvider:
    """Return a provider backed by one shared pair of in-memory stores."""
    job_store = InMemoryJobStore(clock)
    match_store = InMemoryViewerMatchStore()
    unavailable_champion_request_store = InMemoryUnavailableChampionRequestStore()
    web_vital_store = InMemoryWebVitalStore()
    rank_store = InMemoryRankStore()
    feedback_store = InMemoryFeedbackStore()

    @contextmanager
    def provider() -> Iterator[StoreSession]:
        yield StoreSession(
            job_store=job_store,
            match_store=match_store,
            counter_store=counter_store,
            unavailable_champion_request_store=unavailable_champion_request_store,
            web_vital_store=web_vital_store,
            rank_store=rank_store,
            feedback_store=feedback_store,
        )

    return provider


class _LazyCorpusStore:
    """A counters store whose connection opens on first use.

    With a separate corpus database, most requests (lookups, history, rank,
    feedback) never touch counter data; opening a second connection for each of
    them would only add latency.
    """

    def __init__(self, open_connection: Callable[[], Any]) -> None:
        self._open = open_connection
        self._conn: Any = None
        self._store: Any = None

    def __getattr__(self, name: str) -> Any:
        if self._store is None:
            from lol_intel.counters.store import PgCounterStore

            self._conn = self._open()
            self._store = PgCounterStore(self._conn)
        return getattr(self._store, name)

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()


def pg_store_provider(
    database_url: str,
    *,
    statement_timeout_ms: int | None = None,
    corpus_database_url: str | None = None,
) -> StoreProvider:
    """Open a fresh psycopg connection for every request or background job.

    `corpus_database_url`, when set, is where counters, tier list and build data
    are read from: the read-only replica of the worker's database
    (docs/WORKER_SPLIT.md). Everything the site itself writes stays on
    `database_url`.
    """

    @contextmanager
    def provider() -> Iterator[StoreSession]:
        # Keep the package importable without the Phase 5 store or psycopg.
        from lol_intel.counters.store import PgCounterStore

        conn = connect(database_url, statement_timeout_ms=statement_timeout_ms)
        corpus = (
            _LazyCorpusStore(
                lambda: connect(corpus_database_url, statement_timeout_ms=statement_timeout_ms)
            )
            if corpus_database_url
            else None
        )
        try:
            yield StoreSession(
                job_store=PgJobStore(conn),
                match_store=PgViewerMatchStore(conn),
                counter_store=corpus if corpus is not None else PgCounterStore(conn),
                unavailable_champion_request_store=PgUnavailableChampionRequestStore(conn),
                web_vital_store=PgWebVitalStore(conn),
                rank_store=PgRankStore(conn),
                feedback_store=PgFeedbackStore(conn),
            )
        finally:
            conn.close()
            if corpus is not None:
                corpus.close()

    return provider


@dataclass(frozen=True)
class ApiDeps:
    client: Any
    puuid_cache: PuuidCache
    route_cache: RouteCache
    stores: StoreProvider
    runner: JobRunner
    clock: Clock
    cors_origins: tuple[str, ...]
    fail_unfinished_on_startup: bool = True
