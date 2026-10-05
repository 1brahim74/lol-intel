# Riot account linking security gate

Riot Sign On is not live. This document is a release gate, not a score where
safe defaults can compensate for one critical failure. Any blocker below keeps
account creation disabled.

## Current ten-item audit

| Control | Current public site | Account-launch requirement |
|---|---|---|
| HTTPS forced | Yes | Keep HSTS and automatic certificate renewal |
| Passwords hashed | Not applicable; no passwords | Do not add site passwords; use Riot OAuth |
| Bot protection on signup | Not applicable; no signup | Rate limit OAuth starts/callbacks and add challenge only when abuse warrants it |
| Sessions expire | No sessions exist | Rotating 30-day idle, 90-day absolute server sessions |
| CSRF protection | No cookie-authenticated writes | OAuth state + PKCE and CSRF token/origin checks for authenticated writes |
| Reset links expire and are single-use | No passwords or resets | Do not add password reset; recovery happens through Riot |
| Scoped database credential | Database secrets are server-only, but services share one application role | Blocker: separate migration, API, crawler, worker, maintenance, and backup roles |
| Logs scrub secrets and identifiers | API keys are not logged; Riot errors no longer include request URLs/PUUIDs | Add structured redaction tests for cookies, OAuth codes, tokens, email, PUUID, and DSNs |
| Billing alerts | AWS budget monitoring is operationally required | Confirm alert recipients before launch and test one notification |
| Automated backups | Yes; encrypted off-host backup and restore verification | Include account/session/token tables in restore tests |

## Non-negotiable blockers

- Riot production application and Riot Sign On approval, client ID, callback
  allowlist, and approved product registration.
- No OAuth client secret, Riot token, database URL, service role, or signing key
  in browser bundles, local storage, logs, analytics, or error bodies.
- OAuth Authorization Code flow with PKCE, an unpredictable single-use `state`,
  exact callback matching, and a five-minute callback window.
- Server-side token exchange. Encrypt Riot refresh/access tokens with a key held
  outside PostgreSQL and record key version for rotation.
- Session cookie: opaque random token, only a hash in PostgreSQL, `Secure`,
  `HttpOnly`, `SameSite=Lax`, narrow path/domain, idle and absolute expiry,
  rotation after login and privilege changes, revocation on logout/deletion.
- Separate CSRF token plus Origin/Referer validation for state-changing account
  requests. SameSite is defence in depth, not the only check.
- Per-IP and per-account limits on OAuth start, callback, refresh, profile sync,
  export, and deletion. Do not challenge ordinary public reading.
- Row ownership checks on every account query. Never trust a PUUID, session ID,
  or account ID supplied by the browser as proof of ownership.
- Scoped PostgreSQL roles. The web/API role cannot migrate, manage roles, read
  backup credentials, or access unrelated operational tables.
- Dependency, secret, SAST, and production-build scans in CI. Account release
  fails on a secret in the client bundle or a critical/high finding without an
  explicit reviewed exception.

## Persistent login

The default is a 30-day idle session with a 90-day absolute limit. A valid use
rotates the session token periodically. “Remember me” may extend idle time but
never removes the absolute expiry. The device list shows creation, last use,
coarse device label, and revocation control. Logging out revokes the current
session; “log out all devices” revokes every session.

## Rank and LP snapshots

Match-v5 does not contain LP gained or lost. League-v4 provides current rank
and `leaguePoints`. After linking, a background sync records snapshots with the
observed time and latest match ID. A per-match delta is displayed only when
exactly one ranked match falls between two snapshots and there is no decay or
administrative rank change signal. Promotions, demotions, placements, decay,
and multi-match gaps are labelled as changes between snapshots, not attributed
to one game.

## Deletion and children

Verified users can export data, disconnect Riot, revoke sessions, and request
deletion. Deletion removes tokens, sessions, rank snapshots, viewer details,
lookup jobs, and direct account records. Anonymous corpus aggregates remain
only when they cannot be linked back to an account profile.

No account is created for a child under 13. The age screen is neutral and runs
before collecting account profile data. Where local law requires consent for
older minors, account creation pauses for a reviewed parent/guardian process.

