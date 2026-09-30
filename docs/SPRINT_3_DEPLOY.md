# Sprint 3 deployment runbook

> **Historical document.** Production moved from the DigitalOcean host in this
> file to AWS Lightsail. Do not run the old `root@167.71.199.67` commands.
> Current access, deployment, page-editing, and refresh instructions are in
> [`PRODUCTION_AWS.md`](PRODUCTION_AWS.md).

Written for whoever deploys this (today: the project's one operator). Sprint 3's code is merged and
tested offline; nothing here has run against the live droplet yet. Follow this top to bottom.

**Do not start until Sprint 2's exit gate has passed** (`SPRINT_3_PLAN.md` §0). The week-long run
began 2026-09-14 02:56:34 UTC and ends ~2026-09-21 03:00 UTC.

## 0. What is already true

- `sprint-3` on GitHub holds every piece: region resolution, account/history collection, jobs,
  stats, the FastAPI layer and the Next.js frontend in `web/`.
- The droplet (167.71.199.67, 4 GB) runs `crawler`, `postgres`, `redis` from `/opt/lol-intel`.
  It is **not** a git checkout: code arrives by tar over ssh (§2).
- `.env` exists only on the droplet and is gitignored. It holds the Riot Personal key. Never
  commit it, never echo it into a commit message.
- Migrations 0002 (`viewer_match`) and 0003 (`job.error/route/updated_at`) have NOT been applied to
  production yet. Both are additive.

## 1. Before touching anything: take the baselines

Two exit-gate items are comparisons, so the "before" numbers must exist first.

```sh
ssh root@167.71.199.67 'cd /opt/lol-intel && docker compose exec -T crawler \
    python /app/scripts/ingest_rate.py --days 1'          # gate: ingest rate must not drop
ssh root@167.71.199.67 'cd /opt/lol-intel && docker compose exec -T postgres \
    psql -U lolintel -d lolintel -c "SELECT count(*) FROM match; SELECT count(*) FROM lane_matchup;"'
```

Write both down. Re-run the same two commands after deploy and compare.

Measured 2026-09-16 (mid-run, before any Sprint 3 code touched the box):

| | |
|---|---|
| `match` rows | 302,062 |
| `lane_matchup` rows | 1,208,248 |
| `match` rows with `is_corpus = FALSE` | **0** |
| `alembic_version` | 0001 |

That zero is the number §7's corpus-purity item must still show afterwards.

## 2. Ship the code (does not touch the running crawler)

From the repo root, on the machine holding the checkout:

```sh
git checkout sprint-3 && git pull
git ls-files | tar -czf - -T - | ssh root@167.71.199.67 "tar -xzf - -C /opt/lol-intel"
```

`git ls-files` ships tracked files only, so the droplet's `.env` survives untouched.

## 3. Add the API's one new setting

```sh
ssh root@167.71.199.67 'cd /opt/lol-intel && cp .env .env.bak-pre-sprint3 && \
    grep -q API_CORS_ORIGINS .env || echo "API_CORS_ORIGINS=http://167.71.199.67" >> .env'
```

Keep the backup: it is the fastest rollback for a bad edit.

## 4. Apply the migrations and start the API

`docker compose up -d api` pulls in `migrate` (it is a dependency), which runs
`alembic upgrade head` and applies 0002 and 0003. **The crawler is not restarted and its image is
not rebuilt** — building one service does not touch another's image.

```sh
ssh root@167.71.199.67 'cd /opt/lol-intel && docker compose build api && docker compose up -d api'
ssh root@167.71.199.67 'cd /opt/lol-intel && docker compose logs --tail=30 migrate; docker compose ps'
```

Confirm, before going further:

```sh
ssh root@167.71.199.67 'cd /opt/lol-intel && docker compose exec -T postgres psql -U lolintel \
    -d lolintel -c "\d viewer_match" -c "\d job" -c "SELECT version_num FROM alembic_version;"'
```

`alembic_version` must read `0003`, `job` must have `error`, `route` and `updated_at`, and
`viewer_match` must exist.

## 5. Smoke-test the API on the box

It listens on `127.0.0.1:8000` by design, so test it from the droplet:

```sh
ssh root@167.71.199.67 'curl -s -X POST localhost:8000/api/v1/lookups \
    -H "Content-Type: application/json" -d "{\"riot_id\":\"<a real Riot ID>\"}"'
# -> 202 {"job_id":...,"puuid":...,"status":"QUEUED"}
ssh root@167.71.199.67 'curl -s localhost:8000/api/v1/jobs/<job_id>'
# poll until DONE, then:
ssh root@167.71.199.67 'curl -s "localhost:8000/api/v1/players/<puuid>/history?tz_offset_minutes=0"'
```

Also check the two deliberate failure shapes: a Riot ID without `#` must return
`400 {"error":"invalid_riot_id",...}`, and an unknown id must return `404 job_not_found`.

## 6. The frontend, and the one thing that will bite

`NEXT_PUBLIC_API_BASE_URL` is inlined by `next build`; it is NOT read at runtime. The API is bound
to `127.0.0.1:8000` and must never be published to the internet. So `deploy/Caddyfile` serves ONE
origin on port 80: `/api/*` goes to `api:8000` (prefix intact — FastAPI serves `/api/v1/...`), and
everything else to `web:3000`. Same origin means production needs no CORS at all.

Set the origin BEFORE building, because the value is baked into the browser bundle:

```sh
ssh root@167.71.199.67 'cd /opt/lol-intel &&     grep -q PUBLIC_SITE_ORIGIN .env || echo "PUBLIC_SITE_ORIGIN=http://167.71.199.67" >> .env'
ssh root@167.71.199.67 'cd /opt/lol-intel && docker compose build web && docker compose up -d web proxy'
```

`docker compose build web` on the droplet runs `npm ci` and `next build` inside the image: a few
minutes, ~1 GB of RAM, and it does not touch the crawler. If the box is tight on memory, check
`free -h` first.

The firewall currently allows SSH only, so the site is unreachable until port 80 is opened. This is
the step that actually exposes the site publicly, over plain HTTP:

```sh
ssh root@167.71.199.67 'ufw allow 80/tcp && ufw status'
curl -sI http://167.71.199.67/ | head -3          # from your own machine: 200 from the frontend
curl -s http://167.71.199.67/api/v1/jobs/not-a-uuid   # {"error":"job_not_found",...}
```

Changing `PUBLIC_SITE_ORIGIN` later needs `docker compose build web` again — a restart keeps serving
the old bundle. Keep `API_CORS_ORIGINS` equal to the same origin: it is unused behind the proxy but
matters the moment anything calls the API cross-origin (a local `npm run dev` against production,
for example).

TLS, a domain, backups and the rest of the hardening are Phase 4 (`PROGRESSION_PLAN.md`). Until
then the site is IP-only plain HTTP: fine for handing the URL to one stranger (§7's last gate item),
not fine for anything public or indexed.

## 7. Verify the sprint exit gate (`SPRINT_3_PLAN.md` §6)

Run the scripted checks first — they cover §5's calls plus every documented error shape, and exit
non-zero if anything is off:

```sh
ssh root@167.71.199.67 'cd /opt/lol-intel && docker compose exec -T api     python /app/scripts/verify_sprint3.py --base-url http://localhost:8000 --riot-id "<a real Riot ID>"'
```

It also proves the job's `completed` actually advanced rather than jumping from 0 to done. What it
cannot see from outside — ingest rate and corpus purity — stays below.


| Gate item | How to check |
|---|---|
| A cold Riot ID from any region returns a real result | §5, with a Riot ID from a region outside EUW/KR |
| A repeat lookup costs zero extra Riot calls for cached things | run the same lookup twice; the second must not re-hit account-v1 (`docker compose logs api`) |
| The crawler's ingest rate has not measurably dropped | re-run §1's `ingest_rate.py`, compare |
| No corpus table gained a row from this write path | the SQL below, all three counts must be 0 |
| A stranger given only the URL gets a result without asking | hand over the URL, watch, do not coach |

```sh
ssh root@167.71.199.67 'cd /opt/lol-intel && docker compose exec -T postgres psql -U lolintel -d lolintel -c "
  SELECT count(*) AS corpus_false FROM match WHERE is_corpus = FALSE;
  SELECT count(*) AS viewer_rows_in_corpus FROM match m
    WHERE EXISTS (SELECT 1 FROM viewer_match v WHERE v.match_id = m.match_id)
      AND m.is_corpus = FALSE;
  SELECT count(*) AS orphan_matchups FROM lane_matchup l
    WHERE NOT EXISTS (SELECT 1 FROM match m WHERE m.match_id = l.match_id AND m.is_corpus);"'
```

## 7.5 Phase 5 counters (migrations 0005 and 0006)

The Counter Finder ships with the same images; nothing extra runs. What the migrations add:

- `agg_champion_band` and `agg_matchup_band` — materialised views over `lane_matchup`, created
  **WITH DATA**, so they are populated by the migration itself and `REFRESH ... CONCURRENTLY`
  (which Postgres refuses on a never-populated view) is legal from the first deploy.
- `agg_region_agreement`, `agg_*_pooled`, `agg_*_served`, `agg_serving_patch` — plain views that
  read the two above, so they are always current and never need refreshing.

Building them takes only a read lock on `lane_matchup`, so the crawler keeps inserting throughout.

**Refreshing after new games arrive** (the aggregates are a snapshot, not live):

```sh
ssh root@167.71.199.67 'cd /opt/lol-intel && docker compose exec -T api     python /app/scripts/refresh_counters.py'
```

Safe to run any time: a session advisory lock makes a second concurrent refresh a no-op rather
than a queue, so a manual run cannot collide with the five-minute cron.

**An empty Counter Finder is usually correct, not broken.** Three thresholds gate it, and early in
a patch none of them are met:

| Gate | Requirement |
|---|---|
| A champion appears | all three bands at `n >= 150` |
| A pair (matchup) appears | all three matchup bands at `n >= 150`, else it counts in `suppressed_matchups` |
| The trap badge | every pair band at `n >= 1000` AND the gap's lower 95% bound still above 3 pp |
| A patch is served at all | 25,000 corpus matches in every band, EUW + KR pooled |

Check where the corpus actually stands before concluding anything is wrong:

```sh
ssh root@167.71.199.67 'cd /opt/lol-intel && docker compose exec -T postgres psql -U lolintel     -d lolintel -c "SELECT * FROM agg_serving_patch;"     -c "SELECT count(*) FROM agg_champion_band;" -c "SELECT count(*) FROM agg_matchup_band;"'
```

## 8. Rollback

```sh
ssh root@167.71.199.67 'cd /opt/lol-intel && docker compose stop api'   # crawler keeps running
```

That alone removes all Sprint 3 behaviour: the crawler never reads `viewer_match` or `job`. Leave
the migrations in place — they are additive and harmless. Only if a migration itself is the problem:
`docker compose run --rm migrate alembic downgrade 0001`, which drops `viewer_match` and the new
`job` columns (and the viewer data in them).

## 9. After a successful deploy

- Re-measure the ingest rate for a couple of days; §3.1's whole premise is that the crawler backs
  off as viewer traffic grows, and only measurement shows whether the 80/100 split still holds.
- Watch disk: `viewer_match` grows with every lookup, unlike the corpus, and nothing prunes it yet.
- Then Phase 4 (Deploy) per `PROGRESSION_PLAN.md`: domain, TLS, the proxy, and backups.
