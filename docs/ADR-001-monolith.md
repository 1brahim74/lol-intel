# ADR-001: Keep the crawler as a monolith

- **Status:** Accepted
- **Date:** 2026-09-09

## Context

The crawler is a single bounded process that seeds players, discovers match IDs,
fetches match data, parses timelines, and writes PostgreSQL rows. Corpus B adds a
second endpoint and more tables, but not an independently deployable product.

## Decision

Keep the crawler as one Python process with protocol-based storage and client
boundaries. Run it as one Compose service and keep parsing pure and independently
testable.

## Consequences

- Deployment and restart behavior remain simple for the unattended week-long run.
- A failure cannot be isolated to one stage, so status transitions and checkpoints
  must remain explicit.
- Protocols and pure parsers preserve testability without paying for service
  orchestration, queues, or network serialization.
- Split services can be reconsidered when ingestion and serving have independent
  scaling or availability requirements.
