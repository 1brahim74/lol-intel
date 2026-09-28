"""Offline tests for build clustering.

The behaviour these pin down is the reason the module exists: a matchup where
some players build one item and some another must not be averaged into a single
sequence. Every case below is hand-written games, no database.
"""

from __future__ import annotations

from lol_intel.counters.items import item_gold
from lol_intel.counters.builds import (
    MAX_BOOTS,
    MIN_BUILD_GAMES,
    PurchaseRow,
    cluster_builds,
)

# Real ids, so the classification (item_meta.json) is exercised rather than
# mocked: 3078 Trinity Force, 6631 Stridebreaker, 3161 Spear of Shojin,
# 3742 Dead Man's Plate, 1055 Doran's Blade, 2003 Health Potion,
# 3047 Plated Steelcaps, 3111 Mercury's Treads, 1036 Long Sword (component).
TRINITY, STRIDEBREAKER, SHOJIN, DEADMANS = 3078, 6631, 3161, 3742
DORANS, POTION, LONG_SWORD = 1055, 2003, 1036
STEELCAPS, MERCS, SWIFTIES = 3047, 3111, 3009


def game(match_id, win, purchases):
    """purchases: [(item_id, minute), ...]"""
    return [
        PurchaseRow(
            match_id=match_id, win=win, item_id=item, ts_ms=int(minute * 60_000)
        )
        for item, minute in purchases
    ]


def games(prefix, count, win_count, purchases):
    rows = []
    for index in range(count):
        rows += game(f"{prefix}{index}", index < win_count, purchases)
    return rows


def test_the_matchup_the_user_described_returns_both_builds():
    # "darius sion matchup happened 25 times, 12 of them build trinity, 13 build
    # stridebreaker" -- at that sample the win rates cannot separate, so both are
    # shown and neither is preferred.
    rows = games("t", 12, 7, [(DORANS, 0.2), (TRINITY, 11.0), (SHOJIN, 19.0)])
    rows += games("s", 13, 7, [(DORANS, 0.2), (STRIDEBREAKER, 10.8), (SHOJIN, 19.4)])

    result = cluster_builds(rows)

    assert result["games_with_items"] == 25
    assert [build["core"][0] for build in result["builds"]] == [
        STRIDEBREAKER,
        TRINITY,
    ]
    assert [build["games"] for build in result["builds"]] == [13, 12]
    assert result["builds_differ_significantly"] is False
    assert all(build["preferred"] is False for build in result["builds"])


def test_a_landslide_is_reported_and_the_winner_is_preferred():
    # 90% over 40 games against 20% over 40: the interval on the difference
    # clears zero comfortably, so the page may lead with one build.
    rows = games("a", 40, 36, [(DORANS, 0.2), (TRINITY, 11.0)])
    rows += games("b", 40, 8, [(DORANS, 0.2), (STRIDEBREAKER, 10.8)])

    result = cluster_builds(rows)

    assert result["builds_differ_significantly"] is True
    preferred = [b for b in result["builds"] if b["preferred"]]
    assert len(preferred) == 1
    assert preferred[0]["core"][0] == TRINITY
    assert preferred[0]["win_rate"] == 0.9


def test_each_build_is_measured_only_inside_its_own_games():
    # The bug this module was written to remove: Trinity's timing must not be
    # pulled by the games that built Stridebreaker.
    rows = games("t", 10, 5, [(TRINITY, 11.0)])
    rows += games("s", 10, 5, [(STRIDEBREAKER, 20.0)])

    builds = {b["core"][0]: b for b in cluster_builds(rows)["builds"]}

    trinity_steps = {s["item_id"]: s for s in builds[TRINITY]["timeline"]}
    assert set(trinity_steps) == {TRINITY}
    assert trinity_steps[TRINITY]["median_minute"] == 11.0
    assert trinity_steps[TRINITY]["share"] == 1.0


