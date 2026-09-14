# Sprint 2 — "Self-sufficient"

**Scope-boxed, not time-boxed.** Derived from `LoL_Laning_Intelligence_Plan_v4.md` — Phase 2.

> **Sprint goal (one sentence):**
> You stop babysitting the crawler, and it keeps filling both corpora while you build everything else.

---

## 0. Why this is Sprint 2, and why nothing else is

Sprint 1 proved the pipe exists. It did **not** prove the pipe can be left alone. Those are
different claims, and the gap between them is this sprint.

Three things are true right now that were not true yesterday, and each one sets up a task here:

1. **The crawler runs on a droplet, not a desktop.** Nobody is watching its stdout. A failure
   that prints a traceback and keeps going is invisible; a failure that silently stops ingesting
   one band is worse.
2. **`FAILED` is a terminal state.** `crawl_queue.attempts` increments on every `mark()`, but
   nothing ever moves a `FAILED` row back to `PENDING`. A transient 5xx during a Riot incident
   permanently discards that match. Today that is a slow leak; over a week it is a real hole.
3. **Three real timelines are sitting in `tests/fixtures/`.** They were captured in Sprint 1
   specifically so the parser could not define its own test. That debt comes due now.

**Sprint 2 contains no user-facing anything.** Still no frontend, no API, no metric. The
deliverable is a crawler that survives a week alone, plus a second corpus accumulating behind it.

---

## 1. In scope

| Plan ID | Task | Why it belongs in Sprint 2 |
|---|---|---|
| P2-1 | `FAILED` requeue with attempt cap, structured JSON logs, checkpointing | Unattended means failures must self-heal or be legible |
| P2-2 | Ingest-rate query: matches/day **per band**, and the ratio between bands | The rate limiter still fails silently; this is how you find out |
| P2-3 | Corpus B: timeline parser (pure) + worker (I/O) | The detectors are the product, and every one needs timelines |
| P2-4 | ADR-001 monolith · ADR-002 denormalised `lane_matchup` | Written while the reasoning is fresh, not reconstructed later |

## 2. Explicitly out of scope — do not start these

- ❌ Any frontend, page, or component — Phase 3
- ❌ Any detector D1–D10 — Phase 6. **Corpus B collects the inputs; it computes none of them.**
- ❌ Any aggregate or materialised view — Phase 5
- ❌ On-demand viewer lookups (`is_corpus = FALSE` write path) — Phase 3
- ❌ The §6.0 "V2" lane-departure heuristic — explicitly deferred by the plan itself

> **The tempting mistake this sprint is writing a detector.** You will have `current_gold` at
> every minute and every `CHAMPION_KILL` with a victim, and D1 ("died with unspent gold") will
> look like a twenty-line function. It is — and it is still Phase 6, because a detector written
> before its baselines exist has no threshold to fire against, only a guess. Collect now.

---

## 3. Four decisions to make before any code

These are the Sprint 2 equivalent of Phase 0's frozen decisions. Each is expensive to reverse
because **timelines are never persisted raw** — getting one wrong means re-fetching every
timeline you already parsed, at one request each.

### 3.1 ⚠️ Disk is the binding constraint, and it is tighter than it looks

Measured on the droplet, 2026-09-09:

```
/dev/vda1   8.7G total   5.5G free
Corpus A:   14 MB across 1,955 matches   -> ~7.2 KB/match
```

Corpus B is heavier than Corpus A by an order of magnitude. Rough per-match estimate for a
~28-minute game, storing **four laners only**:

| Table | Rows/match | Est. size |
|---|---|---|
| `timeline_frame` | 4 laners × ~29 frames = ~116 | ~9 KB |
| `item_event` | ~48 | ~2 KB |
| `lane_event` | ~150–250 | ~20 KB |
| | **+ indexes ~40%** | **~45 KB/match** |

At 5.5 GB free that is **~120,000 matches**, and at Corpus B's throughput (see §3.2) the disk
fills in **roughly four days** — before the one-week exit gate can even complete.

**This must be resolved before S2-D writes a single row.** Options, cheapest first:

1. **Store frames and events for the four laners only** (recommended, and assumed throughout
   this plan). Nothing in D1–D10 references a jungler, bot or support. Cuts ~60%.
2. **Do not store `lane_event.payload` JSONB except where a detector needs it.** `CHAMPION_KILL`
   carries `victimDamageDealt`/`victimDamageReceived` arrays that are enormous and that no
   detector reads. Typed columns only, payload trimmed to a whitelist. This is the single
   largest lever after (1).
3. **Resize the droplet or attach a volume.** Costs money; decide with the numbers from S2-D's
   acceptance query, not before.
4. **Sample Corpus B** rather than 100% coverage. Last resort — it weakens every timing
   baseline in §6.1 and the sample maths in §5.2 assume full coverage.

> Do (1) and (2) unconditionally. Measure. Then decide about (3) and (4) with real numbers.

**UPDATE 2026-09-10 — re-measured at volume: ~92 KB/match.** (The first reading of 112 KB came
from only 64 matches, where fixed table and index overhead had not amortised. 92 KB is the
figure to use; it is measured over **5,460** Corpus B matches.) Still roughly **2× the 45 KB
estimated here**, so the estimate was optimistic, just not as badly as the first reading
suggested.

