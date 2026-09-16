# Progression Plan — Phase Gate Ladder

**Companion to `LoL_Laning_Intelligence_Plan_v4.md` and `SPRINT_1_PLAN.md`.**
This document answers one question: *what am I allowed to work on right now, and how do I know when I'm allowed to work on the next thing?*

---

## 1. The two-track model

The plan has no dates, which makes it easy to miss that it actually describes **two tracks running simultaneously**, not one sequence.

```
TRACK 1 — THE CRAWLER  (starts at Sprint 1, never stops)
  ├─ Corpus A: match summaries, 3 bands round-robin ──────────────────────────>
  └─ Corpus B: timelines (adds at Phase 2) ──────────────────────────────────>
        │              │               │                │                │
        v              v               v                v                v
      3k            25k × 3        Corpus B         200k × 3         (accrues
   all 3 bands     unlocks L1     unlocks D1-D9    unlocks L2 if      forever)
   (P1 gate)       + monotonicity                   ever reached
                                                    (it probably won't — §4)

TRACK 2 — THE BUILD  (gated, serial, one phase at a time)
  Phase 0 ─> Phase 1 ─> Phase 2 ─> Phase 3 ─> Phase 4 ─> Phase 5 ─> Phase 6 ─> Phase 7
  decisions   pipe    self-suff.  1st user   DEPLOY    counters   report    outliers
```

**The rule that follows from this:** Track 1 must never be blocked by Track 2. If a build task would require stopping, restarting, or migrating the crawler, that task is wrong until you find a way to do it without interrupting the flow. Data lost to downtime is data lost permanently (§1.1).

---

## 2. The gate ladder

A phase is not done when the code works. **A phase is done when its exit criteria are met and every previous phase still works.**

| # | Phase | Gate condition (all must hold) | What it unlocks |
|---|---|---|---|
| **0** | Decisions | Six decisions in README; you've stopped thinking about them | Permission to write schema |
| **1** | The pipe | 8 h unattended · restart = zero dupes · ≥3,000 matches **across all three bands, none under ~15%** · a 429 slept, not crashed | Permission to stop watching it |
| **2** | Self-sufficient crawl | Full week unattended (key rotation aside) · Corpus B accumulating · disk usage flat and predictable | Permission to build features |
| **3** | First stranger-usable thing | A person who doesn't know what you're building gets a result without asking you a question | Something worth deploying |
| **4** | **Deploy** | A live URL renders **every** page with the Riot API unreachable | Every later feature ships into something real |
| **5** | Counter Finder | The counter list for a popular champion is defensible — you can explain every number, including the suppressed ones | — |
| **6** | Laning Report | Ten hand-checked games where you agree with the ranked output | — |
| **7** | Outlier Builds | Every claim carries `n_players`, `n_games`, and a CI, and nothing on the page reads as advice | — |

### The two orderings that matter most

**Deploy at Phase 4, before most features.** The plan calls this "the single highest-value reordering," and it is the mitigation for R1 (perpetual prototype). Deploying converts *a project you're working on* into *a thing that exists*. Everything after Phase 4 ships into something real instead of into a branch.

**Phase 3 before Phase 6**, even though Phase 6 is the headline feature. Deep History is summary-only — no timelines, no patch-matched baselines — so it runs on data you already have on day one. The Laning Report needs Corpus B *and* patch-pinned baselines. Cheapest real feature first (§9).

---

## 3. Dependency graph — what actually blocks what

```
Phase 0 decisions
   │
   ├──> §8 schema ──> Phase 1 pipe ──> Corpus A data
   │                       │                │
   │                       v                ├──> Phase 3 Deep History ──> Phase 4 DEPLOY
   │                  Phase 2 hardening      │           (summary-only)        │
   │                       │                 │                                │
   │                       └──> Corpus B ────┼──> Phase 6 Laning Report <──────┤
   │                          (timelines)    │      (needs timelines +         │
   │                                         │       patch baselines)          │
   │                                         │                                 │
   │                                         ├──> Phase 5 Counters <───────────┤
   │                                         │      (needs 25k/band)           │
   │                                         │                                 │
   │                                         └──> Phase 7 Outliers <───────────┘
   │                                                (zero extra API calls —
   │                                                 GROUP BY over lane_matchup)
   │
   └──> tier_band / perk_ids / final_items  ← forget any one and every branch above re-crawls
```

Two things worth noticing in that graph:

