# AWS production operations

This is the authoritative runbook for the live Laning Lab deployment. The older
Sprint 3 runbook describes the retired DigitalOcean host and is historical only.

## Access metadata (no secrets)

| Setting | Production value |
|---|---|
| Public site | `https://laninglab.com` |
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
  "cd /opt/lol-intel && sudo docker compose build api migrate viewer_worker refresh && sudo docker compose run --rm migrate && sudo docker compose up -d api viewer_worker"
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

Invoke-WebRequest https://laninglab.com -Method Head
Invoke-RestMethod "https://laninglab.com/api/v1/counters/tier-list?role=TOP&band=HIGH&region=ALL"
```

The proxy waits for both the API and frontend health checks before routing a
fresh Compose start. The public liveness endpoint is:

```powershell
Invoke-RestMethod "https://laninglab.com/api/healthz"
```

`PUBLIC_SITE_ORIGIN` is compiled into the Next.js bundle. A change to it needs
`docker compose build web`; restarting the existing image is insufficient.
`INTERNAL_API_BASE_URL=http://api:8000` is a runtime-only Compose setting used
by Server Components. It must stay on the private service name; browsers never
receive it.

## Search visibility

The frontend generates these crawler resources from tracked code:

- `https://laninglab.com/robots.txt`
- `https://laninglab.com/sitemap.xml`
- canonical and Open Graph metadata on every public route
- a server-rendered default tier list, cached against the API for five minutes
- current Top and Middle champion detail URLs in the sitemap, each with a
  server-rendered win-rate snapshot, measured builds and rune pages
- current Top and Middle opponent-counter URLs, seeded from the served shortcut
  and pair-ready lists and rendered with direct matchup samples

`www.laninglab.com` permanently redirects to the canonical apex domain. Caddy
also adds the tracked security headers in `deploy/Caddyfile`.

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
views. Production must therefore run `scripts/refresh_counters.py` every five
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

## Current infrastructure notes

- DNS A records for `laninglab.com` and `www.laninglab.com` point to
  `52.74.208.5` at Spaceship.
- The old DigitalOcean host `167.71.199.67` is a rollback source only. Its
  application stack is stopped; do not deploy there.
- The PostgreSQL data lives in the Lightsail instance's Docker volume. Never
  remove volumes during a normal deployment.
- `.env` and database credentials are server-local secrets. Inspect only the
  specific setting required for a task and do not print the whole file.
