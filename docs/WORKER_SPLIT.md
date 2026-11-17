# Site / worker split

## Why

Everything ran on one Lightsail instance (`lol-intel-production`, 8 GB, 2 vCPU,
burstable). From early November the crawl, the 30-minute counters refresh and the
nightly backup used slightly more CPU than the instance's baseline (~30%). The
burst balance drained for two weeks and reached 0% on 17 Nov 2026; from then on
the host was throttled and counters pages took 10-20 s. Postgres was the main
consumer (~175% CPU during refresh), not the crawler process itself.

The split puts the heavy, delay-tolerant work on its own instance so it can run
out of credits without slowing the website.

## Hosts

| | `lol-intel-production` (site) | `lol-intel-worker` |
|---|---|---|
| Public IP | 52.74.208.5 (static) | 18.142.27.20 (static) |
| Private IP | 172.26.0.56 | 172.26.0.242 |
| Runs | proxy, web, api, viewer_worker, redis, postgres (site data), corpus_replica (read-only corpus) | crawler, postgres (corpus primary), counters refresh |
| Writes | viewer lookups, jobs, rank tracking, feedback, web vitals | match, lane_matchup, item_event, bot_lane_game, jungle_game, crawl_queue, player, aggregates |

## Shared Riot budget

The crawler on the worker and the site's lookups and rank checks spend the same
Riot API key. Both use the rate-limit counters in the site's Redis (reached over
the private network, password protected), exactly as the two processes did when
they shared a host. A second Redis would let each side believe it owned the
whole budget.

## How the site reads the corpus

The worker's Postgres is the primary for all corpus data. The site runs a
read-only streaming replica of it (`corpus_replica`, compose profile `replica`,
volume `corpusreplica`), seeded with `pg_basebackup -R -S site_replica` and kept
current over the private network (replication user `replicator`, password
`REPLICATION_PASSWORD` in both `.env` files; pg_hba on the worker admits only
172.26.0.56). The API reads counters, tier list and builds through
`CORPUS_DATABASE_URL` (the replica); everything the site writes stays in its own
`postgres` (`DATABASE_URL`). Replay lag is normally under a second.

The replica replaced an earlier plan to ship a "serving copy" every two hours:
the raw rows the pages read live (about 6.6M lane rows, 1.6M games and 12.8M item
purchases for the current windows) were too large to reload that often.

## What the site reads from corpus data

Counters, tier list and champion pages read the materialized aggregates and
`counter_patch_window` / `counter_patch_state` / `counter_published`. A few
endpoints also read raw rows live (`counters/store.py`):

- item builds and runes: `lane_matchup` + `item_event`, band HIGH, HIGH window
  (one patch);
- summoner spells: `lane_matchup`, all bands, HIGH window;
- level duels: `lane_matchup` rows with lane-kill data, all bands, MID window
  (three patches).

These live reads are why the site keeps a full replica rather than only the
finished aggregates.

## Deploying

Each host has `/opt/lol-intel/.host-role` (`site` or `worker`);
`deploy/deploy_remote.sh` builds and starts only that role's services and cron
jobs. `scripts/deploy_production.ps1` deploys the site, `scripts/deploy_worker.ps1`
the worker. Deploy the worker first when a release changes the corpus schema.

## Status (17 Nov 2026)

1. Done: worker restored from the 16 Nov S3 backup; migrations at head.
2. Done: worker crawler and the 2-hourly refresh run on the worker, using the
   site Redis (bound to 172.26.0.56:6380, password protected) as the shared
   Riot rate-limit store.
3. Done: site replica seeded and streaming; API reads the corpus from it.
4. Done: site crawler stopped, site refresh cron removed. Site steal time fell
   from 50-70% to about 3%.
5. Open: after a week without problems, drop the corpus tables from the site
   database, move the corpus backup to the worker, and add a burst-credit alarm
   for both hosts.
