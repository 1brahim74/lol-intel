# S1-B — Riot API key: application, verification, rotation

**Task P1-1.** Two parts: file the Personal App application (you, ~20 min, then ~10 business
days of waiting), and verify the dev key works today (one command).

The waiting is not blocking — **you crawl on the dev key while the application sits**. That's
the whole reason this task comes first: it costs twenty minutes and buys back ten days.

---

## Part 1 — File the Personal App application

Go to https://developer.riotgames.com → **Register Product** → **Personal API Key**.

> ⚠️ **Apply for Personal, not Production.** Production requires a working prototype and
> public readiness — you have neither yet, and applying burns the attempt. Personal keys skip
> verification, don't expire every 24 hours, and suit a small-audience project exactly.

### Draft answers for the form

Adapt these; they're written to match what the reviewers look for — a specific, small,
non-commercial project that names the endpoints it uses.

**Product name**
```
LoL Laning Intelligence
```

**Product URL** — if you don't have one yet, say so plainly rather than inventing one; a dead
link is worse than an honest blank.
```
Not yet deployed. Personal project, currently in development.
Will be a single small web app; happy to provide the URL once it is live.
```

**Product description**
```
A personal, non-commercial web tool that analyses the laning phase (first 14 minutes) of
ranked Solo/Duo games for TOP and MIDDLE lane.

For a given player it compares their early-game gold, CS, XP and item timings against
patch-matched baselines drawn from three skill bands (Gold–Platinum, Emerald–Diamond,
Master+), and highlights where the game diverged from those baselines.

The analysis is a transparent rule engine, not machine learning: every result names the
specific in-game event that produced it. All statistics are displayed with their sample
size and confidence intervals.

Audience is small — myself and a handful of friends. Not monetised, no advertising, no
resale or redistribution of Riot data.
```

**Which APIs will you use?**
```
- ACCOUNT-V1        Riot ID -> PUUID lookup
- LEAGUE-V4         Seeding the Master+ band (challenger/grandmaster/master leagues)
- LEAGUE-EXP-V4     Seeding Gold/Platinum/Emerald/Diamond by tier and division
- MATCH-V5          Match IDs by PUUID, match summaries, and match timelines
```

**How will you store data?**
```
PostgreSQL, self-hosted. Only derived per-participant fields are persisted (gold, CS, XP,
levels, item purchase events, kill events, runes, final items).

Raw match timeline payloads are parsed in-stream and discarded — never stored. Only
aggregated, patch-pinned statistics are served to users.
```

**Rate limiting**
```
Client-side dual-window limiter enforcing both 20 requests/1s and 100 requests/120s, with
per-method counters reconciled against the X-App-Rate-Limit-Count response header on every
call. 429 responses sleep for exactly the Retry-After duration. 5xx responses use capped
exponential backoff. No parallel requests beyond the configured window.
```

### After submitting

- [ ] Application submitted
- [ ] **Daily key-rotation alarm set** — this is risk R3, and it stalls the crawl silently
- [ ] Note the submission date here: `________`

---

## Part 2 — Verify the dev key

Platform is `euw1`, and EUW routing is uniform (`europe` serves both `match-v5` and
`account-v1`), so there is no route ambiguity to resolve — this is a straight key check plus
one format confirmation.

```bash
export RIOT_API_KEY="RGAPI-xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx"
```

### 2a. Key is alive, and **both** corpus platforms are reachable

The corpus is `euw1` + `kr`, so both must answer. One key covers all regions.

```bash
for P in euw1 kr; do
  CODE=$(curl -s -o /dev/null -w "%{http_code}" \
    "https://${P}.api.riotgames.com/lol/league/v4/challengerleagues/by-queue/RANKED_SOLO_5x5" \
    -H "X-Riot-Token: ${RIOT_API_KEY}")
  echo "${P}: ${CODE}"
done
```

| Result | Meaning |
|---|---|
| `200` on both | ✅ Key valid, both corpus platforms reachable |
| `403` | Key expired or wrong — regenerate at developer.riotgames.com |
| `429` | Rate limited already — wait for `Retry-After` |