- **Phase 7 costs zero additional API calls.** `lane_matchup` already stores `puuid` on every row, so "top observed one-tricks" is a `GROUP BY` over data you have (§7.1). It is the cheapest phase in the plan and it is scheduled last — correctly, because it is also the most dangerous to ship (§7.2 selection bias).
- **Everything traces back to the three re-crawl columns.** They are free in the match summary and fatal to omit.
- **Phase 6 now has a soft dependency on Phase 5.** The gap-gated ceiling (§6.1.4) reads `agg_champion_gap`, which Phase 5 builds. This costs nothing — Phase 5 already precedes Phase 6 in the ladder — and it is *soft*: a champion with no gap available falls back to the thin default rather than blocking the chart. Keep it soft. A hard dependency would mean a suppressed champion renders no report at all.

---

## 4. The data accumulation ladder

Code completion is not the only gate. Some phases are also gated on **how much the crawler has collected**, and that clock started in Sprint 1.

Slices are crawled **round-robin across `platform × band`** (six of them), so they fill together and wall-clock time to a threshold is the per-slice time, not six times it. Rate-limit buckets are per-region, so the second region is roughly a free parallel crawl rather than a halving.

| Threshold | Unlocks | Per band | Wall clock, 1 region | Wall clock, **pooled EUW+KR** |
|---|---|---|---|---|
| 3,000 matches, balanced | Phase 1 exit | — | < 1 day | < 1 day |
| n ≥ 150 per group | Anything appears at all | — | early | early |
| ~25,000 | **L1 — Champion Executability Gap.** Always ships. | 25k | ~5 days | **~2.5 days** |
| ~25,000 in *all three* | **Monotonicity flag** (§5.1.1) — the noise filter | 25k | same rows, free | same rows, free |
| both regions at n≥150, all 3 bands | **§5.3 pooling verdict** — poolable vs region-sensitive (whole 95% difference interval inside the 5 pp practical margin; EUW vs KR only) | — | n/a | early, needs balance |
| n ≥ 1,000 per matchup | A winrate delta that beats its own error bars | — | — | — |
| ~200,000 | **L2 — Pair-level Trap Counter** | 200k | ~40 days ❌ | **~20 days ❌** |

### ⚠️ Reality check on L2 — run the arithmetic before you plan around it

The plan states the sample requirement (§5.2) and the ingest rate (P2-2) but never multiplies them out. Doing so:

- Two champions at ~5% pick rate meet in ~0.5% of games, so **1,000 pairings needs ~200,000 matches per band**.
- At ~5k/band/day that is **~40 days of crawling**.
- A patch lasts **~14 days**, and §1.2 forbids pooling aggregates across patches.

**So L2 is not reachable on a single reference patch.** One region misses by ~3×; **pooled EUW+KR still misses by ~1.4×** (~20 days against a ~14-day patch). L1, at ~2.5 days pooled, fits with room to spare.

**Pooling is the only lever that moves L2 — and two regions is not enough.** The path, in order:

1. Crawl `euw1` + `kr` (Sprint 1) — deliberately the hardest pair to pool, hence the strongest test
2. Run the §5.3 agreement test once both clear n≥150 in all three bands
3. **If it passes**, widen to `eun1` / `tr1` / `ru` → ~20k/day/band → **~10 days, L2 fits**
4. **If it fails**, drop pooling, serve per-region, and L2 stays out of reach

Step 3 is the only thing that crosses the L2 line, and only step 2 justifies it. Widening before testing would be assuming the answer.

**The third band does not change this verdict either way** — both the requirement and the fill rate are per-band, so the ratio is identical to the two-band case. Three bands cost more total API budget; they do not push L2 further out of reach. What they *do* change is the n=150 floor, which now has to clear in three buckets instead of two before a champion appears at all — expect a sparser page early on.

This does not break the plan. §5.2 already designs for it with the two-layer metric, where "L1 always ships" and L2 is explicitly "where n allows." But treat L2 as **a bonus that may never trigger**, not a milestone to schedule against. Concretely:

- Phase 5's gate must be satisfiable by **L1 + monotonicity alone**. If your exit criteria secretly assume L2 exists, Phase 5 will never exit — that is R1 wearing a disguise.
- If you want L2 reachable, that is a decision to raise ingest rate or narrow scope (one role, or back to two bands) — and it belongs in **Phase 0**, frozen, not discovered at Phase 5.
- Suppress under n=150 and show Data Dragon's `info.difficulty` instead, **labelled a designer estimate, not data.**

