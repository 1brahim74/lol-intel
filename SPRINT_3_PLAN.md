# Sprint 3 — "First thing a stranger can use"

**Scope-boxed, not time-boxed.** Derived from `LoL_Laning_Intelligence_Plan_v4.md` — Phase 3.

> **Sprint goal (one sentence):**
> Someone who has never heard of this project types a Riot ID and gets a real result, with no
> question asked back.

---

## 0. Why this is Sprint 3, and why nothing else is

**Do not start this until Sprint 2's exit gate is met.** `SPRINT_2_PLAN.md` §8 is explicit: the
crawler runs a full week unattended, Corpus B is accumulating, disk is measured and safe, ingest
rates are written down, and a real requeue-and-succeed has been observed in logs — not just that
the code compiles. As of this writing every item on that gate is still open except the code
existing. Check `SPRINT_2_PLAN.md` §6 before doing anything below.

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
- ❌ Touching the crawler's ingest logic — this sprint is a second, independent write path
  (`is_corpus = FALSE`) that must not interact with the crawler's own tables except by reading
  `match`/`lane_matchup` rows the crawler already wrote

> **The tempting mistake this sprint is polishing the frontend before the region-resolution
> algorithm is right.** A pretty page that 404s for half of Riot's regions is worse than an ugly
> one that works everywhere — P3-1b is unglamorous and is also the one piece of this sprint that
> silently breaks a user's very first attempt if it's wrong. Get it right before P3-4/P3-5.

---

## 3. Decisions to make before any code

### 3.1 ⚠️ This sprint adds a second, competing consumer of the same rate-limit budget

The crawler already runs at 80% of Riot's true ceiling specifically so a *future* on-demand
consumer wouldn't starve behind it (S1-D's whole justification, written in Sprint 1 before this
sprint existed). That future is now. Concretely:

- The crawler's `DualWindowLimiter` counters live in Redis, keyed `rl:{region}:{method}`. **The
  on-demand service must share the same Redis counters**, not run its own — two independent
  limiters each thinking they have the full ceiling would together blow past Riot's real limit.
- At 100% combined utilization the crawler starves silently (a slow site, not an error) — this is
  exactly the failure mode S1-D's headroom exists to prevent. If a viewer request is visibly slow
  under crawler load, that is the signal to revisit the 80% split, not to raise it blindly.
- **Recommendation:** give on-demand requests *priority* over the crawler's own queue claims where
  the two contend for the same regional bucket — a viewer is waiting in real time; the crawler is
  not. This needs its own small design (a priority queue in front of the shared limiter, or simply
  metering on-demand traffic at cost and letting the crawler back off when its own reconciled
  count is high) before P3-1 ships, not after a user notices a hang.

### 3.2 Where does this service run, relative to the crawler?

The crawler is a single long-running Python process, deliberately (`ADR-001`). Phase 3 needs an
HTTP-facing service (the on-demand lookup + job worker) and a frontend. **Recommendation:** a
second process, same droplet, same Postgres/Redis — not a rewrite of the crawler into a
web framework, and not a separate host (that's Phase 4's job, and doing it now is exactly the
"reordering" the master plan warns against doing early). Confirm the droplet has the memory
headroom for a second process before assuming this; check `free -h` on the box, not on paper.

### 3.3 Caching keys, exactly, because getting this wrong means paying for the same Riot call twice

Per §10's steady-state count (5 calls warm, up to 8 cold):

| What | Cache key | TTL | Why |
|---|---|---|---|
| Riot ID → puuid | Riot ID | 30 days | Names change rarely; this is `account-v1`'s own guidance |
| puuid → regional route | puuid | 30 days | Resolved once per §3.4 below, alongside the puuid |
| puuid → recent match ids | puuid | 5 minutes | A viewer might have a game finish mid-session |
| match summary (any match, any viewer) | `match_id` **globally**, not per-viewer | forever | A completed match never changes, and two visitors may have played the same game — caching per-user duplicates a call that was already paid for |

**The global match-summary cache is the one correctness trap here.** It must **not** write
`is_corpus = TRUE` and must **not** land in `lane_matchup` — that table and that flag belong to
the crawler's corpus exclusively (worker.py's module docstring: *"The crawler is the only write
path allowed to set this TRUE"*). Design a **separate table** for on-demand match caching from
the start, not a conditional write path into the corpus tables — retrofitting that separation
after rows exist in the wrong table is a migration, not a config change.

### 3.4 Region resolution, precisely (P3-1b)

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

---

## 4. Task board, in dependency order

### S3-A · P3-1b · Region resolution

**Depends on:** nothing (besides account-v1 access, already have a Riot key).

Pure resolution logic first, testable offline against scripted responses — same shape as every
other Riot-facing module in this codebase (`RiotClient` injected, no real network in tests).
Implement exactly the 3-step algorithm in §3.4. Cache the result per §3.3.

**Acceptance:** a fixture-driven test proves a wrong tagline hint still resolves correctly via
the probe (construct a case where the hint route returns empty and a different route doesn't).

---

### S3-B · P3-1 · On-demand lookup

**Depends on:** S3-A.

`account-v1/by-riot-id` → puuid → (S3-A for region) → `by-puuid/ids` → match summaries. Reuses
the *parsing* logic already proven in Corpus A (`build_rows()`'s shape) but writes to a
**separate on-demand table**, never `match`/`lane_matchup`, per §3.3. Every row this path writes
sets `is_corpus = FALSE` if it touches the corpus schema at all — but the recommended design
avoids touching it entirely.

**Acceptance:** a lookup for a puuid with zero ranked games returns a clean "no ranked games
found" result, not an exception and not a 404. A second lookup for a puuid already cached costs
zero Riot API calls (assert this against a transport call-counter, the same pattern
`tests/test_discovery.py` already uses).

---

### S3-C · P3-2 · Background job scaffold

**Depends on:** S3-B.

The `job` table already exists (migration 0001: `job_id`, `puuid`, `status`, `total`,
`completed`, `created_at`) — this task is the worker and the polling endpoint, not a schema
change. Cap the on-demand pull at 100–200 games by default; a full-history pull is an explicit
opt-in, not the default path, because 1,000 matches ≈ 1,010 calls ≈ 20 minutes and no request
should block on that.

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
| **On-demand traffic starves the crawler** | Same shared rate-limit bucket, now two consumers | §3.1 — priority for viewer requests, measured against `ingest_rate.py` before/after |
| **A viewer's summary lookup pollutes the corpus** | The crawler's `is_corpus` guarantee only holds if nothing else ever sets it TRUE | Separate table from the start (§3.3), not a conditional write path |
| **Region resolution wrong on a stale tagline** | Users don't update `#EUW` after transferring servers | The probe is the real mechanism (§3.4); the tagline only orders which route to try first |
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