**`lane_event` is where it all goes, exactly as §3.1's mitigation (2) predicted:**

| Table | Size | Share of Corpus B |
|---|---|---|
| `lane_event` | 356 MB | **73%** |
| `timeline_frame` | 82 MB | 17% |
| `item_event` | 51 MB | 10% |

If Corpus B ever needs to get cheaper, `lane_event` is the only table worth touching, and
trimming its `payload` JSONB is the lever. Not needed at current disk headroom — noted so the
next person does not have to re-derive it.

Whole-database cost is **~16 KB/match all-in** (598 MB across 37,167 matches), Corpus B included;
the per-Corpus-B figure is higher because only a fraction of matches have been backfilled so far.

The reason it no longer threatens the sprint is that the droplet was resized (512 MB / 8.7 GB →
**4 GB / 80 GB**) after a separate incident, so free disk went 5.4 GB → **74 GB**:

| | Old droplet | Now |
|---|---|---|
| Free disk | 5.4 GB | 74 GB |
| Capacity at 112 KB/match | ~48,000 matches | **~660,000 matches** |
| Runway at ~20 matches/min | **~1.7 days** | **~23 days** |

So option (3) was effectively taken, for unrelated reasons, and it resolved this. Note what the
measured number would have meant otherwise: **1.7 days, not the 4 estimated here** — the disk
would have filled less than halfway into the week-long gate. Options (1) and (2) remain worth
keeping regardless; they are why the figure is 112 KB and not several times that.

### 3.2 Corpus B halves match throughput — accept it explicitly

Corpus A is one request per match. A timeline is a second request. There is no batching and no
way around it.

| | Requests/match | At the 80 req/120s ceiling |
|---|---|---|
| Corpus A only (today) | 1 | ~40 matches/min |
| A + B, full coverage | 2 | **~20 matches/min** |

The queue already anticipates this: `crawl_queue.corpus` is `CHAR(1) DEFAULT 'A'`, and
`idx_queue_pending` includes it. Corpus B is not a new queue — it is `'B'` rows in the existing
one, claimed by a second worker.

**Recommendation: full coverage, accept 20/min.** A matchup with summary rows but no timeline
cannot produce a laning report at all, and the laning report is the product. Half the matches
with complete data beats all the matches with half the data.

### 3.3 Which participants get stored — decide once, or re-fetch

`timeline_frame`'s primary key is `(match_id, participant_id, minute)`; nothing in the schema
restricts it to laners. Storing all ten is 2.5× the rows for data no detector reads.

**Recommendation: the four laners only** (the same TOP/MIDDLE × both teams that
`lane_matchup` already holds). D8 compares a laner against their opposite laner — both are in
the four. If a future phase genuinely needs jungler frames, that is a re-fetch, and it should be
priced as one rather than pre-paid now.

### 3.4 `minions_killed` must mean the same thing it means in Corpus A

Corpus A writes `lane_matchup.cs = totalMinionsKilled + neutralMinionsKilled`. The timeline's
participant frames expose `minionsKilled` and `jungleMinionsKilled` separately.

**`timeline_frame.minions_killed` must be the sum**, or CS@10 computed from the timeline will
silently disagree with `lane_matchup.cs` for anyone who touched a jungle camp — a discrepancy
that would surface at Phase 5 as an unexplainable baseline drift.

---

## 4. Task board, in dependency order

### S2-A · P2-1 · Make failure self-healing and legible

**Blocks:** the week-long run. **Depends on:** nothing.

Three pieces, none large:

- **`FAILED` requeue with an attempt cap.** Add a status transition returning `FAILED` rows to
  `PENDING` while `attempts < MAX_ATTEMPTS` (3 is reasonable), and a terminal `DEAD` status
  beyond it. `attempts` already increments in `MARK_STATUS`; nothing reads it yet.
  **A 404 must never requeue** — `RiotNotFound` means the match is past retention and will never
  exist. Today both a 404 and an exhausted 5xx land on the same `FAILED`; they need separating,
  or the requeue path will spend the whole budget retrying matches that are gone.
- **Structured JSON logs.** `structlog==24.4.0` is already in `requirements.txt` and unused; the
  crawler prints. Keep the same events (`batch:`, `topped up`, `cycle`, the `[riot]` 429 line) —
  this is a format change, not a content change, so a week of logs is greppable by field.
- **Checkpointing.** Largely done: SIGTERM/SIGINT already finish the cycle before stopping. What
  is missing is recording *where* a cycle stopped, so a restart does not redo the seed pass it
  had just completed.

**Acceptance:**

```sql
-- A row that failed transiently comes back; a 404 does not.
SELECT status, count(*), max(attempts) FROM crawl_queue GROUP BY status;
-- expect: DEAD rows exist only where attempts >= 3, and no row sits at attempts > 3
```

Plus a unit test, offline, that a `RiotUnavailable` requeues and a `RiotNotFound` does not.

