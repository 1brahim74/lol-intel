# LoL Laning Intelligence — Build Plan (v5)
**Solo · open-ended timeline · gated by shipped state, not by dates**

*v4 changes: dates and hour budgets removed. Phases now have entry/exit criteria instead of week numbers. Deploy moved much earlier. Two constraints kept because they're physics, not scheduling — see §1.*

*v5 changes: **three bands instead of two** — `LOW` (Gold–Platinum), `MID` (Emerald–Diamond), `HIGH` (Master+). This costs 1.5× the crawl for equal depth and makes §1.2 worse, and buys two things two bands cannot produce: a **monotonicity test** that separates real executability gaps from sampling noise (§5.1), and a **next-rung baseline** that makes the coaching in P6-6 actionable instead of demoralising. Sample math in §5.2 and the `tier_band` enum in §8 updated accordingly.*

*v5.1 changes: **the band floor rule** (§6.1.1) — a viewer is never shown a band below their own, so a `MID` player sees no `LOW` data. Scoped deliberately in §6.1.2: it governs personalised baselines (Phase 6) only, and must never reach collection or the Executability Gap, both of which require `LOW` unconditionally. P6-6 becomes a variable-width band-window chart; the default band for unknown rank changes from `MID` to `LOW`. Note that the floor removes only bands **beneath** the viewer — a `LOW` viewer still sees all three.*

*v5.2 changes: **gap-gated ceiling** (§6.1.4) — the `HIGH` baseline is drawn solid and framed as a second legitimate target when the champion's Executability Gap is small, because a low gap means Master+ timings are not skill-gated and are therefore copyable. Reuses `agg_champion_gap`; no new data.*

---

## 0. What replaces a deadline

An open-ended personal project needs a stopping rule, or "proper product" becomes a moving target and the thing is never finished. Two mechanisms replace the calendar:

### 0.1 Ship gates

**A phase is not done when the code works. It is done when the exit criteria are met and the previous phase is still working.** No phase starts until the one before it exits. This is the whole scheduling system.

### 0.2 Definition of Done for v1 — binary, no judgement calls

v1 ships when **all** of these are true:

- [ ] A stranger with no LoL account opens the URL and sees a working report in one click
- [ ] They enter their own Riot ID and get a laning report on a current-patch game
- [ ] Every statistic on the site displays its sample size
- [ ] The site renders every page with the Riot API completely unreachable
- [ ] `git clone && docker compose up` reproduces the whole stack from scratch
- [ ] The README states plainly what the tool cannot detect

Nothing on that list is about features. Everything on it is about whether the thing is real. Add features after, not before.

---

## 1. The two constraints that survive removing the deadline

These are not schedule pressure. They don't relax with more time — **one of them gets worse.**

### 1.1 [Certain] Un-crawled data is gone permanently

Riot serves you the present. Games played on the current patch are collectable now and never again in the same form. There is no backfill for a patch you skipped.

So: **the crawler runs before anything else is built.** Not because of a deadline — because a month of not-crawling is a month of data that no amount of later effort recovers. Build the pipe, start it, then take as long as you like on everything else while it fills.

### 1.2 [Certain] A longer timeline makes patch fragmentation *worse*

Patches land roughly every two weeks. Item stats, rune values, and champion kits change with them, so aggregates cannot be pooled across patches — an item-timing p50 from three patches ago is comparing against items that no longer exist.

If the build phase spans six patches, your data is split six ways and each slice is thin. **This is the one thing that gets harder the longer you take.** Two mitigations, both mandatory:

1. `patch` is a column on every table, and no aggregate ever crosses it.
2. **Pick a "reference patch" and crawl it hard.** Better to have one deep, current slice than six shallow ones.

**Three bands make this mitigation more urgent, not less.** Every aggregate is now split `patch × band` three ways instead of two, so the same crawl produces slices two-thirds the depth. The reference-patch discipline is what keeps that survivable.

### 1.3 The one external clock

The Riot Personal App application takes roughly ten business days. Nothing depends on your schedule here — file it early because it costs twenty minutes and the waiting is dead time you can spend crawling on a dev key anyway.

---

## PHASE 0 — Decisions before any code

Getting these wrong means a full re-crawl later. They are cheap now and expensive after ten thousand rows land.

- **Corpus platforms:** a **config list** — **`euw1`** (route `europe`) and **`kr`** (route
  `asia`). These are the only regions the crawler touches and the source of every baseline.
  Chosen on the editorial judgement that major servers' lane outcomes depend less on raw
  mechanical outplay; NA, BR and smaller servers are excluded on that basis.

  **Pooled only where proven** (§5.3). EUW and KR are deliberately the hardest pair to pool,
  which makes them the strongest test of the "majors are comparable" premise. Rate-limit
  buckets are per-region, so a second region is roughly a free parallel crawl — ~2× fill.

- **Viewer platform:** **any region.** A user's own matches are fetched on demand from their
  own region and compared against the EUW baseline. **There is no region lock on users.**

  These are two different settings that must never be conflated. The crawler reads only the
  corpus platform; on-demand lookups read only the viewer's. Conflating them either
  region-locks the product or poisons the baselines — see §8's `is_corpus` and §10.

  **`kr` is deferred, not rejected.** Unlike a band, a corpus platform is additive later: EUW
  baselines stay valid, nothing backfills, nothing re-crawls. What makes the deferral cheap is
  that `platform` is a column on `lane_matchup` and a `GROUP BY` key on every aggregate from
  the first migration (§8).
- **Bands:** three, and only three.

  | Band | Tiers | Why it exists |
  |---|---|---|
  | `LOW` | Gold, Platinum | The population being coached |
  | `MID` | Emerald, Diamond | The **next rung up** — makes advice actionable, and makes the gap testable for monotonicity |
  | `HIGH` | Master, Grandmaster, Challenger | The ceiling the gap is measured against |

  Three, not five — every band multiplies the crawl, and this is already 1.5× the two-band cost. The third band is paid for by §5.1's monotonicity test and P6-6's next-rung baseline; a fourth would buy neither.
- **Roles:** TOP and MIDDLE.
- **Queue:** 420. **Reference patch:** pinned, written down.
- **Store from day one even though you won't use them for months:** `tier_band`, `perk_ids`, `final_items`. All three are free in the match summary. Forgetting any one of them means re-crawling everything.

**Exit:** the six decisions above are written in the README and you have stopped thinking about them.

---

## PHASE 1 — The pipe

> **Goal:** matches flow Riot → Postgres, resumably, unattended.

- **P1-1** File the Riot Personal App application. Dev keys deactivate every 24 h; Personal keys skip verification and suit a small-audience project exactly. Don't apply for Production — it requires a working prototype and public readiness.
- **P1-2** `docker compose` with Postgres + Redis. Alembic migration for §8.
- **P1-3** Riot client + dual-window rate limiter: **20/1s and 100/120s**, per-method counters (`rl:{region}:{method}`), reconcile against `X-App-Rate-Limit-Count` on every response. **429** → sleep exactly `Retry-After`. **403** → key expired, log loudly, exit non-zero. **404** → expected for old matches, skip silently. **5xx** → `min(2^attempt + rand(0,1), 60)`, cap 5 attempts, then `FAILED`. Unit-test with a fake clock — this is the component most likely to silently cost you weeks of crawl.

  **Reserve headroom for on-demand traffic.** Rate-limit buckets are per-region, and the
  crawler runs 24/7 on `europe` — the same bucket a EUW *viewer's* live lookup needs. A
  crawler at 100% of the window starves every user-facing request behind it, which at Phase 3
  looks like a site that hangs. **Cap the crawler at ~80% of each window on the corpus route**
  and leave the rest for viewers. Costs a fifth of the crawl rate; prevents the failure where
  the crawler and the product fight each other. This is cheap now and awkward to retrofit as a
  priority queue later, which is why it belongs in Sprint 1 rather than Phase 3.

  *(Viewer regions other than `europe` have their own buckets and need no reservation — they
  are not contended by the crawler at all.)*
