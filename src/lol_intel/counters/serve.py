"""Phase 5 policy: the stored aggregates become the counters response.

No database here, and no psycopg import: this module is handed a
`models.CounterStore` and returns the response body. That is what makes the
rules below testable against hand-written numbers -- and these rules are the
ones a viewer actually sees when they go wrong:

  * LOW is never dropped for a MID or HIGH viewer (P5-2b / R11). The gap is
    `HIGH - LOW`, so a band filter here would silently zero the Executability
    Gap for every champion on the page while still looking like a fuller table.
  * A missing agreement verdict is not a regional finding. FALSE is; None falls
    back to EUW and carries no flag.
  * A trap badge is a *pair-level* claim, so it requires the pair's own
    reliability; a champion-level gap is a different statement and never
    produces one.
  * A trap badge is also a *confident* claim, so the gap has to survive its own
    error bars: the lower edge of the 95% interval on HIGH minus LOW must clear
    the 3% threshold, not merely the point estimate. A 5-point gap whose
    interval reaches down to 1 point is not evidence of a trap.

Thresholds are evaluated on unrounded values and rounded only for display, so a
pair whose gap is 0.0300001 and one whose gap is 0.03 cannot differ by an
artefact of the formatter. Display rounding is half-up (Decimal, not Python's
banker's-rounding `round()`), matching the sibling history endpoint: 15/16 is
0.938, not 0.938 rounded down to 0.9375-then-0.938-again.

Validation is the API's job, not this module's: `role` and `band` reach here
already checked against the endpoint-specific sets in `models` (`BANDS` for
the Counter Finder and `TIER_LIST_BANDS` for the tier list).
"""

from __future__ import annotations

import math
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Iterable, Mapping, Sequence

from lol_intel.counters.builds import cluster_builds
from lol_intel.counters.champion_builds import build_champion_builds
from lol_intel.counters.tierlist import build_tier_list
from lol_intel.counters.items import item_kind, item_name, item_recipe
from lol_intel.counters.runes import rune_name
from lol_intel.counters.models import (
    BANDS,
    JUNGLE,
    JUNGLE_MIN_SAMPLE,
    MIN_BAND_SAMPLE,
    MIN_BAND_SAMPLES,
    MIN_ITEM_TIMELINE_GAMES,
    MIN_ITEM_TIMELINE_PICK_RATE,
    RELIABLE_MATCHUP_SAMPLE,
    ROLES,
    SOURCE_EUW,
    SOURCE_MAJOR,
    TRAP_GAP_THRESHOLD,
    AgreementCounts,
    BandRow,
    CounterStore,
    SourceBands,
)
from lol_intel.counters.guides import matchup_guide

# Three decimals, matching the history endpoint and the frontend's formatter:
# the page renders percentages to one decimal and gaps in whole percentage
# points, so more precision would be shown to nobody and stored in every
# response.
DISPLAY_PLACES = 3

_BAND_KEYS = {"LOW": "wr_low", "MID": "wr_mid", "HIGH": "wr_high"}


def _round_half_up(value: float, places: int = DISPLAY_PLACES) -> float:
    """Round half away from zero, the way the contract reads.

    `repr` is deliberate: `Decimal(0.9385)` would quantise the binary
    expansion of that float (0.93849999999999...), which is the opposite of the
    intent. The decimal a viewer would write is the one in `repr`.
    """
    quantum = Decimal(1).scaleb(-places)
    return float(
        Decimal(repr(float(value))).quantize(quantum, rounding=ROUND_HALF_UP)
    )


def _stat(row: BandRow) -> dict[str, Any]:
    """One band as the contract wants it: a rate that cannot travel without its
    sample size and its interval (section 7)."""
    return {
        "win_rate": _round_half_up(row.win_rate),
        "n": int(row.n),
        "ci95": _round_half_up(row.ci95),
    }


