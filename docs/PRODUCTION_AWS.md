# AWS production operations

This is the authoritative runbook for the live Laning Lab deployment. The older
Sprint 3 runbook describes the retired DigitalOcean host and is historical only.

## Access metadata (no secrets)

| Setting | Production value |
|---|---|
| Public site | `https://laning.gg` |
| AWS service | Lightsail |
| AWS region | `ap-southeast-1` |
| Instance | `lol-intel-production` |
| Static public IP | `52.74.208.5` |
| SSH user | `ubuntu` |
| Local SSH key | `C:\Users\LEBUSSY\.ssh\lol-intel-lightsail.pem` |
| Application directory | `/opt/lol-intel` |

The SSH key is the credential. There is no SSH password. Never commit, paste,
upload, or print the private key. The path above is deliberately only a pointer
to the key on the operator's Windows machine. Application secrets remain in
`/opt/lol-intel/.env` on the server and must not be copied into Git or chat.

Connect from PowerShell:

```powershell
ssh -i "$env:USERPROFILE\.ssh\lol-intel-lightsail.pem" ubuntu@52.74.208.5
```

The instance can also be inspected without SSH:

```powershell
aws lightsail get-instance `
  --instance-name lol-intel-production `
  --region ap-southeast-1
```

## Where to edit the website

- Page and component code: `web/src/`
- Browser API client and mock data: `web/src/lib/api.ts`
- Backend HTTP routes: `src/lol_intel/api/`
- Tier-list response assembly and policy: `src/lol_intel/counters/`
- Public proxy/TLS routing: `deploy/Caddyfile`
- Runtime configuration: `/opt/lol-intel/.env` on the server only

Production is not a Git checkout. Edit and test in the local repository, commit
and push the change, then send the tracked commit to `/opt/lol-intel`. Do not
edit generated frontend files inside a running container; rebuilding the image
will discard those edits.

Before editing, preserve unrelated working-tree changes:

```powershell
git status --short
```

For frontend work, run:

```powershell
cd web
npm run lint
npm run build
cd ..
```

Run the relevant Python tests for backend work; use the full suite before a
high-risk deployment:

```powershell
python -m pytest
```

## Deploy a committed change

The normal production deployment is one command from a clean tracked tree:

```powershell
.\scripts\deploy_production.ps1
```

It archives the current commit, builds and tags every application image with
the commit, runs migrations, waits for health checks, recreates the proxy so it
resolves fresh container addresses, installs tracked cron files, and runs the
public smoke test. The previous release remains on the host. Roll it back with:

```powershell
.\scripts\rollback_production.ps1
```

Pass a recorded hexadecimal revision to roll back to a specific retained
release. Database migrations must remain backward compatible with the previous
image; the current migrations are additive for this reason.

After migration `0023`, `viewer_match` can hold ARAM, Arena, Normal, and Flex
rows. A release older than `0023` ignores the `queue_id` column and would show
those games as ranked ones, so after rolling back past it, delete them:
`DELETE FROM viewer_match WHERE queue_id <> 420;`. Players' next lookups
collect them again once a newer release is running.

The following archives tracked files from the current commit. It cannot
overwrite the server's untracked `.env` file. Using a temporary archive avoids
PowerShell changing binary data in a pipeline.

```powershell
$archive = Join-Path $env:TEMP "lol-intel-deploy.tar"
git archive --format=tar --output=$archive HEAD
scp -i "$env:USERPROFILE\.ssh\lol-intel-lightsail.pem" `
  $archive ubuntu@52.74.208.5:/tmp/lol-intel-deploy.tar
ssh -i "$env:USERPROFILE\.ssh\lol-intel-lightsail.pem" ubuntu@52.74.208.5 `
  "sudo tar -xf /tmp/lol-intel-deploy.tar -C /opt/lol-intel && rm /tmp/lol-intel-deploy.tar"
Remove-Item -LiteralPath $archive
```

For a page-only change, rebuild and restart the frontend:

```powershell
ssh -i "$env:USERPROFILE\.ssh\lol-intel-lightsail.pem" ubuntu@52.74.208.5 `
  "cd /opt/lol-intel && sudo docker compose build web && sudo docker compose up -d web proxy"
```

For an API/backend change, rebuild the API and run migrations through Compose:

```powershell
ssh -i "$env:USERPROFILE\.ssh\lol-intel-lightsail.pem" ubuntu@52.74.208.5 `
  "cd /opt/lol-intel && sudo docker compose build api migrate viewer_worker refresh && sudo docker compose run --rm migrate && sudo docker compose up -d api viewer_worker && sudo docker compose up -d --force-recreate proxy"
```

Rebuild or restart `crawler` only when crawler code or crawler configuration
changed. There must be only one crawler replica because all regions share its
rate-limit coordination. Long player-history jobs run in `viewer_worker`, not
the API container. There must also be one viewer worker: it owns recovery of a
job left `RUNNING` by an interrupted worker.

