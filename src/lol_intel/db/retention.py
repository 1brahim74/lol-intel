"""Retention windows for personal and optional performance data.

`scripts/prune_personal_data.py` deletes by these rules and
`scripts/production_status.py` alerts from them, so the pruner and the monitor
cannot disagree about what "expired" means. docs/PRIVACY_DATA_MAP.md states the
same windows to users; change all three together.
"""

from __future__ import annotations

from typing import NamedTuple


class RetentionRule(NamedTuple):
    name: str
    table: str
    timestamp_column: str
    days: int
    predicate: str = ""


RETENTION_RULES = (
    RetentionRule("viewer_matches", "viewer_match", "fetched_at", 365),
    RetentionRule(
        "jobs", "job", "created_at", 90, "status IN ('DONE', 'FAILED')"
    ),
    RetentionRule("performance_samples", "web_vital_sample", "created_at", 30),
    RetentionRule("feedback", "feedback", "created_at", 180),
    RetentionRule("rank_snapshots", "rank_snapshot", "captured_at", 90),
    # Tracking lapses after 30 days without the browser that started it opening
    # the player's history, so an opt-in someone else started cannot linger.
    RetentionRule("rank_tracking", "rank_tracking", "last_seen_at", 30),
)


def expired_condition(rule: RetentionRule, grace_days: int = 0) -> str:
    """SQL WHERE clause for rows older than the rule's window plus grace_days."""
    condition = (
        f"{rule.timestamp_column} < now() - INTERVAL '{rule.days + grace_days} days'"
    )
    if rule.predicate:
        condition += f" AND {rule.predicate}"
    return condition