def _monotonic(bands: Mapping[str, BandRow]) -> bool:
    """Section 5.1.1's monotonicity check, with the plan's half-CI slack.

    `wr(LOW) <= wr(MID) <= wr(HIGH)` allowing for overlapping intervals: each
    rung only has to reach the one below it minus half of *its own* interval, so
    a curve that is genuinely rising but noisy through the middle band is not
    failed for it. The slack is half of the upper rung's ci95 in both
    comparisons, exactly as section 8 writes it.
    """
    low, mid, high = bands["LOW"], bands["MID"], bands["HIGH"]
    return bool(
        mid.win_rate >= low.win_rate - mid.ci95 / 2
        and high.win_rate >= mid.win_rate - high.ci95 / 2
    )


def _gap_lower_bound(bands: Mapping[str, BandRow]) -> float:
    """The lower edge of the 95% interval on HIGH minus LOW.

    The two bands are disjoint sets of games, so the variances add and the
    difference's half-width is `sqrt(ci95_high**2 + ci95_low**2)`: each `ci95`
    in the response is already `1.96 * SE`, so squaring the intervals and adding
    is the same arithmetic as summing the variances under the square root. The
    trap badge is decided on this number rather than the point estimate, because
    a gap that only clears 3% at its centre has not been shown to clear it.
    """
    high, low = bands["HIGH"], bands["LOW"]
    return (high.win_rate - low.win_rate) - math.hypot(high.ci95, low.ci95)


def _clears_floor(served: SourceBands) -> bool:
    """Section 5.2's gate: all three bands, each at or above the floor.

    The views already apply `HAVING count(*) >= 150` per band, so a band under
    the floor normally arrives absent rather than small. This checks both facts
    anyway because the gate is a promise the response makes ("a champion appears
    only after all three bands clear n >= 150"), and a promise that depends on a
    different module being right is not one this module can keep.
    """
    return served.complete and all(
        served.by_band[item].n >= MIN_BAND_SAMPLES[item] for item in BANDS
    )


def _selected_pair_stat(served: SourceBands, band: str) -> dict[str, float | int] | None:
    """Return one displayable direct result for the viewer's requested band.

    A High-minus-Low gap needs every band, but a viewer asking the Low question
    should not lose an earned Low pair result just because High is still filling.
    """
    row = served.by_band.get(band)
    if row is None or row.n < MIN_BAND_SAMPLES[band]:
        return None
    return {
        "win_rate": row.win_rate,
        "n": row.n,
        "ci95": row.ci95,
        "floor": MIN_BAND_SAMPLES[band],
    }


def _profile(served: SourceBands) -> tuple[dict[str, Any], float, bool]:
    """Build one champion-or-pair profile, plus the raw values the badge and the
    ranking need.

    Returns `(profile, raw_gap, monotonic)`. The raw gap is returned alongside
    the rounded one because the trap threshold is a real-number comparison, and
    re-deriving it from the printed value would let rounding decide whether a
    badge appears.
    """
    bands = served.by_band
    gap = bands["HIGH"].win_rate - bands["LOW"].win_rate
    monotonic = _monotonic(bands)
    profile: dict[str, Any] = {
        key: _stat(bands[band])
        for band, key in _BAND_KEYS.items()
    }
    profile["gap"] = _round_half_up(gap)
    profile["monotonic"] = monotonic
    profile["n_min_band"] = int(served.n_min_band)
    return profile, gap, monotonic


def _empty_response(
    *, role: str, band: str, enemy_champion_id: int
) -> dict[str, Any]:
    """The honest empty state: nothing to serve yet, and not an error.

    Section 9.1 labels the patch on every page, so a server with no qualifying
    patch says so with `patch: null` rather than inventing a label or
    pretending the request was malformed.
    """
    return {
        "patch": None,
        "role": role,
        "enemy_champion_id": int(enemy_champion_id),
        "viewer_band": band,
        "agreement": {
            "compared_champions": 0,
            "poolable_champions": 0,
            "pass_rate": None,
        },
        "minimum_sample": MIN_BAND_SAMPLE,
        "minimum_samples": {item.lower(): value for item, value in MIN_BAND_SAMPLES.items()},
        "reliable_matchup_sample": RELIABLE_MATCHUP_SAMPLE,
        "counters": [],
        "suppressed_matchups": 0,
    }


