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
| 403 | `forbidden` | `DELETE .../rank-tracking` without the token its `POST` issued |
| 503 | `riot_unavailable` | Riot kept failing after retries — frontend shows "try again shortly" |
| 500 | `internal_error` | Anything else. Never leaks a stack trace. |

**"No ranked games" is NOT an error.** A real account with no games in any tracked mode returns
200 with `no_ranked_games: true` (see history below). The name predates Flex, ARAM
and Arena tracking; it now means "no tracked games at all". `SPRINT_3_PLAN.md` §3.3 and the master plan §10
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

Default pull is capped at **40 games**. Optional `"full_history": true` in the body raises the
cap to 100 games; default is `false`. The caps keep a first lookup to about a minute.

## 2. Poll a job

`GET /api/v1/jobs/{job_id}`

**200 OK**

```json
{
  "job_id": "0b4f6c1e-3f0a-4d8e-9b1a-2f6d5c7e8a90",
  "puuid": "…",
  "status": "RUNNING",
  "total": 40,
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

`GET /api/v1/players/{puuid}/history?tz_offset_minutes=180&mode=all`

`tz_offset_minutes` is the viewer's UTC offset (integer, `-720`…`840`, default `0`), used only to
bucket `by_hour`. The frontend sends `-new Date().getTimezoneOffset()`.

`mode` narrows every statistic and `recent_matches` to one game mode. Values: `all` (default),
`ranked_solo` (queue 420), `ranked_flex` (440), `normal` (400 Draft, 430 Blind, 480 Swiftplay,
490 Quickplay), `aram` (450), `arena` (1700 and 1710), and `other`.
Anything else is `400 invalid_request`. Every game Riot returns is collected whatever its queue; a queue the
server does not recognise (URF, Clash, bots, custom games, future modes) is `other`, so no game
is silently dropped. The tier list, counters and builds are unaffected: they stay Ranked
Solo/Duo only.

**200 OK**

```json
{
  "puuid": "…",
  "route": "asia",
  "generated_at": "2026-09-14T03:10:00Z",
  "game_count": 150,
  "mode": "all",
  "mode_counts": {
    "all": 150, "ranked_solo": 118, "ranked_flex": 6, "normal": 12,
    "aram": 12, "arena": 2, "other": 0
  },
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
  ],
  "recent_matches": [
    {
      "match_id": "EUW1_123",
      "platform": "euw1",
      "champion_id": 103,
      "role": "MIDDLE",
      "win": true,
      "game_start": "2026-09-14T02:20:00Z",
      "game_duration_s": 1830,
      "kills": 8,
      "deaths": 3,
      "assists": 11,
      "total_cs": 221,
      "vision_score": 24,
      "gold_earned": 13240,
      "champion_level": 17,
      "item_ids": [6655, 3020, 3100],
      "summoner_spell_ids": [4, 14],
      "rune_ids": [8112, 8139, 8140, 8105, 8237, 8210]
    }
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
- `rank` is `{solo, flex}` (each `{tier, division, lp, wins, losses, hot_streak}` or `null` when unranked), or `null` when Riot could not be asked. It is fetched live from League-v4 when the history opens and cached briefly in memory. Nothing is stored unless the player opted in (below).
- `rank_tracking` is true once the player pressed "Track my rank": `POST /api/v1/players/{puuid}/rank-tracking` opts in (404 `player_not_found` for an unknown player), saves the current rank and returns `{rank_tracking, token}`. The random token is shown once and only its SHA-256 hash is stored; `token` is `null` when someone else already tracks that player. `DELETE` must send it as `X-Rank-Token` (otherwise 403 `forbidden`) and then deletes every saved snapshot. While tracking, ranked matches in `recent_matches` carry `lp_change` (integer, or `null`). It is set when exactly one game of that queue ended between the last snapshot before the game's end and the next snapshot whose game count moved, and the win or loss agrees; a division change inside one tier counts as plain LP (Gold IV 99 to Gold III 18 is +19). A move to another tier gives `lp_change: null` and `rank_event: "promoted"` or `"demoted"` instead (Riot resets LP on promotion). Remakes are ignored; anything ambiguous gives `null`. Riot provides no per-game LP, so earlier games never get a value.
- `game_count` counts games in the selected `mode`. `mode_counts` always counts the whole fetched
  history per mode, whatever the filter, so a client can show how many games each mode holds.
  The history covers the newest games the lookup fetched (40 by default, 100 with `full_history`),
  across every mode, newest first.
- `role` values are Riot's `teamPosition` strings: `TOP`, `JUNGLE`, `MIDDLE`, `BOTTOM`, `UTILITY`,
  or `UNKNOWN` when Riot left it empty. All roles are included here — the TOP/MID restriction
  applies to the laning report (Phase 6), not to Deep History.
- `by_hour.hour` is `0`–`23` in the viewer's local time after applying `tz_offset_minutes`.
- `by_champion` returns `champion_id` only. Mapping ids to names/icons is the frontend's job, from
  Data Dragon (Riot's public static data), never from a Riot API call.
- `recent_matches` returns at most 20 newest games in the selected mode (see `mode`). Each carries
  `queue_id` and `mode`. It includes only the requested player's fields; teammate and opponent identities are not
  persisted for viewer history. LP delta is deliberately absent because
  Match-v5 does not provide it.
- When `no_ranked_games` is `true`: `game_count` is `0` and every list is `[]`. `route` is `null`
  when no route had any games at all (nothing was ever found to resolve); otherwise it is the
  route string. `no_ranked_games` is about the whole history: a mode filter with no games leaves it
  `false` and just returns `game_count: 0`.
- `other_queue_games` separates the two very different empty results, which a viewer reads as "the
  site is broken" unless they are told apart:
  - `no_ranked_games: true` with `other_queue_games: true` — Riot reported games for the account
    but returned none to collect. Every mode is collected, so this is rare. `route` is the
    account's route.
  - `no_ranked_games: true` with `other_queue_games: false` — Riot returned no games at all for this
    account on any route.
  It is always `false` when tracked games exist, so the frontend only ever reads it in the empty
  state. Measured case that motivated it: an account with only Normal Draft games was told it had
  "no ranked games to show yet", which read as a failure; Normals are now collected like any
  other mode.
- Ordering is part of the contract, because the frontend renders lists in the order received:
  `tilt_curve` by `game_index` ascending; `by_champion` by `games` descending, ties by
  `champion_id` ascending; `by_role` by `games` descending, ties by `role` ascending; `by_hour` by
  `hour` ascending.

## 3.1 Expand one recent match

`GET /api/v1/players/{puuid}/matches/{match_id}`

The match must already belong to that player's stored recent history. The API
then fetches the summary from Riot on demand and returns the scoreboard: two sides, or eight duos
in Arena.
Other participants are returned to the requesting browser but are not written
to `viewer_match`; the in-process response cache expires after 30 seconds.

```json
{
  "match_id": "EUW1_123",
  "game_start": "2026-09-14T02:20:00Z",
  "game_duration_s": 1830,
  "queue_id": 420,
  "mode": "ranked_solo",
  "teams": [
    {
      "team_id": 100,
      "win": true,
      "placement": null,
      "participants": [
        {
          "puuid": null,
          "riot_id": "Player#EUW",
          "is_viewer": false,
          "champion_id": 103,
          "champion_level": 17,
          "role": "MIDDLE",
          "kills": 8,
          "deaths": 3,
          "assists": 11,
          "damage_to_champions": 32036,
          "gold_earned": 16300,
          "total_cs": 251,
          "vision_score": 18,
          "item_ids": [6655, 3020, 3100],
          "summoner_spell_ids": [4, 14],
          "rune_ids": [8112, 8139, 8140, 8105, 8237, 8210]
        }
      ]
    }
  ]
}
```

`mode` is `null` for a queue the site does not track. `placement` is the finishing place of an
Arena duo (`1`–`8`, from Riot's `subteamPlacement`) and `null` in two-sided modes. In Arena, `teams`
are duos ordered by placement and `team_id` is Riot's `playerSubteamId`; ARAM and Arena
participants have `role: "UNKNOWN"`.

Only the viewed player's own PUUID is returned; every other participant's
`puuid` is `null`. `riot_id` may also be `null` when Riot omitted it. The route
does not claim a carry score, historical rank badge, timeline, or LP delta.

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

## 4.1 High-elo builds for one pair

`GET /api/v1/counters/{enemy_champion_id}/items?role=TOP&champion_id=54`

What high-elo players actually build in this exact matchup, grouped by build and measured over every
game we have, from `item_event` (Riot's `ITEM_PURCHASED` events, `ITEM_UNDO` already rolled back).

**High band only, and `band` is always `"HIGH"`** — the band whose policy is a single patch and the
two core regions (migration 0011), so a build describes one patch's meta rather than an average over
five patches and five regions.

**Games are grouped by their first legendary item before anything is averaged.** This is the whole
design. Averaging across every game blends builds that never coexisted: in a 25-game matchup where
12 build Trinity Force and 13 build Stridebreaker, a single mean interleaves the components of both
into a sequence nobody played — which is exactly what an earlier version of this endpoint served.
Cluster first, average inside the cluster, and each build is internally coherent while still being
a statistic rather than one lucky game.

**200 OK**

```json
{
  "patch": "16.18",
  "refreshed_at": "2026-09-18T08:31:42Z",
  "role": "TOP",
  "champion_id": 122,
  "enemy_champion_id": 14,
  "band": "HIGH",
  "pair_games": 35,
  "games_with_items": 31,
  "minimum_sample": 25,
  "builds_differ_significantly": false,
  "builds": [
    {
      "core": [6631, 3161, 3742],
      "games": 13,
      "wins": 7,
      "win_rate": 0.538,
      "ci95": 0.271,
      "share": 0.419,
      "preferred": false,
      "timeline": [
        {"item_id": 1055, "kind": "completed", "median_minute": 0.2, "share": 0.923, "games": 12}
      ]
    }
  ],
  "boots": [
    {"item_id": 3047, "games": 11, "wins": 6, "win_rate": 0.545, "ci95": 0.294}
  ],
  "names": {"1055": "Doran's Blade", "3047": "Plated Steelcaps", "3161": "Spear of Shojin",
            "3742": "Dead Man's Plate", "6631": "Stridebreaker"},
  "summoners": [
    {"spells": [4, 14], "games": 600, "share": 0.592, "win_rate": 0.55}
  ]
}
```

`summoners` (added after §4.1): the summoner-spell pairs this champion took into this opponent, in the
same policy window as the build but across every rank. `spells` are Riot spell ids, low to high.
Only pairs with at least 25 games appear, at most three, most played first; a thin matchup returns
`[]` and the page shows no spell line.

Rules both sides rely on:

- A game's **build identity is its first legendary non-boots item** — the Trinity-or-Stridebreaker
  decision. `core` then reports that cluster's first three legendary items in the order most of its
  games bought them, so the card can name the build rather than only its opener.
- **Legendary means cost, not recipe.** Doran's Blade is a finished item that builds into nothing,
  exactly like Trinity Force, so "first completed item" is the same value in nearly every top-lane
  game and would put a whole matchup in one cluster. The line is 2000 gold: starters and the ARAM
  Guardian's line stop at 950 and real build items start at 2200. Cost rather than "has components"
  because Muramana, Seraph's Embrace and Fimbulwinter are legendary items with empty recipes, and a
  recipe rule would silently drop the build of everyone who buys a Tear.
- `builds` is ordered by `games` descending and holds **at most three**. A cluster appears only with
  at least 5 games and at least 10% of `games_with_items`: below that it is one player's experiment,
  not a build.
- **`builds_differ_significantly` decides how many to read as advice.** It is `true` only when the
  95% interval on the difference between the top two builds' win rates excludes zero — then the
  higher one carries `preferred: true` and the page may lead with it. When `false`, no build is
  preferred and both are shown side by side, because the data does not separate them.
  **Expect `false` almost always at these samples**: two builds of ~13 games each carry roughly ±27
  points apiece, so the difference carries ±40 — nothing short of a landslide clears that. Saying so
  is the point; picking the higher number anyway would be inventing a finding.
- Each build's `timeline` is the **component order, ending at the third full item**: the build's
  `core` items (at most three legendary items), the one tier-2 boots most of that build's games
  bought, and every component (at any depth) that goes into those, ordered by `median_minute`, each
  with the `share` of that cluster's games that bought it and the `games` behind it. Components
  bought in under 30% of the build's games are left out. Starters, potions, wards and parts of a
  fourth item are left out on purpose. Timing is the FIRST purchase of an item within a game. Other
  boot choices are in `boots`.
- `boots` lists **up to three** boot choices for the pair with their own games and win rates, since
  boots are a separate decision from the item core and a matchup often has two defensible answers.
- `games_with_items` is the games that actually have timeline data, and is what every `share` and
  win rate here divides by. It is lower than `pair_games` whenever the timeline backfill is behind;
  the page shows both so the reader knows which number a rate rests on.
- When `games_with_items` is under `minimum_sample` (High's floor, 25), `builds` and `boots` are
  `[]`. The floor that governs High win rates governs these too.
- An unknown or never-played pair is a **200** with zeroes and empty lists, not an error.
- `win_rate` is `wins / games` rounded to 3 decimals half-up, and `ci95` is the half-width of its
  95% interval — the same conventions as §4.
- `names` maps every item id in the response to its display name, keyed by id as a string. Item
  artwork is served by id, so without it the page can only write "Item 3078" into a tooltip or an
  `alt`. It is sent as one map rather than a `name` per step because ids repeat across `core`,
  `timeline` and `boots`. An id absent from it is one the shipped classification cannot name; the
  page falls back to the number. Artwork still comes from the frontend's local Data Dragon cache,
  never from a Riot API call.
- `role` must be `TOP` or `MIDDLE` and `champion_id` a positive integer; anything else is
  `invalid_request` with HTTP 400.

## 4.2 Champion tier list, by band or all ranks, with the patch-to-patch delta

`GET /api/v1/counters/tier-list?role=TOP&band=HIGH&region=ALL`

Every champion's win rate in one role, one skill-band choice and one server, ranked highest to
lowest, each carrying whether -- and how much -- that rate moved from the last mature patch.
`band=ALL` is the whole-ladder choice: it sums integer games and wins across LOW, MID and HIGH,
then recomputes `win_rate` and `ci95` from those totals. It never averages the three band rates,
and a champion appears only after all three constituent rows clear the per-band floor; a partial
ladder is not presented as all ranks.

`region` is optional and defaults to `"ALL"`. It is exactly one of `"ALL"`, `"EUW"`, `"KR"`, or
`"SEA"`; anything else is `invalid_request`. `"ALL"` is unchanged from before this parameter
existed: the region-pooled-or-EUW-fallback basis described below. A named server instead reads
that one platform's own single-patch rows, unpooled -- there is no agreement test to run when only
one region is being read, so `source` is the region's own name and `region_sensitive` is always
`false` on that basis. Production includes Singapore in `COUNTER_CORE_PLATFORMS`, so SEA fills
LOW, MID and HIGH; a newly enabled slice can still return `champions: []` until its single-patch
rows clear the normal sample floor.

**This is the one counters endpoint that reads a genuinely single patch, not the served window.**
Every other number in §4 is drawn from `counter_patch_window` (band-specific: five patches for LOW,
three for MID, the newest one for HIGH -- see migration 0011), because that pooling is what lets a
LOW or MID number exist at all on a young patch. That same pooling is the wrong basis for "did this
change last patch": comparing two windows that share four of their five patches would either hide a
real swing inside the shared patches or invent one out of the one patch that differs. So `patch` and
`previous_patch` here are always one real patch each, on the same region-pooled-or-EUW-fallback
basis §4's `baseline_source`/`region_sensitive` already use (section 5.3), scoped to one band or
summed across all three for `band=ALL`. The consequence is real and stated on purpose: a LOW or MID
champion list here is shorter than the equivalent §4 roster, because fewer champions clear 150
single-patch games than clear the windowed floor.

**200 OK**

```json
{
  "patch": "16.19",
  "previous_patch": "16.18",
  "role": "TOP",
  "band": "HIGH",
  "region": "ALL",
  "minimum_sample": 150,
  "refreshed_at": "2026-09-28T05:08:15Z",
  "champions": [
    {
      "champion_id": 122,
      "source": "MAJOR",
      "region_sensitive": false,
      "n": 1842,
      "wins": 967,
      "win_rate": 0.525,
      "ci95": 0.023,
      "previous": {
        "source": "MAJOR",
        "region_sensitive": false,
        "n": 5210,
        "wins": 2687,
        "win_rate": 0.516,
        "ci95": 0.014
      },
      "delta": 0.009,
      "delta_significant": false
    }
  ]
}
```

Rules both sides rely on:

- `champions` is sorted by `win_rate` descending, champion id ascending on a tie. Sorting by
  `delta` instead is the frontend's job: the whole list is every champion played in one role, small
  enough to re-sort client-side, and shipping it pre-sorted two ways would just be two opinions
  about which one matters more.
- `source` and `region_sensitive` are the same section 5.3 fields §4's `baseline_source` is:
  `"MAJOR"` when EUW and KR were pooled, `"EUW"` and `region_sensitive: true` when they disagreed,
  `"EUW"` and `region_sensitive: false` when there was no verdict to compare (a young patch, most
  often). A champion's basis can differ between `patch` and `previous_patch` -- the agreement test
  is run per patch -- so `previous` states its own `source` and `region_sensitive` rather than
  inheriting the current entry's.
- `previous` is `null`, and so are `delta` and `delta_significant`, when the champion has no row on
  `previous_patch` -- a new or reworked champion, or one that simply did not clear the floor last
  patch. `previous_patch` itself is `null` on the rare occasion no earlier patch is mature enough to
  compare against (the corpus's first mature patch); every champion's `previous` is then `null` too,
  for that reason rather than a database error.
- `delta` is `win_rate - previous.win_rate`, rounded to 3 decimals half-up, and can be negative.
  `delta_significant` is `true` only when the 95% interval on the *difference* between the two win
  rates excludes zero -- the same test §4.1 uses to decide whether one build beats another, applied
  here to "did this champion's rate actually move." **Expect `false` for most champions on a patch
  that just went live**: a fresh single patch's sample is small by construction, and the interval on
  the difference is correspondingly wide. That is the honest answer, not a defect in the endpoint.
- `minimum_sample` (150) is the same per-band floor `agg_champion_band` enforces before a champion's
  raw single-patch row exists at all (migration 0005); a champion under it on either patch simply
  has no row there, which is why `champions` can be empty for a band on a very young patch. For
  `band=ALL`, all three rows must clear that floor before the champion contributes at all.
- An unserved patch (nothing has been promoted yet) is a **200** with `patch: null`,
  `previous_patch: null`, and `champions: []`, not an error.
- `win_rate` and `ci95` follow §4's conventions: 3 decimals, rounded half-up.
- `role` must be `TOP` or `MIDDLE`, `band` must be `LOW`, `MID`, `HIGH`, or `ALL`, and `region` (optional)
  must be `ALL`, `EUW`, `KR`, or `SEA`; anything else is `invalid_request` with HTTP 400.


## 4.3 High-elo builds for one champion, any opponent, with runes

`GET /api/v1/counters/champion-builds?role=TOP&champion_id=122`

The builds a champion actually takes across the whole High band -- every lane opponent, not one --
each carrying the rune page most of that build's own games ran. Where §4.1 answers "what do people
build in this exact matchup", this answers "what does this champion build, full stop", and is what
the tier list (§4.2) and the Counter Finder link to when a viewer opens a champion's build card.

**Same clustering as §4.1, same floor, same everything except the opponent scope.** Games are
grouped by their first legendary item and measured only inside their own group, for the identical
reason §4.1 exists: a champion whose games split between two builds must not be averaged into a
path neither build's players actually bought. `champion_games` plays `pair_games`'s role: the
champion's own total High-band game count, so the reader can tell "the item backfill is behind"
from "this champion is rarely played" the same way §4.1 already lets them.

**Runes are measured, not reviewed.** Each build's `runes` is the keystone, both rune trees and
every minor rune most common **among that specific build's own games** -- not a champion-wide
average, and not the separately-maintained reviewed guide data any matchup page shows. A rune page
is voted as a whole tuple together, never field by field, for the same reason an item core is: a
build's keystone and its secondary tree must come from games that actually ran that keystone, not
be assembled from whichever tree was independently most popular across different games.

**200 OK**

```json
{
  "patch": "16.19",
  "role": "TOP",
  "champion_id": 122,
  "band": "HIGH",
  "champion_games": 1842,
  "games_with_items": 1780,
  "minimum_sample": 25,
  "builds_differ_significantly": false,
  "builds": [
    {
      "core": [6631, 3742, 3161],
      "games": 480,
      "wins": 252,
      "win_rate": 0.525,
      "ci95": 0.045,
      "share": 0.27,
      "preferred": false,
      "timeline": [
        {"item_id": 1055, "kind": "completed", "median_minute": 0.2, "share": 0.923, "games": 443}
      ],
      "runes": {
        "keystone_id": 8010,
        "primary_style": 8000,
        "sub_style": 8200,
        "rune_ids": [8010, 9111, 9104, 8299, 8446, 8242],
        "games": 260,
        "share": 0.542
      }
    }
  ],
  "boots": [
    {"item_id": 3047, "games": 950, "wins": 490, "win_rate": 0.516, "ci95": 0.032}
  ],
  "names": {"1055": "Doran's Blade", "3047": "Plated Steelcaps"},
  "rune_names": {"8010": "Conqueror", "8000": "Precision", "8200": "Sorcery"}
}
```

Rules both sides rely on, all of them §4.1's own except the last:

- `core`, `games`, `wins`, `win_rate`, `ci95`, `share`, `preferred`, `timeline`, `boots`,
  `builds_differ_significantly`, `games_with_items`, `minimum_sample` (High's floor, 25 games) and
  their floor-gating behaviour are §4.1's, unchanged, just read with no opponent filter.
- `champion_games` is this champion's own total High-band games on the patch, any opponent, and
  `games_with_items` is the subset with a readable timeline -- lower than `champion_games` exactly
  when the timeline backfill is behind, the same relationship `pair_games`/`games_with_items` have.
- `runes` is `null` for a build whose games carry no rune data at all (a rare very-early corpus row,
  or a game the crawler could not read runes from) -- an absence of evidence, not a fabricated page.
  When present, `games` and `share` are that page's own sample within the build's games, because a
  rune choice is a distribution like a build path is, not a certainty.
- `rune_ids` is the whole ordered page (four primary selections, two secondary), so a build card can
  draw every rune, not only the keystone and the two tree headers.
- `names` and `rune_names` map every item id and every rune id in the response to its display name,
  the same reason and the same shape §4.1's `names` exists: an id is unreadable on its own, and both
  ship from a local Data Dragon cache generated once, never from a live Riot API call.
- `role` must be `TOP` or `MIDDLE` and `champion_id` a positive integer; anything else is
  `invalid_request` with HTTP 400.
- Not folded into another response and not cached, the same reasoning §4.1 gives: one indexed read
  for one champion, asked for only when a viewer opens that card.


## 4.4 Who wins the same-level 1v1, per level

`GET /api/v1/counters/{enemy_champion_id}/levels?role=TOP|MIDDLE&champion_id=…`

Counts solo kills between the two lane opponents, before laning ended, while
both were the same level. Kills with assists (ganks) and kills across a level
gap are excluded. Pooled across every band's counter window, because a
per-level split needs every fight available. Only games crawled after lane
kills started being recorded (migration `0022`) contribute, so `games` starts
at zero and grows.

```json
{
  "patch": "16.19",
  "role": "TOP",
  "champion_id": 2,
  "enemy_champion_id": 12,
  "games": 1840,
  "minimum_fights": 20,
  "levels": [
    {"level": 3, "wins": 22, "losses": 9, "fights": 31, "enough": true},
    {"level": 5, "wins": 8, "losses": 6, "fights": 14, "enough": false}
  ]
}
```

`wins` are fights `champion_id` won. A level absent from `levels` has no
recorded fights. Below `minimum_fights` (`enough: false`) the web shows the
count but no winner. `400 invalid_request` for an unsupported role.

## What is deliberately not here

- No rank, region, role, or match-ID inputs anywhere (master plan §10: the user types exactly a
  Riot ID and, later, a champion name).
- No item-build or rune-build fields anywhere outside §4.1 and §4.3, and neither of those ever
  draws one from LOW or MID: both are `band='HIGH'` (Master/Grandmaster/Challenger) only. LOW and
  MID stay inputs to the win-rate gap and monotonicity stats in §4 itself, and no build or rune
  figure may be drawn from a pool that includes them. A build path derived from mixed or lower
  bands is not an answer to "what do the good players build".
- No endpoint returns another player's data beyond what that player's own Riot ID lookup produced.
- No laning-report or baseline endpoints — those are Phase 6.

## Abuse limits and input rules (added after the run-1 security audit)

- `POST /api/v1/lookups` has its own per-client limit (default burst 10, 6 a minute, `LOOKUP_*`). Over it, or when 100 lookups are already queued, the API answers `429 rate_limited`. Asking again for a player whose job is still `QUEUED` or `RUNNING` returns that same job instead of queuing another. An unknown Riot ID is remembered for 5 minutes. A Riot ID is at most 100 characters and its name and tag cannot be `.` or `..`.
- When the shared Riot budget would make a visitor's request wait longer than `INTERACTIVE_RIOT_MAX_WAIT_SECONDS`, the API answers `503 riot_unavailable` instead of holding the connection.
- Every champion id on a `/api/v1/counters/...` route and on `unavailable-requests` must be a champion the site knows (`src/lol_intel/counters/roster.py`); anything else is `400 invalid_request`. Player ids and match ids must match `^[A-Za-z0-9_-]{1,100}$`.
- Cold reads of counters, tier-list, champion-builds, items and level-duels are limited per client (default burst 10, 30 a minute) before the shared budget. champion-builds, items and level-duels are cached for 120 seconds in their own cache.
- `GET /api/v1/players/{puuid}/history` accepts an optional `X-Rank-Token`. Only a request carrying the token of the browser that started rank tracking renews that tracking; it lapses after 30 days without one. `POST .../rank-tracking` is limited to 5 starts an hour per client.
- Per-client limits key an IPv6 client on its /64 prefix.
- Request bodies over 64 KB are refused at the proxy (`413`).
- While tracking is on, the viewer worker also fetches the player's rank about every 10 minutes (one league-v4 call per tracked player, at most 200 per pass) and saves a snapshot when it changed, so LP change can be attached to each ranked game even if the page was not open.
- `POST /api/v1/feedback` (the "Wrong? Tell me" form) takes `{path, message, context?, contact?, website?}` and answers `204`. `path` is a site path, `message` is 3 to 1,000 characters, `contact` at most 100. A non-empty `website` (a hidden field only bots fill) is dropped quietly with the same `204`. Limits: 3 messages then 6 an hour per client, and a site-wide cap; over them the API answers `429`. Control and direction characters are removed before storing. Read it on the server with `scripts/read_feedback.py`.
