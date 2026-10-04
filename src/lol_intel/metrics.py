"""Anonymous Core Web Vitals samples used for production performance alerts."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol


@dataclass(frozen=True, slots=True)
class WebVitalSample:
    metric: str
    value: float
    rating: str
    path: str
    created_at: datetime | None = None


class WebVitalStore(Protocol):
    def record(self, sample: WebVitalSample) -> None: ...


class InMemoryWebVitalStore:
    def __init__(self) -> None:
        self.samples: list[WebVitalSample] = []

    def record(self, sample: WebVitalSample) -> None:
        self.samples.append(sample)


class PgWebVitalStore:
    def __init__(self, conn: Any) -> None:
        self._conn = conn

    def record(self, sample: WebVitalSample) -> None:
        try:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO web_vital_sample (metric, value, rating, path)
                    VALUES (%s, %s, %s, %s)
                    """,
                    (sample.metric, sample.value, sample.rating, sample.path),
                )
                cur.execute(
                    "DELETE FROM web_vital_sample "
                    "WHERE created_at < now() - INTERVAL '30 days'"
                )
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise
