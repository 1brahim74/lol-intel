"""Report Corpus ingest rate by platform and tier band (S2-B / P2-2).

Usage, from the repo root with `src` importable:

    PYTHONPATH=src python scripts/ingest_rate.py --days 7

or, against the live droplet (the crawler image carries both psycopg and
`PYTHONPATH=/app/src`, and its env already holds `DATABASE_URL`):

    docker compose exec -T crawler python /app/scripts/ingest_rate.py --days 7

The report counts only corpus matches (``is_corpus = TRUE``), and emits one
row for every platform/band combination observed in the selected window.

The plan's thresholds for reading the output: dramatically below ~5k/day/band
means the rate limiter is wrong, and one band lagging the others badly means
the seeder is.
"""

from __future__ import annotations

import argparse
import os
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import psycopg
from psycopg.rows import dict_row

from lol_intel.db.stores import normalise_dsn

BANDS = ("LOW", "MID", "HIGH")


@dataclass(frozen=True, slots=True)
class IngestRate:
    platform: str
    band: str
    matches: int
    matches_per_day: Decimal
    ratio_to_fastest_band: Decimal | None
    ratio_to_low_band: Decimal | None


QUERY = """
WITH platforms AS (
    SELECT DISTINCT platform
    FROM match
    WHERE is_corpus
      AND ingested_at >= now() - (%s * INTERVAL '1 day')
),
bands(band) AS (
    VALUES ('LOW'::tier_band), ('MID'::tier_band), ('HIGH'::tier_band)
),
counts AS (
    SELECT platform, band, count(*)::bigint AS matches
    FROM match
    WHERE is_corpus
      AND ingested_at >= now() - (%s * INTERVAL '1 day')
    GROUP BY platform, band
),
rates AS (
    SELECT
        platforms.platform,
        bands.band,
        COALESCE(counts.matches, 0)::bigint AS matches,
        COALESCE(counts.matches, 0)::numeric / %s AS matches_per_day
    FROM platforms
    CROSS JOIN bands
    LEFT JOIN counts
      ON counts.platform = platforms.platform
     AND counts.band = bands.band
),
with_ratios AS (
    SELECT
        platform,
        band,
        matches,
        matches_per_day,
        matches_per_day / NULLIF(
            max(matches_per_day) OVER (PARTITION BY platform), 0
        ) AS ratio_to_fastest_band,
        matches_per_day / NULLIF(
            max(matches_per_day) FILTER (WHERE band = 'LOW')
                OVER (PARTITION BY platform), 0
        ) AS ratio_to_low_band
    FROM rates
)
SELECT platform, band, matches, matches_per_day,
       ratio_to_fastest_band, ratio_to_low_band
FROM with_ratios
ORDER BY platform, band
"""


def fetch_rates(database_url: str, days: int) -> list[IngestRate]:
    """Fetch ingest rates from PostgreSQL for the last ``days`` days.

    The URL is normalised through the same helper the crawler uses.
    `DATABASE_URL` in this project is a SQLAlchemy URL
    (`postgresql+psycopg://...`) because Alembic needs that form, and
    psycopg rejects it outright -- passing it straight through here failed
    with `missing "=" after "postgresql+psycopg://..."` the first time this
    script was ever run. Importing rather than re-deriving the fix is the
    point: this is the second place that trap has bitten.
    """
    with psycopg.connect(
        normalise_dsn(database_url), row_factory=dict_row
    ) as connection:
        with connection.cursor() as cursor:
            cursor.execute(QUERY, (days, days, days))
            return [
                IngestRate(
                    platform=row["platform"],
                    band=row["band"],
                    matches=row["matches"],
                    matches_per_day=row["matches_per_day"],
                    ratio_to_fastest_band=row["ratio_to_fastest_band"],
                    ratio_to_low_band=row["ratio_to_low_band"],
                )
                for row in cursor.fetchall()
            ]


def _format(value: Any, places: int) -> str:
    return "-" if value is None else f"{value:.{places}f}"


def print_report(rates: list[IngestRate], days: int) -> None:
    """Print a stable, grep-friendly report for operators."""
    print(f"lookback_days={days}")
    print("platform band matches matches_per_day ratio_to_fastest ratio_to_low")
    for rate in rates:
        print(
            f"{rate.platform} {rate.band} {rate.matches} "
            f"{_format(rate.matches_per_day, 2)} "
            f"{_format(rate.ratio_to_fastest_band, 3)} "
            f"{_format(rate.ratio_to_low_band, 3)}"
        )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--database-url",
        default=os.environ.get("DATABASE_URL"),
        help="PostgreSQL URL; defaults to DATABASE_URL",
    )
    parser.add_argument(
        "--days", type=int, default=7, help="Lookback window in days (default: 7)"
    )
    args = parser.parse_args()
    if not args.database_url:
        parser.error("--database-url or DATABASE_URL is required")
    if args.days <= 0:
        parser.error("--days must be greater than zero")
    return args


def main() -> None:
    args = parse_args()
    print_report(fetch_rates(args.database_url, args.days), args.days)


if __name__ == "__main__":
    main()