def test_the_strip_is_the_component_order_and_stops_at_three_items():
    # A real game buys dozens of wards and parts of a fourth item on the way;
    # the strip keeps the starting buy and the order that leads to the core and
    # the boots, and ends at the third full item.
    RANDUINS = 3143
    rows = games(
        "g",
        8,
        4,
        [
            (DORANS, 0.2),
            (POTION, 0.2),
            (POTION, 4.0),
            (LONG_SWORD, 3.0),
            (1001, 4.0),
            (STEELCAPS, 9.0),
            (TRINITY, 11.0),
            (SHOJIN, 19.0),
            (DEADMANS, 24.0),
            (RANDUINS, 30.0),
        ],
    )
    timeline = cluster_builds(rows)["builds"][0]["timeline"]
    ids = [step["item_id"] for step in timeline]
    # Components of the core are kept, in purchase order, with the finished items.
    assert LONG_SWORD in ids and 1001 in ids
    assert ids.index(LONG_SWORD) < ids.index(TRINITY) < ids.index(SHOJIN) < ids.index(DEADMANS)
    # The opening buy leads the strip; the fourth item never appears.
    assert ids[:2] == [DORANS, POTION] and RANDUINS not in ids
    assert ids[-1] == DEADMANS
    assert [i for i in ids if item_gold(i) >= 2000] == [TRINITY, SHOJIN, DEADMANS]


def test_a_part_few_players_bought_is_not_in_the_order():
    rows = games("a", 10, 5, [(TRINITY, 11.0), (LONG_SWORD, 3.0)])
    rows += games("b", 10, 5, [(TRINITY, 11.0)])
    assert LONG_SWORD in {s["item_id"] for s in cluster_builds(rows)["builds"][0]["timeline"]}
    rows = games("a", 2, 1, [(TRINITY, 11.0), (LONG_SWORD, 3.0)])
    rows += games("b", 10, 5, [(TRINITY, 11.0)])
    assert LONG_SWORD not in {s["item_id"] for s in cluster_builds(rows)["builds"][0]["timeline"]}


def test_only_the_most_bought_boots_appear_in_a_build_strip():
    rows = games("a", 6, 3, [(TRINITY, 11.0), (STEELCAPS, 9.0)])
    rows += games("b", 3, 1, [(TRINITY, 11.0), (MERCS, 9.0)])
    strip = [s["item_id"] for s in cluster_builds(rows)["builds"][0]["timeline"]]
    assert STEELCAPS in strip and MERCS not in strip


def test_a_build_too_rare_to_be_a_pattern_is_not_shown():
    rows = games("common", 20, 10, [(TRINITY, 11.0)])
    rows += games("rare", MIN_BUILD_GAMES - 1, 3, [(DEADMANS, 12.0)])

    cores = [build["core"][0] for build in cluster_builds(rows)["builds"]]

    assert cores == [TRINITY]


def test_boots_are_counted_on_their_own_axis_and_capped():
    rows = games("a", 10, 6, [(TRINITY, 11.0), (STEELCAPS, 10.0)])
    rows += games("b", 8, 3, [(TRINITY, 11.0), (MERCS, 10.0)])
    rows += games("c", 6, 3, [(TRINITY, 11.0), (SWIFTIES, 10.0)])
    rows += games("d", 4, 2, [(TRINITY, 11.0), (1082, 10.0)])

    boots = cluster_builds(rows)["boots"]

    assert len(boots) <= MAX_BOOTS
    assert [option["item_id"] for option in boots] == [STEELCAPS, MERCS, SWIFTIES]
    assert boots[0]["games"] == 10 and boots[0]["wins"] == 6
    assert boots[0]["win_rate"] == 0.6
    # The sample size travels with the rate, and the interval with both.
    assert boots[0]["ci95"] > 0


def test_one_off_boots_are_not_an_option():
    # Seen live: one game of Gluttonous Greaves reported "0.0% +/-0.0%", which
    # reads as the most certain number on the page. A proportion's interval
    # collapses at p=0, so the floor has to keep the row out, not the interval.
    rows = games("a", 20, 10, [(TRINITY, 11.0), (STEELCAPS, 10.0)])
    rows += game("oddball", False, [(TRINITY, 11.0), (3111, 10.0)])

    boots = cluster_builds(rows)["boots"]

    assert [option["item_id"] for option in boots] == [STEELCAPS]


def test_base_boots_are_not_a_boots_choice():
    # Everyone buys Boots of Speed; the decision is the upgrade.
    rows = games("a", 8, 4, [(1001, 4.0), (TRINITY, 11.0), (STEELCAPS, 10.0)])
    assert [option["item_id"] for option in cluster_builds(rows)["boots"]] == [
        STEELCAPS
    ]


