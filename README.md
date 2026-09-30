# LoL Laning Intelligence

A laning-phase analysis tool for League of Legends: it compares your early game against
patch-matched baselines from three skill bands and shows you where your game diverged.

Production access, deployment, page-editing, and aggregate-refresh instructions live in
[`docs/PRODUCTION_AWS.md`](docs/PRODUCTION_AWS.md). That runbook contains only non-secret access
metadata; private keys and `.env` values must never be committed.

> **Status: live at `laninglab.com` on AWS Lightsail.** Historical sprint plans
> remain in the repository; use the production runbook above for current
> operational facts.

---

## Phase 0 decisions — FROZEN

Changing any of these after the crawl starts means **re-crawling everything**. They are
settled. Stop thinking about them.

| Decision | Value |
|---|---|
| **Corpus platforms** (baselines) | **`euw1` + `kr`** — the only regions crawled |
| **Corpus routes** | `euw1` → `europe` · `kr` → `asia` (platform ID for league/summoner, regional route for `match-v5`) |
| **Pooling** | Pooled into one baseline **only where cross-region agreement is proven** — see below |
| **Viewer platform** (a user's own games) | **any region** — resolved per user |
| **Bands** | `LOW` = Gold, Platinum · `MID` = Emerald, Diamond · `HIGH` = Master, Grandmaster, Challenger |
| **Roles** | `TOP`, `MIDDLE` |
| **Queue** | `420` (Ranked Solo/Duo) |
| **Reference patch** | `16.17` — with rollover, see below |

### Two regions, two different jobs

This is the decision most likely to be misread later, so it is stated plainly:

| | **Corpus region** | **Viewer region** |
|---|---|---|
| What it is | Where baselines come from | Where a user's own matches come from |
| Value | `euw1`, fixed | Whatever the user plays on |
| Who reads it | The crawler (Sprint 1) | On-demand lookups (Phase 3, Phase 6) |
| Changes per user? | Never | Every user |

**The crawler only ever touches `euw1`. On-demand lookups only ever touch the viewer's own
region.** A player in NA, KR or SEA gets *their own* data pulled from *their own* region, and
is compared against EUW baselines. There is no region lock on who can use the site.

### Why these two regions

**Editorial judgement, recorded so it isn't re-litigated:** on major servers, lane outcomes
are believed to depend less on raw mechanical outplay and more on execution and macro, which
makes the patterns a coaching tool wants to teach show up more cleanly. NA, BR and the smaller
servers are excluded on that basis; the major servers are treated as broadly comparable.

**`euw1` + `kr` is deliberately the hardest pair to pool.** They have the most distinct
reputations of the majors, so they are the strongest possible test of the "majors are more or
less the same" premise. If agreement holds between EUW and KR, widening to EUNE/TR/RU later is
well-supported and mechanical. If it fails between EUW and KR, it would very likely have
failed anywhere — and better to learn that from two regions than from five.

> This premise is a **stated assumption, not a measured fact** — but unlike most such
> assumptions it is now **load-bearing** (pooling depends on it), so it is tested rather than
> asserted. See the pooling policy below.

### Pooling policy — pool only what agreement supports

Regions are crawled separately and **`platform` is a key on every aggregate.** A pooled
baseline is published *per champion*, and only where the regions demonstrably agree.

**The test.** For each `(patch, role, champion, band)`, compare the per-region winrates using
the standard error of a difference in proportions:

```
SE_diff = sqrt( p_euw(1-p_euw)/n_euw  +  p_kr(1-p_kr)/n_kr )
agree   = |p_euw - p_kr|  +  1.96 * SE_diff  <=  0.05
```

This is a **practical equivalence test, not a significance test.** The older `|p_euw - p_kr| <
1.96 * SE_diff` asks only whether the two regions are *statistically distinguishable*, which is
an absence of evidence: with enough games a fraction of a point is "a difference", and a thin
sample can hide a real one. Requiring the whole 95% interval on the difference to fit inside a
**5 percentage-point margin** asks the question pooling actually needs — are the two regions
interchangeable in practice? 5 pp is the conservative default; no other contract names a margin.

A champion is **poolable** only if it agrees in **all three bands** — the same all-or-nothing
rule used for the monotonicity check. Otherwise practical equivalence was not established, so it
is served per-region and flagged; this can mean a larger difference or an interval too wide to
establish pooling safely.

The comparison is deliberately and **only EUW vs KR**. A third corpus platform is additive to
collection, but excluded from this test before the regions are counted, so widening the corpus can
never change (or erase) a champion's verdict. It cannot contribute to the `MAJOR` baseline until a
separate agreement policy explicitly includes it.

| Outcome | Served as | Shown as |
|---|---|---|
| Agrees in all 3 bands | Pooled `MAJOR` baseline — bigger `n`, tighter CI | "EUW + KR combined" |
| Practical equivalence not established in any band | `euw1` baseline only | **"Region-sensitive"** flag |

**A champion that does not establish pooling is a finding, not a defect.** It needs an EUW-only
baseline because the data did not establish that the two regions can be pooled safely.

**Report the headline number.** The share of champions passing the agreement test is the
empirical verdict on the premise above, and it belongs on the site and in the README once
measured: *"X% of champions agree with each other in EUW and KR within the 5 pp practical
margin."*

**If agreement fails broadly**, that is a designed outcome, not a crisis: fall back to
per-region baselines, keep L1 and the Executability Gap exactly as they are, and drop pooling.
Nothing else in the product depends on it.

### What pooling does and does not unlock

| | One region | `euw1` + `kr` pooled | 4–5 majors pooled |
|---|---|---|---|
| Fill rate per band | ~5k/day | ~10k/day | ~20k/day |
| L1 (25k/band) | ~5 days | ~2.5 days | ~1.5 days |
| **L2 (200k/band)** | ~40 days ❌ | **~20 days ❌** | **~10 days ✅** |
| vs. a ~14-day patch | misses by 3× | **misses by ~1.4×** | **fits** |

> ⚠️ **Two regions do not unlock L2.** It gets close and still misses the patch window. This
> configuration buys a *verified answer* on whether pooling is legitimate; widening to four or
> five majors is what would actually cross the L2 line, and that step is only justified once
> the agreement test has passed.

### What this means for how comparisons are framed

EUW is a **named yardstick, not a peer group.** Rank names are not equivalent across regions —
Gold on one server is not the same standard as Gold on another — so the site must never imply
peer-equivalence:

| ❌ Never say | ✅ Say instead |
|---|---|
| "You're behind for your rank" | "You're behind the EUW Gold–Platinum median" |
| "Players at your level do X" | "The EUW Gold–Platinum baseline is X" |
| *(baseline region unstated)* | Baseline region named on every report |

Because the comparison group is fixed and identical for every user, it works like a
standardised benchmark: it claims nothing about who is equivalent to whom, and every user is
measured against the same thing. That is a stronger honesty position than same-region
comparison would have been.

### Adding more regions later

Corpus platforms are a **config list**, and adding one is additive — existing baselines stay
valid, nothing backfills, nothing re-crawls:

| | Adding a **band** later | Adding a **corpus region** later |
|---|---|---|
| Effect on existing data | Current product is missing a dimension it needed | Existing baselines stay fully valid |
| Requires re-crawl? | Effectively yes | **No** — just start another crawl |

Candidates, in order, **once the EUW/KR agreement test passes**: `eun1`, `tr1`, `ru`. Each
adds ~5k/day/band and moves L2 closer. Excluded on the premise above: `na1`, `br1`, and the
smaller servers.

> ✅ **P6-4 is unblocked by this design.** Phase 6's exit gate requires hand-checking ten of
> *your own* games. Because viewer region is independent of corpus region, you can validate
> against your own games on whatever server you actually play — the validation loop the plan
> calls "the only one available to you" works regardless of where you play.

---

## Patch rollover policy

Aggregates are patch-pinned and **never pooled across patches** (§1.2). But a brand-new
patch has zero data, so "serve current patch only" means the site goes blank on patch day.

Three states, one `ACTIVE` at a time:

| State | Meaning |
|---|---|
| `ACTIVE` | The patch currently being served. **Exactly one.** |
| `INCOMING` | The newest patch, accumulating. Crawled, not served. |
| `RETIRED` | Superseded. Kept read-only for one cycle, then dropped. |

**Promotion.** `INCOMING` becomes `ACTIVE` once it clears the serving threshold
(**≥25k matches in all three bands** — the L1 requirement) . The previous `ACTIVE` becomes
`RETIRED`. Promotion is **global and atomic**: one patch for the whole site, never a page
mixing champion A on 16.18 with champion B on 16.17.

**Serving an `ACTIVE` patch also requires the threshold.** The counters endpoint prefers the
`ACTIVE` patch but serves it only when it also clears the ≥25k-per-band bar, so a patch promoted
by hand before its data arrived falls back to the newest qualifying slice rather than serving an
empty page. Status alone is not enough to be served.

**This is a failover between slices, not a merge.** No aggregate ever contains rows from two
patches, so §1.2's hard rule holds unchanged.

**Retirement lags promotion by one cycle.** Do not drop the old slice at the moment you
promote — if the new slice turns out broken (a bad parse, a starved band), the retired patch
is your only rollback. Drop order at retirement:

1. `timeline_frame` / `item_event` / `lane_event` for the retired patch — the disk hogs, drop first
2. `lane_matchup` / `match` for the patch **before** that — small, so they can wait

**Expected behaviour on a ~14-day patch cycle**, at ~5k matches/day/band:

| Days into new patch | Serving | Labelled as |
|---|---|---|
| 0–5 | previous patch (`ACTIVE`) | "Patch 16.17 · new patch still collecting" |
| 5–14 | new patch (promoted) | "Patch 16.18" |

So roughly 5 stale-but-labelled days and 9 fresh days per cycle.

**Honesty requirement.** Every page shows which patch its numbers come from, next to the
sample size. Serving 16.17 data three days into 16.18 is fine; serving it *silently* is not.

### What this means for the crawler — nothing

`patch` is derived from each match's own `info.gameVersion` (truncate `"16.17.123.4567"` →
`"16.17"`), **not from config**. Matches self-label as they arrive, so the crawler needs no
rollover logic. The only crawler-side concern is that match discovery's `startTime` tracks
the `INCOMING` patch's release epoch.