**Status: ✅ complete, merged to `master`** — [`crawler/worker.py`](src/lol_intel/crawler/worker.py)
(`requeue_failed()`, `MAX_ATTEMPTS`), wired into the crawler's cycle in
[`crawler/__main__.py`](src/lol_intel/crawler/__main__.py) as the very first step, before seeding.
Checkpointing was already mostly there from Sprint 1 (SIGTERM/SIGINT finish the cycle before
stopping); the "resume the seed pass" half of it was **not** built — see §9 below, it's real
scope this plan under-specified. Structured JSON logs (`structlog`) were **not** built either —
the crawler still `print()`s. Neither is a correctness gap, both are still open work.

**The 404-vs-5xx distinction turned out to need five statuses, not two.** Building this surfaced
that `FAILED` was doing service for four unrelated conditions at once (404, our-own-bad-request,
a malformed per-match field, and a config-level "platform not crawled" case) alongside the one
genuinely transient case. All five got split out — see §9.1, the first bug this sprint actually
caught.

---

### S2-B · P2-2 · Watch the ingest rate, per band

**Depends on:** nothing. Do it early — it is the instrument for everything after.

A query, checked into `scripts/`, reporting matches/day **per `platform × band`** and the ratio
between bands. The plan's threshold: dramatically below ~5k/day/band means the rate limiter is
wrong, and one band lagging the others means the seeder is.

> `match.ingested_at` already exists and is indexed (`idx_match_ingested`). This is a query, not
> a schema change.

**Acceptance:** the query runs against the live droplet and its numbers are written down
somewhere. A rate nobody looked at is a rate nobody fixed.

**Status: ✅ complete — run against the live droplet 2026-09-10, numbers below.**
[`scripts/ingest_rate.py`](scripts/ingest_rate.py).

**Running it for the first time found two defects, both of the "never actually executed" kind:**
1. It passed `DATABASE_URL` straight to `psycopg.connect()`, which rejects the
   `postgresql+psycopg://` dialect form Alembic requires — it died with
   `missing "=" after "postgresql+psycopg://..."` on the very first invocation. Now imports
   `normalise_dsn` from `db/stores.py`, where that exact trap was already solved and documented.
   Second place it has bitten.
2. It could not be executed **anywhere** on the droplet: the Dockerfile never copied `scripts/`
   into the image, and the host has no psycopg. A deliverable whose acceptance criterion is
   literally "run it and write the numbers down" was not runnable. `Dockerfile` now copies
   `scripts/`.

**Measured, 1-day window, 2026-09-10 01:15 UTC:**

```
lookback_days=1
platform band matches matches_per_day ratio_to_fastest ratio_to_low
euw1     LOW  6762   6762.00         0.882            1.000
euw1     MID  5065   5065.00         0.661            0.749
euw1     HIGH 7666   7666.00         1.000            1.134
kr       LOW  5895   5895.00         0.821            1.000
kr       MID  4678   4678.00         0.652            0.794
kr       HIGH 7180   7180.00         1.000            1.218
```

**Reading it against the plan's own thresholds:**
- *"Dramatically below ~5k/day/band means the rate limiter is wrong."* All six slices sit at or
  above ~4.7k, total **37,246/day**. The limiter is not the problem.
- *"One band lagging the others badly means the seeder is."* `MID` is the slowest on both
  platforms, and consistently so (0.661 euw1, 0.652 kr) — a systematic pattern, not noise.
  Plausibly just population and games-per-player: Master+ players play far more games each,
  Gold/Platinum is a much larger population, and Emerald/Diamond is squeezed between the two.
  **Not starved, so not acting on it** — but re-check after a quiet day, and if MID stays near
  0.65 with volume still above 5k/day, it needs no fix.

> ⚠️ **These numbers are contaminated and should be re-measured on a quiet day.** The 24 hours
> they cover included a 2-hour rate-limiter stall, an OOM outage, a droplet resize and reboot,
> roughly six redeploys, and a stretch where the seeder discovered nothing at all
> (`PENDING_BY_SLICE`, §9.10). Steady-state numbers will be higher and the band ratios cleaner.
> The criterion "numbers written down" is met; "numbers you'd base a decision on" is not yet.

---

### S2-C · P2-3a · The timeline parser — pure, offline, fixture-driven

**Depends on:** §3 decisions. **Blocks:** S2-D.

Same shape as Sprint 1's `build_rows()`: a pure function from a parsed timeline JSON to rows,
with no client, no store, no clock. Every rule below is testable against the three committed
fixtures alone.

**The fixtures already expose six traps. Each one is a test.**

1. **The final frame collides with the previous minute bucket.** Verified in *all three*
   fixtures — LOW ends `[..., 720292, 729095]`, both of which floor to minute 12. Naive
   `timestamp // 60000` violates the `(match_id, participant_id, minute)` primary key. Decide
   the rule (drop the partial end-of-game frame, or index frames by position rather than derived
   minute) and test it on all three.
2. **`participantId: 0` events exist** — 2, 2 and 3 of them across the three fixtures, including
   an `ITEM_PURCHASED` at `timestamp: 0`. There is no participant 0. Filter, do not insert.
3. **Event fields are not stable across matches.** The HIGH fixture's `CHAMPION_KILL` has no
   `assistingParticipantIds` and no `victimDamageDealt`; the LOW fixture's does. Every field
   access must be `.get()`, and the test suite must parse all three fixtures, not one.