def test_a_game_that_finished_no_item_still_counts_and_does_not_crash():
    rows = games("finished", 8, 4, [(DORANS, 0.2), (TRINITY, 11.0)])
    rows += game("surrendered", False, [(LONG_SWORD, 3.0), (POTION, 0.2)])

    result = cluster_builds(rows)

    assert result["games_with_items"] == 9
    assert result["builds"][0]["games"] == 8


def test_no_games_is_an_empty_answer():
    result = cluster_builds([])
    assert result == {
        "games_with_items": 0,
        "builds": [],
        "boots": [],
        "builds_differ_significantly": False,
    }


def test_the_core_is_the_typical_order_not_one_game_order():
    # Eight games buy Trinity then Shojin; two buy Shojin first. The core should
    # read as the majority ordering rather than whichever game came back first.
    rows = games("major", 8, 4, [(TRINITY, 11.0), (SHOJIN, 19.0)])
    rows += games("minor", 2, 1, [(TRINITY, 11.0), (DEADMANS, 18.0)])

    assert cluster_builds(rows)["builds"][0]["core"] == [TRINITY, SHOJIN]


def test_the_core_never_repeats_an_item_across_slots():
    # Seen live at 789 real games: independent per-slot voting reported
    # "Stridebreaker > Sterak's Gage > Sterak's Gage" -- an item that won both
    # the slot-2 and slot-3 vote from different groups of games, even though no
    # single game in the cluster ever bought it twice.
    MURAMANA = 3042
    rows = games("a", 6, 3, [(TRINITY, 11.0), (DEADMANS, 15.0), (SHOJIN, 20.0)])
    rows += games("b", 5, 2, [(TRINITY, 11.0), (STRIDEBREAKER, 15.0), (DEADMANS, 20.0)])
    rows += games("c", 5, 2, [(TRINITY, 11.0), (MURAMANA, 15.0), (DEADMANS, 20.0)])

    core = cluster_builds(rows)["builds"][0]["core"]

    assert core == [TRINITY, DEADMANS, SHOJIN]
    assert len(core) == len(set(core))


def test_the_opener_is_not_the_fork():
    # The bug this pins: Doran's Blade is a completed item that builds into
    # nothing, so "first completed item" was the same value in every top-lane
    # game and the whole matchup collapsed into a single cluster. The fork is
    # the first item expensive enough to name a build after.
    rows = games("t", 12, 6, [(DORANS, 0.2), (POTION, 0.2), (TRINITY, 11.0)])
    rows += games("s", 12, 6, [(DORANS, 0.2), (POTION, 0.2), (STRIDEBREAKER, 10.8)])

    result = cluster_builds(rows)

    assert len(result["builds"]) == 2
    assert all(DORANS not in build["core"] for build in result["builds"])
    # It still opens the strip -- it is part of the order, just not the fork the
    # build is named after.
    steps = [s["item_id"] for s in result["builds"][0]["timeline"]]
    assert steps[0] == DORANS


def test_a_legendary_with_no_recipe_still_names_its_build():
    # Muramana, Seraph's Embrace and Fimbulwinter are finished items with an
    # empty `from` list. Clustering on "has components" would drop them, and
    # with them the build of everyone who buys a Tear.
    MURAMANA = 3042
    rows = games("m", 10, 6, [(3070, 2.0), (MURAMANA, 14.0)])

    build = cluster_builds(rows)["builds"][0]

    assert build["core"] == [MURAMANA]
    assert build["games"] == 10


def test_match_ids_identify_exactly_the_games_in_each_cluster():
    # counters/champion_builds.py joins a build's own games against a second
    # fact (runes) through this list -- it has to be exactly that build's
    # games, not the whole matchup's, and every response strips it back out.
    rows = games("t", 10, 5, [(TRINITY, 11.0)])
    rows += games("s", 10, 5, [(STRIDEBREAKER, 20.0)])

    builds = {b["core"][0]: b for b in cluster_builds(rows)["builds"]}

    assert set(builds[TRINITY]["match_ids"]) == {f"t{i}" for i in range(10)}
    assert set(builds[STRIDEBREAKER]["match_ids"]) == {f"s{i}" for i in range(10)}
