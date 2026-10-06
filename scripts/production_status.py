"""Emit one machine-readable production health snapshot from PostgreSQL."""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime
from decimal import Decimal
from typing import Any

import psycopg
from psycopg.rows import dict_row

from lol_intel.db.retention import RETENTION_RULES, expired_condition
from lol_intel.db.stores import normalise_dsn

# The refresh cron runs every 30 minutes; alert after one missed run plus slack.
REFRESH_MAX_SECONDS = 45 * 60
# The pruner runs daily; two days of slack tolerates one missed run before
# expired personal data becomes an alert.
PRIVACY_GRACE_DAYS = 2
INGEST_MAX_SECONDS = 3 * 60 * 60
PATCH_READY_GAMES = 25_000
WEB_VITAL_TARGETS = {"LCP": 2500.0, "INP": 200.0, "CLS": 0.1}


def _configured_ingestion_slices() -> set[tuple[str, str]]:
    corpus_raw = os.environ.get(
        "CORPUS_PLATFORMS", "euw1:europe,kr:asia,na1:americas,eun1:europe,sg2:sea"
    )
    core_raw = os.environ.get("COUNTER_CORE_PLATFORMS", "euw1,kr")
    corpus = {
        entry.split(":", 1)[0].strip()
        for entry in corpus_raw.split(",")
        if entry.strip()
    }
    core = {entry.strip() for entry in core_raw.split(",") if entry.strip()}
    return {(platform, "LOW") for platform in corpus} | {
        (platform, band)
        for platform in core
        for band in ("LOW", "MID", "HIGH")
    }


def privacy_retention_query() -> str:
    """One row of booleans: does any row outlive its window plus cron slack?"""
    checks = ", ".join(
        f"EXISTS (SELECT 1 FROM {rule.table} "
        f"WHERE {expired_condition(rule, PRIVACY_GRACE_DAYS)}) AS {rule.name}"
        for rule in RETENTION_RULES
    )
    return f"SELECT {checks}"


def privacy_retention_overdue(row: dict[str, bool]) -> list[str]:
    return [rule.name for rule in RETENTION_RULES if row[rule.name]]


def _json(value: Any) -> Any:
    if isinstance(value, (datetime, Decimal)):
        return str(value)
    return value


def main() -> int:
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        raise SystemExit("DATABASE_URL is required")

    snapshot: dict[str, Any] = {"status": "ok", "alerts": []}
    with psycopg.connect(normalise_dsn(database_url), row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT refreshed_at,
                       EXTRACT(EPOCH FROM now() - refreshed_at)::bigint AS age_seconds
                FROM counter_refresh_state WHERE singleton
                """
            )
            refresh = cur.fetchone()
            snapshot["aggregates"] = refresh
            if not refresh or refresh["refreshed_at"] is None:
                snapshot["alerts"].append("aggregates_have_never_refreshed")
            elif refresh["age_seconds"] > REFRESH_MAX_SECONDS:
                snapshot["alerts"].append("aggregates_stale")

            cur.execute(
                """
                SELECT platform, band::text AS band, max(ingested_at) AS latest,
                       EXTRACT(EPOCH FROM now() - max(ingested_at))::bigint AS age_seconds,
                       count(*) FILTER (
                           WHERE ingested_at >= now() - INTERVAL '24 hours'
                       )::bigint AS matches_24h
                FROM match
                WHERE is_corpus
                GROUP BY platform, band
                ORDER BY platform, band
                """
            )
            expected_slices = _configured_ingestion_slices()
            ingestion = [
                row
                for row in cur.fetchall()
                if (row["platform"], row["band"]) in expected_slices
            ]
            snapshot["ingestion"] = ingestion
            stale_slices = [
                f"{row['platform']}/{row['band']}"
                for row in ingestion
                if row["age_seconds"] > INGEST_MAX_SECONDS
            ]
            if stale_slices:
                snapshot["alerts"].append(
                    "ingestion_stale:" + ",".join(stale_slices)
                )
            present_slices = {(row["platform"], row["band"]) for row in ingestion}
            missing_slices = sorted(expected_slices - present_slices)
            if missing_slices:
                snapshot["alerts"].append(
                    "ingestion_missing:"
                    + ",".join(f"{platform}/{band}" for platform, band in missing_slices)
                )

            cur.execute(
                """
                WITH latest AS (
                    SELECT patch
                    FROM match
                    WHERE is_corpus AND platform IN ('euw1', 'kr')
                    GROUP BY patch
                    ORDER BY split_part(patch, '.', 1)::int DESC,
                             split_part(patch, '.', 2)::int DESC
                    LIMIT 1
                )
                SELECT latest.patch, bands.band,
                       count(match.match_id)::bigint AS games,
                       count(match.match_id) >= %s AS ready
                FROM latest
                CROSS JOIN (VALUES ('LOW'), ('MID'), ('HIGH')) AS bands(band)
                LEFT JOIN match
                  ON match.patch = latest.patch
                 AND match.band::text = bands.band
                 AND match.platform IN ('euw1', 'kr')
                 AND match.is_corpus
                GROUP BY latest.patch, bands.band
                ORDER BY bands.band
                """,
                (PATCH_READY_GAMES,),
            )
            snapshot["latest_patch_readiness"] = cur.fetchall()

            cur.execute(
                "SELECT patch FROM agg_counter_window_serving_patch LIMIT 1"
            )
            serving = cur.fetchone()
            snapshot["serving_patch"] = serving["patch"] if serving else None

            cur.execute(
                """
                SELECT metric, count(*)::bigint AS samples,
                       percentile_cont(0.75) WITHIN GROUP (ORDER BY value) AS p75
                FROM web_vital_sample
                WHERE created_at >= now() - INTERVAL '24 hours'
                GROUP BY metric
                ORDER BY metric
                """
            )
            vitals = cur.fetchall()
            snapshot["web_vitals_24h"] = vitals
            for row in vitals:
                if row["samples"] >= 20 and row["p75"] > WEB_VITAL_TARGETS[row["metric"]]:
                    snapshot["alerts"].append(f"web_vital_poor:{row['metric']}")

            cur.execute(
                """
                SELECT status, count(*)::bigint AS jobs
                FROM job
                WHERE created_at >= now() - INTERVAL '24 hours'
                GROUP BY status ORDER BY status
                """
            )
            snapshot["lookup_jobs_24h"] = cur.fetchall()

            cur.execute(privacy_retention_query())
            overdue = privacy_retention_overdue(cur.fetchone())
            snapshot["privacy_retention_overdue"] = overdue
            if overdue:
                snapshot["alerts"].append(
                    "privacy_retention_overdue:" + ",".join(overdue)
                )

    if snapshot["alerts"]:
        snapshot["status"] = "alert"
    print(json.dumps(snapshot, default=_json, separators=(",", ":")))
    return 2 if snapshot["alerts"] else 0


if __name__ == "__main__":
    sys.exit(main())
