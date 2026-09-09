# ADR-002: Denormalise `lane_matchup`

- **Status:** Accepted
- **Date:** 2026-09-09

## Context

The primary serving queries filter and group by platform, patch, band, role,
champion, and opponent. Those dimensions are available at Corpus A ingest time.
Reconstructing them through joins for every request would make the hot path more
complex and would repeatedly join the same four laners per match.

## Decision

Store the matchup dimensions and summary statistics directly on
`lane_matchup`. Keep `match` as the match-level record and use
`(match_id, participant_id)` as the matchup key.

## Consequences

- Serving queries stay single-table and can use the lookup indexes directly.
- The crawler writes slightly more data and must keep duplicated patch, band, and
  platform values consistent with `match`.
- The write path is the consistency boundary: rows are inserted in one
  transaction, and restart-safe `ON CONFLICT DO NOTHING` behavior is retained.
- Adding a new corpus platform is additive configuration and ingestion, not a
  schema redesign.
