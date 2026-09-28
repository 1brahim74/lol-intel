"""Group a matchup's games into builds, then measure each one.

The mistake this module exists to undo: averaging item timings across every game
of a pair. In a matchup where 12 players build Trinity Force and 13 build
Stridebreaker, the mean interleaves the components of both into a sequence
nobody played -- a Youmuu's piece, then a Stridebreaker piece, then a completed
item from neither. The fix is to cluster first and average inside the cluster,
so every build shown is internally coherent AND still a statistic rather than
one lucky game.

Three decisions live here, all of them judgement calls worth stating:

  * **A game's build is its first legendary non-boots item.** That is the real
    fork in a matchup, it is stable (players commit to it early), and it leaves
    enough games per cluster to say anything at all. Clustering on the full
    three-item core instead produces mostly singletons at these sample sizes.
  * **Boots are a separate decision.** They are chosen against the enemy's
    damage type rather than as part of the damage core, so they are counted on
    their own axis and reported separately.
  * **A build only beats another when the interval says so.** `_separates`
    requires the 95% interval on the difference to exclude zero. At ~13 games a
    side that is a ~40-point bar, so it will almost never fire -- and that is
    the honest answer, not a defect. Reporting the higher of two indistinct
    numbers as "the better build" is how a sample-size problem turns into
    advice.

Everything here is a pure function over rows, so the whole thing is testable
without a database. The proportion arithmetic (`_win_rate`, `_ci95`,
`_separates`) lives in `counters/stats.py` now that a second feature needs the
same tests; the names are re-imported under their old underscored spelling so
nothing below has to change.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Iterable, Sequence

from lol_intel.counters.items import item_gold, item_kind, item_recipe
from lol_intel.counters.stats import ci95 as _ci95
from lol_intel.counters.stats import round3 as _round3
from lol_intel.counters.stats import separates as _separates
from lol_intel.counters.stats import win_rate as _win_rate

# Boots of Speed: everyone buys it, so it carries no information about which
# boots the player chose. The choice is the tier-2 upgrade.
BASE_BOOTS_ID = 1001

# What counts as "a build item" -- the cheapest real one on the patch is 2200
# (Shurelya's, Locket, Ardent Censer), and the most expensive thing that is not
# one is 950 (the ARAM Guardian's line). Doran's items, Cull and the support
# quest line sit at 400-450.
#
# Without this the grouping is meaningless rather than merely coarse: Doran's
# Blade is a completed item that builds into nothing, so "first completed item"
# is the same value in nearly every top-lane game and the whole matchup lands in
# one cluster. Gold also keeps Muramana, Seraph's Embrace and Fimbulwinter --
# legendary items with no recipe, which a "must have components" rule would
# quietly drop from the builds of everyone who buys them.
BUILD_ITEM_GOLD = 2000

# A cluster has to clear both to be shown: enough games to carry a rate at all,
# and enough of the matchup to be a pattern rather than one player's experiment.
# Boots are held to the same floor, and for a sharper reason: a single 0-for-1
# game reports a 0.0% win rate with a +/-0.0% interval, because the interval of
# a proportion collapses at p=0. It would render as the most precise number on
# the page while being the least informed one.
MIN_BUILD_GAMES = 5
MIN_BUILD_SHARE = 0.10
MAX_BUILDS = 3
MAX_BOOTS = 3
CORE_ITEMS = 3
# Components below this share of a build's games are left out of its strip.
MIN_STEP_SHARE = 0.3
# Purchases inside this window are the starting buy, not part of the build.
STARTER_WINDOW_MS = 90_000


@dataclass(frozen=True, slots=True)
class PurchaseRow:
    """One purchase, carrying the game it belongs to and that game's result."""

    match_id: str
    win: bool
    item_id: int
    ts_ms: int


def _minutes(ms: int) -> float:
    return float(
        (Decimal(int(ms)) / Decimal(60_000)).quantize(
            Decimal("0.1"), rounding=ROUND_HALF_UP
        )
    )


def _games_from_rows(
    rows: Iterable[PurchaseRow],
) -> dict[str, tuple[bool, list[PurchaseRow]]]:
    """Fold purchase rows into one ordered purchase list per game."""
    games: dict[str, tuple[bool, list[PurchaseRow]]] = {}
    for row in rows:
        win, purchases = games.setdefault(row.match_id, (bool(row.win), []))
        purchases.append(row)
    for _, purchases in games.values():
        purchases.sort(key=lambda row: (row.ts_ms, row.item_id))
    return games


