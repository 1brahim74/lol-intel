"""Resolve a viewer's match-v5 regional route.

A Riot ID tagline is useful as an ordering hint, but it is not authoritative:
match-v5 is addressed by regional route and the account's actual match history
is the source of truth.  The cache and client are injected so this module can
be used without a database or network in tests.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Protocol

from lol_intel.riot.client import RiotClient, RiotNotFound, RiotUnavailable
from lol_intel.riot.clock import Clock

ROUTES: tuple[str, ...] = ("americas", "asia", "europe", "sea")
RANKED_QUEUE_ID = 420
ROUTE_CACHE_TTL_SECONDS = 2_592_000
NO_RANKED_TTL_SECONDS = 3600          # not 30 days: the player may rank tomorrow
_CACHED_NONE_WITH_OTHER = "-other"    # sentinel values stored in the route cache
_CACHED_NONE_EMPTY = "-empty"


@dataclass(frozen=True, slots=True)
class RouteResolution:
    route: str | None
    other_queue_games: bool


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


def _any_queue_match_ids_url(route: str, puuid: str) -> str:
    return (
        f"{_route_host(route)}/lol/match/v5/matches/by-puuid/{puuid}/ids"
        "?count=1"
    )


def _match_summary_url(route: str, match_id: object) -> str:
    return (
        f"{_route_host(route)}/lol/match/v5/matches/{match_id}"
    )


def resolve_route_detail(
    client: RiotClient,
    cache: RouteCache,
    puuid: str,
    tag_line: str,
) -> RouteResolution:
    """Resolve and cache the regional route where ``puuid`` plays.

    Ranked Solo/Duo decides first: two old Quickplay games on ME1 beat five
    current ranked games on SG2 when the probe used any queue, so
    first-non-empty-wins is not reliable. Accounts with no ranked games fall
    back to the newest game in any queue, since Deep History also tracks Flex,
    ARAM, ARAM Mayhem, and Arena.
    A missing account on one route is expected, while client failures that
    indicate an unavailable service or invalid key deliberately pass through.
    Expiry is owned by the injected cache.
    """

    cached_route = cache.get(puuid)
    if cached_route is not None:
        if cached_route == _CACHED_NONE_WITH_OTHER:
            return RouteResolution(None, True)
        if cached_route == _CACHED_NONE_EMPTY:
            return RouteResolution(None, False)
        return RouteResolution(cached_route, False)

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
        for route in routes:
            try:
                body = client.get(
                    region=route,
                    method="match-v5.getMatchIdsByPUUID",
                    url=_any_queue_match_ids_url(route, puuid),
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
            # WHY: without the negative cache every repeat lookup of an
            # account with no games costs 8 Riot calls on a public,
            # unauthenticated endpoint; cache for 1 hour because the player
            # may start playing tomorrow.
            cache.set(puuid, _CACHED_NONE_EMPTY, NO_RANKED_TTL_SECONDS)
            return RouteResolution(None, False)

    if len(candidates) == 1:
        winner = candidates[0][0]
        cache.set(puuid, winner, ROUTE_CACHE_TTL_SECONDS)
        return RouteResolution(winner, False)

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
    return RouteResolution(best_route, False)


def resolve_route(
    client: RiotClient,
    cache: RouteCache,
    puuid: str,
    tag_line: str,
) -> str | None:
    """Resolve a route while preserving the original plain-route API."""
    return resolve_route_detail(client, cache, puuid, tag_line).route
