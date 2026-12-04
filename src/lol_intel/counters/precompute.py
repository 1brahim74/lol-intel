"""Finished API answers, built once per counters refresh.

Every answer here is assembled by the same function the API calls on a cache
miss, with the same `refreshed_at` field, so a stored answer and a live one are
identical. The refresh job (worker host) builds the whole set and replaces the
table in one transaction; the API looks an answer up by its key and only builds
live when there is no entry or the entry is older than `MAX_AGE_HOURS`
(docs/WORKER_SPLIT.md).
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any, Callable, Iterator

from lol_intel.counters.models import (
    BANDS,
    JUNGLE,
    JUNGLE_MIN_SAMPLE,
    REGIONS,
    ROLES,
    TIER_LIST_BANDS,
    TIER_LIST_ROLES,
)
from lol_intel.counters.roster import CHAMPION_IDS

# An entry older than this is ignored and the answer is built live, so a refresh
# that failed to precompute can never pin a page to old data for long.
MAX_AGE_HOURS = 6
# The most-played list the shortcuts endpoint returns (api/app.py _SHORTCUT_LIMIT).
SHORTCUT_LIMIT = 6
# Stop adding answers after this long; the rest are built live on request.
TIME_BUDGET_SECONDS = 75 * 60


BOT_DUOS_KEY = "bot-duos"


def jungle_guide_key(champion_id: int) -> str:
    return f"jungle-guide:{int(champion_id)}"


def support_guide_key(champion_id: int) -> str:
    return f"support-guide:{int(champion_id)}"


def counters_key(role: str, band: str, enemy_champion_id: int) -> str:
    return f"counters:{role}:{band}:{int(enemy_champion_id)}"


def tier_list_key(role: str, band: str, region: str) -> str:
    return f"tier-list:{role}:{band}:{region}"


def shortcuts_key(role: str, band: str) -> str:
    return f"shortcuts:{role}:{band}"


def champion_builds_key(role: str, champion_id: int) -> str:
    return f"champion-builds:{role}:{int(champion_id)}"


def _utc_timestamp(value: datetime | None) -> str | None:
    """Same rendering as api/app.py `_utc_timestamp`."""
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def build_shortcuts_body(store: Any, role: str, band: str) -> dict[str, Any]:
    """The shortcuts answer, exactly as the API assembles it."""
    patch = store.serving_patch()
    return {
        "patch": patch,
        "role": role,
        "band": band,
        "champion_ids": [] if patch is None else list(store.popular_champion_ids(patch, role, band, SHORTCUT_LIMIT)),
        "pair_ready_champion_ids": [] if patch is None else list(store.pair_ready_opponent_ids(patch, role)),
    }


def _by_popularity(store: Any, role: str) -> list[int]:
    """Every roster champion, the most-visited ones first.

    If the time budget runs out, the answers left to build live are the
    champions almost nobody looks up.
    """
    patch = store.serving_patch()
    first: list[int] = []
    if patch is not None:
        for champion_id in [
            *store.popular_champion_ids(patch, role, "HIGH", 60),
            *store.pair_ready_opponent_ids(patch, role),
        ]:
            if champion_id in CHAMPION_IDS and champion_id not in first:
                first.append(int(champion_id))
    return first + sorted(set(CHAMPION_IDS) - set(first))


def iter_answers(
    store: Any, *, clock: Callable[[], float] = time.monotonic
) -> Iterator[tuple[str, dict[str, Any]]]:
    """(key, body) for every common request, cheapest families first."""
    from lol_intel.counters.serve import (
        build_champion_builds_response,
        build_counters_response,
        build_tier_list_response,
    )

    started = clock()
    refreshed_at = _utc_timestamp(store.last_refresh_at())

    def stamped(body: dict[str, Any]) -> dict[str, Any]:
        body["refreshed_at"] = refreshed_at
        return body

    for role in ROLES:
        for band in BANDS:
            yield shortcuts_key(role, band), build_shortcuts_body(store, role, band)
    for role in TIER_LIST_ROLES:
        for band in TIER_LIST_BANDS:
            for region in REGIONS:
                yield tier_list_key(role, band, region), stamped(
                    build_tier_list_response(store, role=role, band=band, region=region)
                )
    from lol_intel.counters.bot_duos import build_bot_duos_response

    yield BOT_DUOS_KEY, stamped(build_bot_duos_response(store))
    from lol_intel.counters.jungle_guides import MATCHUP_PATCHES, build_jungle_guide_response

    # One read of every jungler pair, then one answer per jungler in it.
    jungle_rows = store.jungle_matchup_rows(MATCHUP_PATCHES)
    for champion_id in sorted({row.champion_id for row in jungle_rows[1]} & set(CHAMPION_IDS)):
        yield jungle_guide_key(champion_id), stamped(
            build_jungle_guide_response(store, champion_id, rows=jungle_rows)
        )
    from lol_intel.counters.support_guides import build_support_guide_response, support_tip_champion_ids

    # One read of every support pair and every duo, then one answer per support
    # that has tips or measured lanes.
    support_rows = store.support_matchup_rows(MATCHUP_PATCHES)
    duo_rows = store.bot_duo_rows(MATCHUP_PATCHES)
    supports = {row.champion_id for row in support_rows[1]} | set(support_tip_champion_ids())
    for champion_id in sorted(supports & set(CHAMPION_IDS)):
        yield support_guide_key(champion_id), stamped(
            build_support_guide_response(store, champion_id, rows=support_rows, duo_rows=duo_rows)
        )
    order = {role: _by_popularity(store, role) for role in ROLES}
    # Jungle builds (migration 0036), most-played junglers first, interleaved
    # with the lanes below: the budget runs out partway through the lane long
    # tail, so queueing these after it left every jungle page building live.
    jungle_games: dict[int, int] = {}
    for row in jungle_rows[1]:
        jungle_games[row.champion_id] = jungle_games.get(row.champion_id, 0) + row.n
    junglers = sorted(
        (cid for cid, games in jungle_games.items() if cid in CHAMPION_IDS and games >= JUNGLE_MIN_SAMPLE),
        key=lambda cid: -jungle_games[cid],
    )
    # Popular champions' counters and builds pages first, then the long tail,
    # so a budget cut only ever leaves rarely visited pages to build live.
    for rank in range(len(CHAMPION_IDS)):
        if rank < len(junglers):
            if clock() - started > TIME_BUDGET_SECONDS:
                return
            yield champion_builds_key(JUNGLE, junglers[rank]), stamped(
                build_champion_builds_response(store, role=JUNGLE, champion_id=junglers[rank])
            )
        for role in ROLES:
            if rank >= len(order[role]):
                continue
            champion_id = order[role][rank]
            for band in BANDS:
                if clock() - started > TIME_BUDGET_SECONDS:
                    return
                yield counters_key(role, band, champion_id), stamped(
                    build_counters_response(store, role=role, band=band, enemy_champion_id=champion_id)
                )
            if clock() - started > TIME_BUDGET_SECONDS:
                return
            yield champion_builds_key(role, champion_id), stamped(
                build_champion_builds_response(store, role=role, champion_id=champion_id)
            )


SQL_DELETE_ALL = "DELETE FROM precomputed_response"
SQL_INSERT = "INSERT INTO precomputed_response (key, body) VALUES (%s, %s)"


def record_precomputed_responses(conn: Any, store: Any = None) -> int:
    """Rebuild every stored answer; returns how many were written.

    Answers are built first and written in one transaction, so a reader on the
    replica sees the whole old set or the whole new set, never a mix.
    """
    from psycopg.types.json import Jsonb

    from lol_intel.counters.store import PgCounterStore

    store = store or PgCounterStore(conn)
    rows = [(key, Jsonb(body)) for key, body in iter_answers(store)]
    if not rows:
        return 0
    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute(SQL_DELETE_ALL)
            cur.executemany(SQL_INSERT, rows)
    return len(rows)