After any deployment:

```powershell
ssh -i "$env:USERPROFILE\.ssh\lol-intel-lightsail.pem" ubuntu@52.74.208.5 `
  "cd /opt/lol-intel && sudo docker compose ps"

Invoke-WebRequest https://laning.gg -Method Head
Invoke-RestMethod "https://laning.gg/api/v1/counters/tier-list?role=TOP&band=HIGH&region=ALL"
```

The proxy waits for both the API and frontend health checks before routing a
fresh Compose start. The public liveness endpoint is:

```powershell
Invoke-RestMethod "https://laning.gg/api/healthz"
```

`PUBLIC_SITE_ORIGIN` is compiled into the Next.js bundle. A change to it needs
`docker compose build web`; restarting the existing image is insufficient.
`INTERNAL_API_BASE_URL=http://api:8000` is a runtime-only Compose setting used
by Server Components. It must stay on the private service name; browsers never
receive it.

## Search visibility

The frontend generates these crawler resources from tracked code:

- `https://laning.gg/robots.txt`
- `https://laning.gg/sitemap.xml`
- canonical and Open Graph metadata on every public route
- a server-rendered default tier list, cached against the API for five minutes
- current Top and Middle champion detail URLs in the sitemap, each with a
  server-rendered win-rate snapshot, measured builds and rune pages
- current Top and Middle opponent-counter URLs, seeded from the served shortcut
  and pair-ready lists and rendered with direct matchup samples

`www.laninglab.com` permanently redirects to the canonical apex domain. Caddy
also adds the tracked security headers in `deploy/Caddyfile` and strips both
application `Server` and framework `X-Powered-By` disclosure headers.

The `sc-domain:laninglab.com` Google Search Console property was verified by
DNS on 2026-10-04. Its sitemap was submitted and processed successfully with
270 discovered pages on that date. The verification TXT record at the apex is
load-bearing and must remain in Spaceship DNS. Never add its private value to
this document or Git; verification tokens belong only in provider
configuration.

Bing Webmaster ownership remains account-level external state. After verifying
it, submit the sitemap URL above. For either provider, inspect `/tier-list` to
confirm its rendered HTML contains champion rows after a major frontend change.

Bing ownership was verified by CNAME on 2026-10-04 and the sitemap processed
successfully with 270 discovered URLs. The Bing CNAME is load-bearing and must
remain in Spaceship DNS.

IndexNow uses `INDEXNOW_KEY` from the server-local `.env`; never put its value in
Git, logs, or chat. The frontend exposes the matching text response at the
origin root as `/<key>.txt`, and the API image contains a submission command. Use the
sitemap form once when enabling the integration, then submit only URLs that were
actually added, changed, or deleted:

```powershell
ssh -i "$env:USERPROFILE\.ssh\lol-intel-lightsail.pem" ubuntu@52.74.208.5 `
  "cd /opt/lol-intel && sudo docker compose exec -T api python /app/scripts/submit_indexnow.py --core"
```

For a specific changed page, replace `--core` with `--url` followed by its
canonical URL. A successful command prints only the URL count and HTTP status;
it never prints the key.

## Counter refresh schedule

The crawler writes live tables, while the tier list reads materialized aggregate
views. Production must therefore run `scripts/refresh_counters.py` every thirty
minutes. Without this job, the page's "Stats last refreshed" timestamp freezes
and champion build counts can temporarily compare new item rows with an old
aggregate denominator.

The tracked schedule is `deploy/lol-intel-refresh.cron`. Install or restore it:

```powershell
scp -i "$env:USERPROFILE\.ssh\lol-intel-lightsail.pem" `
  deploy/lol-intel-refresh.cron `
  ubuntu@52.74.208.5:/tmp/lol-intel-refresh.cron

ssh -i "$env:USERPROFILE\.ssh\lol-intel-lightsail.pem" ubuntu@52.74.208.5 `
  "sudo install -m 0644 /tmp/lol-intel-refresh.cron /etc/cron.d/lol-intel-refresh && sudo systemctl restart cron"
```

Run and verify a refresh manually:

```powershell
ssh -i "$env:USERPROFILE\.ssh\lol-intel-lightsail.pem" ubuntu@52.74.208.5 `
  "cd /opt/lol-intel && sudo docker compose --profile operations run --rm --no-deps refresh"

ssh -i "$env:USERPROFILE\.ssh\lol-intel-lightsail.pem" ubuntu@52.74.208.5 `
  "systemctl is-active cron; sudo tail -n 30 /var/log/lol-intel-refresh.log"
```

Refreshes use a PostgreSQL advisory lock. If a manual run overlaps cron, one
process prints `skipped: another refresh already holds the advisory lock`; that
is expected and does not indicate data loss. The refresh is a separate one-shot
container so rebuilding or replacing the API cannot interrupt it.