4. **`ITEM_UNDO` carries no back-reference.** It has `beforeId`, `afterId` and `goldGain` — not
   the timestamp of the purchase being undone. Resolution rule: an `ITEM_UNDO` with
   `beforeId = X` cancels that participant's most recent prior `ITEM_PURCHASED` of `X`.
   `afterId = 0` is a plain refund. The LOW fixture has **6** undos to test against.
5. **`teamId` on `BUILDING_KILL` and `TURRET_PLATE_DESTROYED` is the *losing* team.** Verified:
   `killerId: 1` (team 100) with `teamId: 200`. D7 counts "yours vs opponent's" and will be
   exactly backwards if this is assumed the other way.
6. **`WARD_PLACED` uses `creatorId`, not `participantId`.** A generic actor extractor keyed on
   `participantId` silently drops every ward.

**`laning_end_s` (§6.0), the one derived field this sprint computes:**

```
laning_end_s = min(first OUTER_TURRET BUILDING_KILL in that player's lane, either team, 840)
```

- Role → `laneType` mapping is `TOP → TOP_LANE`, `MIDDLE → MID_LANE` (both confirmed present in
  the fixtures).
- **Either team's turret ends laning**, so do not filter on `teamId` here.
- The **HIGH fixture has no `BUILDING_KILL` at all** — it is the 840-cap fallback case, and that
  is why its lack of an early turret is useful rather than a gap.
- LOW has an `OUTER_TURRET` at 652s in `TOP_LANE`; MID has one at 608s. Both are real assertions.

**Acceptance:** all three fixtures parse; `laning_end_s` is 652 / 608 / 840 for the respective
lanes; no test touches the network, a database, or a clock.

**Status: ✅ complete, merged to `master`** — [`crawler/timeline.py`](src/lol_intel/crawler/timeline.py),
[`tests/test_timeline.py`](tests/test_timeline.py). All six listed traps are real and all six
were hit by the first implementation — see §9.2/§9.3 for the two that were caught by review
rather than by the fixtures directly (`TURRET_PLATE_DESTROYED`'s actor field, and lane_event's
participant filter). `laning_end_s` values match exactly: 652 / 608 / 840.

**One thing this plan didn't anticipate:** `TimelineRows` needed its own `match_id` field, not
just frames/items/lane_events/laning_end_s. See §9.5 — a match whose four laners produce zero
frames or item rows (a real, if rare, case) has nowhere else to read `match_id` from at
persistence time.

---

### S2-D · P2-3b · The Corpus B worker

**Depends on:** S2-C, S2-A, §3.

- Enqueue `corpus = 'B'` rows for matches already `DONE` as Corpus A.
- A worker claiming `corpus = 'B'`, reusing the same round-robin-across-slices claim so Corpus B
  does not starve a band the way FIFO starved `kr/LOW` in Sprint 1.
- One request per match (`match-v5/matches/{id}/timeline`), streaming parse, write
  `timeline_frame` + `item_event` + `lane_event`, backfill `lane_matchup.laning_end_s`, mark done.
- **Never persist the raw timeline.** Parse and discard. The three fixtures are the only raw
  timelines this project will ever keep, and that is deliberate.
- All inserts `ON CONFLICT DO NOTHING`, same as Sprint 1 — restart safety is not re-earned per
  worker, but it is also not inherited automatically.

**Acceptance:**

```sql
-- 1. Every Corpus B match has frames for exactly its four laners
SELECT count(*) FROM (
  SELECT match_id FROM timeline_frame
  GROUP BY match_id HAVING count(DISTINCT participant_id) <> 4
) bad;   -- 0

-- 2. laning_end_s is populated and never exceeds the 840 cap
SELECT count(*) FILTER (WHERE laning_end_s IS NULL) AS unfilled,
       max(laning_end_s) AS worst
FROM lane_matchup lm
JOIN crawl_queue q ON q.match_id = lm.match_id AND q.corpus = 'B' AND q.status = 'DONE';
-- unfilled = 0, worst <= 840

-- 3. THE DISK QUERY -- run this daily, it is the exit gate
SELECT relname, pg_size_pretty(pg_total_relation_size(relid)) AS total
FROM pg_catalog.pg_statio_user_tables ORDER BY pg_total_relation_size(relid) DESC;
```

**Status: ✅ code complete, merged to `master`. ⬜ Never deployed or run against real data.**
[`crawler/corpus_b.py`](src/lol_intel/crawler/corpus_b.py),
[`db/stores.py`](src/lol_intel/db/stores.py) (`PgTimelineStore`, `enqueue_corpus_b`,
`claim_pending_corpus`), wired into [`crawler/__main__.py`](src/lol_intel/crawler/__main__.py) as
the last step of each cycle. **This task is where almost every real bug in this sprint lived** —
read §9 in full before touching this code again. In short: the first version of this task was
written, unit-tested in isolation, and had **zero callers anywhere in application code** — it
would have shipped as dead code that silently did nothing. It is wired in now, but it has never
actually run: none of this task's own acceptance queries have been executed against a real
database, because nothing has deployed this code yet.

**Do not consider this task done until:**
1. It's deployed (redeploying resets Sprint 1's 8-hour clock too — coordinate the timing)
2. The three acceptance queries above return real numbers, not just pass in principle
3. The disk query specifically — §3.1's four-day fill projection was never validated against
   real per-match sizes, only estimated