# The platform an EUW-sourced candidate is served from. A MAJOR candidate sums
# every platform the view returns, which migration 0006 already scopes to the
# two corpus regions -- so pooling needs no list here and cannot fall out of
# step with the views' own definition of the basis.
_EUW_PLATFORM = "euw1"


def _sample_totals(rows: Iterable[Any], *, pooled: bool) -> dict[str, int] | None:
    """Per-band pair counts on the same basis the candidate is served on.

    Summing a pooled candidate's counts across both regions, while an EUW-served
    one counts only euw1, keeps the progress number and the floor on one scale.
    Mixing them would show a count no baseline on screen actually uses.

    `None` when the pair has no games at all: "no games" and "not enough games"
    are different sentences, and the page says something different for each.
    """
    totals = {band: 0 for band in BANDS}
    for row in rows:
        if not pooled and str(row.platform) != _EUW_PLATFORM:
            continue
        band = str(row.band)
        if band in totals:
            totals[band] += int(row.n)
    if not any(totals.values()):
        return None
    return {band.lower(): int(totals[band]) for band in BANDS}


def published_recommendation_count(counters: Sequence[dict[str, Any]]) -> int:
    """How many of an enemy's counter picks the counters page actually lists.

    This mirrors `isPublishedRecommendation` in
    web/src/app/counters/[enemy]/[role]/page.tsx: a pick is listed when it has a
    low-rank result, is not a Hard matchup, and wins at least 47.5% (Easy) or 51%
    of the time. The sitemap uses it to leave out pages that would say "No
    matchup currently clears the publication rules"; change both together
    (tests/test_published_counters.py pins the thresholds).
    """
    count = 0
    for candidate in counters:
        selected = candidate.get("selected_matchup")
        if selected is None:
            selected = (candidate.get("matchup") or {}).get("wr_low")
        difficulty = candidate.get("matchup_difficulty")
        if selected is None or difficulty == "Hard":
            continue
        minimum = 0.475 if difficulty == "Easy" else 0.51
        if float(selected["win_rate"]) >= minimum:
            count += 1
    return count


