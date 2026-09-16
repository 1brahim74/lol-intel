# Sprint 3 — "First thing a stranger can use"

**Scope-boxed, not time-boxed.** Derived from `LoL_Laning_Intelligence_Plan_v4.md` — Phase 3.

> **Sprint goal (one sentence):**
> Someone who has never heard of this project types a Riot ID and gets a real result, with no
> question asked back.

---

## 0. Why this is Sprint 3, and why nothing else is

**Build now; do not DEPLOY until Sprint 2's exit gate is met.** Development of everything below is
offline work — written and tested locally against fakes, on a branch, touching nothing on the
droplet — so it runs in parallel with Sprint 2's 7-day unattended run (second run started
2026-09-14 02:56 UTC, ends ~2026-09-21 03:00 UTC).

What must wait is putting any of it **on the droplet**. Sprint 3 adds a second process sharing the
crawler's rate-limit budget and database; running it there mid-test would contaminate the result,
and a failure could not be attributed to either side. `SPRINT_2_PLAN.md` §8's gate — a full week
unattended, Corpus B accumulating, disk measured, ingest rates written down, a real
requeue-and-succeed observed in logs — must pass before any Sprint 3 deploy. If the week surfaces
another crawler bug, the crawler gets fixed and the clock restarts; Sprint 3 development carries on.

**The crawler keeps running the entire time this sprint happens.** Nothing here pauses it, slows
it deliberately, or touches its containers except to leave headroom for the new traffic this
sprint adds (§3 below is exactly about that headroom).

**Why Deep History first, not the laning report itself.** The laning report (Phase 6) needs
patch-matched baselines that only exist once Corpus A/B have enough volume per band — that data
accumulates on its own schedule, and no amount of frontend work makes it arrive faster. Deep
History needs none of that: it's a viewer's *own* match history, not a comparison against a
baseline. It is the cheapest genuinely useful thing that can ship before the baselines are ready,
and shipping something real early is what turns "a crawler running on a droplet" into a product
someone else can react to.

---

## 1. In scope

| Plan ID | Task | Why it belongs in Sprint 3 |
|---|---|---|
| P3-1 | On-demand lookup: Riot ID → puuid → matches → summaries | The one thing Deep History actually needs |
| P3-1b | Region resolution without asking the user | `match-v5` isn't global; the viewer never sees this |
| P3-2 | Background job scaffold (`job` table, worker, progress poll) | 1,000 matches ≈ 20 minutes; can't be request/response |
| P3-3 | Tilt curve + champion/role/hour splits | The actual content of the first page |
| P3-4 | Next.js shell (shadcn/ui, dark theme) | Zero custom design work — ship, don't decorate |
| P3-5 | Deep History page | Riot ID in, progress bar, tilt curve out |

## 2. Explicitly out of scope — do not start these

- ❌ The laning report, or anything patch-baseline-shaped — Phase 6, needs Corpus A/B volume
  this sprint does not wait for
- ❌ Any detector D1–D10 — still Phase 6, still no baseline to fire against
- ❌ Real deployment (a domain, TLS, a real host for the frontend) — Phase 4, "the reordering
  that matters most" per the master plan; Sprint 3 can run against `localhost`/a dev deploy
- ❌ Rank/region dropdowns, a match-ID input field, or any free-text box — §10's rule is absolute:
  **the user types exactly two things ever**, a Riot ID and a champion name
- ❌ Touching the crawler's ingest logic, or writing to `match`/`lane_matchup` at all — this
  sprint's data is a genuinely separate table (`viewer_match`, §3.4), not `is_corpus = FALSE`
  rows in the corpus schema. `lane_matchup` can't represent it correctly anyway: it's TOP/MID
  only by construction, and a viewer plays any role. Reading corpus tables (to check whether a
  match a viewer played happens to already be corpus data) is fine; writing to them is not.

> **The tempting mistake this sprint is polishing the frontend before the region-resolution
> algorithm is right.** A pretty page that 404s for half of Riot's regions is worse than an ugly
> one that works everywhere — P3-1b is unglamorous and is also the one piece of this sprint that
> silently breaks a user's very first attempt if it's wrong. Get it right before P3-4/P3-5.

---

## 3. Decisions to make before any code

### 3.0 ⚠️ Tech stack for the on-demand service — decided here, not left to guess

The master plan names **Next.js** for the frontend shell (P3-4) and says nothing else about what
powers P3-1/P3-1b/P3-2/P3-3. Left unstated, the natural-looking read — "it's all one Next.js
app" — is the wrong one: it would mean re-implementing the Riot client, the dual-window rate
limiter, and the whole 429/403/404/5xx status policy from scratch in TypeScript, none of it
sharing the Redis counters the crawler already reconciles against, none of it benefiting from the
two rounds of review that got the Python version right (`SPRINT_2_PLAN.md` §9 — read it before
assuming a second implementation of the same policy is a quick job).

