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


# --------------------------------------------------------------- the alert --
# Optional: a message in the owner's private Discord channel for each new
# piece of feedback, so nobody has to remember to read the table. Off until
# FEEDBACK_WEBHOOK_URL is set on the server.

_WEBHOOK_HOSTS = {"discord.com", "ptb.discord.com", "canary.discord.com", "discordapp.com"}
_DISCORD_LIMIT = 1900


def valid_webhook_url(url: str) -> bool:
    """Only an https Discord webhook URL: the URL comes from the server's own
    configuration, and this keeps a typo or a mistake from sending visitor text
    to some other host."""
    from urllib.parse import urlsplit

    parts = urlsplit(url or "")
    return (
        parts.scheme == "https"
        and parts.hostname in _WEBHOOK_HOSTS
        and parts.path.startswith("/api/webhooks/")
        and not parts.username
    )


def webhook_payload(item: Feedback) -> dict[str, Any]:
    """The Discord message. `allowed_mentions` is empty, so nothing a visitor
    types can ping anyone; the text is shown as plain quoted text."""
    quoted = "\n".join("> " + line for line in item.message.splitlines() or [""])
    head = f"**Wrong? Tell me** `{item.path}`" + (f" ({item.context})" if item.context else "")
    text = f"{head}\n{quoted}" + (f"\ncontact: {item.contact}" if item.contact else "")
    return {
        "content": text[:_DISCORD_LIMIT],
        "allowed_mentions": {"parse": []},
        "username": "Laning Lab feedback",
    }


def make_webhook_notifier(url: str, *, post: Any = None):
    """A function that sends one alert; failures are swallowed (the message is
    already saved) and never logged with the URL, which is a secret."""
    if not valid_webhook_url(url):
        return None
    import logging

    log = logging.getLogger(__name__)

    def notify(item: Feedback) -> None:
        try:
            sender = post
            if sender is None:
                import httpx

                sender = lambda target, body: httpx.post(  # noqa: E731
                    target, json=body, timeout=5.0, follow_redirects=False
                )
            sender(url, webhook_payload(item))
        except Exception as exc:  # noqa: BLE001 - an alert must never break the form
            log.warning("feedback alert not sent: %s", type(exc).__name__)

    return notify
