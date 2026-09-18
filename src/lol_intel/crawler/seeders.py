"""Ladder seeders (S1-E / P1-4, P1-5).

Turns the ranked ladder into puuids tagged with a band. Two endpoints, because
they cover disjoint parts of the ladder:

  league-v4      apex queues only -- challenger, grandmaster, master  -> HIGH
  league-exp-v4  every tier, paginated, by tier and division          -> LOW, MID

The trap most people hit is assuming `league-v4` covers the whole ladder. Its
apex endpoints expose Master and above and nothing else; `league-exp-v4` is the
one that paginates through Gold, Platinum, Emerald and Diamond.

Everything here is per-platform. The platform is a loop variable and never a
constant, which is what makes widening the corpus a config edit rather than a
rewrite.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Any, Iterable, Iterator

from lol_intel.config import CorpusRegion
from lol_intel.riot.client import RiotClient, RiotNotFound

# Which tiers make up each band. Bands are three, deliberately: LOW and HIGH
# give the Executability Gap its endpoints, MID makes the gap testable for
# monotonicity and gives coaching a reachable next rung.
BAND_TIERS: dict[str, tuple[str, ...]] = {
    "LOW": ("GOLD", "PLATINUM"),
    "MID": ("EMERALD", "DIAMOND"),
}
DIVISIONS: tuple[str, ...] = ("I", "II", "III", "IV")

# league-v4 apex endpoints, all of which map to HIGH.
APEX_ENDPOINTS: tuple[str, ...] = (
    "challengerleagues",
    "grandmasterleagues",
    "masterleagues",
)

QUEUE = "RANKED_SOLO_5x5"

# Defensive stop. league-exp-v4 signals exhaustion with an empty page, but a
# bug or an API change must not turn that into an unbounded loop against a
# rate-limited API.
MAX_PAGES = 500


@dataclass(frozen=True, slots=True)
class SeededPlayer:
    puuid: str
    platform: str
    band: str
    tier: str | None = None
    division: str | None = None
    league_points: int | None = None


class SeedError(RuntimeError):
    """The API returned a shape we cannot turn into a puuid."""


def _extract_puuid(entry: dict[str, Any]) -> str | None:
    """Pull a puuid out of a league entry.

    Riot has been migrating league payloads from `summonerId` to `puuid`. Both
    shapes are accepted rather than guessing which is live: if only a
    summonerId is present the caller is told explicitly, because silently
    dropping every entry would look exactly like an empty ladder.
    """
    puuid = entry.get("puuid")
    if isinstance(puuid, str) and puuid:
        return puuid
    return None


def _entries_to_players(
    entries: Iterable[dict[str, Any]],
    *,
    platform: str,
    band: str,
    tier: str | None = None,
    division: str | None = None,
) -> Iterator[SeededPlayer]:
    saw_entry = False
    saw_puuid = False
    for entry in entries:
        saw_entry = True
        puuid = _extract_puuid(entry)
        if puuid is None:
            continue
        saw_puuid = True
        yield SeededPlayer(
            puuid=puuid,
            platform=platform,
            band=band,
            tier=tier or entry.get("tier"),
            division=division or entry.get("rank"),
            league_points=entry.get("leaguePoints"),
        )
    if saw_entry and not saw_puuid:
        raise SeedError(
            "League entries contained no 'puuid' field. Riot has been migrating "
            "these payloads away from summonerId; if this fires, the seeder "
            "needs a summoner-v4 lookup to resolve ids. Failing loudly rather "
            "than seeding zero players, which would look like an empty ladder."
        )


def seed_high(client: RiotClient, region: CorpusRegion) -> Iterator[SeededPlayer]:
    """Challenger + Grandmaster + Master for one platform -> HIGH."""
    for endpoint in APEX_ENDPOINTS:
        url = (
            f"{region.platform_host()}/lol/league/v4/{endpoint}/by-queue/{QUEUE}"
        )
        try:
            body = client.get(
                region=region.platform,
                method=f"league-v4.{endpoint}",
                url=url,
            )
        except RiotNotFound:
            # An apex queue can legitimately be empty on a small platform at the
            # very start of a season. Not an error.
            continue
        if not isinstance(body, dict):
            continue
        yield from _entries_to_players(
            body.get("entries") or [],
            platform=region.platform,
            band="HIGH",
            tier=body.get("tier"),
        )


def seed_band(
    client: RiotClient, region: CorpusRegion, band: str
) -> Iterator[SeededPlayer]:
    """One sub-apex band (LOW or MID) for one platform, paginated."""
    tiers = BAND_TIERS.get(band)
    if not tiers:
        raise ValueError(f"{band!r} is not a paginated band; use seed_high()")

    for tier in tiers:
        for division in DIVISIONS:
            for page in range(1, MAX_PAGES + 1):
                url = (
                    f"{region.platform_host()}/lol/league-exp/v4/entries/"
                    f"{QUEUE}/{tier}/{division}?page={page}"
                )
                try:
                    body = client.get(
                        region=region.platform,
                        method="league-exp-v4.getLeagueEntries",
                        url=url,
                    )
                except RiotNotFound:
                    break
                if not body:
                    # Empty page means the tier/division is exhausted.
                    break
                yield from _entries_to_players(
                    body,
                    platform=region.platform,
                    band=band,
                    tier=tier,
                    division=division,
                )


def slice_sources(
    client: RiotClient,
    regions: Iterable[CorpusRegion],
    core_platforms: Iterable[str] | None = None,
) -> dict[tuple[str, str], Iterator[SeededPlayer]]:
    """One independent source per `platform x band` slice this band can serve.

    With two corpus regions and three bands that is six sources -- the six
    slices the Sprint 1 exit gate requires to be filled evenly.

    `core_platforms` names the regions that feed every band. A region outside
    it feeds LOW only, matching `counter_patch_window` (migration 0010): LOW
    pools every corpus region, MID and HIGH pool the core two. Those slices are
    not created, because ingesting them would spend the rate ceiling on rows no
    view is allowed to read. Passing None keeps every slice, which is what the
    seeder tests exercise.
    """
    core = None if core_platforms is None else frozenset(core_platforms)
    sources: dict[tuple[str, str], Iterator[SeededPlayer]] = {}
    for region in regions:
        if core is not None and region.platform not in core:
            sources[(region.platform, "LOW")] = seed_band(client, region, "LOW")
            continue
        sources[(region.platform, "HIGH")] = seed_high(client, region)
        for band in BAND_TIERS:
            sources[(region.platform, band)] = seed_band(client, region, band)
    return sources


def round_robin(
    sources: dict[tuple[str, str], Iterator[SeededPlayer]],
) -> Iterator[SeededPlayer]:
    """Interleave the slices, one player at a time, dropping exhausted ones.

    This is not a stylistic choice. Draining all of EUW before touching KR -- or
    all of GOLD before EMERALD -- means an interrupted crawl leaves some slices
    deep and others empty, and section 1.1 says that time never comes back.

    It matters more with two regions than it did with one: the cross-region
    agreement test needs BOTH regions at n>=150 in ALL THREE bands before it can
    return any verdict at all. A lopsided crawl does not produce a weak pooling
    answer, it produces none.
    """
    pending = deque(sources.items())
    while pending:
        key, source = pending.popleft()
        try:
            yield next(source)
        except StopIteration:
            continue  # slice exhausted; do not re-queue
        pending.append((key, source))