> **Where the third band actually pays off is L1, not L2.** Monotonicity costs zero extra rows beyond what L1 already needs — it is a pivot over `agg_champion_band` — and it arrives at ~5 days along with L1 itself. So the analytical benefit of three bands lands early and cheaply, while the extra cost falls on the L2 tier you were unlikely to reach regardless. That asymmetry is what makes the trade a good one.

> Showing confidence intervals where lolalytics shows a bare percentage is a differentiator, not a compromise. An honest empty state beats a confident wrong number.

---

## 5. Gate checklists — copy these into issues as you reach them

### Gate 0 → 1
- [ ] Platform, bands, roles, queue, reference patch written in README
- [ ] **Three bands documented**: `LOW` = Gold–Platinum, `MID` = Emerald–Diamond, `HIGH` = Master+
- [ ] **Uncovered tiers (Iron/Bronze/Silver) stated in the README** as a deliberate scope choice
- [ ] `tier_band` enum declared `('LOW', 'MID', 'HIGH')` in that order
- [ ] Migration includes `tier_band`, `perk_ids`, `final_items`
- [ ] **Corpus platform (`euw1`) and regional route (`europe`) stored as separate config values** — collapsing them is the API's most common 404
- [ ] **Corpus region and viewer region are distinct settings** — the crawler reads only the corpus; users may be from any region
- [ ] `platform` is a column on `lane_matchup` and a `GROUP BY` key on every aggregate, so `kr` stays additive later
- [ ] `is_corpus` on `match`, defaulting FALSE, and every aggregate filters on it (R13)
- [ ] Crawler capped at ~80% of each rate-limit window on the corpus route, leaving headroom for viewers (R14)
- [ ] **Reference patch pinned (`16.17`) and the §9.1 rollover policy written down**; `patch_state` in the first migration
- [ ] `patch` derived from `info.gameVersion`, never from config
- [ ] §0.2 Definition of Done pasted into the README where you'll see it

### Gate 1 → 2  *(this is the Sprint 1 gate — see `SPRINT_1_PLAN.md` §5)*
- [ ] 8 hours unattended, process still alive, row count still growing
- [ ] Restart resumes with zero duplicate rows
- [ ] ≥ 3,000 matches, **all six `platform × band` slices non-empty** — each region ≥30% of total, no band under ~15% within its region
- [ ] A real 429 in the logs, followed by a sleep, not a stack trace

### Gate 2 → 3
- [ ] A full week unattended, no intervention beyond key rotation
- [ ] Corpus B accumulating **in all three bands** (timelines parsed, blobs discarded)
- [ ] Disk usage flat and predictable — *this is the one that catches you*, because a timeline is 1–3 MB and persisting blobs fills a disk quietly
- [ ] Ingest rate measured per band and sane (not dramatically below ~5k/day/band)
- [ ] **Band ratios stable and comparable** — one band lagging badly points at the seeder, not the limiter
- [ ] ADR-001 (monolith over microservices) and ADR-002 (denormalised `lane_matchup`) written **while the reasoning is fresh**

### Gate 3 → 4
- [ ] Someone who doesn't know what you're building got a result without asking a question
- [ ] Matches cached globally on `match_id`, **not per user** — two visitors may have played the same game
- [ ] **Viewer region resolved without asking** — tagline hint, then probe, then cache `puuid → route` for 30 days (P3-1b). The user still types only their Riot ID.
- [ ] A viewer from outside the corpus region gets a working report, and **the baseline region is named on it**
- [ ] On-demand writes leave `is_corpus = FALSE`; confirm the aggregates' row counts don't move after a viewer lookup
- [ ] Long pulls run as background jobs with progress polling (1,000 matches ≈ 20 min — it cannot be request/response)

### Gate 4 → 5  ← **the most important gate in the plan**
- [ ] Live URL exists
- [ ] Every page renders with the Riot API completely unreachable
- [ ] 3–5 pre-ingested demo matches on the landing page — one click, no LoL account
- [ ] Smoke-tested in a private window with **no API key configured**
- [ ] k3s: Deployment, Service, Ingress + TLS, Secret, PVC, probes, resource limits, CronJob for the crawler