def build_counters_response(
    store: CounterStore,
    *,
    role: str,
    band: str,
    enemy_champion_id: int,
    patch: str | None = None,
) -> dict[str, Any]:
    """Assemble the Counter Finder body for one enemy champion and role.

    `patch` is an escape hatch for tests and for pinning a slice during an
    incident; production passes nothing and gets whatever the store says is
    servable.
    """
    selected_patch = patch if patch is not None else store.serving_patch()
    if selected_patch is None:
        # Nothing has qualified and there is no slice to fall back to. Do not
        # ask the store for rows: an empty page must not depend on the aggregate
        # tables being readable at all.
        return _empty_response(
            role=role, band=band, enemy_champion_id=enemy_champion_id
        )

    champion_rows = store.champion_rows(selected_patch, role)
    matchup_by_champion = {
        row.champion_id: row
        for row in store.matchup_rows(selected_patch, role, enemy_champion_id)
    }
    # Counts for every candidate, floor or no floor (migration 0007). Read once
    # for the whole enemy rather than per candidate: one query answers the page.
    sample_rows_by_champion: dict[int, list[Any]] = {}
    for sample_row in store.matchup_sample_rows(
        selected_patch, role, enemy_champion_id
    ):
        sample_rows_by_champion.setdefault(
            int(sample_row.champion_id), []
        ).append(sample_row)

    # (has_pair, -selected_winrate, -gap, champion_id, entry). Rows with
    # pair data rank first -- the page leads with the requested head-to-head
    # answer -- and the selected viewer band decides their order. Thus LOW
    # Aatrox TOP returns the highest LOW matchup win rates first. LOW stays in
    # every profile because it is the gap baseline; it does not override a MID
    # or HIGH sorting choice. Rows missing head-to-head data follow those
    # answers and use their champion-wide selected-band rate, never a gap, so
    # their fallback order stays useful and deterministic.
    ranked: list[tuple[int, int, float, float, int, float, int, dict[str, Any]]] = []
    suppressed = 0

    for row in champion_rows:
        if row.champion_id == enemy_champion_id:
            # "counters to the champion I picked" has one uninteresting answer.
            continue
        if not _clears_floor(row.served):
            # A champion with two bands is not a smaller claim, it is no claim
            # (section 5.2). It does not appear at all.
            continue

        champion_profile, champion_gap, _ = _profile(row.served)
        selected_winrate = row.served.by_band[band].win_rate
        poolable = row.poolable
        entry: dict[str, Any] = {
            "champion_id": int(row.champion_id),
            "baseline_source": (
                row.served.source
                if row.served.source == "POLICY"
                else SOURCE_MAJOR if poolable is True else SOURCE_EUW
            ),
            "region_sensitive": False if row.served.source == "POLICY" else poolable is False,
            "champion": champion_profile,
            "matchup": None,
            "selected_matchup": None,
            "matchup_difficulty": None,
            # Present even when the pair is withheld below: these counts are
            # what turn "withheld" into "52 games short in Mid", which is the
            # difference between a page that looks broken and one that looks
            # like it is filling.
            "matchup_sample": _sample_totals(
                sample_rows_by_champion.get(int(row.champion_id), ()),
                pooled=poolable is True,
            ),
            "trap_badge": False,
        }
        reviewed_guide = matchup_guide(role, int(row.champion_id), enemy_champion_id)
        if reviewed_guide is not None:
            entry["matchup_difficulty"] = reviewed_guide.get("difficulty")

        pair = matchup_by_champion.get(row.champion_id)
        selected_pair = (
            _selected_pair_stat(pair.served, band) if pair is not None else None
        )
        if selected_pair is not None:
            entry["selected_matchup"] = selected_pair
            selected_winrate = float(selected_pair["win_rate"])
            difficulty = (
                "Easy" if selected_winrate >= 0.52 else
                "Skill / balanced" if selected_winrate >= 0.48 else "Hard"
            )
            entry["matchup_difficulty"] = difficulty
        has_pair = pair is not None and _clears_floor(pair.served)
        if has_pair:
            assert pair is not None  # for type checkers; implied by has_pair
            matchup_profile, matchup_gap, matchup_monotonic = _profile(pair.served)
            reliable = pair.served.reliable
            matchup_profile["reliable"] = reliable
            entry["matchup"] = matchup_profile
            selected_winrate = pair.served.by_band[band].win_rate
            difficulty = (
                "Easy" if selected_winrate >= 0.52 else
                "Skill / balanced" if selected_winrate >= 0.48 else "Hard"
            )
            entry["matchup_difficulty"] = difficulty
            difficulty_rank = {"Easy": 0, "Skill / balanced": 1, "Hard": 2}[difficulty]
            pair_gap_available = pair.served.source != "POLICY"
            pair_gap_rank = 0 if pair_gap_available else 1
            pair_gap_value = -matchup_gap if pair_gap_available else 0.0
            # Every condition, and two of them are what keep a pair-level claim
            # honest: the reliability gate keeps it off a thin sample (a badge at
            # n=180 is exactly what section 5.2's arithmetic warns against), and
            # the lower-bound gate keeps it off a wide interval. A 5-point gap
            # measured to +/-3 points is a gap of somewhere between -1 and 11
            # points, so it never earns a badge no matter how large it prints.
            gap_lower_bound = _gap_lower_bound(pair.served.by_band)
            entry["trap_badge"] = bool(
                pair.served.source != "POLICY"
                and matchup_gap > TRAP_GAP_THRESHOLD
                and gap_lower_bound > TRAP_GAP_THRESHOLD
                and matchup_monotonic
                and reliable
            )
        elif selected_pair is not None:
            # This is a direct answer to the selected Low, Mid, or High
            # question. It has no all-band Executability Gap yet, so it ranks
            # after complete pair profiles and before champion-wide fallbacks.
            difficulty_rank = {
                "Easy": 0,
                "Skill / balanced": 1,
                "Hard": 2,
            }[entry["matchup_difficulty"]]
            pair_gap_rank = 2
            pair_gap_value = 0.0
        else:
            suppressed += 1
            fallback_difficulty = entry.get("matchup_difficulty")
            difficulty_rank = {
                "Easy": 0,
                "Skill / balanced": 1,
                "Hard": 2,
            }.get(fallback_difficulty, 3)
            pair_gap_rank = 2
            pair_gap_value = 0.0

        ranked.append(
            (
                0 if has_pair else 1 if selected_pair is not None else 2,
                pair_gap_rank,
                pair_gap_value,
                -selected_winrate,
                difficulty_rank,
                -champion_gap,
                int(row.champion_id),
                entry,
            )
        )

    ranked.sort(key=lambda item: tuple(item[:-1]))

    counts = store.agreement_counts(selected_patch, role)
    pass_rate = _pass_rate(counts)

    return {
        "patch": selected_patch,
        "role": role,
        "enemy_champion_id": int(enemy_champion_id),
        "viewer_band": band,
        "agreement": {
            "compared_champions": int(counts.compared),
            "poolable_champions": int(counts.poolable),
            "pass_rate": pass_rate,
        },
        "minimum_sample": MIN_BAND_SAMPLE,
        "minimum_samples": {item.lower(): value for item, value in MIN_BAND_SAMPLES.items()},
        "reliable_matchup_sample": RELIABLE_MATCHUP_SAMPLE,
        "counters": [item[-1] for item in ranked],
        "suppressed_matchups": suppressed,
    }


