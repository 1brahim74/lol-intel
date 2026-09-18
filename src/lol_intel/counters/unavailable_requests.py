"""Persist requests for champion-and-role combinations the counter corpus cannot serve."""

from __future__ import annotations

from typing import Any, Protocol


class UnavailableChampionRequestStore(Protocol):
    """A small, write-only product signal kept separate from counter aggregates."""

    def record(self, *, champion_id: int, role: str) -> int:
        """Increment one unavailable champion/role request and return its total."""


class InMemoryUnavailableChampionRequestStore:
    """Test double with the same per-champion-and-role increment semantics."""

    def __init__(self) -> None:
        self._counts: dict[tuple[int, str], int] = {}

    def record(self, *, champion_id: int, role: str) -> int:
        key = (champion_id, role)
        self._counts[key] = self._counts.get(key, 0) + 1
        return self._counts[key]


SQL_RECORD_UNAVAILABLE_CHAMPION = """
INSERT INTO requested_unavailable_champion (
    champion_id, role, request_count, first_requested_at, last_requested_at
)
VALUES (%s, %s, 1, clock_timestamp(), clock_timestamp())
ON CONFLICT (champion_id, role) DO UPDATE
SET request_count = requested_unavailable_champion.request_count + 1,
    last_requested_at = clock_timestamp()
RETURNING request_count
"""


class PgUnavailableChampionRequestStore:
    """Postgres-backed request counter used by the Counter Finder API."""

    def __init__(self, conn: Any) -> None:
        self._conn = conn

    def record(self, *, champion_id: int, role: str) -> int:
        try:
            with self._conn.cursor() as cur:
                cur.execute(SQL_RECORD_UNAVAILABLE_CHAMPION, (champion_id, role))
                row = cur.fetchone()
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise
        return int(row[0])
