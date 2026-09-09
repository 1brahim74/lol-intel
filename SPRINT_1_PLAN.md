# Sprint 1 — "The Pipe"

**Scope-boxed, not time-boxed.** Derived from `LoL_Laning_Intelligence_Plan_v4.md` — Phase 0 + Phase 1.

> **Sprint goal (one sentence):**
> Ranked TOP/MID matches flow Riot → Postgres, resumably and unattended, on a pinned reference patch.

---

## 0. Why this is Sprint 1, and why nothing else is

Plan §1.1 is the whole argument: **un-crawled data is gone permanently.** Every day the crawler is not running is a day of current-patch games that no amount of later effort recovers. §1.2 makes it worse — patches land roughly every two weeks, aggregates can never cross a patch boundary, so a slow start doesn't merely delay the data, it *fragments* it.

Therefore Sprint 1 contains **no user-facing anything**. No frontend, no metric, no API. The single deliverable is a pipe that fills a database while you sleep.

**The sprint is not done when the crawler works once.** It is done when it survives eight unattended hours and a restart. See §5.

---

## 1. In scope

| Plan ID | Task | Why it belongs in Sprint 1 |
|---|---|---|
| Phase 0 | Six decisions, written to README | Wrong now = full re-crawl later |
| P1-1 | File Riot Personal App application | ~10 business days of dead time; starts a clock you don't control (§1.3) |
| P1-2 | `docker compose` (Postgres + Redis) + Alembic migration | Nothing else can land without it |
| P1-3 | Riot client + dual-window rate limiter | The one component that fails *silently* |
| P1-4 | High-elo seeder (`league-v4`) | Source of `HIGH` puuids |
| P1-5 | Low-elo seeder (`league-exp-v4`) | Source of `LOW` puuids |
| P1-6 | Match discovery → `crawl_queue` | Turns puuids into work |
| P1-7 | 3 real timelines saved to `tests/fixtures/` | Must be captured *before* any parser exists |
| P1-8 | Corpus A worker (summary → `match` + `lane_matchup`) | The actual ingest |
| P1-9 | Start it, leave it running | The point of the sprint |

## 2. Explicitly out of scope — do not start these

Listed because each one is tempting, and each one costs crawl time:

- ❌ Any frontend, any page, any component library — Phase 3
- ❌ Corpus B / timeline parsing — Phase 2 (P2-3)
- ❌ Any aggregate, materialised view, or metric — Phase 5
- ❌ Any detector D1–D9 — Phase 6
- ❌ Deployment / k3s — Phase 4
- ❌ Any schema beyond §8 of the plan

**The one deliberate exception is P1-7.** Timeline fixtures get captured in Sprint 1 even though nothing parses them until Phase 2 — because fixtures must exist *before* the parser they constrain. Otherwise the parser defines the test instead of the test defining the parser.

---

## 3. Task board, in dependency order

### S1-A · Phase 0 decisions → README

**Blocks:** everything. Do this in one sitting and stop revisiting it.

Write these six values into `README.md` and treat them as frozen:

```
CORPUS (crawler — this sprint). A LIST, not a value:
  euw1  -> europe      league/summoner use the platform ID, match-v5 the route
  kr    -> asia
Pooling:         only where the §5.3 agreement test passes (Phase 5, not this sprint)
Excluded:        na1, br1, smaller servers

VIEWER (on-demand — Phase 3+, not this sprint):
Platform:        any region      resolved per user, never asked for

Bands:           LOW  = Gold, Platinum
                 MID  = Emerald, Diamond
                 HIGH = Master, Grandmaster, Challenger
Roles:           TOP, MIDDLE
Queue:           420             (ranked solo/duo)
Reference patch: 16.17           (+ rollover policy — §9.1)
Deferred:        kr — additive later, no re-crawl (platform is a GROUP BY key from day one)
```

**Status: ✅ complete** — written to [`README.md`](README.md).

