# API contract — Sprint 3 (Deep History)

The one agreement between the Python backend (FastAPI, `src/lol_intel/`) and the Next.js frontend.
Both sides build to this document. **Neither side changes a shape here without changing this file
first.** See `SPRINT_3_PLAN.md` §3.0 for why the backend is Python and the frontend makes no Riot
API calls of its own.

- Base path: `/api/v1`
- Content type: `application/json` everywhere
- Backend dev URL: `http://localhost:8000`. Frontend reads it from `NEXT_PUBLIC_API_BASE_URL`,
  defaulting to that value.
- CORS: backend allows origin `http://localhost:3000` (Next.js dev) in development.
- All timestamps are ISO-8601 UTC strings (`"2026-09-14T02:56:34Z"`).

## Error body — identical for every non-2xx response

```json
{ "error": "account_not_found", "message": "No Riot account matches that Riot ID." }
```

`error` is a stable machine code from the table below; `message` is human text the frontend may
display as-is. The frontend branches on `error`, never on `message`.

| HTTP | `error` | When |
|---|---|---|
| 400 | `invalid_riot_id` | Riot ID is not `gameName#tagLine` (see validation below) |
| 400 | `invalid_request` | Any other malformed input: a missing/non-JSON body, a missing `riot_id`, a non-boolean `full_history`, or a `tz_offset_minutes` that is not an integer in range. Never FastAPI's default 422 body. |
| 404 | `account_not_found` | account-v1 has no such Riot ID |
| 404 | `job_not_found` | Unknown `job_id` |
| 404 | `player_not_found` | No completed lookup exists yet for that `puuid` |
| 503 | `riot_unavailable` | Riot kept failing after retries — frontend shows "try again shortly" |
| 500 | `internal_error` | Anything else. Never leaks a stack trace. |

**"No ranked games" is NOT an error.** A real account with zero ranked solo/duo games returns 200
with `no_ranked_games: true` (see history below). `SPRINT_3_PLAN.md` §3.3 and the master plan §10
are explicit about this.

## Riot ID validation (backend authoritative, frontend mirrors it for UX only)

Loose on purpose — account-v1 is the real authority, so the backend only rejects inputs that can
never be valid:

- exactly one `#`
- non-empty text on both sides after trimming whitespace
- `tagLine` at most 5 characters

Anything that passes goes to account-v1; its 404 becomes `account_not_found`. Do not invent
stricter rules about allowed characters.

## 1. Start a lookup

`POST /api/v1/lookups`

```json
{ "riot_id": "Faker#KR1" }
```

**202 Accepted**

```json
{ "job_id": "0b4f6c1e-3f0a-4d8e-9b1a-2f6d5c7e8a90", "puuid": "…", "status": "QUEUED" }
```

The backend resolves Riot ID → puuid synchronously (one account-v1 call, cached 30 days), so an
unknown account fails fast with 404 instead of creating a job. Everything slower — region
resolution, match ids, summaries — happens in the job.

If a completed lookup for that puuid is fresh (its match-id list is under 5 minutes old), the job
may complete immediately; the frontend must not assume a job ever passes through `RUNNING`.

Default pull is capped at **150 games**. Optional `"full_history": true` in the body opts in to
the full history; default is `false`.

## 2. Poll a job

`GET /api/v1/jobs/{job_id}`

**200 OK**

```json
{
  "job_id": "0b4f6c1e-3f0a-4d8e-9b1a-2f6d5c7e8a90",
  "puuid": "…",
  "status": "RUNNING",
  "total": 150,
  "completed": 42,
  "error": null
}
```

- `status` is exactly one of `QUEUED`, `RUNNING`, `DONE`, `FAILED` (`SPRINT_3_PLAN.md` S3-C).
- `total` may be `0` while `QUEUED`; `completed` never exceeds `total`.
- On `FAILED`, `error` holds one of the stable codes above (usually `riot_unavailable`); otherwise
  it is `null`.
- Frontend polls every **1.5 s** while `QUEUED`/`RUNNING` and stops on `DONE`/`FAILED`.

## 3. Read a player's history

`GET /api/v1/players/{puuid}/history?tz_offset_minutes=180`