**Decision: the on-demand service is Python, in this same `lol_intel` package, reusing
`RiotClient`/`CorpusRegion`/`Settings`/the Redis-backed `DualWindowLimiter` exactly as the crawler
does.** Expose it over HTTP with **FastAPI** (async-friendly, pairs naturally with the
background-job pattern in S3-C, and needs no new dependency-injection idiom beyond what this
codebase already uses — a `RiotClient` and a store are passed in, same as `ingest_match()` takes
them). **Next.js talks to this API over HTTP and does no Riot API calls of its own.** If this
decision is ever revisited, revisit it explicitly and update this section — don't let an
implementer silently pick differently per task.

**Follow the codebase's existing conventions, not new ones.** Every module in `src/lol_intel/`
follows the same shape: a `Protocol` for storage/client boundaries, a pure function separated from
I/O wherever parsing is involved (`build_rows()`, `parse_timeline()`), an in-memory test double
faithful to the real store's constraints (`InMemoryMatchStore`, `InMemoryQueueStore`), and an
offline pytest suite that touches no network, database, or clock (`FakeClock`, scripted
transports). `psycopg`/`redis` imports stay lazy, inside functions, never at module scope — this
is what keeps the whole suite runnable on a machine without either installed (see
`lol-intel-local-dev-setup` in project memory). New Phase 3 code should look like it was written
by the same person who wrote `worker.py`, not like a different project that happens to share a
repo.

**New schema goes in a new migration file.** `migrations/versions/0001_initial_schema.py` is
already applied on the live droplet — **never edit it**. Any new table (§3.4 below) is
`migrations/versions/0002_....py`, generated the same way 0001 was, additive only.

### 3.1 ⚠️ This sprint adds a second, competing consumer of the same rate-limit budget

The crawler already runs at 80% of Riot's true ceiling specifically so a *future* on-demand
consumer wouldn't starve behind it (S1-D's whole justification, written in Sprint 1 before this
sprint existed). That future is now. Concretely:

- The crawler's `DualWindowLimiter` counters live in Redis, keyed `rl:{region}:{method}`. **The
  on-demand service must share the same Redis counters**, not run its own — two independent
  limiters each thinking they have the full ceiling would together blow past Riot's real limit.
- **The concrete v1 mechanism, not an open question:** construct the on-demand service's own
  `DualWindowLimiter` against the *same* `RedisWindowStore` (same `REDIS_URL`), but built from
  `settings.rate_short_requests`/`settings.rate_long_requests` **directly — not** the
  crawler's `crawler_short_limit`/`crawler_long_limit` (which are already the 80%-derived
  ceiling). The crawler self-limits to 80%, on-demand traffic self-limits to 100%, and because
  both reconcile against the *same* shared counters, the crawler backs off automatically the
  moment combined usage climbs — no separate priority queue needs to exist for a first version.
  If measurement later shows the crawler starving anyway, that is the moment to build a real
  priority mechanism, not before.
- At 100% combined utilization the crawler starves silently (a slow site, not an error) — this is
  exactly the failure mode S1-D's headroom exists to prevent. If a viewer request is visibly slow
  under crawler load, that is the signal to revisit the 80% split, not to raise it blindly.

### 3.2 Where does this service run, relative to the crawler?

The crawler is a single long-running Python process, deliberately (`ADR-001`). Phase 3 needs an
HTTP-facing service (the on-demand lookup + job worker, per §3.0) and a frontend. **Recommendation:**
a second process, same droplet, same Postgres/Redis — not a rewrite of the crawler into a
web framework, and not a separate host (that's Phase 4's job, and doing it now is exactly the
"reordering" the master plan warns against doing early). Confirm the droplet has the memory
headroom for a second process before assuming this; check `free -h` on the box, not on paper.

### 3.3 Region resolution, precisely (P3-1b)

```
1. Tagline hint: #EUW/#NA1/#KR/etc. -> try that route first (cheap, right most of the time)
2. Probe on miss: try remaining routes with by-puuid/ids?count=1, first non-empty wins
   (worst case 4 calls, once, ever, per puuid)
3. Cache puuid -> route for 30 days, alongside the puuid itself
```