### Gate 5 → 6
- [ ] Every number on a popular champion's counter list is explainable, including why some are suppressed
- [ ] `n` and 95% CI displayed on every claim
- [ ] **`LOW` still present in the gap computation for every viewer** — the floor rule does not reach this endpoint (§6.1.2). Verify by requesting the counters API as a `MID` user and confirming `gap` is non-zero and `wr_low` is populated.
- [ ] **§5.3 agreement test run, and its pass rate published** — the empirical verdict on "major servers are comparable," which is the premise pooling rests on. The test is a practical equivalence test (the whole 95% difference interval inside a 5 pp margin), scoped to exactly EUW and KR, so a third corpus platform cannot change it.
- [ ] Poolable champions serve the pooled `MAJOR` baseline; non-poolable ones serve `euw1` and carry a visible **region-sensitive** flag
- [ ] Every baseline names its source on screen — "EUW + KR combined" or "EUW" — never an unlabelled number
- [ ] All three per-band winrates returned and shown as a progression, not just the delta
- [ ] **Trap badge requires the lower 95% bound of `HIGH − LOW` above 3% AND `monotonic`** — a big non-monotonic gap gets no badge, and neither does a big gap whose interval reaches below the threshold
- [ ] **An `ACTIVE` patch below the corpus threshold is not served** — `patch_state.status` alone does not qualify a slice; it falls back to the newest qualifying patch
- [ ] The gate is satisfied by **L1 + monotonicity alone** (see §4)

### Gate 6 → 7
- [ ] Ten of your own games hand-checked, and you agree with the ranked output
- [ ] **`laning_end_s` computed and gating every detector** (§6.0) — pick a game where your turret fell early and confirm no detector fires on the post-lane window
- [ ] Fixed checkpoints (CS@10, CS@14) **unchanged** — `laning_end_s` gates and explains, it never becomes the measurement window
- [ ] Lane-end shown as context: *"your lane ended at X; matchup median is Y"*
- [ ] **Band-window chart** shipped: your curve plus every baseline at or above your floor, **next rung emphasised**, ceiling de-emphasised — *the gap to the next rung is the coaching, the ceiling is context*
- [ ] **Floor rule verified per band** — a `MID` viewer sees no `LOW` line, number, or detector citation anywhere in the report; a `HIGH` viewer sees only `HIGH`; **a `LOW` viewer still sees all three** (the floor removes only bands beneath the viewer)
- [ ] **Gap-gated ceiling working** (§6.1.4) — pick one champion with a small Executability Gap and one with a large gap, and confirm the `HIGH` line is drawn solid-and-targeted for the first, thin-and-contextual for the second
- [ ] Missing or suppressed gap falls back to the thin default, and never blocks the chart from rendering
- [ ] Floor enforced in the **query**, not the component (P6-1) — confirm by checking the API response, not the rendered page
- [ ] Chart renders correctly at 3, 2, and 1 baselines — no empty series, no leaked lower band
- [ ] Suppression stated, not silent — the banner names which bands are excluded and why (§10)
- [ ] Band auto-detected, displayed, overridable; **`LOW` is the default for unknown or uncovered rank**, labelled a target rather than a peer baseline
- [ ] README states plainly what the tool cannot detect
- [ ] Copy is framed as "here's where your game diverged from the baseline," never "here's what you did wrong"

### Gate 7 → v1
- [ ] Every claim carries `n_players`, `n_games`, and a CI
- [ ] Clusters (3+ players) reported, never a single player
- [ ] Every item, rune, and build-path aggregate is sourced only from `HIGH` band rows; verify the
      SQL filter, not just the page label
- [ ] Nothing on the page reads as advice — the §7.2 framing is in the copy, not a footnote

---

## 6. The regression rule

> **A phase is done when its exit criteria are met AND the previous phase still works.**

This is the half of the gate system that is easy to drop, and it is what stops the project turning into a pile of half-working features. Practical form — before declaring any gate passed, re-run the *previous* gate's checklist:

- Reaching Gate 5 means re-confirming the site still renders with the API unreachable (Gate 4).
- Reaching Gate 3 means re-confirming the crawler still runs unattended (Gate 2).
- Every gate from 2 onward means re-confirming the crawler is **still running at all**. Check the row count.

The cheapest version of this is a single dashboard query you run before every gate review:

```sql
SELECT band,
       max(ingested_at)                                                  AS last_ingest,
       count(*) FILTER (WHERE ingested_at > now() - interval '24 hours') AS last_24h,
       count(*)                                                          AS total,
       round(100.0 * count(*) / sum(count(*)) OVER (), 1)                AS pct
FROM match
GROUP BY band
ORDER BY band;
```

Two failure modes to read off it: if `last_ingest` is stale, nothing else on the gate checklist matters — fix that first. If one band's `pct` is drifting downward run over run, the seeder is starving it, and every patch that passes with it starved is a slice you cannot rebuild (§1.1).

---

## 7. v1 Definition of Done tracker

v1 ships when **all six** are true. Binary, no judgement calls (§0.2):