def build_provisional_matchup_response(
    store: CounterStore,
    *,
    role: str,
    champion_id: int,
    enemy_champion_id: int,
    patch: str | None = None,
) -> dict[str, Any]:
    """Return a thin pair's raw result after the viewer explicitly requests it.

    The normal counter response deliberately carries only its game counts below
    the floor. This separate response makes the opt-in visible in the API too:
    raw rates and a provisional High-minus-Low gap cannot be accidentally used
    to order or recommend a counter.
    """
    selected_patch = patch if patch is not None else store.serving_patch()
    empty_bands = {
        band.lower(): {
            "wins": 0,
            "games": 0,
            "win_rate": None,
            "floor": MIN_BAND_SAMPLES[band],
        }
        for band in BANDS
    }
    if selected_patch is None:
        return {
            "patch": None,
            "role": role,
            "champion_id": int(champion_id),
            "enemy_champion_id": int(enemy_champion_id),
            "available": False,
            "bands": empty_bands,
            "gap": None,
        }

    candidate = next(
        (row for row in store.champion_rows(selected_patch, role)
         if row.champion_id == champion_id and _clears_floor(row.served)),
        None,
    )
    if candidate is None:
        return {
            "patch": selected_patch,
            "role": role,
            "champion_id": int(champion_id),
            "enemy_champion_id": int(enemy_champion_id),
            "available": False,
            "bands": empty_bands,
            "gap": None,
        }

    # POLICY and MAJOR rows are pooled; an EUW-served row must not borrow KR
    # results simply because the viewer pressed a reveal button.
    pooled = candidate.poolable is True
    totals = {band: {"wins": 0, "games": 0} for band in BANDS}
    for row in store.raw_matchup_sample_rows(
        selected_patch, role, champion_id, enemy_champion_id
    ):
        if not pooled and row.platform != _EUW_PLATFORM:
            continue
        if row.band in totals:
            totals[row.band]["wins"] += int(row.wins)
            totals[row.band]["games"] += int(row.n)

    bands: dict[str, dict[str, int | float | None]] = {}
    for band in BANDS:
        wins = totals[band]["wins"]
        games = totals[band]["games"]
        bands[band.lower()] = {
            "wins": wins,
            "games": games,
            "win_rate": None if games == 0 else _round_half_up(wins / games),
            "floor": MIN_BAND_SAMPLES[band],
        }

    low_rate = bands["low"]["win_rate"]
    high_rate = bands["high"]["win_rate"]
    gap = (
        None
        if low_rate is None or high_rate is None
        else _round_half_up(float(high_rate) - float(low_rate))
    )
    return {
        "patch": selected_patch,
        "role": role,
        "champion_id": int(champion_id),
        "enemy_champion_id": int(enemy_champion_id),
        "available": any(item["games"] for item in bands.values()),
        "bands": bands,
        "gap": gap,
    }


