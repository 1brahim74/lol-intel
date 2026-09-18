"""Refresh the Phase 5 counter materialised views.

Usage, from the repo root with `src` importable:

    PYTHONPATH=src python scripts/refresh_counters.py

or, on the droplet (the image carries psycopg, `scripts/` and `PYTHONPATH=/app/src`,
and its env already holds `DATABASE_URL`):

    docker compose exec -T api python /app/scripts/refresh_counters.py

Two crons, because the views do not cost the same. Win rates every five
minutes; the item purchase timeline every thirty, since it reads item_event and
its medians move with a patch rather than a minute:

    */5 * * * * cd /opt/lol-intel && docker compose exec -T api \
        python /app/scripts/refresh_counters.py >> /var/log/lol-intel-refresh.log 2>&1
    */30 * * * * cd /opt/lol-intel && docker compose exec -T api \
        python /app/scripts/refresh_counters.py --include-slow >> /var/log/lol-intel-refresh.log 2>&1

Exit codes are deliberate. 0 means "refreshed" *and* "someone else was already
refreshing" -- the second is a correct outcome for an overlapping cron, not a
failure, and returning non-zero for it is how a log line becomes noise nobody
reads. 1 means the refresh genuinely failed.

The views are created populated by migration 0005, so this script never has to
be run before the endpoint works; it exists to keep them current.
"""

from __future__ import annotations

import argparse
import os
import sys

import psycopg

from lol_intel.counters.refresh import refresh_counters
from lol_intel.db.stores import normalise_dsn


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--include-slow",
        action="store_true",
        help=(
            "also refresh the item purchase timeline (~45s). Runs on its own, "
            "slower cron: build-path medians move with a patch, not a minute."
        ),
    )
    parser.add_argument(
        "--database-url",
        default=os.environ.get("DATABASE_URL"),
        help="PostgreSQL URL; defaults to DATABASE_URL",
    )
    args = parser.parse_args()
    if not args.database_url:
        parser.error("--database-url or DATABASE_URL is required")
    return args


def main() -> int:
    args = parse_args()
    # normalise_dsn, not the raw URL: DATABASE_URL is a SQLAlchemy URL
    # (postgresql+psycopg://) and psycopg rejects that form outright. Same trap
    # the ingest-rate report documents; this is the third place it would bite.
    with psycopg.connect(normalise_dsn(args.database_url)) as connection:
        result = refresh_counters(connection, include_slow=args.include_slow)

    if result["skipped"]:
        print(f"skipped: {result['reason']}")
        return 0

    for step in result["refreshed"]:
        mode = "concurrently" if step["concurrently"] else "blocking"
        print(f"refreshed {step['view']} ({mode})")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # noqa: BLE001 - a cron job needs a message and a code
        print(f"refresh failed: {exc}", file=sys.stderr)
        sys.exit(1)
