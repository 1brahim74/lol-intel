# Production storage architecture

PostgreSQL is the serving database, not the raw Riot timeline archive.

## Retained data

- `match` and `lane_matchup` hold the compact facts used by counters and tier
  lists.
- `item_event` holds purchase timing because champion build cards query it.
- `lane_matchup.laning_end_s` holds the only timeline-derived lane boundary
  currently consumed by the product.
- Aggregate tables and materialized views hold request-facing statistics.

## Deliberately discarded data

Minute-by-minute participant frames and generic kill, level, ward, plate, and
building events have no production read path. The crawler derives the useful
facts while it has Riot's response in memory and does not write those raw rows
to PostgreSQL.

The legacy `timeline_frame` and `lane_event` tables remain temporarily during
the migration. They can be dropped only after a complete physical backup has
passed an automated restore verification. Dropping them is expected to release
about 71 GB based on the 2026-10-05 production audit.

## Retention

Serving data is retained by patch window: Low keeps five patches, Mid three,
and High keeps the current and immediately previous patch so the change column
continues to work. Future large event tables must be partitioned by patch so
retirement drops partitions instead of deleting millions of individual rows.

If a future feature needs raw timelines, store compressed source payloads in
object storage with an explicit lifecycle and derive a compact serving table
from them. Do not add an unbounded raw-event table to the serving database.