- **P1-4** High-elo seeder: `league-v4` challenger + grandmaster + master, `RANKED_SOLO_5x5` → puuids tagged `HIGH`, LP stored in `player`. **Runs once per corpus platform** — the platform is a loop variable, never a constant, so widening the corpus later is a config edit.
- **P1-5** Sub-apex seeder: `league-exp-v4/entries/RANKED_SOLO_5x5/{TIER}/{I..IV}?page=N`, paginated. Sixteen tier/division combinations, mapped to two bands:
  - `GOLD` I–IV + `PLATINUM` I–IV → tagged `LOW`
  - `EMERALD` I–IV + `DIAMOND` I–IV → tagged `MID`

  *(`league-v4`'s apex endpoints only expose Master+ — `league-exp-v4` is the endpoint people miss, and it covers every tier uniformly, which is what makes a three-band seeder one loop instead of two code paths.)*

  **Seed round-robin across `platform × band`, not sequentially.** With two corpus regions that is **six slices**. Draining all of EUW before touching KR — or all of GOLD before EMERALD — means an interrupted crawl leaves deep slices and empty ones, and §1.1 says you don't get that time back. Worse for pooling specifically: the §5.3 agreement test needs *both* regions at n≥150 in *all three* bands, so a lopsided crawl produces no verdict at all rather than a weak one.
- **P1-6** Discovery: `match-v5/by-puuid/{puuid}/ids?queue=420&count=100&startTime=<patch epoch>` → `crawl_queue`, `ON CONFLICT DO NOTHING`.
- **P1-7** Save 3 real timelines to `tests/fixtures/` **before** writing any parser.
- **P1-8** Corpus A worker: summary → extract TOP + MID of both teams → write `match` + `lane_matchup` (with perks and final items) → mark DONE. One call per match.

  **Validate roles before writing.** `teamPosition` is Riot's *inference*, and it comes back empty or wrong on a real fraction of games — role swaps, invades, off-meta picks. Require **exactly one TOP and one MIDDLE per team**; otherwise mark the match `SKIPPED_ROLES` and write nothing. Do not attempt to re-infer the role from position data: that is a research project, and it would quietly become the whole sprint.

  **Count the skips and watch the rate.** A few percent is normal and fine. Above ~10% means the validation is too strict or the extraction is wrong, and you want to know that in Sprint 1 rather than at Phase 6.

  **Also filter remakes and early surrenders** — a game ending at 4 minutes has 0 CS at 10:00 and would poison every p50. Drop on `gameDuration` below ~5 minutes or `gameEndedInEarlySurrender`.
- **P1-9** Start it. **Leave it running for the rest of the project.**

**Exit:** crawler survives 8 hours unattended · restart resumes with zero duplicate rows · **≥3,000 matches across all six `platform × band` slices, none starved** (each region ≥30% of the total, and within each region no band under ~15% — a starved slice is a seeder bug, and it is much cheaper to find now than at Phase 5) · a 429 causes a sleep, not a crash.

---

## PHASE 2 — Make the crawl self-sufficient

> **Goal:** you stop babysitting it and it keeps working while you build everything else.

- **P2-1** Checkpointing, graceful shutdown, `FAILED` requeue with attempt cap, structured JSON logs.
- **P2-2** An ingest-rate query: matches/day **per band**. Watch it for a few days. If it's dramatically below ~5k/day/band, the rate limiter is wrong — find out now, not after a month of underfilling. **Also watch the ratio between bands**: three bands should fill at broadly comparable rates, and one lagging badly means the seeder, not the limiter.
- **P2-3** Corpus B worker (match + timeline, all three bands). Streaming parse → `timeline_frame` (incl. `current_gold`, `pos_x/y`), `item_event`, `lane_event`. **Never persist raw timeline blobs** — a timeline is 1–3 MB; keep the fixtures and discard the rest.
- **P2-4** ADR-001 monolith over microservices · ADR-002 denormalised `lane_matchup`. One page each, written while the reasoning is fresh. You will reuse both in interviews.

**Exit:** crawler runs a full week with no manual intervention beyond key rotation · Corpus B accumulating · disk usage is flat and predictable.

---

## PHASE 3 — First thing a stranger can use

> **Goal:** something real, on the internet, that isn't for you.

Deliberately the cheapest feature first: **Deep History** needs no timelines and no patch-matched baselines, so it works on data you already have.

- **P3-1** On-demand lookup: `account-v1/by-riot-id` → puuid (30-day Redis TTL) → `by-puuid/ids` (5-min TTL) → summaries. **Cache matches globally on `match_id`, not per user** — two visitors may have played the same game. **All rows written here set `is_corpus = FALSE`** (§8).

- **P3-1b** **Viewer region resolution — without asking the user.** Riot accounts are global,
  so `account-v1` resolves a Riot ID from any route; but `match-v5` is *not* global and needs
  the viewer's actual regional route. §10 allows the user to type only their Riot ID, so the
  region must be derived, never asked:

  1. **Tagline hint first.** `#EUW`, `#NA1`, `#KR` usually match the region. Try that route first — it is right most of the time and costs nothing when it is.
  2. **Probe on miss.** Try the remaining routes (`americas`, `asia`, `europe`, `sea`) with `by-puuid/ids?count=1`; the first non-empty result wins. Worst case 4 calls, once.
  3. **Cache `puuid → route` for 30 days**, alongside the puuid itself. Every later visit costs zero resolution calls.

  Taglines are user-settable and therefore a hint, never a source of truth — a `#EUW` tag on
  a KR account must resolve correctly, so the probe is the actual mechanism and the hint is
  only an ordering optimisation.

  A player with no ranked games on any route is **not an error**: say "no ranked games found
  for this Riot ID" rather than 404-ing, per §10.
- **P3-2** Background job scaffold (`job` table + worker + progress polling). 1,000 matches ≈ 1,010 calls ≈ 20 minutes; this cannot be a request/response cycle. Cap the on-demand pull at 100–200 games and let users opt into the full history.
- **P3-3** **Tilt curve**: winrate by game-index-within-session (session = games under 45 minutes apart), plus winrate by champion, role, and hour of day.
- **P3-4** Next.js shell: shadcn/ui, dark theme. Zero custom design work — the component library is the design.
- **P3-5** Page: Deep History. Riot ID in, progress bar, tilt curve and champion table out.

**Exit:** you can send the URL to someone who doesn't know what you're building and they get a result without asking you a question.

---

## PHASE 4 — Deploy

> **Goal:** it's live, and it stays live. **Do this before adding more features, not after.**

Deploying early is the single highest-value reordering in this plan. It converts "a project I'm working on" into "a thing that exists," and every later feature ships into something real instead of into a branch.

- **P4-1** **Snapshot mode.** The site serves entirely from Postgres. Live Riot calls only for fresh lookups, and gated behind a banner when the key is dead — never a 500. A public site backed by a key that expires every 24 hours is broken whenever anyone actually visits.
- **P4-2** **3–5 pre-ingested demo matches** on the landing page. A visitor with no LoL account sees the product work in one click.
- **P4-3** k3s on a VPS: Deployment, Service, Ingress + TLS, Secret, PVC, liveness/readiness probes, resource limits, and a **CronJob for the crawler** — which is what it always was. All directly CKA-examinable.
- **P4-4** Smoke test: open the site in a private window with no API key configured. Every page must render.

**Exit:** a live URL that renders every page with the Riot API unreachable.

---

## PHASE 5 — The Counter Finder

> **Goal:** your original insight, shipped.

### 5.1 The metric

> **Executability Gap(champion) = winrate(HIGH) − winrate(LOW)**
> **Trap Counter(A vs B) = lane_winrate(A vs B, HIGH) − lane_winrate(A vs B, LOW)**

A champion that counters B by +5% in Master+ and +0.5% in Gold is a statistical counter low-elo players cannot cash in. That gap is what nobody else surfaces.

### 5.1.1 What the third band buys: monotonicity

The gap itself is still `HIGH − LOW` — the widest spread carries the strongest signal, and `MID` does not belong in the headline number. `MID` earns its crawl cost as a **validator**:

> **Monotonic(x) ⇔ winrate(LOW) ≤ winrate(MID) ≤ winrate(HIGH)**, allowing for overlapping CIs.

A real executability effect is *gradual*: the better players get, the more of the champion's advantage they convert. It should climb through the middle band, not teleport past it.

| Shape | Reading |
|---|---|
| LOW < MID < HIGH | **Genuine executability gap.** Ships with confidence. |
| LOW < HIGH, MID off the line | **Suspect.** A real skill effect has no reason to skip a rung — more likely sampling noise or a band-specific meta artifact. Ship it flagged, or suppress it. |
| Flat across all three | No gap. Not a trap counter, just a champion. |

With two bands every gap is a straight line between two points, and **a straight line through two points always fits perfectly** — there is no residual, so there is nothing to test. The third point is what makes the claim falsifiable. This is the analytical payoff that justifies 1.5× the crawl; without it, the third band is just cost.

### 5.2 [Certain] The sample-size wall, and how to route around it

Winrate deltas have brutal error bars. At n=200 the standard error is ~3.5%, so a "4% advantage" is indistinguishable from noise. You need roughly **n≥1,000 per matchup per band**.

Now the pick-rate math: two champions at ~5% pick rate each meet in ~0.5% of games, so 1,000 pairings needs **~200,000 crawled matches per band**. That's a long crawl even with unlimited time — and patch churn (§1.2) means you can't just wait for it.

**So use a two-layer metric:**

| Layer | Metric | Per band | × 3 bands | At ~5k/day/band |
|---|---|---|---|---|
| **L1 — always ships** | Champion-level Executability Gap | ~25k | ~75k | **~5 days** |
| **L1.5 — cheap, high value** | Monotonicity flag (§5.1.1) | same rows as L1 | — | free |
| **L2 — where n allows** | Pair-level Trap Counter, with `n` and 95% CI | ~200k | ~600k | **~40 days** |

**Read that last row against a ~14-day patch.** L2 needs roughly forty days per band on a single patch that lasts two weeks, and §1.2 forbids pooling across patches. **L2 is therefore not reachable on one reference patch** — it misses by about 3×, and the third band does not change that verdict, because the requirement is per-band and so is the fill rate.

L1, at ~5 days per band, fits inside a patch with room to spare. So:

- **Phase 5's exit criteria must be satisfiable by L1 alone.** A gate that quietly assumes L2 is a gate that never opens — that is R1 wearing a disguise.
- Treat L2 as a bonus that may never trigger, not a milestone to plan against.
- If you want L2 to be reachable, that is a decision to raise the ingest rate or narrow scope (one role, or two bands again) — and it belongs in **Phase 0**, frozen, not discovered at Phase 5.

Suppress anything under n=150 and show Data Dragon's `info.difficulty` instead, **labelled as a designer estimate, not data**. Displaying confidence intervals where lolalytics shows a bare percentage is a differentiator, not a compromise.

> Note that n=150 now has to clear in **three** buckets rather than two before a champion appears at all. Expect a sparser page early on. An honest empty state beats a confident wrong number.

### 5.3 [Assumption — tested, not asserted] Cross-region pooling

Pooling `euw1` and `kr` into one baseline rests on a premise: that major servers are broadly
comparable at the same tier. That premise is **load-bearing** — the L2 sample math depends on
it — so it is measured rather than assumed.

**The test.** Per `(patch, role, champion, band)`, using the standard error of a difference in
proportions:

```
SE_diff = sqrt( p_euw(1-p_euw)/n_euw + p_kr(1-p_kr)/n_kr )
agree   = |p_euw - p_kr| + 1.96 * SE_diff <= 0.05
```

This is a **practical equivalence test, not a significance test.** `|p_euw - p_kr| < 1.96 *
SE_diff` only asks whether the two regions are statistically distinguishable, which is an
absence of evidence: with enough games a fraction of a point counts as "a difference", and a
small sample can hide a real one. Pooling needs the stronger statement — the whole 95% interval
on the difference fits inside a **5 percentage-point margin**, so the regions are interchangeable
in practice. 5 pp is the conservative default; no other contract names a margin.

A champion is **poolable only if it agrees in all three bands** — the same all-or-nothing rule
as the monotonicity check, and for the same reason: a claim that holds in two of three rungs
is not a claim.

The comparison is deliberately and **only EUW vs KR**, scoped before the regions are counted. A
third or fourth corpus platform is additive to collection, but it
can never change the verdict or strip it from a champion.

| Outcome | Baseline served | Presentation |
|---|---|---|
| Agrees in all 3 bands | Pooled `MAJOR` — larger `n`, tighter CI | "EUW + KR combined" |
| Disagrees in any band | `euw1` only | **"Region-sensitive"** flag |

**A failing champion is content, not a defect.** *"This champion performs measurably
differently in KR than in EUW"* is a real finding no aggregate site surfaces. Ship it as a
feature.

**Publish the pass rate.** The share of champions clearing the test is the empirical verdict
on the premise, and it belongs on the site: *"X% of champions agree with each other in EUW and KR
within the 5 pp practical margin."* Reporting it is the difference between an assumption and a
result.

**Designed fallback.** If agreement fails broadly, drop pooling and serve per-region. L1, the
Executability Gap, the monotonicity check and the whole of Phase 6 are unaffected — only L2's
already-slim odds get slimmer. Nothing is staked on the premise holding.

> ⚠️ **Two regions do not reach L2.** ~10k/day/band pooled → ~20 days for 200k, against a
> ~14-day patch: still short by ~1.4×. This configuration buys a *verified answer* on pooling.
> Widening to 4–5 majors (~10 days) is what crosses the line, and is only justified once the
> test has passed.

- **P5-1** `agg_champion_band` and `agg_matchup_band` materialised views (§8), nightly `REFRESH CONCURRENTLY`. Plus `agg_region_agreement` and the pooled views gated on it (§5.3).
- **P5-2** `GET /api/v1/counters/{championId}?role=&band=` — ranked by `winrate_LOW − 0.5`, returning `gap`, `n`, CI, **all three per-band winrates, and the `monotonic` flag** (§5.1.1). Return the three winrates even though the gap is only two of them; the page needs the shape, not just the delta.
- **P5-2b** ⚠️ **The floor rule does not apply to this endpoint** (§6.1.2). `wr_low` is an input to the gap, not a comparison to the viewer, so it is always computed and always returned. What changes per viewer is *emphasis*: highlight their own band's winrate, and let `wr_low` appear only inside the skill-gated explanation. **Do not add a band filter that drops `LOW` rows here** — it silently zeroes out `gap` for every champion.
- **P5-3** Page: enemy champion dropdown, role toggle, optional Riot ID for band auto-detection. **Trap badge when the lower 95% bound of `HIGH − LOW` is above 3% AND `monotonic`** — a large non-monotonic gap gets no badge, because a jump that skips the middle rung is more likely noise than a trap, and a gap whose interval reaches below the threshold is not evidence of one either. Show the three-band winrate progression as a sparkline; the shape is the evidence for the badge.

**Exit:** the counter list for a popular champion is defensible — you can explain every number on the page, including why some are suppressed. **Satisfiable by L1 + monotonicity alone; L2 is not required to pass this gate** (§5.2).

---

## PHASE 6 — The Laning Report

> **Goal:** the headline feature.

### 6.1 Detectors

Timeline frames arrive **once per minute** [Certain]. That resolution defines the feature. Rank by **estimated gold cost** — gold is the right unit and a natural sort key.

### 6.0 When laning actually ends

A fixed 0:00–14:00 window is wrong for any lane that ended early. If your outer turret falls at
8:00, everything after that is not laning — and a detector that doesn't know this will report a
"CS deficit at 14" against a player who correctly left to help elsewhere. That is a
false positive you would meet during P6-4 hand-checking and probably misdiagnose as a bad
threshold.

**Per-player field, computed at timeline parse time (P2-3):**

```
laning_end_s = min(
    first OUTER_TURRET destroyed in that player's lane, either team,
    840                                   -- 14:00 hard cap, never longer
)
```

The signal is a `BUILDING_KILL` timeline event carrying `laneType` and `towerType` — exact,
timestamped, unambiguous, and needing no position maths. **Add `BUILDING_KILL` to the events
captured in `lane_event`** (§8), and make sure at least one Sprint 1 fixture (P1-7) contains an
early tower.

> **V2, only if hand-checking shows it is needed:** a player leaving lane permanently — 3+
> consecutive frames outside their lane corridor. Deliberately deferred: at 1-minute
> resolution a roam-and-return is indistinguishable from a departure for two frames, and dead
> players' reported positions distort it, so it needs death-window exclusion to be
> trustworthy. The turret signal covers the dominant case on its own.

#### 6.0.1 It gates and explains — it does NOT become the measurement window

> ⚠️ **The fixed checkpoints stay.** CS@10 and CS@14 are comparable only because every player
> is measured at the same instant. If each player's window were their own `laning_end_s`, no
> two players' numbers would be comparable and every baseline in §6.1 would collapse.

| Use | Effect |
|---|---|
| **Gate detectors** | D2, D3, D6, D7 do not fire on a window that had already closed |
| **Cap counters** | Plates conceded (D7) counted only up to `laning_end_s` |
| **Explain** | *"Your lane ended at 9:12; the median for this matchup is 13:40"* — a real stat, and one no aggregate site shows |
| **Segment baselines** | `agg_matchup_timing` p50s computed over full-length lanes, so the reference is a normal lane |

Laning phase is therefore **0:00 → `laning_end_s`** for *attribution*, and still 0:00–14:00 for
*measurement*. Keeping those two ideas separate is the whole point.

| # | Detector | Signal | Gold estimate |
|---|---|---|---|
| D1 | Died with unspent gold | `current_gold` at last frame before a `CHAMPION_KILL` you lost | unspent × 0.5 |
| D2 | CS deficit at 10 / 14 | vs your-band p50 **and** next-rung p50 — never a band below your floor (§6.1.1) | deficit × ~22g |
| D3 | Late first back | inferred recall (fountain-radius position + purchases) vs band p50 | idle gold × time |
| D4 | Low-value back | backed under band p25 first-back gold | opportunity cost vs p50 item |
| D5 | Repeat lane deaths | `CHAMPION_KILL`, you as victim, inside your lane corridor | ~300g + tempo per death |
| D6 | Level 6 delay | `LEVEL_UP` vs band p50 | XP-deficit proxy |
| D7 | Plates conceded | `TURRET_PLATE_DESTROYED`, yours vs opponent's, **up to `laning_end_s`** | 175g per plate |
| D10 | Lane ended early | `laning_end_s` well below matchup p50 — evidence is the turret event itself | context, not gold-costed (D7 already prices the plates) |
| D8 | Biggest gold-swing window | minute of largest gold-diff drop vs laner, with the events inside it | the swing itself |
| D9 | Build path divergence | your purchase order vs matchup p50 | flag only, no number |

Nine detectors is a **rule engine, not ML** — every card can name the exact event that triggered it. Unexplainable output helps nobody improve.

**Every detector is gated on `laning_end_s` (§6.0).** A detector must never fire on a window
that had already closed — the commonest false positive in this design, and the one most likely
to make you distrust a threshold that was actually fine.

**Every detector that references a band baseline (D2, D3, D4, D6) obeys the floor rule.** "Band p50" always means the viewer's own band or higher, never a band beneath them. No detector may fire on, or cite, a comparison to a lower band — including the tempting case of a `MID` player having a bad enough game to fall below `LOW` p50. That comparison is vivid but it is not actionable: the corrective action is identical whether they fell below `LOW` p50 or merely below their own, so the only thing the lower number adds is humiliation. §6.2's framing rule ("where your game diverged from the baseline," never "what you did wrong") settles it.

### 6.1.1 The band window: floor rule + next-rung rule

Every personalised comparison is drawn from a **window** over the three bands. The window has a floor and a target.

> **Floor rule — [normative]. Never show a viewer a band below their own.**
> **Next-rung rule — [normative]. The band immediately above the viewer is the target the coaching is written against.**

Together:

| Viewer's band | **Bands shown** | Floor (their baseline) | Next rung — the target | Ceiling | **Bands hidden** | Baselines drawn |
|---|---|---|---|---|---|---|
| `LOW` | **LOW + MID + HIGH** | LOW p50 | **MID p50** | HIGH p50 | **none** | 3 |
| `MID` | **MID + HIGH** | MID p50 | **HIGH p50** | *same as next rung* | `LOW` | 2 |
| `HIGH` | **HIGH** | HIGH p50 | — (they are the ceiling) | — | `LOW`, `MID` | 1 |

> **Read the "bands hidden" column carefully: a `LOW` viewer loses nothing.** The floor only ever removes bands *beneath* the viewer, and nothing in this dataset sits beneath `LOW`. `HIGH` is always visible to a Gold–Platinum player. What the next-rung rule changes for them is **emphasis** — `MID` is the bold "aim here" line — not visibility. Emphasis and visibility are different levers, and only visibility is governed by the floor.

**Why the floor exists.** A band below the viewer is not a target, not a peer group, and not actionable. Telling an Emerald player they are above the Gold median is flattery, not coaching — it is a number that cannot change what they do next. Worse, it is *reassuring*, so it actively competes for attention with the MID→HIGH gap that is the actual finding. Every pixel spent on a band beneath the viewer is a pixel not spent on the one above them.

**Why the next rung exists.** The direct fix for the problem the plan already identified: telling a Gold player what Master+ does is demoralising and unactionable. Telling them what Emerald does is a target they can reach this season.

Two bands could express neither rule — `LOW`'s only comparison was the ceiling, and there was no band below anyone to suppress. Both are things the third band buys.

#### 6.1.2 The one place the floor rule must NOT apply

> ⚠️ **The floor rule governs personalised baselines only (Phase 6). It does not govern collection, and it does not govern the Executability Gap (Phase 5).**

Three separate layers, and conflating them breaks the product:

| Layer | Does the floor apply? | Why |
|---|---|---|
| **Collection** (Phases 1–2) | **No.** Crawl all three bands, always, at full rate. | `LOW` rows are inputs to a champion-level metric, not to one viewer's report. Under-crawling `LOW` is unrecoverable (§1.1). |
| **Population stats** (Phase 5) | **No.** `Gap = wr(HIGH) − wr(LOW)` needs `LOW` by definition. | Suppress `LOW` here and the gap — the entire original insight — cannot be computed at all. |
| **Personal baselines** (Phase 6) | **Yes.** Floor at the viewer's band. | This is the coaching surface, and a band below the viewer has nothing to teach them. |

For a `MID` viewer on the Phase 5 counter page, the resolution is **presentation, not suppression**: the highlighted winrate is `wr_mid` (theirs), `wr_high` is shown as the ceiling, and `wr_low` appears only *inside* the explanation of why a champion is flagged skill-gated — never as a headline number compared against them. The gap is a property of the champion, not a comparison to the viewer, and the copy must read that way.

#### 6.1.3 Resolving the viewer's band

The floor is the **effective** band — detected or overridden, whichever is in force. That keeps one rule instead of two.

| Case | Effective band | Note |
|---|---|---|
| Rank detected, in a covered tier | That band | The normal path |
| Manual override | The overridden band | Overriding *downward* is allowed; it widens their window, and that is their choice to make |
| Iron / Bronze / Silver (uncovered) | `LOW` | `LOW` is *above* them, so label it "a target, not your peer baseline" — do not present it as their own p50 |
| Unranked or undetectable | `LOW` | **Floor low when uncertain** — see below |

**Floor low when the band is uncertain.** An over-inclusive window is merely noisy, and the viewer can see the extra bands and raise the floor themselves. An under-inclusive window silently omits the comparison they needed, and they cannot tell it is missing. Asymmetric costs, so err downward.

#### 6.1.4 Gap-gated ceiling: when `HIGH` is a target, not just context

De-emphasising the ceiling by default is right *on average* and wrong for a specific, identifiable set of champions — and we already compute the number that identifies them.

**The Executability Gap measures how much of a champion's advantage is unlocked by skill.** So it also answers a Phase 6 question: *is the `HIGH` baseline transferable to this viewer?*

- **Small gap** — Master+ players are not converting this champion meaningfully better than Gold–Platinum players. Their timings are not gated behind mechanics the viewer lacks, so the `HIGH` curve is **directly copyable**. Burying it as "context" throws away usable advice.
- **Large gap** — `HIGH`'s numbers rest on execution the viewer does not yet have. The curve is genuinely context, and presenting it as a target is the demoralising failure mode §6.1.1 exists to prevent.

| Executability Gap for this champion | Ceiling line | Framing |
|---|---|---|
| **< ~2%** (not skill-gated) | Solid, same weight as the next rung — a **second legitimate target** | *"Master+ players don't convert this champion much better than your band does. Their timings are a fair target."* |
| ~2–5% (mild) | Thin — default context | *"Master+ shown for reference."* |
| **> ~5%** (strongly skill-gated) | Thin or dashed, explicitly labelled unreachable | *"Master+ players convert this champion far better than Gold–Platinum. Read their curve as context, not a target."* |

This reuses `agg_champion_gap` (§8) and needs **zero additional data** — the same number that drives the Phase 5 trap badge drives the Phase 6 ceiling treatment. It is also the answer to an obvious objection: a blanket "always de-emphasise the ceiling" rule is condescending on exactly those champions where the ceiling is reachable.

> ⚠️ **Honesty constraint.** The gap is a champion-level **winrate** figure; this chart shows a matchup-level **CS/gold curve**. They are correlated, not identical. So the gap may govern **emphasis and copy only** — never present it as a computed claim about the curve itself, and never write "you can reach Master+ CS on this champion" as though it were measured. The defensible sentence is about conversion rates, which is what was actually measured.

**Ordering note:** this makes Phase 6 depend on a Phase 5 aggregate. That is free — Phase 5 already precedes Phase 6 in the gate ladder — but if the gap is unavailable for a champion (suppressed under n=150 in any band), **fall back to the thin default**. Never block the chart on a missing gap.

- **P6-1** `agg_matchup_timing`: p25/p50/p75 item timings, gold/CS/XP curves, **per band** (now three sets). **Load only the bands at or above the viewer's floor** (§6.1.1) — a `MID` request fetches two sets, a `HIGH` request one. Enforce the floor in the query that builds the report, not in the component that renders it: a band that never leaves the database cannot be leaked into the UI by a later refactor.
- **P6-2** D1–D9 as pure functions: `(match_data, baselines) → list[Detection]` with `gold_cost`.
- **P6-3** `POST /api/v1/review {riotId, matchId}` → detections sorted by gold cost.
- **P6-4** **Validation: hand-check 10 of your own games.** If a detector fires on something you know wasn't a mistake, the threshold is wrong. This is the only validation loop available to you and it's the difference between a coach and a noise generator.
- **P6-5** Page: Riot ID → visual match list (champion icon, KDA, W/L, time ago) → click → report.
- **P6-6** **Band-window chart** (not a fixed three-line chart — the line count varies with the viewer, §6.1.1): your gold/CS curve, plus every baseline at or above your floor. `LOW` viewers get three baselines, `MID` two, `HIGH` one. The **next rung is always the emphasised line**; the ceiling, where it is a separate line at all, is thin or dashed. *The gap between you and the next rung is the coaching; the ceiling is context.*

  **Ceiling weight is gap-gated (§6.1.4)**, not fixed: solid and framed as a second target when the champion's Executability Gap is under ~2%, thin when it is larger, with a thin fallback whenever the gap is unavailable.

  Two failure modes to design against: if the ceiling is the visually dominant baseline *on a strongly skill-gated champion*, you have rebuilt the demoralising chart with an extra line on it; and if the chart hardcodes three series, a `MID` viewer gets an empty or — worse — a `LOW` series that the floor rule says they must never see. **Build it as "render the window," never as "render three lines and hide some."** In practice: iterate over a list of bands, don't call a draw function once per named band.
- **P6-7** **Leak Profile**: run D1–D9 across their last 20 current-patch games, aggregate by detector, show the top 3 leaks with total gold cost and the specific games as evidence. One game's mistakes are noise; twenty games' are a signature. Reuses everything in P6-2, so it's nearly free.

### 6.2 What this cannot see — goes in the README

Overclaiming is how coaching tools lose credibility. State plainly: no wave management or freeze detection (minion positions aren't in the timeline; frames are 1/min) · no trading patterns or missed skillshots · no way to know whether you had vision when you died · no way to know whether a death was your fault, your jungler's, or a botlane roam.

Frame output as **"here's where your game diverged from the baseline,"** never **"here's what you did wrong."**

**Exit:** ten hand-checked games where you agree with the ranked output.

---

## PHASE 7 — The Outlier Build Finder

> **Goal:** the thing aggregate sites structurally can't show — the tails.

### 7.1 [Certain] There is no "rank 1 champion" endpoint

Riot publishes no per-champion leaderboard; the sites that show one compute it by crawling. **So do you, already** — `lane_matchup` stores `puuid` on every row, so top one-tricks are a `GROUP BY` over existing data at **zero additional API calls**:

```sql
SELECT puuid, count(*) AS games, avg(win::int) AS wr
FROM lane_matchup
WHERE band = 'HIGH' AND patch = :patch AND champion_id = :champ
GROUP BY puuid
HAVING count(*) >= 15
ORDER BY avg(win::int) * ln(count(*)) DESC
LIMIT 10;
```

Call them **"top observed one-tricks."** Your corpus is a sample of the ladder, not the ladder.

### 7.2 [Certain] The trap — and this is the most dangerous feature in the app

**You selected these players because they win.** Their winrate looking good is the selection criterion, not a finding. When a top one-trick wins 62% on a strange build, the data cannot distinguish *the build is strong* from *the player is strong and wins despite the build*. n=1 player is n=1.

**Never prescriptive. Always divergence:**

> *"3 of the top 10 Ahri one-tricks open Malignance instead of the standard Ludens line. Combined: 47 games, 59% (±14%). Standard: 2,140 games, 51.2% (±2.1%). The interval is too wide to call this better — it's a thing to try, not a thing to copy."*

Report a **cluster** where possible: 3+ players sharing a divergent path is weak evidence; one player is none. Print `n_players`, `n_games`, and the CI on every claim.

- **P7-1** OTP query + `player` join for LP context.
- **P7-2** Build fingerprint: modal keystone, modal first-3-item order. **Build, rune, and
  purchase-path aggregates use `band = 'HIGH'` only** (Master, Grandmaster, Challenger). LOW and
  MID remain inputs to win-rate gaps and monotonicity, but never contribute to a displayed build.
  This is a source rule, not presentation filtering: enforce it in the aggregate query.
- **P7-3** Divergence detection: fingerprint vs champion aggregate; group divergent players into clusters.
- **P7-4** Page, with the §7.2 framing baked into the copy — not a disclaimer at the bottom.

**Exit:** every claim on the page carries `n_players`, `n_games`, and a CI, and nothing on it reads as advice.

---

## 8. Schema

```sql
-- Order matters: Postgres enums sort in declaration order, so LOW < MID < HIGH
-- makes the §5.1.1 monotonicity check an ORDER BY instead of a CASE expression.
-- Get this right in the first migration: ALTER TYPE ... ADD VALUE after rows
-- exist is awkward and historically cannot run inside a transaction block.
CREATE TYPE tier_band AS ENUM ('LOW', 'MID', 'HIGH');
--   LOW  = Gold, Platinum
--   MID  = Emerald, Diamond
--   HIGH = Master, Grandmaster, Challenger

CREATE TABLE player (
    puuid         TEXT PRIMARY KEY,
    band          tier_band NOT NULL,
    tier          TEXT,
    division      TEXT,
    league_points INT,
    seen_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE match (
    match_id        TEXT PRIMARY KEY,
    platform        TEXT        NOT NULL,
    queue_id        INT         NOT NULL,
    patch           TEXT        NOT NULL,
    band            tier_band   NOT NULL,
    game_start      TIMESTAMPTZ NOT NULL,
    game_duration_s INT         NOT NULL,
    has_timeline    BOOLEAN     NOT NULL DEFAULT FALSE,
    -- TRUE only for rows written by the crawler from the corpus platform.
    -- On-demand viewer lookups (any region) write FALSE and are excluded from every
    -- aggregate. Defaults FALSE so a new write path cannot accidentally opt in.
    is_corpus       BOOLEAN     NOT NULL DEFAULT FALSE,
    ingested_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_match_patch_band ON match (patch, band) WHERE is_corpus;

-- One row per TOP/MID laner (4 per match). Denormalised deliberately:
-- the alternative is a self-join on every request. -> ADR-002.
CREATE TABLE lane_matchup (
    match_id       TEXT      NOT NULL REFERENCES match(match_id) ON DELETE CASCADE,
    participant_id SMALLINT  NOT NULL,
    puuid          TEXT      NOT NULL,
    role           TEXT      NOT NULL,          -- 'TOP' | 'MIDDLE'
    band           tier_band NOT NULL,
    patch          TEXT      NOT NULL,
    -- Denormalised from match, same reasoning as the rest of this table (ADR-002).
    -- v1 crawls only 'euw1', so every row carries the same value -- that is deliberate.
    -- Aggregates group by it from day one, so adding 'kr' later is a config entry plus a
    -- new crawl: no migration, no backfill, no re-crawl of existing rows.
    platform       TEXT      NOT NULL,
    champion_id    INT       NOT NULL,
    opponent_id    INT       NOT NULL,
    win            BOOLEAN   NOT NULL,
    gold_earned    INT       NOT NULL,
    cs             INT       NOT NULL,
    kills          SMALLINT  NOT NULL,
    deaths         SMALLINT  NOT NULL,
    assists        SMALLINT  NOT NULL,
    dmg_to_champs  INT       NOT NULL,
    vision_score   SMALLINT  NOT NULL,
    -- free in the match summary; forgetting these means a full re-crawl:
    primary_style  SMALLINT,
    sub_style      SMALLINT,
    keystone_id    INT,
    perk_ids       INT[],
    summoner1_id   SMALLINT,
    summoner2_id   SMALLINT,
    final_items    INT[],
    -- NULL until the Corpus B worker fills it from the timeline (§6.0).
    -- Corpus A rows stay NULL, and that is expected, not a gap.
    laning_end_s   SMALLINT,
    PRIMARY KEY (match_id, participant_id)
);
CREATE INDEX idx_matchup_lookup ON lane_matchup (platform, patch, band, role, champion_id, opponent_id);
CREATE INDEX idx_matchup_otp    ON lane_matchup (platform, patch, band, champion_id, puuid);
CREATE INDEX idx_matchup_puuid  ON lane_matchup (puuid);

-- Corpus B only
CREATE TABLE timeline_frame (
    match_id       TEXT     NOT NULL,
    participant_id SMALLINT NOT NULL,
    minute         SMALLINT NOT NULL,
    total_gold     INT      NOT NULL,
    current_gold   INT      NOT NULL,   -- D1
    xp             INT      NOT NULL,
    minions_killed SMALLINT NOT NULL,
    level          SMALLINT NOT NULL,
    pos_x          INT,                 -- D3, D5
    pos_y          INT,
    PRIMARY KEY (match_id, participant_id, minute)
);

CREATE TABLE item_event (
    match_id       TEXT     NOT NULL,
    participant_id SMALLINT NOT NULL,
    ts_ms          INT      NOT NULL,
    item_id        INT      NOT NULL,
    PRIMARY KEY (match_id, participant_id, ts_ms, item_id)
);  -- ITEM_PURCHASED only; UNDO resolved at parse time

CREATE TABLE lane_event (   -- CHAMPION_KILL, LEVEL_UP, TURRET_PLATE_DESTROYED, WARD_PLACED,
                            -- BUILDING_KILL (carries laneType + towerType -> laning_end_s, §6.0)
    match_id   TEXT     NOT NULL,
    ts_ms      INT      NOT NULL,
    event_type TEXT     NOT NULL,
    actor_id   SMALLINT,
    victim_id  SMALLINT,
    pos_x      INT,
    pos_y      INT,
    payload    JSONB
);
CREATE INDEX idx_lane_event ON lane_event (match_id, event_type);

CREATE TABLE crawl_queue (
    match_id   TEXT PRIMARY KEY,
    band       tier_band NOT NULL,
    corpus     CHAR(1)   NOT NULL DEFAULT 'A',
    status     TEXT      NOT NULL DEFAULT 'PENDING',
    attempts   SMALLINT  NOT NULL DEFAULT 0,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_queue_pending ON crawl_queue (status, corpus) WHERE status = 'PENDING';

CREATE TABLE job (
    job_id     UUID PRIMARY KEY,
    puuid      TEXT NOT NULL,
    status     TEXT NOT NULL DEFAULT 'QUEUED',
    total      INT  NOT NULL DEFAULT 0,
    completed  INT  NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
```

Metric views (Phase 5):

**`platform` is a grouping key on every aggregate**, exactly like `patch`. No aggregate ever
crosses a platform — per-region aggregates are computed first, and pooling happens only above
them, gated by §5.3. This is also what makes adding a third or fourth corpus region additive
rather than a migration.

> ⚠️ **Every aggregate filters `is_corpus`.** Viewer lookups write matches from arbitrary
> regions into the same tables, and those rows must never reach a baseline. Two reasons, and
> the second is the one that bites: their `platform` is wrong for the corpus, **and their
> `band` attribution is unreliable** — corpus matches are tagged from a seeded player of known
> rank, whereas in a viewer's match the other nine players' ranks are unknown. `platform`
> alone is not a sufficient guard, because a EUW viewer's own games would otherwise slip
> straight into the EUW baseline carrying a fabricated band.

```sql
CREATE MATERIALIZED VIEW agg_champion_band AS
SELECT lm.platform, lm.patch, lm.role, lm.champion_id, lm.band,
       count(*) AS n,
       avg(lm.win::int) AS winrate,
       1.96 * sqrt(avg(lm.win::int)*(1-avg(lm.win::int)) / count(*)) AS ci95
FROM lane_matchup lm JOIN match m USING (match_id)
WHERE m.is_corpus
GROUP BY 1,2,3,4,5 HAVING count(*) >= 150;

CREATE MATERIALIZED VIEW agg_matchup_band AS
SELECT lm.platform, lm.patch, lm.role, lm.champion_id, lm.opponent_id, lm.band,
       count(*) AS n,
       avg(lm.win::int) AS winrate,
       1.96 * sqrt(avg(lm.win::int)*(1-avg(lm.win::int)) / count(*)) AS ci95
FROM lane_matchup lm JOIN match m USING (match_id)
WHERE m.is_corpus
GROUP BY 1,2,3,4,5,6 HAVING count(*) >= 150;
CREATE UNIQUE INDEX ON agg_matchup_band (platform, patch, role, champion_id, opponent_id, band);
```

Cross-region agreement (§5.3) — computed from the per-region view, and the gate on pooling.
Scoped to exactly EUW and KR *before* the regions are counted, so widening the corpus does not
change this comparison or the pooled baseline until its agreement policy is expanded.

```sql
CREATE VIEW agg_region_agreement AS
WITH per_band AS (
  SELECT patch, role, champion_id, band,
         max(winrate) FILTER (WHERE platform = 'euw1') AS p_euw,
         max(n)       FILTER (WHERE platform = 'euw1') AS n_euw,
         max(winrate) FILTER (WHERE platform = 'kr')   AS p_kr,
         max(n)       FILTER (WHERE platform = 'kr')   AS n_kr
  FROM agg_champion_band
  WHERE platform IN ('euw1', 'kr')  -- exactly these two, before the count
  GROUP BY 1,2,3,4
  HAVING count(*) = 2          -- both regions cleared n=150 in this band
)
SELECT patch, role, champion_id,
       bool_and(
         abs(p_euw - p_kr)
         + 1.96 * sqrt( p_euw*(1-p_euw)/n_euw + p_kr*(1-p_kr)/n_kr )
         <= 0.05                   -- whole CI inside the practical margin
       ) AS poolable,          -- must hold in EVERY band, hence bool_and
       count(*) AS bands_compared
FROM per_band
GROUP BY 1,2,3
HAVING count(*) = 3;           -- all three bands comparable, or no verdict
```

`poolable = FALSE` is a **region-sensitive champion** — a finding to display, not a row to
hide. Champions absent from this view entirely lack the sample to judge either way, and fall
back to `euw1` like the failures do.

The Executability Gap and its monotonicity flag (§5.1.1) — one pivot over the view above.
A champion only appears here if it cleared n=150 in **all three** bands:

```sql
CREATE VIEW agg_champion_gap AS
SELECT platform, patch, role, champion_id,
       max(winrate) FILTER (WHERE band = 'LOW')  AS wr_low,
       max(winrate) FILTER (WHERE band = 'MID')  AS wr_mid,
       max(winrate) FILTER (WHERE band = 'HIGH') AS wr_high,
       max(winrate) FILTER (WHERE band = 'HIGH')
         - max(winrate) FILTER (WHERE band = 'LOW')          AS gap,
       -- monotone within noise: each rung at least as high as the one below,
       -- allowing a half-CI of slack so overlapping intervals don't fail it
       (max(winrate) FILTER (WHERE band = 'MID')
          >= max(winrate) FILTER (WHERE band = 'LOW')
             - max(ci95) FILTER (WHERE band = 'MID') / 2
        AND max(winrate) FILTER (WHERE band = 'HIGH')
          >= max(winrate) FILTER (WHERE band = 'MID')
             - max(ci95) FILTER (WHERE band = 'HIGH') / 2)    AS monotonic,
       min(n)                                                 AS n_min_band
FROM agg_champion_band
GROUP BY 1,2,3,4
HAVING count(*) = 3;   -- all three bands cleared n=150, or the champion is suppressed
```

---

## 9. Data limits to design around

[Certain] Match summaries are retained ~2 years; **timelines only ~1 year**. `by-puuid/ids` caps at roughly **1,000 IDs** (`start=1000` returns `[]`), 100 per call. Match IDs older than the retention window still appear in the list and **404 on fetch** — treat as expected, skip, don't retry.

**The harder limit is yours, not Riot's:** baselines are patch-pinned, so the mistake engine only runs on current-patch games. Deep history is summary-only and has no such limit — that split is why Phase 3 comes before Phase 6.

### 9.1 Patch rollover — what to serve on patch day

Patch-pinning has a hole this plan didn't previously close: **a brand-new patch has zero
data**, so "serve current patch only" means every aggregate is empty the day a patch lands,
and the mistake engine has nothing to compare against for days.

The fix is a **failover between patch slices, not a merge** — which is why it does not
violate §1.2's hard rule. Aggregates still never pool across patches; the site simply serves
one slice or the other.

| State | Meaning |
|---|---|
| `ACTIVE` | The patch currently served. **Exactly one at a time.** |
| `INCOMING` | Newest patch, being crawled, not yet served. |
| `RETIRED` | Superseded. Read-only for one cycle, then dropped. |

- **Promote** `INCOMING` → `ACTIVE` once it clears **≥25k matches in all three bands** (the
  L1 threshold, §5.2). Promotion is **global and atomic** — never a page mixing one champion
  on 16.18 with another on 16.17.
- **Retire with a one-cycle lag.** Do not drop the old slice at the moment of promotion: if
  the new slice is broken (bad parse, starved band), the retired patch is the only rollback.
  Drop `timeline_frame` / `item_event` / `lane_event` first — they are the disk cost — and
  let `match` / `lane_matchup` wait an extra cycle, since they are small.
- **Label it.** Every page names the patch its numbers come from, beside the sample size.
  Serving 16.17 three days into 16.18 is fine; serving it silently is not — and §0.2 already
  requires sample size everywhere, so patch belongs in the same chip.

On a ~14-day cycle at ~5k/day/band this yields roughly **5 stale-but-labelled days and 9
fresh days** per patch.

**The crawler needs no rollover logic.** `patch` is derived from each match's own
`info.gameVersion`, truncated to major.minor (`"16.17.123.4567"` → `"16.17"`) — **never from
config**. Matches self-label on arrival, so rollover is a *serving* decision over data that
is already correctly tagged. The only crawler-side concern is that discovery's `startTime`
tracks the `INCOMING` patch epoch.

**Schema addition** (belongs in the S1-C migration, not a later one):

```sql
CREATE TABLE patch_state (
    patch        TEXT PRIMARY KEY,
    status       TEXT NOT NULL DEFAULT 'INCOMING',  -- INCOMING | ACTIVE | RETIRED
    released_at  TIMESTAMPTZ,
    promoted_at  TIMESTAMPTZ,
    retired_at   TIMESTAMPTZ
);
-- At most one ACTIVE, enforced by the database rather than by discipline:
CREATE UNIQUE INDEX one_active_patch ON patch_state ((status)) WHERE status = 'ACTIVE';
```

---

## 10. Design rules

> **The user types exactly two things ever: their Riot ID, and a champion name.** Rank, role, region, matchup, match ID — all derived.

No match-ID field. No rank dropdown. No free text anywhere. Every free-text box is a place the product breaks.

Full flow: `account-v1` (1) + region resolution (0–3, first visit only, then cached 30 days) + `league-v4` (1) + match ids (1) + match (1) + timeline (1) = **5 calls steady-state, up to 8 on a first visit**. **A completed match never changes**, so cache reports in Postgres permanently on `(match_id, puuid)`; Riot ID → puuid for 30 days, match list for 5 minutes. Repeat visits cost zero Riot calls. Worth an ADR.

Three honesty banners, or users hit mystery failures: **cross-region baseline** (see below) ·
**TOP/MID only** (disable other rows with a tooltip, don't error) · **which band baseline is
in use**, with a manual override.

**The site is not region-locked.** Any player from any region gets their own data; only the
*baseline* is fixed to the corpus region. That replaces the old region-lock banner with a
disclosure, and it is a strictly better product — but it introduces a claim that must be
stated rather than assumed:

> **Rank names are not equivalent across regions.** Gold on one server is not the same
> standard as Gold on another, so the baseline is presented as a **named benchmark, not a peer
> group**. Every report says which region and band it compares against.

| ❌ Never | ✅ Always |
|---|---|
| "You're behind for your rank" | "You're behind the EUW Gold–Platinum median" |
| "Players at your level do X" | "The EUW Gold–Platinum baseline is X" |
| Baseline region unstated | Region named on every report, beside the sample size |

Because the comparison group is identical for every user, it behaves like a standardised
benchmark: it asserts nothing about who is equivalent to whom. That is a stronger position
than same-region comparison, which would have had to defend cross-region rank equivalence
implicitly and silently.

**Band coverage is its own honesty problem now.** The three bands cover Gold through Challenger, which leaves Iron/Bronze/Silver outside the dataset entirely. Say so on the input rather than silently bucketing a Silver player into `LOW` as though it were their peer group — `LOW` sits *above* them, so it is a target, and every detector would otherwise fire as if they were underperforming their own rank.

Rule: **auto-detect the band, show which one was chosen, allow an override, and label `LOW` as a target rather than a peer baseline for uncovered tiers.**

**`LOW` is the default when rank is unknown or uncovered** — it is the lowest covered band, so it produces the widest window under the floor rule (§6.1.1), and the viewer can raise the floor themselves. An over-inclusive window is visibly noisy; an under-inclusive one hides a comparison the viewer cannot know is missing.

**A fourth banner follows from the floor rule:** when bands are suppressed because the viewer sits above them, say so once — *"Baselines shown: Emerald–Diamond and Master+. Gold–Platinum is below your rank and excluded."* Silent omission looks like missing data and invites the bug report that the site "doesn't show all the bands."

---

## 11. Risks

Note that removing the deadline removes two risks and adds two.

| # | Risk | Likelihood | Mitigation |
|---|---|---|---|
| R1 | **Perpetual prototype — never "done" because "proper" is undefined** | **High** | §0.2 Definition of Done. Binary, no judgement calls. Deploy at Phase 4, before most features. |
| R2 | **Patch fragmentation from a long build window** | **High** | `patch` on every table, no aggregate crosses it, one deep reference patch rather than six shallow slices. **Three bands make this worse** — aggregates split `patch × band` three ways, so each slice is two-thirds the depth of the two-band version. |
| R9 | **A band starves and nobody notices until Phase 5** | Medium | Round-robin seeding (P1-5); per-band ingest ratio watched from P2-2; the Phase 1 exit gate requires all three bands non-empty and none under ~15% of total. |
| R10 | **Uncovered tiers (Iron–Silver) silently bucketed into `LOW`** | Medium | Baseline would sit above the player and every detector fires. Auto-detect, display, allow override, and label `LOW` as a target rather than a peer baseline (§10). |
| R11 | **The floor rule leaks into collection or into Phase 5** | **High** | Reads as an optimisation ("MID users don't need LOW, crawl less of it") and it destroys `Gap = wr(HIGH) − wr(LOW)`. §6.1.2 scopes it to Phase 6 explicitly; P5-2b forbids a band filter on the counters endpoint; the Phase 1 exit gate requires all three bands filled regardless of viewer. |
| R12 | **P6-6 hardcodes three baseline series** | Medium | A `MID` viewer then gets an empty series or a leaked `LOW` line. Build it as "render the window," never "render three and hide some" (P6-6). |
| R13 | **Viewer matches pollute the baselines** | **High** | On-demand lookups write matches from arbitrary regions with unreliable band attribution. `is_corpus` defaults FALSE and every aggregate filters on it (§8). `platform` alone is not a sufficient guard — a EUW viewer's own games would otherwise enter the EUW baseline carrying a fabricated band. |
| R14 | **Crawler starves on-demand traffic** | Medium | Both share the `europe` rate-limit bucket. Crawler capped at ~80% of each window on the corpus route (P1-3). Symptom at Phase 3 is a site that hangs rather than errors, so it is easy to misdiagnose. |
| R15 | **Cross-region baseline read as a peer comparison** | Medium | Rank names are not equivalent across regions. Baseline is framed as a named benchmark, region stated on every report, and the ❌/✅ copy table in §10 is normative. |
| R3 | Forgot to rotate the dev key → crawl stalls silently | High | Daily alarm until the Personal key lands; worker exits non-zero on 403; check row count daily. |
| R4 | Pair-level samples too thin for counters | High | Two-layer metric (§5.2). L1 always ships; L2 degrades with visible CIs. |
| R5 | Outlier Builds ships as prescriptive advice | High | §7.2 framing is mandatory and goes in the copy, not a footnote. |
| R6 | Frontend eats the project | High | shadcn/ui + Recharts. Zero custom design. |
| R7 | Site broken because the key expired | High | Snapshot mode + demo matches (P4-1, P4-2). |
| R8 | Feature creep with no budget to enforce against | **High** | The gate system: nothing new starts until the current phase exits and the previous one still works. |

---

## 12. First session checklist

- [ ] File the Riot Personal App application
- [ ] Confirm the dev key with one `curl`
- [ ] Repo created; `docker compose up` runs Postgres + Redis
- [ ] Daily key-rotation alarm set
- [ ] Phase 0 decisions written into `README.md` — platform, bands, roles, queue, reference patch
- [ ] Migration confirmed to include `tier_band`, `perk_ids`, `final_items` — the three re-crawl traps
- [ ] `tier_band` enum declared as `('LOW', 'MID', 'HIGH')` **in that order** — sort order carries the monotonicity check, and adding a value later is the expensive path
- [ ] §0.2 Definition of Done pasted into the README where you'll see it