Migration `0019` adds a corpus-only covering index for the aggregate joins, and
the refresh connection receives bounded 64 MB work/maintenance memory. These
settings avoid millions of cold heap reads and repeated disk spills without
raising memory limits for the API, crawler, or PostgreSQL generally. A normal
no-backup refresh must finish inside the 45-minute freshness alert window.

## Privacy maintenance

`scripts/prune_personal_data.py` enforces the retention windows published in
`docs/PRIVACY_DATA_MAP.md`. The windows themselves live in
`src/lol_intel/db/retention.py`; the pruner deletes by them and the monitor
alerts from them, so change the code and the data map together.

| Table | Deleted when |
| --- | --- |
| `viewer_match` | `fetched_at` older than 365 days |
| `job` | `created_at` older than 90 days and status `DONE` or `FAILED` |
| `web_vital_sample` | `created_at` older than 30 days |

`deploy/lol-intel-privacy.cron` runs it daily at 03:10 Singapore time as the
profile-only `privacy_maintenance` one-shot container. `deploy_remote.sh`
installs it to `/etc/cron.d/lol-intel-privacy` on every deployment. Run and
verify it manually:

```powershell
ssh -i "$env:USERPROFILE\.ssh\lol-intel-lightsail.pem" ubuntu@52.74.208.5 `
  "cd /opt/lol-intel && sudo docker compose --profile operations run --rm --no-deps privacy_maintenance"

ssh -i "$env:USERPROFILE\.ssh\lol-intel-lightsail.pem" ubuntu@52.74.208.5 `
  "test -f /etc/cron.d/lol-intel-privacy && sudo tail -n 20 /var/log/lol-intel-privacy.log"
```

A healthy run prints one `privacy maintenance complete:` line with per-table
counts. `skipped: privacy maintenance already running` means an overlapping run
holds the transaction-scoped advisory lock; that is expected. Any
`privacy maintenance failed:` line is actionable. All deletes run in one
transaction, so a failure removes nothing and the next run retries.

The production snapshot alerts `privacy_retention_overdue:<rules>` when any row
outlives its window by more than two days, which is one missed daily run of
slack. Investigate the log above, fix the cause, then run the job manually and
confirm the alert clears.

Viewer collection stores only the requested player's participant row; the
other nine players in a scoreboard are fetched from Riot on demand and never
persisted. Migration `0021` removed the legacy rows earlier collection had
saved for players who never requested a lookup.

## Advertising

Ads are off until four server `.env` values are set. While they are empty, no
ad script loads, `/ads.txt` returns 404, the policy pages say the site has no
advertising cookies, and the content security policy stays same-origin.

| `.env` value | Meaning |
| --- | --- |
| `ADSENSE_CLIENT` | Publisher id from AdSense, `ca-pub-` plus 16 digits |
| `ADSENSE_SIDE_SLOT` | Numeric id of a 160×600 display ad unit created in AdSense |
| `AD_CSP_SOURCES` | Image, frame, and connection hosts: `https://*.googlesyndication.com https://*.google.com https://*.doubleclick.net https://*.adtrafficquality.google https://*.gstatic.com` |
| `AD_CSP_SCRIPT_SOURCES` | Script hosts only: `https://pagead2.googlesyndication.com https://fundingchoicesmessages.google.com https://*.adtrafficquality.google` |

The first two are compiled into the web bundle, so set them, then deploy
normally; the deployment rebuilds `web` and recreates `proxy`. Then open a
statistics page on a wide screen and confirm the browser console shows no
Content-Security-Policy violations; add only the specific script host a
violation names, never a `*.google.com` script wildcard. Also confirm
`https://laning.gg/ads.txt` shows the publisher line and the privacy page
shows its Advertising section.

Ads render only as fixed side rails on screens at least 1360 px wide on the
tier list, counters, champion, and methodology pages; they never appear on the
lookup or scoreboard, and narrower screens never download the ad script. In
AdSense, keep Auto ads off (their anchor and vignette formats would cover the
page) and publish a GDPR message under Privacy & messaging so EEA, UK, and
Swiss visitors receive Google's certified consent prompt. Publish that
message before setting the `.env` values: the ad script is what shows it, and
without a published message ads would load without consent where it is required.

## Backups and restore verification