> 📌 **Platform ID and regional route are different things.** `league-v4` / `league-exp-v4`
> (the seeders) take the **platform ID** `euw1`; `match-v5` takes the **regional route**
> `europe`. Keep them as separate config values — collapsing them into one "region" string is
> the single most common 404 in this API, and S1-E is where it would bite.

> 📌 **Corpus region ≠ viewer region.** The crawler touches `euw1` only. Users may be from any
> region — their own matches get fetched from their own region at Phase 3 and compared against
> the EUW baseline. **Nothing about viewer regions is built in Sprint 1**, but two things are
> prepared for it here: `is_corpus` in the S1-C schema, and rate-limit headroom in S1-D.

**Acceptance:** all values in `README.md`, and the §0.2 Definition of Done pasted in below them.

> ⚠️ **Band choice is the expensive one.** Every extra band multiplies the crawl. Three bands is 3× the §5.2 sample requirement — ~200k matches *per band* for pair-level counters, so ~600k total. The third band is paid for by the monotonicity test (§5.1.1) and the next-rung baseline (§6.1.1); it is not free, and it is not reversible without a re-crawl.

> ⚠️ **Tier coverage gap.** Gold–Challenger is covered; **Iron, Bronze and Silver are not.** That is a product decision, not an oversight — write it in the README now, because §10 requires the site to say so rather than silently bucketing a Silver player into `LOW`.

> 🛑 **The band floor rule (§6.1.1) changes nothing in this sprint. Crawl all three bands at full rate.**
>
> The rule says a `MID` viewer is never *shown* `LOW` data. It is a Phase 6 display rule. It reads like a collection optimisation — *"most of my users won't see LOW, so why crawl it hard?"* — and acting on that reading destroys the project's core metric, because `Executability Gap = wr(HIGH) − wr(LOW)` needs `LOW` unconditionally, for every viewer, forever. Under-crawling `LOW` is also unrecoverable (§1.1).
>
> **Collection is viewer-independent. Nothing about who is looking at the site may influence what the crawler collects.** This is risk R11; it is rated High precisely because it sounds sensible.

---

### S1-B · P1-1 · File the Riot Personal App application

**Blocks:** nothing. **Unblocks:** not rotating a key by hand every day forever.

Do this first because it costs ~20 minutes and the ~10-business-day wait is dead time you can spend crawling on a dev key anyway (§1.3).

- Apply for **Personal**, not Production. Production requires a working prototype and public readiness — you have neither yet.
- Set a **daily dev-key rotation alarm** until the Personal key lands (risk R3).

**Acceptance:** application submitted; recurring daily alarm exists; one `curl` confirms the current dev key returns 200.

**Status: ⬜ outstanding — off the critical path, but it starts an external clock.**
Nothing in the repo can complete this. See [`S1B_RIOT_KEY_SETUP.md`](S1B_RIOT_KEY_SETUP.md).
Until the Personal key lands, `RIOT_API_KEY` in `.env` is a 24h dev key and the daily rotation
alarm is the only thing standing between the crawl and a silent overnight stall (R3).

---

### S1-C · P1-2 · Infrastructure

**Depends on:** S1-A — the band enum encodes a Phase 0 decision.

- `docker-compose.yml`: Postgres + Redis, named volumes, healthchecks.
- Alembic migration implementing plan §8 **in full**, including the three re-crawl traps **and the `patch_state` table** (§9.1) — it belongs in the first migration even though nothing reads it until Phase 5, because adding a partial unique index to a live table later is more disruptive than shipping it now.
- **Config must carry platform ID, regional route, and account route as three separate settings** — see S1-A.

**Acceptance — the re-crawl trap check.** Run this before a single row is written:

```sql
-- All three must return a row. A miss here means re-crawling everything later.
SELECT 1 FROM pg_type WHERE typname = 'tier_band';
SELECT 1 FROM information_schema.columns
 WHERE table_name = 'lane_matchup' AND column_name = 'perk_ids';
SELECT 1 FROM information_schema.columns
 WHERE table_name = 'lane_matchup' AND column_name = 'final_items';

-- And the band enum, in the right order. Must return exactly: LOW, MID, HIGH
SELECT e.enumlabel
FROM pg_enum e JOIN pg_type t ON t.oid = e.enumtypid
WHERE t.typname = 'tier_band'
ORDER BY e.enumsortorder;

-- is_corpus must exist AND default FALSE, so a future write path cannot opt in by accident
SELECT column_default, is_nullable FROM information_schema.columns
 WHERE table_name = 'match' AND column_name = 'is_corpus';   -- expect: false, NO
```

> **Why the order is part of the acceptance test.** Postgres enums sort in declaration order, so `LOW < MID < HIGH` makes the §5.1.1 monotonicity check a plain `ORDER BY` instead of a `CASE` expression repeated in every query. And a value added later needs `ALTER TYPE ... ADD VALUE`, which historically cannot run inside a transaction block — awkward with Alembic, and worse once rows exist. One line now, a migration headache later.

Also confirm `git clone && docker compose up` works from a clean directory. That is a v1 Definition-of-Done item (§0.2), and it is far cheaper to keep true continuously than to retrofit at the end.

**Status: ✅ code complete** — `docker-compose.yml`, `migrations/versions/0001_initial_schema.py`,
[`scripts/verify_schema.sql`](scripts/verify_schema.sql). The acceptance queries are scripted but
**not yet run against a live database** — do that before the first ingest.

---

### S1-D · P1-3 · Riot client + rate limiter ⚠️ highest-risk task in the sprint

**Depends on:** S1-C.

This is the only Sprint 1 component that fails **silently**. A crawler that crashes tells you. A crawler quietly running at 20% of its allowed rate tells you nothing — and you find out after a month of underfilled data that §1.1 says cannot be recovered.

Two windows, enforced simultaneously:

| Window | Limit | Crawler ceiling |
|---|---|---|
| Short | 20 requests / 1 s | **16/s** (80%) |
| Long | 100 requests / 120 s | **80/120s** (80%) |

> 📌 **Why the crawler runs at 80%, not 100%.** Rate-limit buckets are per-region, and from
> Phase 3 onward a EUW *viewer's* live lookup competes for the same `europe` bucket the
> crawler saturates 24/7. At 100% the crawler starves every user-facing request behind it, and
> the symptom is a site that hangs rather than errors — easy to misdiagnose as a frontend bug.
> Reserving a fifth of the window now is far cheaper than retrofitting a priority queue later.
> This is the one piece of Phase 3 design that has to land in Sprint 1 (risk R14).

- Per-method counters keyed `rl:{region}:{method}` in Redis.
- **Reconcile against `X-App-Rate-Limit-Count` on every response.** Trust Riot's count over your own — counter drift is what kills the crawl.

Response handling, exactly:

| Status | Action |
|---|---|
| `429` | Sleep **exactly** `Retry-After`. Not a backoff, not a guess. |
| `403` | Key expired. Log loudly, **exit non-zero.** |
| `404` | Expected for matches past retention (§9). Skip silently, **never retry.** |
| `5xx` | `min(2^attempt + rand(0,1), 60)`, cap 5 attempts, then mark `FAILED` |

**Acceptance — unit tests against a fake clock, no network:**

1. 25 requests issued instantly → exactly **16** leave in the first second (80% ceiling).
2. 81 crawler requests in a 120 s window → the 81st waits, leaving 20 slots of headroom unused.
3. `429` with `Retry-After: 7` → sleeps 7 s, then resumes.
4. `403` → process exit code is non-zero.
5. `404` → zero retries, no log noise.
6. `5xx` × 6 → five retries with growing delays, then `FAILED`.

> The fake clock is non-negotiable. Testing this with real sleeps makes the suite take minutes, and a suite that takes minutes is a suite you stop running.