---

### S2-E · P2-4 · Two ADRs

**Depends on:** nothing. One page each, written now while the reasoning is still recoverable.

- **ADR-001** — monolith over microservices.
- **ADR-002** — denormalised `lane_matchup` (the alternative was a self-join on every request).

> The plan notes you will reuse both in interviews. That is a real reason, not a joke: the
> reasoning is fresh exactly once.

**Status: ✅ complete, merged to `master`** — [`docs/ADR-001-monolith.md`](docs/ADR-001-monolith.md),
[`docs/ADR-002-denormalized-lane-matchup.md`](docs/ADR-002-denormalized-lane-matchup.md). Both
read as substantive and accurate on review — correctly describe the actual monolith/protocol
design and the actual reason `lane_matchup` is denormalised (avoiding a self-join on the hot
path). Nothing to redo here.

---

### S2-F · Run the week

**Depends on:** everything above.

Deploy to the droplet, then do not touch it. Key rotation is the only permitted manual
intervention — and it stops being needed the moment the Personal key (S1-B) lands.

**Status: ⬜ not started.** All code this depends on is merged to `master` (`90f0fd6`) but the
droplet is still running the pre-Sprint-2 build. Two things block starting this:
1. Sprint 1's own 8-hour unattended-run gate is still in progress on the droplet (started
   2026-09-09 07:08:48 UTC) — redeploying now would reset that clock a fourth time.
2. Once redeployed, this is a **full week**, not a rerun of Sprint 1's 8 hours — pace
   expectations accordingly.

---

## 5. Critical path

```
S2-A (requeue + logs) ─┬─> S2-D (corpus B worker) ──> S2-F (the week)
S2-C (parser)  ────────┘
S2-B (rate query)   ── independent, do it first anyway; it is the instrument
S2-E (ADRs)         ── fully independent
```

`§3`'s four decisions gate S2-C and S2-D and nothing else — but they gate them hard.

---

## 6. Sprint exit gate

From the plan's Phase 2 exit, plus what Sprint 1 learned:

- [ ] **Crawler runs a full week** with no manual intervention beyond key rotation — **not
      started**, blocked on Sprint 1's own 8-hour gate finishing first
- [ ] **Corpus B is accumulating** — `timeline_frame` growing, `laning_end_s` populating —
      **code ready, never run**
- [ ] **Disk usage is flat and predictable** — measured daily, with a projected fill date that is
      not inside the next month — **never measured against real Corpus B data**, only estimated
- [ ] **Per-band ingest rate is written down**, and no band is lagging the others — **script
      ready** (`scripts/ingest_rate.py`), **never run**
- [ ] **A transient failure requeued and succeeded** — visible in the logs, not just unit tests —
      **not attempted**; same as Sprint 1's 429, this needs deliberate induction, not waiting

> The 429 lesson from Sprint 1 applies again: a gate item that requires observing a failure
> cannot be closed by waiting for correct behaviour. Plan to induce the requeue case.

**Summary as of 2026-09-09: code-complete, operationally unverified.** Every checkbox above is
about *observing the code run against real infrastructure*, and none of that has happened —
correct code merged to `master` and correct code proven to work are different claims. See §9 for
exactly how much daylight there was between "looks right" and "is right" on this task in
particular.

---

## 7. Sprint risks

| Risk | Why it bites here | Mitigation |
|---|---|---|
| **Disk fills mid-week** | Exit gate needs 7 days; naive Corpus B fills 5.5 GB in ~4 | §3.1 — laners only, trim payload, measure daily from day one |
| **Corpus B starves a band** | Same FIFO trap as Sprint 1, one layer down | Reuse the round-robin claim; do not write a fresh `ORDER BY updated_at` |
| **404s requeue forever** | The requeue path spends the whole budget on matches past retention | Separate `RiotNotFound` from `RiotUnavailable` before writing the requeue |
| **Parser written against one fixture** | The HIGH fixture proves fields differ between matches | Every parser test runs all three fixtures |
| **`teamId` read backwards** | D7 counts plates for the wrong team; nothing errors | Asserted directly against fixture values in S2-C |
| **A detector gets written "while it's fresh"** | It is Phase 6 and has no baseline to fire against | §2 |

---

## 8. Sprint 2 Definition of Done

> The crawler has run unattended for a full week with only key rotation, Corpus B is
> accumulating with `laning_end_s` populated and four laners per match, disk growth has been
> measured daily and projects safely past a month, per-band ingest rates are written down and
> comparable, and at least one transient failure has been seen to requeue and succeed — and both
> ADRs are written.

When that is true: **start Phase 3**, and let the crawler keep running the entire time.

---

## 9. What actually went wrong, and what fixed it

Written for whoever picks this up next, including a weaker model that will otherwise have to
re-derive all of this from a diff. Every item below was **independently verified against real
source and, where possible, real fixture or live data** before being called a bug — not accepted
from a single review pass on its word alone. Two full review passes happened; the second one
caught two things the first one missed entirely, which is itself the lesson in §9.4.

### 9.1 `FAILED` meant four different things, and that's what made the requeue task possible to get wrong