| # | Criterion | Earliest phase that can satisfy it |
|---|---|---|
| 1 | A stranger with no LoL account opens the URL and sees a working report in one click | Phase 4 (P4-2 demo matches) |
| 2 | They enter their own Riot ID and get a laning report on a current-patch game | Phase 6 |
| 3 | Every statistic displays its sample size | Phase 5 onward, enforced everywhere |
| 4 | Every page renders with the Riot API completely unreachable | Phase 4 (P4-1 snapshot mode) |
| 5 | `git clone && docker compose up` reproduces the whole stack | Phase 1 — **keep it true, don't retrofit** |
| 6 | README states plainly what the tool cannot detect | Phase 6 (§6.2) |

Nothing on that list is about features. Everything on it is about whether the thing is real. **Add features after, not before.**

---

## 8. Descope rules — decided now, while it's cheap

Deciding these in advance is what stops a thin sample turning into an argument with yourself later.

| If this happens | Then do this | Never do this |
|---|---|---|
| Ingest rate far below ~5k/day/band | Fix the rate limiter first — it's the likely cause and it's silent | Wait it out and hope |
| Pair samples stay under n=1,000 | Ship L1 + monotonicity only; show Data Dragon difficulty, labelled as a designer estimate | Ship L2 without CIs |
| A patch lands mid-build | Keep the reference patch pinned; new patch is a *new* slice | Pool aggregates across patches |
| **Three bands too slow to fill** | Drop `MID` first, not `LOW` or `HIGH` — the gap is `HIGH − LOW`, so dropping either endpoint destroys the core metric, while dropping `MID` only costs the monotonicity check and the next-rung baseline. Write the change in the README. | Silently mix bands into one aggregate |
| **A band starves** | Fix the seeder's round-robin before crawling further; the starved patch-slice is already unrecoverable, so protect the next one | Ship a gap computed from unbalanced bands |
| **A champion clears n=150 in only 2 of 3 bands** | Suppress it — `HAVING count(*) = 3` | Compute the gap from the two bands that happen to qualify |
| **Tempted to crawl `LOW` less because most viewers won't see it** | Nothing. Collection is viewer-independent (R11). `LOW` is half the gap metric. | Let a display rule reach the crawler |
| **A `MID` viewer's report looks thin with only two baselines** | That is the rule working. Fill the space with the MID→HIGH gap, not with a `LOW` line. | Restore `LOW` "for context" |
| A detector fires on something you know wasn't a mistake | The threshold is wrong — fix it (P6-4) | Ship it and let users decide |
| A feature is fun but ungated | It waits. Current phase exits first, previous phase still works | Start it "while thinking about" the current one |

---

## 9. Status log — update at each gate

| Phase | Gate passed? | Date | Notes / what was still broken |
|---|---|---|---|
| 0 — Decisions | ✅ | 2026-09-09 | Six values frozen in `README.md`; see `SPRINT_1_PLAN.md` §S1-A |
| 1 — The pipe | 🔄 | — | Sprint 1. Code complete, deployed to a droplet, ≥3,000 matches, balanced across all six slices, restart-safety proven. **Still open:** the 8-hour unattended run (in progress since 2026-09-09 07:08:48 UTC) and a 429 observed in real logs (needs deliberate induction — see `SPRINT_1_PLAN.md` §S1-I). S1-B (Personal key application) also still not filed. |
| 2 — Self-sufficient | 🔄 | — | Sprint 2. All four tasks (S2-A requeue, S2-B ingest-rate script, S2-C/D Corpus B, S2-E ADRs) code-complete and merged to `master` (`90f0fd6`), after two review passes caught and fixed nine real bugs — see `SPRINT_2_PLAN.md` §9 for the full causal history. **Nothing has been deployed or run yet** — every operational item on the exit gate (Corpus B actually accumulating, disk measured, ingest rate reviewed, a real requeue observed) is still open. |
| 3 — Deep History | ☐ | | Planned in `SPRINT_3_PLAN.md`. Do not start until Phase 2's gate is fully met, not just code-complete. |
| 4 — **Deploy** | ☐ | | The reordering that matters most |
| 5 — Counters | ☐ | | L1 + monotonicity; L2 only if n allows |
| 6 — Laning Report | ☐ | | 10 hand-checked games |
| 7 — Outliers | ☐ | | Divergence, never prescription |
| **v1 Definition of Done** | ☐ | | All six of §7 above |

---

## 10. The one-line summary

> **Sprint 1 starts the crawler. Everything else in the plan is downstream of the crawler having been running for a while — so the only real failure mode is not starting it, or letting it stop.**