The database streams directly to the private encrypted S3 bucket
`laninglab-production-backups-076429318998-ap-southeast-1`; no second local copy
is written to the Lightsail disk. `/etc/cron.d/lol-intel-backup` runs it daily at
02:30 Singapore time. S3 lifecycle policy retains daily copies for 14 days,
Sunday copies for 42 days, and first-of-month copies for 400 days.
The backup is a PostgreSQL 16 physical base backup compressed with Zstandard.
It copies database pages sequentially instead of reconstructing almost 300
million rows through SQL, which is substantially faster for this corpus. The
script uses pipe-failure propagation and a named PostgreSQL session; if a run
is cancelled or its uploader fails, its exit trap terminates that session
instead of leaving an orphan backup consuming production I/O. An archive is
first uploaded under `staging/` and is copied into `daily/` only after the full
producer/uploader pipeline succeeds. Interrupted staging objects and multipart
uploads are removed by the exit trap, with a one-day bucket lifecycle as a
second cleanup boundary. Therefore the restore verifier never selects a
partially uploaded archive as the newest daily backup. While a counter
materialized-view refresh is active, the backup automatically pauses
`pg_basebackup` and resumes the same backup afterward. Public aggregate
freshness therefore has priority over backup throughput. Because tar-to-stdout
uses PostgreSQL's `fetch` WAL mode, the script temporarily reserves an 8 GB
`wal_keep_size` window so a checkpoint cannot recycle the backup's required
WAL before the final archive is assembled. Its exit trap restores the exact
previous setting on success, cancellation, or failure.

The uploader credential is only in root-readable
`/opt/lol-intel/.backup.env`. Never print or copy it into Git. Its IAM user can
only list and read/write objects in this one backup bucket. Rotate it by
creating a replacement access key, updating the file, testing a backup, and
then deleting the old key.

AWS EventBridge invokes `laninglab-monthly-restore-verifier` on the first day of
each month. It launches an encrypted 200 GB disposable EC2 instance, checks the
newest archive with `zstd -t` and `pg_verifybackup`, boots it with PostgreSQL 16,
verifies schema and non-empty core tables, writes a JSON result under
`s3://.../verification/`, and terminates itself.
The instance has no inbound service and exists only for the restore test.
The launcher reuses an already-running verifier and passes the EventBridge event
ID as EC2's idempotency token, so delivery retries cannot create duplicate
restore instances. The disposable PostgreSQL disables durability only inside
that throwaway verifier; production PostgreSQL retains its normal durability
settings.

Check backup state without exposing credentials:

```powershell
aws s3 ls s3://laninglab-production-backups-076429318998-ap-southeast-1/daily/ `
  --region ap-southeast-1
aws s3 ls s3://laninglab-production-backups-076429318998-ap-southeast-1/verification/ `
  --region ap-southeast-1
```

The infrastructure is declared in `deploy/backup-stack.yaml`; its
CloudFormation stack is `laninglab-backups`. The bucket has a retain policy, so
deleting the stack cannot delete the backup data accidentally.

## Monitoring

The hourly production monitor checks the public health endpoint, tier page,
sitemap, aggregate age, container health, crawler and viewer-worker heartbeat,
cron, disk thresholds, ingestion by platform/band, patch readiness, lookup job
outcomes, Core Web Vitals p75, privacy retention, latest S3 backup, and monthly
restore result. Host-side it should also flag a missing
`/etc/cron.d/lol-intel-privacy` or a `privacy maintenance failed` line in
`/var/log/lol-intel-privacy.log` since the previous check.
The database half of that snapshot is available as JSON:

```powershell
ssh -i "$env:USERPROFILE\.ssh\lol-intel-lightsail.pem" ubuntu@52.74.208.5 `
  "cd /opt/lol-intel && sudo docker compose exec -T api python /app/scripts/production_status.py"
```

It exits non-zero for an actionable condition. Web Vital samples are anonymous
path/metric/value measurements retained in PostgreSQL for 30 days; alert
targets are p75 LCP 2.5 s, INP 200 ms, and CLS 0.1.

## Current infrastructure notes

- DNS A records for `laninglab.com` and `www.laninglab.com` point to
  `52.74.208.5` at Spaceship.
- The old DigitalOcean host `167.71.199.67` is a rollback source only. Its
  application stack is stopped; do not deploy there.
- The PostgreSQL data lives in the Lightsail instance's Docker volume. Never
  remove volumes during a normal deployment.
- `.env` and database credentials are server-local secrets. Inspect only the
  specific setting required for a task and do not print the whole file.

## Domain move (November 2026)

The site moved from `laninglab.com` to `laning.gg` (registered at Porkbun, DNS
at Porkbun: A `laning.gg` and A `www` -> `52.74.208.5`). On the server,
`PUBLIC_SITE_HOST=laning.gg`, `PUBLIC_SITE_ORIGIN=https://laning.gg` and
`API_CORS_ORIGINS=https://laning.gg`. Caddy answers `laninglab.com` and
`www.laninglab.com` with a permanent redirect to the same path on `laning.gg`,
so `laninglab.com` must stay registered and pointed at the server for at least
a year. Search Console: add the `laning.gg` property, submit its sitemap, then
use Change of Address from the `laninglab.com` property.
