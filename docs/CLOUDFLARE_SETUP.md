# Putting Cloudflare in front of laninglab.com

Why: Cloudflare absorbs floods and serves the cached pages (`/tier-list`,
`/champions/*`, `/counters/*`, which already send shareable `Cache-Control`)
without touching the server. The code is ready; these are the steps that need
the account owner.

## 1. Account and DNS (owner)
1. Create a free Cloudflare account, add `laninglab.com`, choose the Free plan.
2. Cloudflare imports the DNS records. Check `A laninglab.com -> 52.74.208.5`
   and `www` are present and **proxied (orange cloud)**.
3. At the domain registrar, replace the nameservers with the two Cloudflare
   gives you. Wait until Cloudflare says "Active".
4. SSL/TLS mode: **Full (strict)**. (Caddy already holds a valid certificate.)

## 2. Tell the server to trust Cloudflare (before the firewall step)
Without this the API would see only Cloudflare's addresses and rate-limit all
visitors as one. Build the value and add it to the server `.env`:

```
curl -s https://www.cloudflare.com/ips-v4 https://www.cloudflare.com/ips-v6 | tr '\n' ' '
# .env:  CLOUDFLARE_RANGES=173.245.48.0/20 103.21.244.0/22 ...   (the output)
docker compose up -d caddy
```

Caddy then reads the visitor address from `CF-Connecting-IP` only for
connections that come from those ranges, and writes it into
`X-Forwarded-For` for the API (a visitor-supplied value is discarded). Tested
on Caddy 2.11.4: a spoofed header is ignored both with and without the ranges.

## 3. Lock the origin (owner, AWS Lightsail firewall)
Only after step 2 works: restrict ports 80 and 443 to Cloudflare's ranges (the
same list), leaving SSH as it is. Otherwise anyone can still hit
`52.74.208.5` directly and skip every protection. Cloudflare changes its list
rarely; re-run step 2's command a few times a year.

## 4. Rules in the dashboard
- Security > WAF > Rate limiting: `/api/v1/feedback*` and `/api/v1/viewer*`,
  e.g. 30 requests per 10 seconds per IP, action Block for 10 minutes.
- Security > Bots: turn on Bot Fight Mode.
- Caching: leave defaults. The origin sends `s-maxage=300` on the shared pages
  and no-store on everything else, so nothing private is cached.
- Do not cache `/api/*`.

## 5. Check
Open the site, then `curl -I https://laninglab.com/tier-list` should show
`cf-cache-status: HIT` on the second request. Submit a "Wrong? Tell me" and
confirm it arrives (it is rate-limited per visitor address, so this proves the
real address is passed through).