def _first_purchase_ms(purchases: Sequence[PurchaseRow]) -> dict[int, int]:
    """Earliest purchase of each item in one game.

    Five potions are one timing, not five, or every consumable drags its own
    median into the first minute and takes the build path with it.
    """
    first: dict[int, int] = {}
    for row in purchases:
        first.setdefault(row.item_id, row.ts_ms)
    return first


def _is_build_item(item_id: int) -> bool:
    """A finished, non-boots item expensive enough to name a build after."""
    return item_kind(item_id) == "completed" and item_gold(item_id) >= BUILD_ITEM_GOLD


def _build_order(purchases: Sequence[PurchaseRow]) -> list[int]:
    """The legendary items of one game, in purchase order.

    Starters are left out on purpose. A game that opened Doran's Blade and
    finished Stridebreaker took the Stridebreaker build; nobody describes it as
    "the Doran's Blade build", and treating the opener as the fork would put
    every top-lane game in one group.
    """
    seen: list[int] = []
    for row in purchases:
        if _is_build_item(row.item_id) and row.item_id not in seen:
            seen.append(row.item_id)
    return seen


def _boots_choice(purchases: Sequence[PurchaseRow]) -> int | None:
    """The tier-2 boots a game committed to, if any."""
    for row in purchases:
        if item_kind(row.item_id) == "boots" and row.item_id != BASE_BOOTS_ID:
            return row.item_id
    return None


def _modal_core(orders: Sequence[Sequence[int]]) -> list[int]:
    """The cluster's typical first items: the most common item per slot.

    Slot by slot rather than "the most common whole sequence", because order
    shifts with recall gold and whole-sequence voting fragments into
    singletons. Each slot's vote excludes items the core has already claimed:
    no single game ever buys the same legendary item twice (`_build_order`
    already dedupes within a game), but two DIFFERENT items can each win their
    own slot's vote by a plurality drawn from different games, and without this
    exclusion a busy cluster could report the same item at two positions --
    a core no game in it actually bought.
    """
    core: list[int] = []
    for slot in range(CORE_ITEMS):
        counts = Counter(
            order[slot]
            for order in orders
            if len(order) > slot and order[slot] not in core
        )
        if not counts:
            break
        # Ties break on the item id, so the same data always renders the same.
        item_id = min(counts.items(), key=lambda pair: (-pair[1], pair[0]))[0]
        core.append(item_id)
    return core


def _ingredients(item_id: int) -> set[int]:
    """Every component, at any depth, that goes into one item."""
    found: set[int] = set()
    pending = list(item_recipe(item_id))
    while pending:
        part = pending.pop()
        if part not in found:
            found.add(part)
            pending.extend(item_recipe(part))
    return found


def _cluster_timeline(
    cluster_games: Sequence[tuple[str, bool, list[PurchaseRow]]],
    core: Sequence[int],
) -> list[dict[str, Any]]:
    """Per-item timing and share, measured only inside this build.

    The strip is the build's purchase order, and it stops at the third full item:
    the starting buy, the core items (at most CORE_ITEMS), the boots most of its
    games bought, and the components that go into those are kept. A real game
    buys 30 other things on the way -- wards, parts of a fourth item -- and
    drawing them all buried the order the page exists to show.
    Alternative boots are answered by the separate `boots` list.
    """
    games = len(cluster_games)
    timings: dict[int, list[int]] = defaultdict(list)
    for _, _, purchases in cluster_games:
        for item_id, ts_ms in _first_purchase_ms(purchases).items():
            timings[item_id].append(ts_ms)

    boots_bought = {
        item_id: len(stamps)
        for item_id, stamps in timings.items()
        if item_kind(item_id) == "boots" and item_id != BASE_BOOTS_ID
    }
    # Most bought wins; ties go to the lower id so the same data renders the same.
    chosen_boots = (
        min(boots_bought.items(), key=lambda pair: (-pair[1], pair[0]))[0]
        if boots_bought
        else None
    )
    wanted = {int(item_id) for item_id in core}
    if chosen_boots is not None:
        wanted.add(int(chosen_boots))
    kept = set(wanted)
    for item_id in wanted:
        kept |= _ingredients(item_id)

    steps: list[dict[str, Any]] = []
    for item_id, stamps in timings.items():
        stamps.sort()
        middle = len(stamps) // 2
        median_ms = (
            stamps[middle]
            if len(stamps) % 2
            else (stamps[middle - 1] + stamps[middle]) // 2
        )
        common = len(stamps) / len(cluster_games) >= MIN_STEP_SHARE
        # The opening buy is the start of the order: the cheap finished item
        # (Doran's, Cull) and the potions bought in the first minute and a half.
        starter = (
            common
            and median_ms <= STARTER_WINDOW_MS
            and (
                item_kind(item_id) == "consumable"
                or (
                    item_kind(item_id) == "completed"
                    and item_gold(item_id) < BUILD_ITEM_GOLD
                )
            )
        )
        if int(item_id) not in kept and not starter:
            continue
        # A part bought in only a few games is one player's route, not the order.
        if int(item_id) not in wanted and not common:
            continue
        steps.append(
            {
                "item_id": int(item_id),
                "kind": item_kind(item_id),
                "median_minute": _minutes(median_ms),
                "share": _round3(len(stamps) / games) if games else 0.0,
                "games": len(stamps),
            }
        )
    steps.sort(
        key=lambda step: (step["median_minute"], -step["share"], step["item_id"])
    )
    return steps


