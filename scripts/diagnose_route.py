"""Show what every regional route actually holds for one Riot ID.

Operator diagnostic for region resolution (SPRINT_3_PLAN.md 3.3). The probe
resolves a puuid to the FIRST route with any match ids; an account with history
on more than one route (a server transfer, old normals) can therefore resolve to
a route that holds none of its ranked games. This prints, per route, how many
unfiltered and ranked ids Riot returns and how recent the newest ranked game is,
so the ordering rule can be judged against real data rather than a guess.

    python scripts/diagnose_route.py "gameName#tagLine"

Read-only: it fetches ids and at most one summary per route.
"""

import sys
from datetime import datetime, timezone

from lol_intel.api.__main__ import build_viewer_client
from lol_intel.config import get_settings
from lol_intel.riot.client import RiotNotFound
from lol_intel.viewer.account import lookup_account
from lol_intel.viewer.region import ROUTES


class NoCache:
    def get(self, key):
        return None

    def set(self, key, value, ttl_seconds):
        pass


def ids(client, route, puuid, query):
    url = (
        f"https://{route}.api.riotgames.com/lol/match/v5/matches/"
        f"by-puuid/{puuid}/ids?{query}"
    )
    try:
        return client.get(region=route, method="match-v5.getMatchIdsByPUUID", url=url)
    except RiotNotFound:
        return "404"
    except Exception as exc:
        return f"{type(exc).__name__}: {exc}"


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    settings = get_settings()
    client = build_viewer_client(settings)
    account = lookup_account(client, NoCache(), sys.argv[1])
    print(f"puuid={account.puuid[:16]}... gameName={account.game_name} tag={account.tag_line}")

    for route in ROUTES:
        any_ids = ids(client, route, account.puuid, "count=5")
        ranked = ids(client, route, account.puuid, "queue=420&count=5")
        line = f"{route:9} any={any_ids if isinstance(any_ids, str) else len(any_ids)}"
        line += f"  ranked={ranked if isinstance(ranked, str) else len(ranked)}"
        newest = None
        first = None
        if isinstance(ranked, list) and ranked:
            first = ranked[0]
        elif isinstance(any_ids, list) and any_ids:
            first = any_ids[0]
        if first:
            url = f"https://{route}.api.riotgames.com/lol/match/v5/matches/{first}"
            try:
                body = client.get(region=route, method="match-v5.getMatch", url=url)
                info = body.get("info", {}) if isinstance(body, dict) else {}
                ts = info.get("gameStartTimestamp")
                if isinstance(ts, int):
                    newest = datetime.fromtimestamp(ts / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
                line += f"  newest={newest} queue={info.get('queueId')} platform={info.get('platformId')}"
            except Exception as exc:
                line += f"  summary_error={type(exc).__name__}"
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