Before S2-A, `ingest_match()` returned `FAILED` for a 404 (permanent — the match aged out of
Riot's retention), a 4xx that was our own fault (permanent — retrying doesn't fix a bad request),
a genuinely transient 5xx, and (in `run_once()`) a platform no longer in corpus config
(permanent — a config problem, not a network blip). Adding "retry `FAILED` rows automatically"
on top of that would have meant retrying 404s forever, burning the whole requeue budget on
matches that will never exist.

**Fix:** five statuses instead of one. `FAILED` now means *only* "transient, worth another try".
`NOT_FOUND`, `BAD_REQUEST`, `MALFORMED` (an unparseable per-match field, e.g. `gameVersion`), and
`NO_REGION` are permanent and `requeue_failed()` never touches them. `DEAD` is what `FAILED`
becomes once it exhausts `MAX_ATTEMPTS` (3).

**A second bug rode along with this one:** `requeue_failed()`'s Postgres implementation ran two
sequential `UPDATE`s with no `try/except/rollback`, despite the connection being held for the
crawler's *entire lifetime* (opened once in `run_forever()`, never reconnected). An uncaught
exception between the two statements would have left that one connection permanently in
Postgres's "transaction aborted" state — every later call (`mark()`, `claim_pending()`, the next
sweep) would then fail too, until the whole process was restarted. Ironic, since this is the code
whose entire job is making the crawler *not* need restarting. Fixed by wrapping both statements in
the same `try/except Exception: rollback(); raise` pattern `PgMatchStore.save()` already used one
class away — the fix existed in the same file the whole time.

### 9.2 Every `TURRET_PLATE_DESTROYED` event was silently dropped, 100% of the time

`_actor_id()` mapped an event's actor field by type: `WARD_PLACED` → `creatorId`,
`CHAMPION_KILL`/`BUILDING_KILL` → `killerId`, everything else → `participantId`. But
`TURRET_PLATE_DESTROYED` has **no `participantId` field at all** — only `killerId`. So every
plate event fell into the "everything else" branch, read a field that doesn't exist, and got
`actor_id = None`. Verified directly against the LOW fixture: 17 real plate events in the raw
JSON, 0 reaching `lane_event` before the fix.

**Fix:** add `TURRET_PLATE_DESTROYED` to the `killerId` branch.

### 9.3 `lane_event` kept events from all ten participants, not the four tracked laners

The original filter was `if actor_id is None and victim_id not in laner_ids: continue` — read
carefully, that keeps an event *unless nobody at all did it*. Any non-laner's `LEVEL_UP` or
`WARD_PLACED` (which is most of them — ten participants generate these, not four) sailed through,
because having *any* non-null actor was enough. Verified against the LOW fixture: 53% of parsed
`lane_event` rows were from non-laner participants (ids outside the tracked four).

**The fix took two rules, not one**, because "belongs to a tracked lane" means different things
for different event types:
- `CHAMPION_KILL`/`LEVEL_UP`/`WARD_PLACED` are personal — kept only when a tracked laner is the
  actor **or** the victim.
- `BUILDING_KILL`/`TURRET_PLATE_DESTROYED` are positional — kept when `laneType` is TOP or MID,
  *regardless of who got the kill*. This one needed its own reasoning: a jungler taking mid's
  outer-turret plate still costs the mid laner that plate for D7's purposes, and the LOW fixture
  has a real example (`killerId=8`, not a laner, on a `MID_LANE` plate) that a pure
  actor-identity filter would have dropped. This mirrors a filtering rule `_laning_end()` already
  used for `BUILDING_KILL` in the same file — the correct pattern was already in the codebase,
  just not applied consistently.

### 9.4 The whole Corpus B feature was written, tested, and never called from anywhere

