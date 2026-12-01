"""Pure statistics for a player's fetched match history."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Iterable

from lol_intel.viewer.queues import ALL_MODES, MODE_KEYS, mode_for_queue

SESSION_GAP = timedelta(minutes=45)
TZ_OFFSET_MIN = -720
TZ_OFFSET_MAX = 840
# Every game a lookup collects (history.py FULL_HISTORY_MAX_IDS), so the
# "100 games" lookup lists all 100 instead of only the newest 20.
RECENT_MATCH_LIMIT = 100


def win_rate(wins: int, games: int) -> float:
    """Return a three-decimal, half-up rounded win rate."""
    if games <= 0:
        raise ValueError("games must be greater than zero")
    value = (Decimal(wins) / Decimal(games)).quantize(
        Decimal("0.001"), rounding=ROUND_HALF_UP
    )
    return float(value)


def _ordered_rows(rows: Iterable[Any]) -> list[Any]:
    return sorted(rows, key=lambda row: (row.game_start, row.match_id))


def _bucket(bucket: dict[Any, list[int]], key: Any, win: bool) -> None:
    values = bucket.setdefault(key, [0, 0])
    values[0] += 1
    values[1] += int(win)


def tilt_curve(rows: Iterable[Any]) -> list[dict[str, Any]]:
    """Aggregate wins by one-based game position within a session."""
    ordered = _ordered_rows(rows)
    aggregate: dict[int, list[int]] = {}
    game_index = 0
    previous_start: datetime | None = None

    for row in ordered:
        if previous_start is None or row.game_start - previous_start >= SESSION_GAP:
            game_index = 1
        else:
            game_index += 1
        _bucket(aggregate, game_index, row.win)
        previous_start = row.game_start

    return [
        {
            "game_index": index,
            "games": games,
            "wins": wins,
            "win_rate": win_rate(wins, games),
        }
        for index, (games, wins) in sorted(aggregate.items())
    ]


def by_champion(rows: Iterable[Any]) -> list[dict[str, Any]]:
    """Aggregate wins by champion, ordered by sample size then champion id."""
    aggregate: dict[int, list[int]] = {}
    for row in rows:
        _bucket(aggregate, row.champion_id, row.win)

    return [
        {
            "champion_id": champion_id,
            "games": games,
            "wins": wins,
            "win_rate": win_rate(wins, games),
        }
        for champion_id, (games, wins) in sorted(
            aggregate.items(), key=lambda item: (-item[1][0], item[0])
        )
    ]


def by_role(rows: Iterable[Any]) -> list[dict[str, Any]]:
    """Aggregate wins by role, replacing missing roles with ``UNKNOWN``."""
    aggregate: dict[str, list[int]] = {}
    for row in rows:
        role = row.role or "UNKNOWN"
        _bucket(aggregate, role, row.win)

    return [
        {
            "role": role,
            "games": games,
            "wins": wins,
            "win_rate": win_rate(wins, games),
        }
        for role, (games, wins) in sorted(
            aggregate.items(), key=lambda item: (-item[1][0], item[0])
        )
    ]


def _utc_datetime(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        return value
    return value.astimezone(timezone.utc)


def by_hour(rows: Iterable[Any], tz_offset_minutes: int) -> list[dict[str, Any]]:
    """Aggregate wins by local hour after applying a viewer UTC offset."""
    if not TZ_OFFSET_MIN <= tz_offset_minutes <= TZ_OFFSET_MAX:
        raise ValueError("tz_offset_minutes is outside the supported range")

    aggregate: dict[int, list[int]] = {}
    offset = timedelta(minutes=tz_offset_minutes)
    for row in rows:
        hour = (_utc_datetime(row.game_start) + offset).hour
        _bucket(aggregate, hour, row.win)

    return [
        {
            "hour": hour,
            "games": games,
            "wins": wins,
            "win_rate": win_rate(wins, games),
        }
        for hour, (games, wins) in sorted(aggregate.items())
    ]


def _row_mode(row: Any) -> str:
    # Rows stored before queues were recorded are Ranked Solo/Duo.
    return mode_for_queue(getattr(row, "queue_id", 420))


def build_history(
    puuid: str,
    route: str | None,
    rows: Iterable[Any],
    *,
    tz_offset_minutes: int,
    generated_at: datetime,
    other_queue_games: bool = False,
    mode: str = ALL_MODES,
) -> dict[str, Any]:
    """Build the contract-shaped history response from already-fetched rows.

    `mode` narrows every statistic and the recent-match list to one game mode;
    `mode_counts` always describes the full history so the filter buttons can
    show how many games each mode holds.
    """
    if generated_at.tzinfo is None or generated_at.utcoffset() is None:
        raise ValueError("generated_at must be timezone-aware")

    # Validate the offset before doing any aggregation, including for an empty
    # history.  Materialising once also lets each pure aggregation see all rows.
    if not TZ_OFFSET_MIN <= tz_offset_minutes <= TZ_OFFSET_MAX:
        raise ValueError("tz_offset_minutes is outside the supported range")
    everything = list(rows)
    for row in everything:
        if row.puuid != puuid:
            raise ValueError("row puuid does not match the requested puuid")
    if mode != ALL_MODES and mode not in MODE_KEYS:
        raise ValueError(f"unknown game mode: {mode}")
    mode_counts = {ALL_MODES: len(everything), **{key: 0 for key in MODE_KEYS}}
    for row in everything:
        mode_counts[_row_mode(row)] += 1
    materialized = (
        everything
        if mode == ALL_MODES
        else [row for row in everything if _row_mode(row) == mode]
    )

    generated_utc = generated_at.astimezone(timezone.utc).replace(microsecond=0)
    recent_matches = [
        {
            "match_id": row.match_id,
            "platform": row.platform,
            "champion_id": row.champion_id,
            "role": row.role or "UNKNOWN",
            "queue_id": getattr(row, "queue_id", 420),
            "mode": _row_mode(row),
            "win": row.win,
            "game_start": _utc_datetime(row.game_start)
            .replace(microsecond=0)
            .strftime("%Y-%m-%dT%H:%M:%SZ"),
            "game_duration_s": row.game_duration_s,
            "kills": row.kills,
            "deaths": row.deaths,
            "assists": row.assists,
            "total_cs": row.total_cs,
            "vision_score": row.vision_score,
            "gold_earned": row.gold_earned,
            "champion_level": row.champion_level,
            "item_ids": list(row.item_ids),
            "summoner_spell_ids": list(row.summoner_spell_ids),
            "rune_ids": list(row.rune_ids),
        }
        for row in sorted(
            materialized, key=lambda item: (item.game_start, item.match_id), reverse=True
        )[:RECENT_MATCH_LIMIT]
    ]
    return {
        "puuid": puuid,
        "route": route,
        "generated_at": generated_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "game_count": len(materialized),
        "mode": mode,
        "mode_counts": mode_counts,
        # True only when no tracked game exists at all; a mode with zero games
        # is just an empty filter, not an empty account.
        "no_ranked_games": not everything,
        "other_queue_games": other_queue_games,
        "tilt_curve": tilt_curve(materialized),
        "by_champion": by_champion(materialized),
        "by_role": by_role(materialized),
        "by_hour": by_hour(materialized, tz_offset_minutes),
        "recent_matches": recent_matches,
    }