def _pass_rate(counts: AgreementCounts) -> float | None:
    """Section 5.3's published pass rate, or null when nobody sat the test.

    `null` and `0.0` are different answers: the first says the corpus has no
    comparable champions yet, the second says no champion it could compare
    established practical equivalence between EUW and KR. Publishing 0.0 for the
    empty case would report the crawl's progress as if it were a regional finding.
    """
    if counts.compared <= 0:
        return None
    return _round_half_up(counts.poolable / counts.compared)


# Re-exported for the API's validation step so the endpoint and this module
# cannot drift about which roles and bands exist.
__all__ = [
    "build_counters_response",
    "build_provisional_matchup_response",
    "BANDS",
    "ROLES",
]


# ------------------------------------------------- item purchase timeline --
# High only, and that is a scope decision rather than a shortcut: High is the
# band served from a single patch and the two core regions (migration 0011), so
# a build path here describes one patch's meta instead of an average across
# five patches and five regions.
ITEM_TIMELINE_BAND = "HIGH"


def _timeline_share(part: int, whole: int) -> float:
    """A share, rounded to 3 decimals half-up like every proportion here."""
    if whole <= 0:
        return 0.0
    return float(
        (Decimal(int(part)) / Decimal(int(whole))).quantize(
            Decimal("0.001"), rounding=ROUND_HALF_UP
        )
    )


def _timeline_minutes(ms: int) -> float:
    """Milliseconds as decimal minutes, one decimal, half-up."""
    return float(
        (Decimal(int(ms)) / Decimal(60_000)).quantize(
            Decimal("0.1"), rounding=ROUND_HALF_UP
        )
    )


def build_item_timeline_response(
    store: CounterStore,
    *,
    role: str,
    champion_id: int,
    enemy_champion_id: int,
    patch: str | None = None,
) -> dict[str, Any]:
    """Assemble contract 4.1: the builds this pair actually takes.

    Every game of the pair is read, grouped by its first completed item, and
    measured inside its group. Clustering before averaging is the whole point --
    a single mean over a matchup where some build Trinity and others
    Stridebreaker describes a sequence nobody played.
    """
    selected_patch = patch if patch is not None else store.serving_patch()
    floor = MIN_BAND_SAMPLES[ITEM_TIMELINE_BAND]
    body: dict[str, Any] = {
        "patch": selected_patch,
        "role": role,
        "champion_id": int(champion_id),
        "enemy_champion_id": int(enemy_champion_id),
        "band": ITEM_TIMELINE_BAND,
        "pair_games": 0,
        "games_with_items": 0,
        "minimum_sample": floor,
        "builds_differ_significantly": False,
        "builds": [],
        "boots": [],
        "names": {},
        "summoners": [],
    }
    if selected_patch is None:
        return body

    body["pair_games"] = int(
        store.pair_band_games(
            selected_patch, role, champion_id, enemy_champion_id, ITEM_TIMELINE_BAND
        )
    )
    clustered = cluster_builds(
        store.pair_purchases(
            selected_patch, role, champion_id, enemy_champion_id
        )
    )
    # A build path is useful even below the usual High floor as long as the
    # same route repeats. The response carries the sample, while the web keeps
    # the outcome statistics and any "preferred" claim withheld until the
    # floor is met. This preserves the route without turning 10 games into a
    # win-rate recommendation.
    body["games_with_items"] = int(clustered["games_with_items"])
    body["builds"] = _strip_match_ids(clustered["builds"])
    body["boots"] = clustered["boots"]
    body["names"] = _item_names(body["builds"], body["boots"])
    body["summoners"] = _summoner_options(
        store.pair_summoners(selected_patch, role, champion_id, enemy_champion_id)
    )
    if clustered["games_with_items"] >= floor:
        body["builds_differ_significantly"] = bool(
            clustered["builds_differ_significantly"]
        )
    return body