Rollover is a **serving** concern implemented over correctly-tagged data. Keep it that way.

---

## The three re-crawl traps

These columns are free in the match summary and fatal to omit. Forgetting any one means
re-crawling everything:

- `tier_band` — declared `('LOW', 'MID', 'HIGH')` **in that order** (enum sort order carries
  the monotonicity check, and `ALTER TYPE ... ADD VALUE` after rows exist is the expensive path)
- `perk_ids`
- `final_items`

---

## Definition of Done for v1

Binary, no judgement calls. v1 ships when **all** of these are true:

- [ ] A stranger with no LoL account opens the URL and sees a working report in one click
- [ ] They enter their own Riot ID and get a laning report on a current-patch game
- [ ] Every statistic on the site displays its sample size
- [ ] The site renders every page with the Riot API completely unreachable
- [ ] `git clone && docker compose up` reproduces the whole stack from scratch
- [ ] The README states plainly what the tool cannot detect

Nothing on that list is about features. Everything on it is about whether the thing is real.
**Add features after, not before.**

---

## What this tool cannot detect

*(Filled in properly at Phase 6 — §6.2. Stated here from the start because overclaiming is
how coaching tools lose credibility.)*

- No wave management or freeze detection — minion positions aren't in the timeline, and
  frames arrive only once per minute
- No trading patterns, no missed skillshots
- No way to know whether you had vision when you died
- No way to know whether a death was your fault, your jungler's, or a botlane roam

Output is framed as **"here's where your game diverged from the baseline,"** never
**"here's what you did wrong."**

---

## Coverage

Bands cover **Gold through Challenger**. Iron, Bronze and Silver are **not** in the dataset —
a deliberate scope decision, not an oversight. For a player below Gold, `LOW` is shown as a
*target*, not as their peer baseline.
