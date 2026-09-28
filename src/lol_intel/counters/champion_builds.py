"""Attach a champion's measured rune page to its measured builds.

Contract 4.3 is contract 4.1's `cluster_builds` (the same grouping, the same
floors, the same "a build only beats another when the interval says so" rule)
applied with no lane opponent, plus one thing 4.1 has no reason to carry: which
runes went with each build.

Runes are not purchases, so they cannot ride along inside a `PurchaseRow` the
way item timings do -- they are one fact per game, not a stream of events. The
join back to a build happens through `match_ids`, the internal-only key
`cluster_builds` now carries on every build for exactly this purpose (see
`builds.py`): for each build, look only at the games in its own `match_ids`,
and mode over the *whole* rune page -- keystone, both trees and every minor
rune together -- rather than each field independently. Voting field by field
would let a page assemble a keystone from one cluster of games and a
secondary tree from a different one, the same mistake `cluster_builds` itself
exists to rule out for items.

A build with no rune data at all (every game in it predates rune tracking, or
the crawler could not read it) reports `runes: None` rather than a fabricated
page -- an absence of evidence, not a finding.
"""

from __future__ import annotations

from collections import Counter
from typing import Any, Mapping, Sequence

from lol_intel.counters.builds import PurchaseRow, cluster_builds
from lol_intel.counters.models import RuneRow
from lol_intel.counters.stats import round3


def _modal_rune_page(
    match_ids: Sequence[str], runes_by_match: Mapping[str, RuneRow]
) -> dict[str, Any] | None:
    """The build's own most common rune page, or None if it has no rune data.

    `games` and `share` are the sample behind the page, exactly the discipline
    every other rate in this build carries -- a rune choice is a distribution
    like a build path is, not a certainty.
    """
    counts: Counter[tuple[int, int, int, tuple[int, ...]]] = Counter()
    for match_id in match_ids:
        row = runes_by_match.get(match_id)
        if row is None:
            continue
        if row.keystone_id is None or row.primary_style is None or row.sub_style is None:
            continue
        counts[(row.keystone_id, row.primary_style, row.sub_style, row.rune_ids or ())] += 1

    if not counts:
        return None

    # Most common wins; ties break on the tuple itself so the same data always
    # renders the same, the same idiom `builds.py`'s own tie-breaks use.
    (keystone_id, primary_style, sub_style, rune_ids), games = min(
        counts.items(), key=lambda item: (-item[1], item[0])
    )
    total = len(match_ids)
    return {
        "keystone_id": keystone_id,
        "primary_style": primary_style,
        "sub_style": sub_style,
        "rune_ids": list(rune_ids),
        "games": games,
        "share": round3(games / total) if total else 0.0,
    }


def build_champion_builds(
    purchases: Sequence[PurchaseRow], runes: Sequence[RuneRow]
) -> dict[str, Any]:
    """`cluster_builds`'s own result, each build carrying its `runes` (or None).

    Returns the same `games_with_items`, `builds`, `boots` and
    `builds_differ_significantly` shape contract 4.1 does; the caller adds the
    champion's own identifiers, floors and `games_with_items` against the
    champion-wide total rather than a pair's.
    """
    clustered = cluster_builds(purchases)
    runes_by_match = {row.match_id: row for row in runes}

    builds: list[dict[str, Any]] = []
    for build in clustered["builds"]:
        entry = {
            key: value for key, value in build.items() if key != "match_ids"
        }
        entry["runes"] = _modal_rune_page(build["match_ids"], runes_by_match)
        builds.append(entry)

    return {
        "games_with_items": clustered["games_with_items"],
        "builds": builds,
        "boots": clustered["boots"],
        "builds_differ_significantly": clustered["builds_differ_significantly"],
    }