`enqueue_corpus_b()` and `process_batch()` existed, had unit tests, and had **zero callers in
`src/`** outside their own tests. `run_forever()`'s cycle was still `recover → seed → discover →
drain` (Corpus A only) — nothing in the actual crawler loop ever promoted a match to Corpus B or
drained it. Deployed as-is, `timeline_frame`/`item_event`/`lane_event`/`laning_end_s` would have
stayed empty forever, with no error indicating why, because nothing was actually broken — it was
just never invoked. Confirmed by grepping `__main__.py` directly for every Corpus B symbol and
finding none.

**Fix:** wired in as the last step of each cycle — promote finished Corpus A matches, then drain
a smaller batch than Corpus A's own (a timeline is a *second* request per match on top of the
summary Corpus A already paid for, so Corpus B halves throughput at the same rate ceiling; see
§3.2).

**The lesson that matters more than the bug:** a first review pass focused specifically on the
new Corpus B files (`corpus_b.py`, `timeline.py`) found six real issues and missed this one and
the `CLAIM_PENDING` bug below — both live in files the new feature *touches* but didn't *add*
(`__main__.py`, the pre-existing `CLAIM_PENDING` query). A review scoped to "the new code" will
miss a bug in "the old code that the new code now interacts with." **A second pass, re-reviewing
the whole branch rather than just the diff, is what caught both.** Budget for that second pass;
don't treat the first clean review as the finish line.

### 9.5 `CLAIM_PENDING` (Corpus A's own claim query) had no `corpus` filter

Once `enqueue_corpus_b()` flips a finished Corpus A row to `corpus = 'B', status = 'PENDING'`,
that row is still sitting in `crawl_queue` with `status = 'PENDING'` — the *only* thing that's
supposed to distinguish it now is `corpus = 'B'`. But `CLAIM_PENDING` (used by Corpus A's own
drain, unrelated to the new `CLAIM_PENDING_CORPUS` query written for Corpus B) never checked
`corpus` at all — it was written back in Sprint 1, when there was only ever one corpus. Left
alone, Corpus A's drain would have claimed that same row right back, re-fetched it through the
**summary** endpoint instead of the timeline, marked it `DONE` again, and silently stolen it from
Corpus B before `claim_pending_corpus('B', ...)` ever saw it as pending.

**Fix:** `CLAIM_PENDING` now has `AND corpus = 'A'` in its `WHERE` clause. One line, but only
findable by reading the live SQL directly rather than trusting a description of it — this is
exactly the kind of thing that "looks fine" in every individual file and is only wrong once two
features share a table.

### 9.6 `TimelineRows` had no `match_id` of its own — a real edge case would crash the save

`PgTimelineStore.save_timeline()` derived `match_id` as `rows.frames[0].match_id if rows.frames
else rows.item_events[0].match_id`. If a match's four laner ids matched **neither** any frame nor
any item event in that particular timeline (a real, if uncommon, case — nothing guarantees every
laner appears in every kind of row), both collections are empty and `rows.item_events[0]` raises
`IndexError` — even though `rows.laning_end_s` (computed unconditionally from the laner map) still
has real entries that need `match_id` to write.

**Fix, at the root rather than the symptom:** `TimelineRows` now carries `match_id` as its own
field, set once in `parse_timeline()` (which already computes it locally), so nothing downstream
ever needs to derive it from a collection that might be empty.

### 9.7 `lane_event.payload` (JSONB) was passed as a bare Python `dict`

psycopg3, unlike psycopg2, has **no default adapter for a plain dict** against a JSONB column.
Passed bare, the first non-empty `lane_events` batch would raise `"cannot adapt type 'dict'"` —
at the real database boundary, a failure no in-memory-double test could ever catch, because the
doubles don't know what psycopg would or wouldn't accept.

**Fix:** wrap with `psycopg.types.json.Jsonb(...)`, imported lazily and only when there's a row
to wrap (so the offline test suite still runs on a machine without psycopg installed — same
discipline `connect()` already followed for the same reason). A dedicated test exists but is
`pytest.importorskip("psycopg")`-guarded, since this project's own local dev venv deliberately
excludes that driver (see `lol-intel-local-dev-setup` in project memory).

### 9.8 Smaller cleanup, folded in while touching the same code

- `corpus_b.py` had re-declared its own `DONE`/`FAILED`/`SKIPPED_QUEUE` string constants instead
  of importing worker.py's real ones — and had mapped a 404 to `SKIPPED_QUEUE`, a name that
  already means "non-ranked match" in `worker.py`. Now imports the real vocabulary
  (`NOT_FOUND`/`BAD_REQUEST`/`DONE`/`FAILED`/`SKIPPED_ROLES`) directly.
- `timeline_url()` hand-rolled a host string needing a separate `.format()` call; `fetch_timeline()`
  now takes a `CorpusRegion` and reuses `route_host()`, the same helper `ingest_match()` uses.
- `TERMINAL_FAILURE_STATUSES` was defined with a comment claiming it "keeps the sweep and its
  tests honest about the vocabulary" — and nothing anywhere actually read it. Now consumed
  directly by a test asserting the requeue SQL's `WHERE` clause matches it, so a status added to
  one and not the other fails a test instead of shipping silently.
- `process_batch()` only caught `RiotNotFound`/`RiotUnavailable`, missing `RiotBadRequest` and any
  guard against a non-dict body — both of which `ingest_match()` already handles. A platform with
  no configured region raised a bare `KeyError` instead of the `NO_REGION`-equivalent handling
  `run_once()` already has for the identical condition. Both brought in line.

### 9.10 The rate limiter wedged permanently after a host reboot (`2feedd5`)

The droplet was resized and rebooted; the crawler then sat silent for ~2 hours with every health
signal green — container up, 0 restarts, no error, 1 second of CPU burned. Two defects:

1. **Wrong timebase.** `RealClock` used `time.monotonic()`, which restarts at 0 on reboot, while
   `RedisWindowStore` deliberately persists across reboots. Persisted scores up to 34,268 (the
   previous boot's uptime) were compared against a clock reading 995, so all 13,525 entries looked
   "recent" against a limit of 80. Now wall-clock.
2. **Unbounded wait.** `_wait_needed()` returned `oldest + window - now` with no ceiling, and
   `acquire()` slept on that one value without re-reading the store — so even after the stale
   keys expired on schedule, nothing woke it. Now clamped to the window length; `acquire()`
   already loops, so a short wait just re-checks.

### 9.11 Every Corpus B row was written under a `match_id` that joined to nothing (`3ebd837`)

`parse_timeline` resolved the id as `info.gameId or metadata.matchId`. `gameId` is a bare number
(`7963243107`); `matchId` is the platform-prefixed id (`EUW1_7963243107`) every other table keys
on. `gameId` is always truthy, so it always won: 11,868 timeline frames, 20,784 lane events and
8,426 item events orphaned, and `laning_end_s` NULL everywhere because the update matched zero
rows. Found only by running S2-D's acceptance join against live data. My own test had asserted
`match_id` was *truthy* — which the bug satisfied perfectly. Fixed by preferring `matchId` and by
passing the queued id explicitly from `process_batch`. Orphaned rows deleted, queue reset.

### 9.12 The Corpus B backlog silently halted all new match discovery (`9c27dab`)

`PENDING_BY_SLICE` had no corpus filter. With Corpus A at 0 pending and Corpus B at 25,513, it
reported 4,000+ per slice, so no slice looked starved and the seeder discovered nothing. That
inverts §1.1: it paused unrecoverable work (new current-patch games) to do recoverable work
(timelines for matches already stored). Same root cause as §9.5 — a query written when only one
corpus existed. All eight `crawl_queue` queries were then audited; the requeue queries and
`MARK_STATUS` are *correctly* corpus-agnostic, and tests now assert both directions.

### 9.13 `ingest_rate.py` could not run in any environment that existed (`f03f853`)

First execution crashed: it passed the `postgresql+psycopg://` URL straight to
`psycopg.connect()`, the trap `normalise_dsn()` already solved. And `scripts/` was never copied
into the image while the host has no psycopg, so the one deliverable whose acceptance criterion
is "run it and write the numbers down" was unrunnable. Script now reuses `normalise_dsn`;
`Dockerfile` copies `scripts/`.

