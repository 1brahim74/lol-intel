"""Delete expired viewer and optional performance records.

Viewer details are a convenience cache, not the statistical corpus. Keeping a
bounded cache preserves Deep History while avoiding indefinite profile storage.
"""

from __future__ import annotations

import os
import sys
from lol_intel.db.retention import RETENTION_RULES, expired_condition
from lol_intel.db.stores import normalise_dsn


LOCK_ID = 749_216_403


def prune(cursor) -> dict[str, int] | None:
    """Apply every rule in the caller's transaction; None if another run holds the lock."""
    # Transaction-scoped: released on commit or rollback, so a failed DELETE
    # cannot leave the lock held or mask the original error with an unlock.
    cursor.execute("SELECT pg_try_advisory_xact_lock(%s)", (LOCK_ID,))
    if not cursor.fetchone()[0]:
        return None
    deleted: dict[str, int] = {}
    for rule in RETENTION_RULES:
        cursor.execute(f"DELETE FROM {rule.table} WHERE {expired_condition(rule)}")
        deleted[rule.name] = cursor.rowcount
    return deleted


def main() -> int:
    database_url = os.environ.get("DATABASE_URL", "")
    if not database_url:
        raise RuntimeError("DATABASE_URL is required")

    import psycopg

    with psycopg.connect(normalise_dsn(database_url)) as connection:
        with connection.cursor() as cursor:
            deleted = prune(cursor)
        connection.commit()

    if deleted is None:
        print("skipped: privacy maintenance already running")
        return 0
    print(
        "privacy maintenance complete: "
        + " ".join(f"{name}={count}" for name, count in deleted.items())
    )
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # noqa: BLE001 - cron must emit one useful failure.
        print(f"privacy maintenance failed: {exc}", file=sys.stderr)
        sys.exit(1)
