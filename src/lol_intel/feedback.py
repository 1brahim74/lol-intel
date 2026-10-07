"""Feedback from visitors who spot a mistake ("Wrong? Tell me").

Anonymous by design: a short message, the page it was sent from, and an
optional contact the sender chooses to give. Nothing identifies the sender
(no IP, no account); the per-client limit works from memory only. Rows are
deleted after 180 days (db/retention.py).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Protocol

MESSAGE_MAX = 1000
CONTACT_MAX = 100
CONTEXT_MAX = 120

# Everything except tab and newline that a terminal or a log could misread.
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069]")


def clean(value: str | None, limit: int) -> str | None:
    """Trim, drop control and direction characters, cap the length."""
    if value is None:
        return None
    text = _CONTROL.sub("", value).strip()
    return text[:limit] or None


@dataclass(frozen=True, slots=True)
class Feedback:
    path: str
    message: str
    context: str | None = None
    contact: str | None = None


class FeedbackStore(Protocol):
    def record(self, item: Feedback) -> None: ...

    def recent(self, limit: int) -> list[Any]: ...


class InMemoryFeedbackStore:
    def __init__(self) -> None:
        self.items: list[Feedback] = []

    def record(self, item: Feedback) -> None:
        self.items.append(item)

    def recent(self, limit: int) -> list[Feedback]:
        return list(reversed(self.items))[:limit]


class PgFeedbackStore:
    def __init__(self, conn: Any) -> None:
        self._conn = conn

    def record(self, item: Feedback) -> None:
        try:
            with self._conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO feedback (path, context, message, contact) "
                    "VALUES (%s, %s, %s, %s)",
                    (item.path, item.context, item.message, item.contact),
                )
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise

    def recent(self, limit: int) -> list[Any]:
        with self._conn.cursor() as cur:
            cur.execute(
                "SELECT id, created_at, path, context, message, contact "
                "FROM feedback ORDER BY created_at DESC LIMIT %s",
                (int(limit),),
            )
            rows = cur.fetchall()
        self._conn.commit()
        return rows
