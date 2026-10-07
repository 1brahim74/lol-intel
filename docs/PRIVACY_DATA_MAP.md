# Privacy and third-party data map

Updated 5 October 2026. This inventory must be reviewed whenever a dependency,
Riot endpoint, account feature, payment feature, analytics tool, or email tool
is added.

| Data | Source | Purpose | Store | Retention |
|---|---|---|---|---|
| Riot ID to PUUID mapping | Visitor + Riot account-v1 | Resolve requested report | Redis | 30 days |
| PUUID to regional route | Riot match-v5 probes | Route match requests | Redis | 30 days; empty result 1 hour |
| Lookup job status, tag line, route | Public lookup | Run and diagnose requested job | PostgreSQL `job` | 90 days after done/failed |
| Requested player match detail (any game mode; includes the queue id) | Riot match-v5 | Recent matches and aggregates, filterable by game mode | PostgreSQL `viewer_match` | 365 days from fetch |
| "Wrong? Tell me" message, page path, optional contact | The visitor, by choice | Fix mistakes the visitor points out | PostgreSQL `feedback` | 180 days |
| Core Web Vitals + page path | Browser, opt-in only | Performance diagnosis | PostgreSQL `web_vital_sample` | 30 days |
| Rank snapshots (tier, division, LP, wins, losses, time), only for a player who pressed "Track my rank" | Riot league-v4, when the history opens and about every 10 minutes from the viewer worker while tracking is on | Per-game LP change on ranked matches | PostgreSQL `rank_snapshot`, `rank_tracking` | Snapshots 90 days; tracking lapses after 30 days without a visit from the browser that started it (only that browser's token renews it); "Stop tracking" deletes it at once |
| Public corpus match aggregates | Riot API crawler | Tier lists, counters, builds | PostgreSQL corpus tables | Band/patch retention policy |
| Advertising cookies and identifiers (only when AdSense is enabled) | Google AdSense in the browser, wide-screen statistics pages only | Serving and measuring ads | Google, under its own policies; never sent Riot IDs or match data | Set by Google |
| Encrypted physical backup | Production PostgreSQL | Disaster recovery | Private encrypted S3 | Daily 14d, weekly 42d, monthly 400d |
| Remembered Riot ID | Explicit browser choice | Prefill lookup | Browser local storage | Until user clears it |
| Privacy choice | Browser | Honour optional performance choice | Browser local storage | Until user clears or policy version changes |

`viewer_match` stores only the player directly requested by a lookup. It does
not retain the other nine participants for cache reuse. It stores no chat,
friends, email, password, precise location, or payment details.

## Third-party and SDK audit

| Provider or package | Browser contact | Data/purpose | Decision |
|---|---|---|---|
| Riot Games APIs | Server-side | Account resolution and match/rank data | Required; registered product and policy compliance | Current rank (League-v4) is fetched on demand and not stored.
| Riot Data Dragon CDN | Yes, for small game images | Static champion/item/rune assets; receives normal HTTP metadata | Allowed; consider first-party mirroring if browser disclosure changes |
| AWS Lightsail / S3 | Server infrastructure | Hosting and encrypted backup | Required processor/infrastructure |
| Domain/DNS provider | DNS requests | Domain resolution | Required infrastructure |
| Next.js / React / Base UI / Tailwind | No third-party runtime service | Application code | Retained |
| Recharts | No third-party runtime service | Local chart rendering | Retained |
| Lucide | No third-party runtime service | Limited functional icons | Retained; no decorative icon grids |
| Geist | No third-party font request | Locally bundled typography | Retained under SIL OFL |
| Advertising/behavioural analytics | None | None | Prohibited unless separately reviewed and consented |
| Payment/review/chat SDK | None | None | Not present |

## Product-claim audit

- No testimonials, reviews, user counts, trust badges, or partner logos are
  displayed.
- No paid placement, checkout, trial, subscription, discount timer, or hidden
  fee exists.
- Statistical claims carry sample, patch, role, band, region, and uncertainty
  where applicable. Observed outcomes are not called guarantees.
- Optional choices are off by default and refusal has equal visual prominence.
- No marketing email is sent. If email is introduced, every marketing message
  requires separate opt-in and a working one-click unsubscribe link.