**The tagline is a hint, never a source of truth** — a `#EUW` tag on a KR account happens (people
don't update tags) and must still resolve correctly. The probe is the real mechanism; the hint
only saves a round trip when it happens to be right. Do not skip the probe on a tagline match
without also verifying the account actually has data on that route.

**"No ranked games found" is not an error.** A player with zero ranked games on any route is a
valid, expected outcome — say so plainly rather than surfacing a 404 or a generic failure (§10).

### 3.4 Caching keys and the on-demand table's actual schema

Per §10's steady-state count (5 calls warm, up to 8 cold):

| What | Cache key | TTL | Why |
|---|---|---|---|
| Riot ID → puuid | Riot ID | 30 days | Names change rarely; this is `account-v1`'s own guidance |
| puuid → regional route | puuid | 30 days | Resolved once per §3.3, alongside the puuid |
| puuid → recent match ids | puuid | 5 minutes | A viewer might have a game finish mid-session |
| match summary (any match, any viewer) | `match_id` **globally**, not per-viewer | forever | A completed match never changes, and two visitors may have played the same game — caching per-user duplicates a call that was already paid for |

**Negative results need caching too (added 2026-09-16, from live traffic).** An account with no
ranked games resolves no route, so nothing was cached and every repeat lookup re-probed every route:
4 ranked probes plus 4 any-queue probes, 8 Riot calls, on a public endpoint with no auth or rate
limit in front of it. Cache the "no ranked route" answer for **1 hour** (not 30 days — the player
may rank tomorrow), distinguishing "has other-queue games" from "no games at all" so the page can
say which.

**The global match-summary cache is the one correctness trap here.** It must **not** write
`is_corpus = TRUE` and must **not** land in `lane_matchup` — that table and that flag belong to
the crawler's corpus exclusively (worker.py's module docstring: *"The crawler is the only write
path allowed to set this TRUE"*). A **separate table**, in a new migration (§3.0), not a
conditional write path into the corpus tables — retrofitting that separation after rows exist in
the wrong table is a migration, not a config change.

**Concrete schema, so this isn't left to invent per-task** — one row per (match, viewer),
deliberately *not* restricted to TOP/MID (a viewer plays any role, unlike the corpus):

```sql
CREATE TABLE viewer_match (
    match_id        TEXT        NOT NULL,
    puuid           TEXT        NOT NULL,
    platform        TEXT        NOT NULL,
    champion_id     INT         NOT NULL,
    role            TEXT,                    -- Riot's teamPosition, unvalidated -- any role
    win             BOOLEAN     NOT NULL,
    game_start      TIMESTAMPTZ NOT NULL,     -- session-boundary input for S3-D's tilt curve
    game_duration_s INT         NOT NULL,
    fetched_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (match_id, puuid)
);
CREATE INDEX idx_viewer_match_puuid ON viewer_match (puuid, game_start);
```

`ON CONFLICT (match_id, puuid) DO NOTHING` on insert, same restart-safety pattern every other
insert in this codebase uses — a second lookup of an already-cached match must add zero rows,
not error.

---

## 4. Task board, in dependency order

### S3-A · P3-1b · Region resolution

**Depends on:** nothing (besides account-v1 access, already have a Riot key).

Pure resolution logic first, testable offline against scripted responses — same shape as every
other Riot-facing module in this codebase (`RiotClient` injected, no real network in tests).
Implement exactly the 3-step algorithm in §3.3. Cache the result per §3.4.

**Acceptance:** a fixture-driven test proves a wrong tagline hint still resolves correctly via
the probe (construct a case where the hint route returns empty and a different route doesn't).

---

### S3-B · P3-1 · On-demand lookup

**Depends on:** S3-A.

`account-v1/by-riot-id` → puuid → (S3-A for region) → `by-puuid/ids` → match summaries. Reuses
the *parsing* logic already proven in Corpus A (`build_rows()`'s shape) but writes only to
`viewer_match` (§3.4) — never `match`/`lane_matchup`, and never sets `is_corpus` on anything,
because nothing this task writes touches a row that column exists on.

**Acceptance:** a lookup for a puuid with zero ranked games returns a clean "no ranked games
found" result, not an exception and not a 404. A second lookup for a puuid already cached costs
zero Riot API calls (assert this against a transport call-counter, the same pattern
`tests/test_discovery.py` already uses).

---

### S3-C · P3-2 · Background job scaffold

**Depends on:** S3-B.

The `job` table already exists (migration 0001: `job_id`, `puuid`, `status`, `total`,
`completed`, `created_at`, `status DEFAULT 'QUEUED'`) — this task is the worker and the polling
endpoint, not a schema change. **Status vocabulary, explicit rather than invented per-task**,
matching this project's existing pattern of naming every state rather than leaving one implicit:
`QUEUED` → `RUNNING` → `DONE`, or `RUNNING` → `FAILED` on an unrecoverable error partway through
(a viewer sees "something went wrong, try again" — not a stuck progress bar). Cap the on-demand
pull at 100–200 games by default; a full-history pull is an explicit opt-in, not the default
path, because 1,000 matches ≈ 1,010 calls ≈ 20 minutes and no request should block on that.

**Acceptance:** a job started, polled, and completed end-to-end against a fixture-driven fake
client; progress reported (`completed`/`total`) actually advances rather than jumping straight
from 0 to done.

---

### S3-D · P3-3 · Tilt curve and splits

**Depends on:** S3-B (needs real match rows to compute over).

- **Tilt curve:** win rate by game-index-within-session, where a session is games under 45
  minutes apart. Pure computation over already-fetched match rows — no new Riot calls.
- **Splits:** win rate by champion, role, and hour of day.

**Acceptance:** a session boundary at exactly 45 minutes is tested on both sides (44:59 same
session, 45:01 new session) — an off-by-one here silently merges or splits sessions wrong for
every user, forever, and nobody would notice from the numbers alone.

---

### S3-E · P3-4 · Next.js shell

**Depends on:** nothing (can start in parallel with S3-A–D).

shadcn/ui, dark theme, zero custom design work — the component library **is** the design per the
master plan's explicit instruction. Resist the urge to theme this; that is Phase 3 scope creep
into work nobody asked for yet.

---

### S3-F · P3-5 · Deep History page

**Depends on:** S3-B, S3-C, S3-D, S3-E.

Riot ID in (one text field, per §10 — no rank dropdown, no region picker, no match-ID field),
progress bar while S3-C's job runs, tilt curve and champion table out. Three honesty banners are
mandatory, not polish (§10):

1. **Cross-region baseline disclosure** — not yet load-bearing this sprint (Deep History has no
   baseline), but the banner *component* should exist now since Phase 6 needs it immediately.
2. **TOP/MID only** — disable other role rows with a tooltip explaining why, never error.
3. **Which band baseline is in use** — same note as (1): build the component, most of its content
   arrives in Phase 6.

**Acceptance:** "you can send the URL to someone who doesn't know what you're building and they
get a result without asking you a question" (the plan's own exit line, verbatim). Test this
literally — hand the URL to someone who has not seen this conversation and watch what they do.

---

## 5. Critical path

```
S3-A (region resolution) ──> S3-B (lookup) ──┬──> S3-C (job scaffold) ──┐
                                              └──> S3-D (tilt curve)     ├──> S3-F (the page)
S3-E (Next.js shell)     ── independent, parallel ──────────────────────┘
```

---

## 6. Sprint exit gate

- [ ] A Riot ID with zero prior lookups, from any region, returns a real result within S3-C's job
      time budget
- [ ] A repeat lookup costs zero additional Riot API calls for anything cached
- [ ] The crawler's ingest rate (per `scripts/ingest_rate.py`, already built in Sprint 2) has not
      measurably dropped since this sprint's traffic started sharing the rate-limit budget
- [ ] No corpus table (`match`, `lane_matchup`, `timeline_frame`, `item_event`, `lane_event`) has
      gained a single `is_corpus = FALSE` row or any row from this sprint's write path
- [ ] A stranger, handed only the URL, gets a result without asking a question

---

## 7. Sprint risks

| Risk | Why it bites here | Mitigation |
|---|---|---|
| **On-demand traffic starves the crawler** | Same shared rate-limit bucket, now two consumers | §3.1 — on-demand self-limits to 100%, crawler stays at 80% against the same reconciled counters; measure with `ingest_rate.py` before/after regardless |
| **A viewer's summary lookup pollutes the corpus** | The crawler's `is_corpus` guarantee only holds if nothing else ever sets it TRUE | Separate `viewer_match` table from the start (§3.4), not a conditional write path |
| **Region resolution wrong on a stale tagline** | Users don't update `#EUW` after transferring servers | The probe is the real mechanism (§3.3); the tagline only orders which route to try first |
| **A 20-minute full-history pull blocks a request** | 1,000 matches ≈ 1,010 Riot calls | S3-C's job scaffold exists specifically so this is never synchronous |
| **Frontend work starts before region resolution is solid** | A pretty page that 404s for half of Riot's regions is worse than an ugly one that works | Build S3-A/B first; §2's explicit warning |

---

## 8. Sprint 3 Definition of Done

> A stranger can visit the site, type only a Riot ID, and get a real Deep History result —
> tilt curve, champion/role/hour splits — regardless of their region, with the three mandatory
> honesty banners in place, without the crawler's own ingest rate measurably degrading, and
> without a single row from this sprint's write path ever entering a corpus table.

When that is true: **Phase 4 (Deploy)** is next per the master plan — "the reordering that
matters most." Keep the crawler running the entire time; it still does not stop until the whole
v1 product is done.
