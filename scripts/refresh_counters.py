"""Refresh the Phase 5 counter aggregates (P5-1).

Usage, from the repo root:

    PYTHONPATH=src python scripts/refresh_counters.py

or on the droplet, where the image already carries psycopg, PYTHONPATH=/app/src
and DATABASE_URL:

    docker compose exec -T api python /app/scripts/refresh_counters.py

Intended to run nightly, beside the crawler. The exit code is 0 for a completed
refresh AND for a run that correctly did nothing because another was already in
flight; it is non-zero only when the database refused the work. A skip is
printed rather than swallowed, because "the scheduler ran and nothing happened"
is worth being able to see.
"""

from __future__ import annotations

import argparse
import os
import sys

from lol_intel.counters.refresh import RefreshResult, refresh_aggregates
from lol_intel.db.stores import connect


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--database-url",
        default=os.environ.get("DATABASE_URL"),
        help="PostgreSQL URL; defaults to DATABASE_URL",
    )
    args = parser.parse_args()
    if not args.database_url:
        parser.error("--database-url or DATABASE_URL is required")
    return args


def print_report(result: RefreshResult) -> None:
    if result.skipped:
        print("refresh skipped: another run holds the advisory lock")
        return
    print(f"refreshed {len(result.views)} aggregate(s)")
    for view in result.views:
        mode = "concurrently" if view.concurrent else "with data"
        print(f"{view.view} {mode}")


def main() -> int:
    args = parse_args()
    with connect(args.database_url) as connection:
        result = refresh_aggregates(connection)
    print_report(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())