> 📌 **Rate-limit buckets are per-region**, which is why a second corpus region is roughly a
> free parallel crawl rather than a halving of the first. Confirm your limiter keys its
> counters as `rl:{region}:{method}` — a single global counter would throw that away and
> silently halve the crawl.

### 2a-bis. Corpus routes differ — confirm both

`match-v5` takes the **regional route**, and the two corpus platforms don't share one:

```bash
echo "euw1 -> europe ; kr -> asia"
for R in europe asia; do
  CODE=$(curl -s -o /dev/null -w "%{http_code}" \
    "https://${R}.api.riotgames.com/lol/match/v5/matches/BOGUS_ID" \
    -H "X-Riot-Token: ${RIOT_API_KEY}")
  echo "${R}: ${CODE}   # 404 = route alive (bogus id), 403 = key problem"
done
```

A `404` here is **success** — it means the route answered and simply had no such match. A
`403` means the key, not the route.

### 2b. Riot ID → puuid on the `europe` route

```bash
GAME_NAME="YourName"
TAG_LINE="EUW"

curl -s "https://europe.api.riotgames.com/riot/account/v1/accounts/by-riot-id/${GAME_NAME}/${TAG_LINE}" \
  -H "X-Riot-Token: ${RIOT_API_KEY}"
```

Returns a JSON body containing `puuid`. A `404` here means the Riot ID doesn't exist **on
EUW** — which is itself the P6-4 answer: if your own account isn't on EUW, resolve that
before S1-E (see the README's P6-4 warning).

### 2c. `match-v5` on the same `europe` route

```bash
PUUID="<puuid from 2b>"

curl -s -o /dev/null -w "%{http_code}\n" \
  "https://europe.api.riotgames.com/lol/match/v5/matches/by-puuid/${PUUID}/ids?queue=420&count=1" \
  -H "X-Riot-Token: ${RIOT_API_KEY}"
```

`200` confirms match access. Note the asymmetry worth internalising now: **`euw1` for
league/summoner, `europe` for account/match.** Mixing them is the single most common 404 in
this API, and S1-E will hit it if config collapses the two into one "region" string.

### 2d. Confirm the patch string format

```bash
MATCH_ID="<a match id from 2c>"

curl -s "https://europe.api.riotgames.com/lol/match/v5/matches/${MATCH_ID}" \
  -H "X-Riot-Token: ${RIOT_API_KEY}" | grep -o '"gameVersion":"[^"]*"'
```

Expect something like `"gameVersion":"16.17.123.4567"`. The crawler truncates this to the
first two components (`16.17`) for the `patch` column. **Confirm the format matches before
S1-H writes it into every row** — a wrong truncation silently poisons every aggregate, and
you would not notice until Phase 5.

---

## Part 3 — Key rotation until the Personal key lands

Dev keys deactivate every 24 hours. Until Personal is approved:

- [ ] Daily alarm to regenerate at https://developer.riotgames.com
- [ ] Key read from env/secret, never hardcoded — rotation must not require a code change
- [ ] Worker **exits non-zero on 403** (P1-3), so a dead key is loud, not silent
- [ ] Check the row count daily — a flat count is the real symptom

> The failure mode here isn't a crash, it's an overnight stall you don't notice for three
> days. §1.1: that data is gone permanently.

---

## S1-B done when

- [ ] Personal App application submitted, date recorded above
- [ ] Daily rotation alarm set
- [ ] `2a` returns `200` for **both** `euw1` and `kr`
- [ ] `2a-bis` returns `404` (not `403`) on both `europe` and `asia` — routes alive
- [ ] `2b` returns a puuid for your own Riot ID
- [ ] `2c` returns `200` — `match-v5` reachable on your own region's route
- [ ] `2d` confirms the `gameVersion` format

Phase 0 then exits and S1-C (infrastructure) is unblocked.

> **Your own account does not need to be on a corpus region.** Corpus region (`euw1`, `kr`)
> and viewer region (anywhere) are separate settings, so P6-4's "hand-check ten of your own
> games" works from whatever server you play on. Use *your* region's route for `2b`–`2d`.