**Status: ✅ complete** — [`riot/rate_limiter.py`](src/lol_intel/riot/rate_limiter.py),
[`riot/client.py`](src/lol_intel/riot/client.py), [`riot/clock.py`](src/lol_intel/riot/clock.py).
All six acceptance cases covered against the fake clock; no test touches the network or sleeps.

---

### S1-E · P1-4 + P1-5 · Seeders

**Depends on:** S1-D.

Two endpoints, covering disjoint parts of the ladder, feeding three bands — **run once per corpus platform.** Platform is a loop variable, never a constant: that is what makes widening to `eun1`/`tr1` later a config edit rather than a rewrite.

- **HIGH** — `league-v4` challenger + grandmaster + master, `RANKED_SOLO_5x5` → puuids tagged `HIGH`, LP written to `player`.
- **LOW + MID** — `league-exp-v4/entries/RANKED_SOLO_5x5/{TIER}/{I..IV}?page=N`, paginated. Sixteen tier/division combinations:

| Tiers | Divisions | Combos | → band |
|---|---|---|---|
| `GOLD`, `PLATINUM` | I–IV | 8 | `LOW` |
| `EMERALD`, `DIAMOND` | I–IV | 8 | `MID` |

× 2 platforms = **six `platform × band` slices** to keep filled evenly.

> 📌 **The trap most people hit:** `league-v4`'s apex endpoints only expose Master and above. `league-exp-v4` is the one you need for everything below, it paginates, and it handles every tier uniformly — which is why a three-band seeder is one loop over a tier→band mapping table, not three code paths.

> ⚠️ **Seed round-robin across `platform × band`, not sequentially.** Draining all of EUW before touching KR — or all of GOLD before EMERALD — leaves deep slices and empty ones if the crawl is interrupted, and §1.1 says that time doesn't come back.
>
> This matters more than it did with one region: the §5.3 agreement test needs **both** regions at n≥150 in **all three** bands before it can return any verdict at all. A lopsided crawl doesn't produce a weak pooling answer — it produces none.

**Acceptance:** all six slices present and none starved.

```sql
SELECT platform, band, count(*),
       round(100.0 * count(*) / sum(count(*)) OVER (), 1) AS pct
FROM player GROUP BY platform, band ORDER BY platform, band;
-- six rows; each platform ~50% of total, no band under ~15% within its platform
```

**Status: ✅ code complete** — [`crawler/seeders.py`](src/lol_intel/crawler/seeders.py).
Round-robin over all six `platform × band` slices is unit-tested. The balance query is a
**live-data check** and stays open until the crawl has run.

---

### S1-F · P1-6 · Discovery → `crawl_queue`

**Depends on:** S1-E.

`match-v5/by-puuid/{puuid}/ids?queue=420&count=100&startTime=<reference patch epoch>` → insert into `crawl_queue` with `ON CONFLICT DO NOTHING`.

That `ON CONFLICT DO NOTHING` is what makes the crawler restart-safe. It is one clause, and it carries the sprint's entire resumability guarantee.

Caps to design around (§9): `by-puuid/ids` returns roughly **1,000 IDs max** (`start=1000` returns `[]`), 100 per call.

**Acceptance:** running discovery twice over the same puuid set adds zero rows the second time.

