"""Turn two patches' champion win rates into a tier list and its delta.

The question this answers is "how is this champion doing in this band, and did
that change from last patch" -- one number and one comparison, both carrying
their own sample size, because a win rate without an `n` is not a claim this
site is willing to make anywhere else.

Two decisions worth stating:

  * **The delta is only ever between two genuinely single-patch numbers.**
    The live counters page pools several patches together for LOW and MID
    bands to reach a usable sample (`counter_patch_window`), and that pooling
    is the wrong basis for "what changed this patch": pooling the current
    patch with three of the same four patches the previous number already
    pooled would compare two windows that mostly overlap, and either hide a
    real swing inside the shared patches or invent one from the one patch that
    differs. `counters/store.py`'s `champion_band_rows` reads a plain,
    unwindowed patch instead, so the two sides of a delta never share a game.

  * **A delta is only ever "significant" when the interval on the difference
    excludes zero**, the same test `counters/builds.py` uses to decide whether
    one build beats another (`counters/stats.py`'s `separates`). A patch that
    just went live has a small single-patch sample by construction, so most
    deltas on a fresh patch will not clear this bar -- that is the correct
    answer, not a defect, and the alternative (reporting the point estimate as
    "up" or "down" regardless of its own noise) is how a balance patch note
    gets written from nothing.

Everything here is a pure function over rows, so the whole thing is testable
without a database, the same discipline `builds.py` was written under.
"""

from __future__ import annotations

from typing import Any, Sequence

from lol_intel.counters.models import SOURCE_EUW, SOURCE_MAJOR, ChampionPatchBandRow
from lol_intel.counters.stats import round3, separates


def _entry(row: ChampionPatchBandRow) -> dict[str, Any]:
    return {
        "source": SOURCE_MAJOR if row.poolable is True else SOURCE_EUW,
        "region_sensitive": row.poolable is False,
        "n": int(row.n),
        "wins": int(row.wins),
        "win_rate": round3(row.win_rate),
        "ci95": round3(row.ci95),
    }


def build_tier_list(
    current: Sequence[ChampionPatchBandRow],
    previous: Sequence[ChampionPatchBandRow],
) -> list[dict[str, Any]]:
    """One entry per champion in `current`, each carrying its patch-to-patch
    delta when `previous` has that champion too.

    Sorted by `win_rate` descending, champion id ascending on a tie, so the
    same data always renders in the same order. Sorting by delta instead is a
    client-side concern -- the whole list is small enough (every champion
    played in one role) that re-sorting it is free, and returning it
    pre-sorted twice would just be two different opinions about which one
    matters more.
    """
    previous_by_champion = {row.champion_id: row for row in previous}

    entries: list[dict[str, Any]] = []
    for row in current:
        entry = {"champion_id": int(row.champion_id), **_entry(row)}
        earlier = previous_by_champion.get(row.champion_id)
        if earlier is None:
            entry["previous"] = None
            entry["delta"] = None
            entry["delta_significant"] = None
        else:
            entry["previous"] = _entry(earlier)
            entry["delta"] = round3(row.win_rate - earlier.win_rate)
            entry["delta_significant"] = separates(
                row.wins, row.n, earlier.wins, earlier.n
            )
        entries.append(entry)

    entries.sort(key=lambda entry: (-entry["win_rate"], entry["champion_id"]))
    return entries