SUMMONER_MIN_GAMES = 25
SUMMONER_MAX_OPTIONS = 3


def _summoner_options(
    rows: Sequence[tuple[int, int, int, int]],
) -> list[dict[str, Any]]:
    """The spell pairs worth showing: at least 25 games, most played first.

    Below 25 games a share is noise, so a thin matchup shows no spell line at
    all rather than a confident-looking one.
    """
    total = sum(games for _, _, games, _ in rows)
    options = [
        {
            "spells": [int(a), int(b)],
            "games": int(games),
            "share": round(games / total, 3) if total else 0.0,
            "win_rate": round(wins / games, 3) if games else 0.0,
        }
        for a, b, games, wins in rows
        if games >= SUMMONER_MIN_GAMES
    ]
    return options[:SUMMONER_MAX_OPTIONS]


def _strip_match_ids(builds: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop `cluster_builds`'s internal `match_ids` before a response ships it.

    `match_ids` exists so a caller can join a build's games against a second,
    non-item fact -- `counters/champion_builds.py` joins it against runes.
    Real match ids are not a number any contract has a reason to publish, so
    every response builder in this module calls this before returning.
    """
    return [
        {key: value for key, value in build.items() if key != "match_ids"}
        for build in builds
    ]


def _item_names(
    builds: Sequence[dict[str, Any]], boots: Sequence[dict[str, Any]]
) -> dict[str, str]:
    """Every id in this response, named once.

    Sent as a map rather than a `name` on each step because ids repeat across a
    build's core, its timeline and the boots row; the page looks each one up
    where it draws it.
    """
    ids: set[int] = {int(option["item_id"]) for option in boots}
    for build in builds:
        ids.update(int(item_id) for item_id in build["core"])
        ids.update(int(step["item_id"]) for step in build["timeline"])
    return {str(item_id): item_name(item_id) for item_id in sorted(ids)}


def build_tier_list_response(
    store: CounterStore,
    *,
    role: str,
    band: str,
    region: str = "ALL",
    patch: str | None = None,
) -> dict[str, Any]:
    """One band choice's champions, ranked by win rate, each carrying its
    patch-to-patch delta.

    `band="ALL"` is the tier-list-only whole-ladder choice. The store sums
    games and wins across LOW, MID and HIGH and recomputes the rate and
    interval from those totals; it never averages the three band rates.

    `patch` is a test seam exactly like `build_item_timeline_response`'s: the
    live route always leaves it None and takes whatever `store.serving_patch()`
    returns. `previous_patch` can be None even when `patch` is not -- a brand
    new patch's predecessor is still its predecessor, but a patch with no
    mature patch before it (the corpus's very first one) has nothing to diff
    against, and every entry's `delta` says so honestly rather than comparing
    against an empty read.

    `region` picks the same server for both patches: "ALL" reads the pooled/
    served basis every other champion number on the site uses, and a named
    server (`models.REGIONS`) reads that one platform's raw rows instead.
    """
    selected_patch = patch if patch is not None else store.serving_patch()
    body: dict[str, Any] = {
        "patch": selected_patch,
        "previous_patch": None,
        "role": role,
        "band": band,
        "region": region,
        "minimum_sample": JUNGLE_MIN_SAMPLE if role == JUNGLE else MIN_BAND_SAMPLE,
        "champions": [],
    }
    if selected_patch is None:
        return body

    previous_patch = store.previous_serving_patch(selected_patch)
    body["previous_patch"] = previous_patch
    current_rows = store.champion_band_rows(selected_patch, role, band, region)
    previous_rows = (
        store.champion_band_rows(previous_patch, role, band, region)
        if previous_patch is not None
        else ()
    )
    body["champions"] = build_tier_list(current_rows, previous_rows)
    return body


def build_champion_builds_response(
    store: CounterStore,
    *,
    role: str,
    champion_id: int,
    patch: str | None = None,
) -> dict[str, Any]:
    """Assemble contract 4.3: the builds this champion actually takes, high elo,
    any opponent, with the runes measured alongside each one.

    Same clustering as contract 4.1 (`build_item_timeline_response`), minus the
    opponent scope: a champion's build is a fact about the champion, not about
    which lane opponent this game happened to be seeded into. `champion_games`
    plays `pair_games`'s role -- the champion's own total, so the reader can
    tell "backfill is behind" from "this champion barely gets played" the same
    way the pair page already lets them.
    """
    selected_patch = patch if patch is not None else store.serving_patch()
    floor = MIN_BAND_SAMPLES[ITEM_TIMELINE_BAND]
    body: dict[str, Any] = {
        "patch": selected_patch,
        "role": role,
        "champion_id": int(champion_id),
        "band": ITEM_TIMELINE_BAND,
        "champion_games": 0,
        "games_with_items": 0,
        "minimum_sample": floor,
        "builds_differ_significantly": False,
        "builds": [],
        "boots": [],
        "names": {},
        "rune_names": {},
    }
    if selected_patch is None:
        return body

    body["champion_games"] = int(
        store.champion_band_games(
            selected_patch, role, champion_id, ITEM_TIMELINE_BAND
        )
    )
    clustered = build_champion_builds(
        store.champion_purchases(selected_patch, role, champion_id),
        store.champion_runes(selected_patch, role, champion_id),
    )
    body["games_with_items"] = int(clustered["games_with_items"])
    body["builds"] = clustered["builds"]
    body["boots"] = clustered["boots"]
    body["names"] = _item_names(body["builds"], body["boots"])
    body["rune_names"] = _rune_names(body["builds"])
    # A build path -- and the runes measured alongside it -- is useful even
    # below the usual High floor as long as the same route repeats, the same
    # reasoning `build_item_timeline_response` states: the response carries
    # the sample, and the web withholds the win-rate framing and any
    # "preferred" claim until the floor is met, rather than turning 10 games
    # into a recommendation.
    if clustered["games_with_items"] >= floor:
        body["builds_differ_significantly"] = bool(
            clustered["builds_differ_significantly"]
        )
    return body


def _rune_names(builds: Sequence[dict[str, Any]]) -> dict[str, str]:
    """Every rune id in this response, named once -- the keystone, both tree
    headers, and every minor rune, the same reason `_item_names` exists for
    items: an id on its own is unreadable."""
    ids: set[int] = set()
    for build in builds:
        page = build.get("runes")
        if page is None:
            continue
        ids.add(int(page["keystone_id"]))
        ids.add(int(page["primary_style"]))
        ids.add(int(page["sub_style"]))
        ids.update(int(rune_id) for rune_id in page["rune_ids"])
    return {str(rune_id): rune_name(rune_id) for rune_id in sorted(ids)}
