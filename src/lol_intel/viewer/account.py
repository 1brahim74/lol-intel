"""Riot ID to puuid lookup for viewer history."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import quote

from lol_intel.riot.client import (
    RiotClient,
    RiotKeyError,
    RiotNotFound,
    RiotUnavailable,
)
from lol_intel.riot.clock import Clock

ACCOUNT_CACHE_TTL_SECONDS = 2_592_000
# An unknown Riot ID is remembered briefly so repeated or scripted guesses of
# the same name do not each cost a Riot call. Short, because the account may be
# created (or renamed) at any moment.
NOT_FOUND_TTL_SECONDS = 300
_NOT_FOUND = "!not-found"


class InvalidRiotId(ValueError):
    """The input is not a Riot ID accepted by the API contract."""


class AccountNotFound(Exception):
    """Riot has no account matching the supplied Riot ID."""


@dataclass(frozen=True, slots=True)
class AccountRef:
    puuid: str
    game_name: str
    tag_line: str


class PuuidCache(Protocol):
    def get(self, key: str) -> str | None: ...

    def set(self, key: str, puuid: str, ttl_seconds: int) -> None: ...


class InMemoryPuuidCache:
    """Small expiry-aware cache used by the service and offline tests."""

    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self._entries: dict[str, tuple[str, float]] = {}

    def get(self, key: str) -> str | None:
        entry = self._entries.get(key)
        if entry is None:
            return None
        puuid, expires_at = entry
        if self._clock.now() >= expires_at:
            del self._entries[key]
            return None
        return puuid

    def set(self, key: str, puuid: str, ttl_seconds: int) -> None:
        self._entries[key] = (puuid, self._clock.now() + ttl_seconds)


def _without_invisible_characters(value: str) -> str:
    """Drop format characters (zero-width spaces, direction marks, BOM...).

    Copying a name from a web page or the Riot client often carries one along.
    It is invisible in the input box but makes Riot answer "no such account",
    and a real Riot ID can never contain one.
    """
    return "".join(ch for ch in value if unicodedata.category(ch) != "Cf")


def parse_riot_id(raw: str) -> tuple[str, str]:
    """Trim and validate a Riot ID using the intentionally loose contract."""
    if isinstance(raw, str):
        raw = _without_invisible_characters(raw)
    if not isinstance(raw, str) or raw.count("#") != 1:
        raise InvalidRiotId("Riot ID must contain exactly one '#' character")
    game_name, tag_line = (part.strip() for part in raw.split("#"))
    if not game_name or not tag_line:
        raise InvalidRiotId("Riot ID game name and tag line must be non-empty")
    if game_name in {".", ".."} or tag_line in {".", ".."}:
        # quote() leaves dots alone, and an HTTP client collapses dot segments,
        # which would turn the account URL into a different Riot path.
        raise InvalidRiotId("Riot ID parts cannot be dot segments")
    if len(tag_line) > 5:
        raise InvalidRiotId("Riot ID tag line must be at most 5 characters")
    return game_name, tag_line


def lookup_account(
    client: RiotClient,
    cache: PuuidCache,
    riot_id: str,
) -> AccountRef:
    """Resolve a Riot ID, using a case-insensitive 30-day puuid cache."""
    game_name, tag_line = parse_riot_id(riot_id)
    key = f"{game_name}#{tag_line}".lower()
    cached = cache.get(key)
    if cached == _NOT_FOUND:
        raise AccountNotFound(f"No Riot account matches {game_name}#{tag_line}")
    if cached is not None:
        return AccountRef(cached, game_name, tag_line)

    url = (
        "https://europe.api.riotgames.com/riot/account/v1/accounts/by-riot-id/"
        f"{quote(game_name, safe='')}/{quote(tag_line, safe='')}"
    )
    try:
        body: Any = client.get(
            region="europe",
            method="account-v1.getByRiotId",
            url=url,
        )
    except RiotNotFound as exc:
        cache.set(key, _NOT_FOUND, NOT_FOUND_TTL_SECONDS)
        raise AccountNotFound(f"No Riot account matches {game_name}#{tag_line}") from exc
    # RiotKeyError and RiotUnavailable are deliberately not caught: their
    # retry/status meaning belongs to RiotClient and must reach the caller.
    if not isinstance(body, dict):
        raise RiotUnavailable(
            "unexpected account response body: "
            f"expected dict, got {type(body).__name__}"
        )
    puuid = body.get("puuid")
    if not isinstance(puuid, str) or not puuid:
        raise RiotUnavailable("unexpected account response: missing non-empty puuid")

    cache.set(key, puuid, ACCOUNT_CACHE_TTL_SECONDS)
    return AccountRef(puuid, game_name, tag_line)


def cached_account(cache: PuuidCache, riot_id: str) -> AccountRef | None:
    """The account for a Riot ID someone already looked up, without calling Riot.

    Share cards are fetched by link-preview bots, so they may only show players
    the site already knows; None means "not looked up recently".
    """
    game_name, tag_line = parse_riot_id(riot_id)
    cached = cache.get(f"{game_name}#{tag_line}".lower())
    if cached is None or cached == _NOT_FOUND:
        return None
    return AccountRef(cached, game_name, tag_line)