`tz_offset_minutes` is the viewer's UTC offset (integer, `-720`…`840`, default `0`), used only to
bucket `by_hour`. The frontend sends `-new Date().getTimezoneOffset()`.

**200 OK**

```json
{
  "puuid": "…",
  "route": "asia",
  "generated_at": "2026-09-14T03:10:00Z",
  "game_count": 150,
  "no_ranked_games": false,
  "other_queue_games": false,
  "tilt_curve": [
    { "game_index": 1, "games": 60, "wins": 33, "win_rate": 0.55 },
    { "game_index": 2, "games": 41, "wins": 20, "win_rate": 0.488 }
  ],
  "by_champion": [
    { "champion_id": 157, "games": 22, "wins": 13, "win_rate": 0.591 }
  ],
  "by_role": [
    { "role": "MIDDLE", "games": 90, "wins": 50, "win_rate": 0.556 }
  ],
  "by_hour": [
    { "hour": 21, "games": 17, "wins": 7, "win_rate": 0.412 }
  ]
}
```

Rules both sides rely on:

- **Every bucket carries `games`** — the sample size is part of the value, not decoration
  (master plan §7: every statistic displays its sample size).
- `win_rate` is `wins / games`, rounded to 3 decimals half-up (`1/16` → `0.063`, not Python's
  banker's-rounded `0.062`), and a bucket with `games = 0` is omitted rather than sent with a
  division by zero.
- `tilt_curve`: a *session* is consecutive games whose start times are **less than 45 minutes**
  apart (S3-D). `game_index` is the 1-based position within its session. A 45:00 gap starts a new
  session.
- `role` values are Riot's `teamPosition` strings: `TOP`, `JUNGLE`, `MIDDLE`, `BOTTOM`, `UTILITY`,
  or `UNKNOWN` when Riot left it empty. All roles are included here — the TOP/MID restriction
  applies to the laning report (Phase 6), not to Deep History.
- `by_hour.hour` is `0`–`23` in the viewer's local time after applying `tz_offset_minutes`.
- `by_champion` returns `champion_id` only. Mapping ids to names/icons is the frontend's job, from
  Data Dragon (Riot's public static data), never from a Riot API call.
- When `no_ranked_games` is `true`: `game_count` is `0` and every list is `[]`. `route` is `null`
  when no route had any ranked games at all (nothing was ever found to resolve); otherwise it is the
  route string.
- `other_queue_games` separates the two very different empty results, which a viewer reads as "the
  site is broken" unless they are told apart:
  - `no_ranked_games: true` with `other_queue_games: true` — the account HAS match history (Normal,
    ARAM, Flex…) but nothing in Ranked Solo/Duo, the only queue Deep History analyses.
  - `no_ranked_games: true` with `other_queue_games: false` — Riot returned no games at all for this
    account on any route.
  It is always `false` when ranked games exist, so the frontend only ever reads it in the empty
  state. Measured case that motivated it: an account with ARAM on EUN1 and Normal Draft on SG2 and
  zero ranked games was told it had "no ranked games to show yet", which read as a failure.
- Ordering is part of the contract, because the frontend renders lists in the order received:
  `tilt_curve` by `game_index` ascending; `by_champion` by `games` descending, ties by
  `champion_id` ascending; `by_role` by `games` descending, ties by `role` ascending; `by_hour` by
  `hour` ascending.

## 4. Find counters against an enemy champion

`GET /api/v1/counters/shortcuts?role=TOP&band=MID` returns up to six champion
ids from the currently served patch, ordered by their game count in that exact
role and skill band. The Counter Finder uses it to keep shortcut buttons in
sync with the selected lane and elo; popularity is not a matchup recommendation.

It also returns `pair_ready_champion_ids`: the enemy champion ids on the served patch and role for
which at least one candidate's pair clears the floor in all three bands. Pair readiness does not
depend on the viewer band, so this list is per role. It is routinely EMPTY early in a patch — a
pair needs 150 games per band in the explicitly labeled two-adjacent-patch window on one region, which the most-played matchup reaches
only late — and it exists so the page can point at matchups that have pair data instead of leaving
a viewer to discover by trial that most are withheld. Full shape:
`{patch, role, band, champion_ids, pair_ready_champion_ids}`.

`GET /api/v1/counters/{enemy_champion_id}?role=TOP&band=MID`

`role` is required and is exactly `TOP` or `MIDDLE`. `band` is required and is exactly `LOW`,
`MID`, or `HIGH`; it is echoed as `viewer_band`. The path id must be a positive integer. Every
invalid value uses the standard `invalid_request` error body with HTTP 400. The frontend never sees
FastAPI's default 422 body.

**200 OK**

```json
{
  "patch": "16.17",
  "refreshed_at": "2026-09-16T13:25:18Z",
  "role": "TOP",
  "enemy_champion_id": 58,
  "viewer_band": "MID",
  "agreement": {
    "compared_champions": 16,
    "poolable_champions": 15,
    "pass_rate": 0.938
  },
  "minimum_sample": 150,
  "reliable_matchup_sample": 1000,
  "counters": [
    {
      "champion_id": 54,
      "baseline_source": "MAJOR",
      "region_sensitive": false,
      "champion": {
        "wr_low": {"win_rate": 0.511, "n": 24000, "ci95": 0.006},
        "wr_mid": {"win_rate": 0.544, "n": 21000, "ci95": 0.007},
        "wr_high": {"win_rate": 0.579, "n": 19000, "ci95": 0.007},
        "gap": 0.068,
        "monotonic": true,
        "n_min_band": 19000
      },
      "matchup": {
        "wr_low": {"win_rate": 0.482, "n": 1200, "ci95": 0.028},
        "wr_mid": {"win_rate": 0.536, "n": 1100, "ci95": 0.029},
        "wr_high": {"win_rate": 0.551, "n": 1050, "ci95": 0.030},
        "gap": 0.069,
        "monotonic": true,
        "n_min_band": 1050,
        "reliable": true
      },
      "matchup_sample": {"low": 1200, "mid": 1100, "high": 1050},
      "trap_badge": true
    }
  ],
  "suppressed_matchups": 4
}
```

`enemy_champion_id` above is a placeholder for the requested positive integer; champion names and
icons remain a frontend Data Dragon concern. The response rules are:

- `wr_low`, `wr_mid`, and `wr_high` are always returned for a qualifying champion, regardless of
  the requested viewer band. LOW is an input to the Executability Gap, so MID and HIGH requests
  must still contain `wr_low` and a populated `gap`. The viewer band changes emphasis only.
- A champion appears only when all three champion-level bands have `n >= 150`. A pair is shown
  only when all three matchup bands have `n >= 150`; otherwise `matchup` is `null` and
  `suppressed_matchups` counts it. A null matchup means pair data was suppressed, not that the
  champion is weak.
- Every statistic contains `win_rate`, `n`, and `ci95`. Display proportions use three-decimal
  half-up rounding. Monotonicity and the trap badge use the unrounded proportions. The badge is
  true only when matchup data exists, its curve is monotonic, every pair band has `n >= 1000`, and
  the **lower 95% bound of High minus Low is still above `0.03`**: `gap - sqrt(ci95_high² +
  ci95_low²) > 0.03`. A 5-point gap measured to ±3 points does not clear that bar — its interval
  reaches below the threshold — so the point estimate alone is never enough.
- `matchup_sample` carries the pair's raw per-band game counts (`low`, `mid`, `high`) on the same
  basis as `baseline_source`, and is present whenever the pair has at least one game — **including
  when `matchup` is `null`**, which is the point: a viewer can see that a pair is 52 games short of
  the floor rather than being told only that it is withheld. It is **counts only, never win rates**.
  Showing a win rate from 98 games is exactly the noise the floor exists to suppress, while showing
  the count is a fact that explains the absence. `null` only when the pair has no games at all.
- `baseline_source` names the basis on screen: `MAJOR` means the pooled EUW + KR baseline, while
  `EUW` is the fallback for an explicit non-poolable verdict or a missing verdict.
  `region_sensitive` is true only when practical equivalence was not established. That can mean a
  difference over the margin or an interval too wide to establish pooling; an untested champion is
  not presented as a regional finding.
- Pooling is a **practical equivalence test**, not a significance test. For each champion and band
  the whole 95% interval on the difference must sit inside a **5 percentage-point margin**:
  `|p_euw - p_kr| + 1.96 * sqrt(p_euw(1-p_euw)/n_euw + p_kr(1-p_kr)/n_kr) <= 0.05`. A champion is
  pooled (`MAJOR`) only when that holds in all three bands; otherwise it is served from EUW. The
  comparison is deliberately and only EUW vs KR: adding a third corpus platform never changes the
  verdict.
- Patch selection prefers `patch_state.status = 'ACTIVE'`, but **only when that patch also clears
  the corpus threshold** (25,000 corpus matches in every band, EUW + KR pooled). A patch cannot be
  served on its status alone.
- The endpoint is protected by a **bounded, TTL-limited server-side response cache**, keyed by
  role, band and enemy champion id (256 entries and a 30-second TTL by default), plus a global
  120-request-per-minute budget with a 30-request burst. Two identical requests inside the TTL
  return the same body without another database read; cycling arbitrary IDs cannot create
  unbounded cold reads. After a patch rollover the previous body can be served for at most one TTL. There is no client caching
  contract, and no `Cache-Control` header is promised.
- Candidates with matchup data come first, ordered by the selected viewer band's matchup win rate
  descending, then champion-level gap descending, then champion id ascending. Candidates without
  matchup data follow, ordered by their champion-wide selected-band win rate descending, then
  champion-level gap descending, then champion id ascending. LOW remains in the response as the
  gap baseline.
- The patch label belongs beside the sample sizes. All numbers are from one selected patch; no
  aggregate crosses patches.
- `refreshed_at` is the UTC time when every counter aggregate last completed refreshing. It is
  `null` before the first completed refresh; it never reports the start of a failed or partial run.

If no patch has qualified for serving, or the selected patch has no rows for the requested role, the
endpoint still returns 200 with the same shape: `patch: null` (or the selected patch when it has no
role rows), `counters: []`, `suppressed_matchups: 0`, and
`agreement: {"compared_champions": 0, "poolable_champions": 0, "pass_rate": null}`. This is
an honest empty state while the corpus is collecting, rather than an API error.

## 4.1 High-elo item purchase timeline for one pair

`GET /api/v1/counters/{enemy_champion_id}/items?role=TOP&champion_id=54`

When and in what order high-elo players actually buy items in this exact matchup, measured from
`item_event` (Riot's `ITEM_PURCHASED` timeline events, with `ITEM_UNDO` already rolled back by the
parser).

**High band only, and `band` is always `"HIGH"`.** That is deliberate, not a limitation: High is the
band whose policy is a single patch and the two core regions (`SPRINT_3_PLAN.md` §5, migration
0011), so a build path served here describes one patch's meta rather than an average over five
patches and five regions. A Low-band build timeline would be a different claim and is not served.

**200 OK**

```json
{
  "patch": "16.18",
  "refreshed_at": "2026-09-18T08:01:49Z",
  "role": "TOP",
  "champion_id": 54,
  "enemy_champion_id": 126,
  "band": "HIGH",
  "pair_games": 48,
  "minimum_sample": 25,
  "steps": [
    {
      "item_id": 1055,
      "kind": "completed",
      "recipe": [],
      "games": 44,
      "pick_rate": 0.917,
      "median_minute": 1.4,
      "p25_minute": 1.2,
      "p75_minute": 2.1
    }
  ]
}
```

Rules both sides rely on:

- `steps` is ordered by `median_minute` ascending, ties by `pick_rate` descending then `item_id`
  ascending. The frontend renders that order as the timeline and may group adjacent steps that share
  a minute.
- **Timing is the FIRST purchase of that item within a game.** A player who buys five potions
  contributes one timing, not five, so a consumable cannot drag a step earlier than the build
  actually is. `games` counts games that bought the item at all; `purchases` is deliberately not
  served, because it answers no question the page asks.
- A step appears only when `games >= 5` **and** `pick_rate >= 0.15`. Two players buying something
  is not a build path, and an unfiltered list is a log rather than a timeline.
- `pick_rate` is `games / pair_games`, rounded to 3 decimals half-up — the same rounding as every
  other proportion in this contract.
- When `pair_games < minimum_sample` (High's floor, 25 games), `steps` is `[]`. The floor that
  governs High win rates governs this too; the page says how short the pair is rather than drawing a
  build path from a handful of games.
- An unknown or never-played pair is a **200** with `pair_games: 0` and `steps: []`. It is not an
  error, for the same reason "no ranked games" is not an error.
- `median_minute`, `p25_minute` and `p75_minute` are decimal minutes from game start, rounded to one
  decimal. The quartiles are what make a step honest: "third item at 19.4 min (25–75%: 16.8–22.1)"
  is a distribution, while a bare median reads as a schedule.
- `kind` is one of `completed`, `boots`, `component`, `consumable`, `trinket`, classified from Riot
  static data (`scripts/build_item_meta.py`). **The build path a reader recognises is `completed`
  plus `boots`**; the rest is what a real game also buys on the way there. Measured case: Darius into
  Sion returns 32 steps, 23 of them components, potions, wards and trinkets — an honest log that
  reads as noise beside the reviewed guide's three-item core, which is why the kinds exist. One rule
  is not obvious: tier-2 boots (Plated Steelcaps, Swifties) upgrade further in this patch, so they
  carry an `into` and must be classified by their `Boots` tag, or the boots step disappears from
  every build.
- `recipe` lists the component ids a `completed` or `boots` item is built from, so a cell can show
  its parts the way a build page does. It is `[]` for every other kind.
- `build` is **one real game's purchase order**, and it is the primary thing this endpoint
  answers. An average across games blends builds that never coexisted: some Darius-into-Sion games
  build Youmuu's and others Stridebreaker, so aggregated "steps" interleaved the components of
  both and produced a path nobody played — which is what `steps` alone looked like on the live
  site. Shape:
  `{tier, platform, win, game_duration_s, purchases: [{item_id, minute, kind, recipe}]}`, with
  `purchases` in the order they happened.
  - The game is chosen by **rank first** — Challenger, then Grandmaster, then Master, then unknown
    — with ties going to more LP, then to a win over a loss, then to the most recent game.
  - `tier` may be `null`: about half of High lane rows belong to players the crawler never seeded,
    and "Master+ and no finer" is an honest label rather than a reason to hide the build.
  - It carries **no puuid and no summoner name**, by construction: the page shows a build, not a
    person. It also carries no win rate, because one game is an instance, not a statistic — that is
    what `steps` is for, and the page keeps the two clearly apart.
  - It is served **even when `pair_games` is under `minimum_sample`**, unlike `steps`. The floor
    keeps a rate off a thin sample; one game is an instance rather than a rate, and on a rare
    matchup it is the most useful thing the corpus holds.
  - `null` when the pair has no High games at all on this patch.
- `steps` remains the aggregate answer to "how often is each item bought, and when", and is the
  secondary view: useful context beside one concrete build, misleading as a build path on its own.
- `refreshed_at` is when the aggregates behind this response last finished refreshing, echoing §4.
- Item ids map to names and artwork on the frontend, from its local Data Dragon cache — never from a
  Riot API call, exactly as champion ids do.
- `role` must be `TOP` or `MIDDLE` and `champion_id` a positive integer; anything else is
  `invalid_request` with HTTP 400.

## What is deliberately not here

- No rank, region, role, or match-ID inputs anywhere (master plan §10: the user types exactly a
  Riot ID and, later, a champion name).
- No item-build, rune-build, or build-path fields. The counter response is win rate only, so
  there is no build shape here to source. If one is added to this feature later it must come
  exclusively from `band='HIGH'` (Master/Grandmaster/Challenger): LOW and MID stay inputs to the
  win-rate gap and monotonicity stats, and no build figure may be drawn from mixed or lower
  bands. A build path derived from a pool that includes LOW or MID is not an answer to "what do
  the good players build".
- No endpoint returns another player's data beyond what that player's own Riot ID lookup produced.
- No laning-report or baseline endpoints — those are Phase 6.
