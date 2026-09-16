"""Resolve a viewer's match-v5 regional route.

A Riot ID tagline is useful as an ordering hint, but it is not authoritative:
match-v5 is addressed by regional route and the account's actual match history
is the source of truth.  The cache and client are injected so this module can
be used without a database or network in tests.
"""

from __future__ import annotations

import re
from typing import Protocol

from lol_intel.riot.client import RiotClient, RiotNotFound, RiotUnavailable
from lol_intel.riot.clock import Clock

ROUTES: tuple[str, ...] = ("americas", "asia", "europe", "sea")
RANKED_QUEUE_ID = 420
ROUTE_CACHE_TTL_SECONDS = 2_592_000


class RouteCache(Protocol):
    """Storage for resolved puuid-to-route mappings."""

    def get(self, puuid: str) -> str | None: ...

    def set(self, puuid: str, route: str, ttl_seconds: int) -> None: ...


class InMemoryRouteCache:
    """An expiry-aware in-memory implementation of :class:`RouteCache`."""

    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self._entries: dict[str, tuple[str, float]] = {}

    def get(self, puuid: str) -> str | None:
        entry = self._entries.get(puuid)
        if entry is None:
            return None

        route, expires_at = entry
        if self._clock.now() >= expires_at:
            del self._entries[puuid]
            return None
        return route

    def set(self, puuid: str, route: str, ttl_seconds: int) -> None:
        self._entries[puuid] = (
            route,
            self._clock.now() + ttl_seconds,
        )


_TAG_TO_ROUTE = {
    "EUW": "europe",
    "EUNE": "europe",
    "TR": "europe",
    "RU": "europe",
    "ME": "europe",
    "NA": "americas",
    "BR": "americas",
    "LAN": "americas",
    "LAS": "americas",
    "KR": "asia",
    "JP": "asia",
    "OCE": "sea",
    "SG": "sea",
    "PH": "sea",
    "TH": "sea",
    "TW": "sea",
    "VN": "sea",
}


def _hint_route(tag_line: str) -> str | None:
    """Return the regional route suggested by a Riot ID tagline."""
    tag = tag_line.strip().upper()
    tag = tag.removeprefix("#")
    tag = re.sub(r"\d+$", "", tag)
    return _TAG_TO_ROUTE.get(tag)


def _route_host(route: str) -> str:
    """Build the Riot regional route host used by match-v5."""
    return f"https://{route}.api.riotgames.com"


def _match_ids_url(route: str, puuid: str) -> str:
    return (
        f"{_route_host(route)}/lol/match/v5/matches/by-puuid/{puuid}/ids"
        f"?queue={RANKED_QUEUE_ID}&count=1"
    )


def _match_summary_url(route: str, match_id: object) -> str:
    return (
        f"{_route_host(route)}/lol/match/v5/matches/{match_id}"
    )


def resolve_route(
    client: RiotClient,
    cache: RouteCache,
    puuid: str,
    tag_line: str,
) -> str | None:
    """Resolve and cache the regional route where ``puuid`` has ranked games.

    WHY: two old Quickplay games on ME1 beat five current ranked games on SG2
    when the probe used any queue, so first-non-empty-wins is not reliable.
    A missing account on one route is expected, while client failures that
    indicate an unavailable service or invalid key deliberately pass through.
    Expiry is owned by the injected cache.
    """

    cached_route = cache.get(puuid)
    if cached_route is not None:
        return cached_route

    hint = _hint_route(tag_line)
    routes = ([hint] if hint is not None else []) + [
        route for route in ROUTES if route != hint
    ]

    candidates: list[tuple[str, object]] = []
    for route in routes:
        try:
            body = client.get(
                region=route,
                method="match-v5.getMatchIdsByPUUID",
                url=_match_ids_url(route, puuid),
            )
        except RiotNotFound:
            continue

        if not isinstance(body, list):
            raise RiotUnavailable(
                f"unexpected response body from route {route}: "
                f"expected list, got {type(body).__name__}"
            )
        if body:
            candidates.append((route, body[0]))

    if not candidates:
        return None

    if len(candidates) == 1:
        winner = candidates[0][0]
        cache.set(puuid, winner, ROUTE_CACHE_TTL_SECONDS)
        return winner

    best_route = candidates[0][0]
    best_timestamp: int | None = None
    for route, match_id in candidates:
        try:
            summary = client.get(
                region=route,
                method="match-v5.getMatch",
                url=_match_summary_url(route, match_id),
            )
        except RiotNotFound:
            timestamp = None
        else:
            timestamp = None
            if isinstance(summary, dict):
                info = summary.get("info")
                if isinstance(info, dict):
                    value = info.get("gameStartTimestamp")
                    if isinstance(value, int) and not isinstance(value, bool):
                        timestamp = value

        if timestamp is not None and (
            best_timestamp is None or timestamp > best_timestamp
        ):
            best_route = route
            best_timestamp = timestamp

    cache.set(puuid, best_route, ROUTE_CACHE_TTL_SECONDS)
    return best_route