**Status: ✅ complete** — [`crawler/discovery.py`](src/lol_intel/crawler/discovery.py),
[`tests/test_discovery.py`](tests/test_discovery.py). The acceptance ("a second pass adds zero
rows") is asserted three ways: a repeated pass, two players sharing a match, and duplicate ids
inside one page. Routing (`europe`/`asia`, never `euw1`/`kr`) and the 1000-id cap are covered too.

---

### S1-G · P1-7 · Capture timeline fixtures

**Depends on:** S1-D. **Must land before Phase 2 writes any parser.**

Save **3 real timelines** into `tests/fixtures/` — **one per band**, which is what makes three the right number now:

- one `LOW` game, one `MID` game, one `HIGH` game,
- **at least one with an outer turret falling well before 14:00** — this is what P2-3's
  `laning_end_s` parser (§6.0) is tested against, and a fixture set where every lane runs the
  full 14 minutes cannot exercise it at all,
- prefer one with an early surrender or unusual duration (edge case),
- prefer one containing an `ITEM_UNDO` — Phase 2 must resolve those at parse time.

**Acceptance:** three JSON files committed. Note that P2-3 forbids persisting timeline blobs in the database — these fixtures are the only raw timelines you will ever keep, and that is intentional.

**Status: ✅ complete** — three real timelines captured 2026-09-09, in
[`tests/fixtures/`](tests/fixtures/) (`index.json` records what each contains):
  - LOW  `EUW1_7963243107` — outer turret at 10:52, 6 ITEM_UNDOs
  - MID  `EUW1_7969134794` — outer turret at 10:08, 2 ITEM_UNDOs
  - HIGH `EUW1_7969390917` — no early turret in the candidates checked, 2 ITEM_UNDOs

The "at least one early outer turret" requirement is satisfied (LOW + MID); HIGH's fixture is
otherwise valid but does not exercise that path. If P2-3's `laning_end_s` parser needs a second
HIGH-band early-turret case, capture one more before writing it.

---

### S1-H · P1-8 · Corpus A worker

**Depends on:** S1-F and S1-D.

Per match: fetch summary → extract TOP + MID **from both teams** (4 rows) → write `match` + `lane_matchup` including perks and final items → mark `DONE`. **One API call per match.**

> 📌 **The crawler sets `is_corpus = TRUE`.** It is the only write path that may. Everything
> else — every on-demand viewer lookup from Phase 3 onward — leaves the `FALSE` default, which
> is what keeps arbitrary-region viewer matches out of the EUW baselines (R13).

> 📌 **`patch` comes from the match, never from config.** Truncate `info.gameVersion` (`"16.17.123.4567"`) to major.minor → `"16.17"`. Matches self-label on arrival, which is what makes the §9.1 rollover a pure serving decision with no crawler logic. Verify the format in S1-B step 2d first — a wrong truncation silently poisons every aggregate downstream, and you would not notice until Phase 5.

> ⚠️ **Validate roles, and skip what doesn't validate.** `teamPosition` is Riot's *inference*,
> not ground truth — it comes back empty or wrong on a real fraction of games (role swaps,
> invades, off-meta picks). Require **exactly one TOP and one MIDDLE per team**; otherwise mark
> the match `SKIPPED_ROLES` and write nothing.
>
> Do **not** try to re-infer roles from position data. That is a research project and it would
> become the whole sprint.
>
> Also drop remakes and early surrenders (`gameDuration` under ~5 min, or
> `gameEndedInEarlySurrender`) — a 4-minute game has 0 CS at 10:00 and would poison every p50.

**Acceptance:** exactly 4 `lane_matchup` rows per **ingested** match, plus a skip rate you have
actually looked at.

```sql
-- 1. Every ingested match has exactly 4 laners
SELECT count(*) FROM (
  SELECT match_id FROM lane_matchup GROUP BY match_id HAVING count(*) <> 4
) bad;   -- must be 0

-- 2. Skip rate is sane. A few percent is normal; above ~10% means the
--    validation is too strict or the extraction is wrong -- find out now.
SELECT status, count(*),
       round(100.0 * count(*) / sum(count(*)) OVER (), 1) AS pct
FROM crawl_queue GROUP BY status;
```

> The original form of this test — "exactly 4 rows per match, no exceptions" — **would fail on
> real data**, because it assumed Riot's role inference is always right. Skipped matches are a
> normal operating condition, not a bug; what matters is that the rate stays low and you know
> what it is.

**Status: ✅ code complete** — [`crawler/worker.py`](src/lol_intel/crawler/worker.py),
[`tests/test_worker.py`](tests/test_worker.py), persistence in
[`db/stores.py`](src/lol_intel/db/stores.py). Four rows per ingested match, `is_corpus = TRUE`,
patch taken from `info.gameVersion`, role validation → `SKIPPED_ROLES`, remakes → `SKIPPED_SHORT`,
and both re-crawl-trap columns populated. The **skip rate is a live-data check** — `IngestReport`
prints it every cycle; look at it on day one.

---

### S1-I · P1-9 · Start it

**Depends on:** everything above.

Start the crawler and **leave it running for the remainder of the project.** This is not a step you complete — it is a state you enter and never leave.

**Status: 🟢 RUNNING on a DigitalOcean droplet** (`167.71.199.67`, `/opt/lol-intel`), not the
desktop it started on. Sequence: ran first on the desktop (`docker compose up -d`, host ports
5433/6380 — 5432/6379 were taken by an unrelated `sprint1` stack); moved to the droplet the same
day because an 8-hour-then-a-week unattended run cannot depend on a personal machine staying on.
Code shipped to the droplet via `scp`/`tar` (no git remote existed yet at that point) —
`.env` is not tracked, so it was recreated on the box by hand and is **not** the same file as
local; DB/Redis ports are **not published** on the droplet (deliberately, unlike the desktop —
see the S2 section below for why this mattered).

Verified live on the droplet: schema check all 7 green, 4 laners per ingested match, skip rate
0–8% per batch, `perk_ids`/`final_items` 100% populated, `is_corpus` all TRUE, patch
self-labelled `16.17`, six `platform × band` slices balanced 30–35% each, restart → zero
duplicate rows, sustained ~30–40 matches/min (the 80/120s ceiling). Match count passed 3,000
within the first two hours and kept climbing (13,900+ by the time Sprint 2's code was ready).

Also created since: a **private** GitHub repo, `1brahim74/lol-intel` (briefly public for a few
minutes on first push — history was scanned for secrets before and after, none found, but this
is why it's private now).

**Exit-gate status, precisely:**
- ✅ ≥3,000 matches across all six slices, none starved
- ✅ restart resumes with zero duplicate rows (tested explicitly, twice)
- 🔄 8-hour unattended run — **in progress**; the crawler was redeployed several times during
  Sprint 1 (each redeploy resets this clock: the `SKIPPED_QUEUE` addition, then the port/firewall
  fix, then the crash-loop fix after that). The clock currently running started **2026-09-09
  07:08:48 UTC** with 0 restarts since.
- ⬜ a 429 causing a sleep, observed in real logs — not yet attempted; needs a deliberate
  induction (running a second client at higher utilisation against the same bucket), same as the
  reasoning below for why this can't just be waited for.

> **Lesson, stated plainly for whoever reads this next:** the 429 gate item can't be satisfied by
> waiting, because a correctly-behaving rate limiter (running at 80% of the true ceiling,
> reconciling against Riot's own count every response) *shouldn't* produce 429s. Zero 429s across
> thousands of matches is the limiter working, not evidence against the gate. If you're reading
> this and the induction still hasn't happened, that's the one deliberate action needed to close
> Sprint 1 for good — everything else is either done or is "keep waiting."

⚠️ **The dev key expires 24h after creation** — rotate it by regenerating at
developer.riotgames.com, updating `.env` **on the droplet** (`ssh root@167.71.199.67`), and
`docker compose up -d crawler` there. S1-B (the Personal key application) is what makes this
stop being a recurring chore, and it is still not filed.

---

## 4. Critical path

```
S1-A (decisions)
  └─> S1-C (infra) ──> S1-D (rate limiter) ─┬─> S1-E (seeders) ──> S1-F (discovery) ──> S1-H (worker) ──> S1-I (run)
                                            │
                                            └─> S1-G (fixtures)      [parallel, off critical path]

S1-B (Riot app)  ── fully independent; do it first anyway, it starts an external clock
```

Only **S1-B** and **S1-G** sit off the critical path. Everything else is strictly serial, so there is no parallelism to exploit and no benefit to pulling later tasks forward.

---

## 5. Sprint exit gate — all four, verified rather than assumed

From the plan's Phase 1 Exit:

- [ ] **Crawler survives 8 hours unattended** — start it, walk away, return to a live process and a growing row count.
- [ ] **Restart resumes with zero duplicate rows** — `docker compose restart`, then confirm no PK violations and no double-counted matches.
- [ ] **≥ 3,000 matches across all six `platform × band` slices, none starved** — each region ≥30% of the total, and within each region no band under ~15%.
- [ ] **A 429 causes a sleep, not a crash** — confirmed in logs from the real run, not only in unit tests.

Plus the Phase 0 gate:

- [ ] The six decisions are in the README, and you have stopped thinking about them.

**Verification queries:**

```sql
-- 1. Volume and balance across all six platform x band slices.
--    Six rows. Each platform ~50% of the total; within a platform, no band under ~15%.
--    A missing or starved slice is a seeder bug, and it is vastly cheaper to find
--    here than at Phase 5 -- where a lopsided crawl yields no pooling verdict at all.
SELECT platform, band, count(*),
       round(100.0 * count(*) / sum(count(*)) OVER (),                1) AS pct_total,
       round(100.0 * count(*) / sum(count(*)) OVER (PARTITION BY platform), 1) AS pct_in_platform
FROM match WHERE is_corpus GROUP BY platform, band ORDER BY platform, band;

-- 2. No duplicate ingest after restart
SELECT count(*) FROM (
  SELECT match_id FROM match GROUP BY match_id HAVING count(*) > 1
) d;   -- 0

-- 3. Queue is draining, not stuck
SELECT status, count(*) FROM crawl_queue GROUP BY status;

-- 4. The re-crawl traps actually populated, not merely present in the schema
SELECT count(*) FILTER (WHERE perk_ids    IS NULL) AS null_perks,
       count(*) FILTER (WHERE final_items IS NULL) AS null_items
FROM lane_matchup;   -- both ~0
```

> **A note on the volume gate.** At the plan's healthy ingest rate (P2-2), 3,000 matches arrives quickly. So the *binding* constraints here are the 8-hour unattended run, the restart test, and **band balance** — not the row count. Don't let a fast total convince you the sprint is finished while one band sits at 2%.

---

## 6. Sprint risks

| Risk | Why it bites here | Mitigation |
|---|---|---|
| **Rate limiter silently wrong** | Underfills for weeks; §1.1 makes that unrecoverable | Fake-clock unit tests (S1-D); check the ingest rate on day 2, don't wait |
| **Dev key not rotated** (R3) | Crawl stalls silently overnight | Daily alarm; worker exits non-zero on 403; check row count daily |
| **Phase 0 decision reopened mid-sprint** | Band or patch change invalidates rows already crawled | Decisions freeze at S1-A. Reopening one means accepting a re-crawl. |
| **A §8 column forgotten** | Full re-crawl (`tier_band`, `perk_ids`, `final_items`) | The S1-C assertion queries, run before first ingest |
| **`tier_band` enum wrong or mis-ordered** | `ALTER TYPE ... ADD VALUE` post-crawl is awkward and can't run in a transaction block; wrong order breaks the monotonicity `ORDER BY` | The enum-order query in S1-C, run before first ingest |
| **One band starves** (R9) | Discovered at Phase 5, by which point the missing patch-slice is unrecoverable | Round-robin seeding (S1-E); band-balance check in the exit gate |
| **Starting the frontend "just to see something"** (R6, R8) | Every hour spent is an hour not crawling | §2 is the answer. The gate system exists for exactly this. |

---

## 7. Sprint 1 Definition of Done

> The crawler has run unattended for eight hours, survived a restart without duplicating a row, logged at least one `429`-and-sleep, and holds ≥3,000 matches spread across all three bands with none under ~15% and with `perk_ids` and `final_items` populated — and the six Phase 0 decisions, including the three-band split, are written down and settled.

When that is true: **do not start Phase 3.** Start Phase 2, and let the crawler keep running the entire time.