def cluster_builds(rows: Iterable[PurchaseRow]) -> dict[str, Any]:
    """Group games by their first completed item and measure each group.

    Returns the `builds`, `boots`, `games_with_items` and
    `builds_differ_significantly` parts of contract 4.1; the caller adds the
    pair's own identifiers and floors.
    """
    games = _games_from_rows(rows)
    games_with_items = len(games)
    if not games_with_items:
        return {
            "games_with_items": 0,
            "builds": [],
            "boots": [],
            "builds_differ_significantly": False,
        }

    # Match id travels alongside (win, purchases) in each cluster so a caller
    # that needs a second, non-item fact about the same games -- runes, most
    # often -- can join back to it without re-deriving which games are in
    # which build. `cluster_builds` itself never reads it.
    clusters: dict[int, list[tuple[str, bool, list[PurchaseRow]]]] = defaultdict(list)
    orders: dict[int, list[list[int]]] = defaultdict(list)
    boots_games: dict[int, list[bool]] = defaultdict(list)

    for match_id, (win, purchases) in games.items():
        build_order = _build_order(purchases)
        if build_order:
            key = build_order[0]
            clusters[key].append((match_id, win, purchases))
            orders[key].append(build_order)
        # Boots are counted for every game, including one that never finished an
        # item: the choice was still made.
        boots = _boots_choice(purchases)
        if boots is not None:
            boots_games[boots].append(win)

    builds: list[dict[str, Any]] = []
    for key, cluster_games in clusters.items():
        count = len(cluster_games)
        share = count / games_with_items
        if count < MIN_BUILD_GAMES or share < MIN_BUILD_SHARE:
            continue
        wins = sum(1 for _, win, _ in cluster_games if win)
        core = _modal_core(orders[key])
        builds.append(
            {
                "core": core,
                "games": count,
                "wins": wins,
                "win_rate": _win_rate(wins, count),
                "ci95": _ci95(wins, count),
                "share": _round3(share),
                "preferred": False,
                "timeline": _cluster_timeline(cluster_games, core),
                # Internal only -- every caller in this repo strips it before a
                # response leaves the server. Real match ids are not a number
                # this feature has any reason to publish.
                "match_ids": [match_id for match_id, _, _ in cluster_games],
            }
        )

    builds.sort(key=lambda build: (-build["games"], build["core"]))
    builds = builds[:MAX_BUILDS]

    differ = False
    if len(builds) >= 2:
        first, second = builds[0], builds[1]
        differ = _separates(
            first["wins"], first["games"], second["wins"], second["games"]
        )
        if differ:
            leader = max(builds[:2], key=lambda build: build["win_rate"])
            leader["preferred"] = True

    boots = [
        {
            "item_id": int(item_id),
            "games": len(results),
            "wins": sum(1 for win in results if win),
            "win_rate": _win_rate(sum(1 for win in results if win), len(results)),
            "ci95": _ci95(sum(1 for win in results if win), len(results)),
        }
        for item_id, results in boots_games.items()
        if len(results) >= MIN_BUILD_GAMES
        and len(results) / games_with_items >= MIN_BUILD_SHARE
    ]
    boots.sort(key=lambda option: (-option["games"], option["item_id"]))

    return {
        "games_with_items": games_with_items,
        "builds": builds,
        "boots": boots[:MAX_BOOTS],
        "builds_differ_significantly": differ,
    }
