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
| Public IP | 52.74.208.5 (static) | 13.212.251.130 |
| Private IP | 172.26.0.56 | 172.26.0.242 |
| Runs | proxy, web, api, viewer_worker, redis, postgres (site data + serving copy) | crawler, postgres (full corpus), counters refresh, corpus backup |
| Writes | viewer lookups, jobs, rank tracking, feedback, web vitals | match, lane_matchup, item_event, bot_lane_game, jungle_game, crawl_queue, player, aggregates |

## Shared Riot budget

The crawler on the worker and the site's lookups and rank checks spend the same
Riot API key. Both use the rate-limit counters in the site's Redis (reached over
the private network, password protected), exactly as the two processes did when
they shared a host. A second Redis would let each side believe it owned the
whole budget.

## What the site reads from corpus data

Counters, tier list and champion pages read the materialized aggregates and
`counter_patch_window` / `counter_patch_state` / `counter_published`. A few
endpoints also read raw rows live (`counters/store.py`):

- item builds and runes: `lane_matchup` + `item_event`, band HIGH, HIGH window
  (one patch);
- summoner spells: `lane_matchup`, all bands, HIGH window;
- level duels: `lane_matchup` rows with lane-kill data, all bands, MID window
  (three patches).

So the site needs the aggregates plus a window-sized subset of the raw tables,
not the 30+ GB corpus.

## Serving copy

The worker builds the serving copy after each refresh; the site loads it into a
fresh schema and swaps it in with a schema rename inside one transaction, so a
reader sees either the old copy or the new one, never a mix. The API reaches the
copy through `search_path = serving, public`; site-owned tables stay in `public`.

## Cut-over checklist

1. Worker restored from the latest S3 backup; migrations at head.
2. Worker crawler + refresh running against the worker database, with the site
   Redis as the shared rate-limit store.
3. First serving copy loaded on the site and checked against the live pages.
4. Site crawler and refresh cron disabled; API switched to the serving schema.
5. After a week without problems: drop the corpus tables from the site database
   and move the corpus backup to the worker.