### 9.14 A dropped connection killed the whole process

`RiotClient.get()` retried only on HTTP status codes. A connection that failed before producing
one — `httpx.ReadTimeout` (2026-09-12 17:08, in discovery) and `httpx.RemoteProtocolError`
(21:20, in Corpus B) — escaped `run_forever()` and killed the crawler. The restart policy revived
it within a second both times, so no data was lost, but it had two further consequences: the
week-long run was not genuinely unattended, and **the queue-level requeue path never ran once**,
because every real transient failure was either recovered by client retries (503/504) or crashed
the process. `HttpxTransport` now translates `httpx.TransportError` into `RiotTransportError`,
which the client retries exactly like a 5xx and then surfaces as `RiotUnavailable` → `FAILED` →
`requeue_failed()`.

### 9.15 The budget split quietly shrank the usable corpus

Measured 2026-09-14: ~50k matches/day discovered against ~18k timelines/day, **32% Corpus B
coverage and falling**, a 168k backlog spanning 16.16–16.18. Two causes:

- `WORK_BATCH=300` vs `CORPUS_B_WORK_BATCH=100` gave Corpus A 3× the requests. Every match costs
  one A request and one B request, so full coverage — §3.2's recorded decision — needs 1:1. Now
  150:150.
- `CLAIM_PENDING_CORPUS` drained oldest-first, spending timeline budget on patches the rollover
  policy retires first. Now newest `game_start` first within each slice, still round-robin.
  Ordered by `game_start`, not the patch string, because `"16.9"` sorts after `"16.18"` as text.

Patch **16.18** also landed during the run (35,304 matches by then). Per the README's rollover
policy the crawler has no rollover logic; discovery's `startTime` moved to the INCOMING patch:
`REFERENCE_PATCH=16.18`, `REFERENCE_PATCH_EPOCH=1788991200` (2026-09-09 22:00 UTC, just before
the first 16.18 game observed).

**Measured after the redeploy (2026-09-14, first two cycles):**

| Phase | Duration |
|---|---|
| Corpus A drain, 150 matches | ~209 s |
| Corpus B drain, 150 timelines | ~163–172 s |
| Full cycle | **~372 s** |

The split is exactly 1:1 (`ingested=150`, `corpus B: done=150`), ~48 requests/minute.

The newest-first claim is not free: `EXPLAIN ANALYZE` on live data puts it at **~1.2 s per call**
(sequential scan of ~168k pending rows, hash join to ~248k matches, window sort over 168k). An
index would not help — two-thirds of `crawl_queue` matches the filter and the cost is the sort.
Corpus B claims 25 at a time for a 150 batch, so ~6 calls, ~7 s — **~1.9% of cycle time**.
Accepted rather than redeployed for; revisit only if the backlog grows enough to change that.

**What 1:1 does and does not buy.** Corpus A now discovers about as fast as Corpus B drains, so
the backlog **holds steady rather than shrinking**. Full coverage of the INCOMING patch comes from
the newest-first ordering, not from the backlog clearing. Older-patch matches stay uncovered
until discovery slows — which the rollover policy tolerates, since retired patches drop their
timeline tables first.

**The week-long clock restarts from this redeploy.**

### 9.9 What this suggests as a general pattern, going forward

Every real bug above was in code that had passing unit tests. Not one of the tests were wrong —
the doubles faithfully modeled what their author believed the real dependency did. The bugs were
in the belief: what field a Riot event actually carries, what a shared query actually filters on,
whether a downstream module actually gets called. **The fixes that mattered were the ones checked
against something real** — the actual fixture JSON, the actual SQL text, an actual grep for
callers — not the ones taken on a description's word. If you're extending Corpus B further
(detectors, Phase 6), verify claims about Riot's data shape against `tests/fixtures/*.json`
directly before writing code against them; the fixtures exist for exactly this.
