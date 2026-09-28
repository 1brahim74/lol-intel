"""Offline tests for attaching runes to a champion's measured builds.

No database: hand-written purchases (exactly `test_counters_builds.py`'s own
fixtures) plus hand-written rune rows are the whole input.
"""

from __future__ import annotations

from lol_intel.counters.builds import PurchaseRow
from lol_intel.counters.champion_builds import build_champion_builds
from lol_intel.counters.models import RuneRow

TRINITY, STRIDEBREAKER, SHOJIN = 3078, 6631, 3161
DORANS = 1055

ELECTROCUTE, DOMINATION, SORCERY = 8112, 8100, 8200
CONQUEROR, PRECISION, RESOLVE = 8010, 8000, 8400
PAGE_A = (ELECTROCUTE, 8126, 8139, 8106, 8234, 8236)
PAGE_B = (CONQUEROR, 8009, 8021, 9104, 8446, 8451)


def game(match_id, win, purchases):
    return [
        PurchaseRow(match_id=match_id, win=win, item_id=item, ts_ms=int(minute * 60_000))
        for item, minute in purchases
    ]


def games(prefix, count, win_count, purchases):
    rows = []
    for index in range(count):
        rows += game(f"{prefix}{index}", index < win_count, purchases)
    return rows


def rune_row(match_id, keystone, primary, sub, page):
    return RuneRow(
        match_id=match_id, keystone_id=keystone, primary_style=primary,
        sub_style=sub, rune_ids=page,
    )


def test_a_build_reports_the_rune_page_most_of_its_own_games_ran():
    rows = games("t", 8, 4, [(DORANS, 0.2), (TRINITY, 11.0)])
    runes = [
        rune_row(f"t{i}", ELECTROCUTE, DOMINATION, SORCERY, PAGE_A)
        for i in range(6)
    ] + [rune_row(f"t{i}", CONQUEROR, PRECISION, RESOLVE, PAGE_B) for i in range(6, 8)]

    body = build_champion_builds(rows, runes)

    build = body["builds"][0]
    assert build["core"] == [TRINITY]
    assert "match_ids" not in build
    assert build["runes"]["keystone_id"] == ELECTROCUTE
    assert (build["runes"]["primary_style"], build["runes"]["sub_style"]) == (
        DOMINATION, SORCERY,
    )
    assert build["runes"]["rune_ids"] == list(PAGE_A)
    assert build["runes"]["games"] == 6
    assert build["runes"]["share"] == 0.75


def test_each_build_is_matched_only_to_its_own_games_runes():
    # The bug this exists to rule out: a Trinity build must never report a
    # rune page that actually belongs to the Stridebreaker games.
    rows = games("t", 6, 3, [(TRINITY, 11.0)])
    rows += games("s", 6, 3, [(STRIDEBREAKER, 11.0)])
    runes = [rune_row(f"t{i}", ELECTROCUTE, DOMINATION, SORCERY, PAGE_A) for i in range(6)]
    runes += [rune_row(f"s{i}", CONQUEROR, PRECISION, RESOLVE, PAGE_B) for i in range(6)]

    body = build_champion_builds(rows, runes)
    by_core = {b["core"][0]: b for b in body["builds"]}

    assert by_core[TRINITY]["runes"]["keystone_id"] == ELECTROCUTE
    assert by_core[STRIDEBREAKER]["runes"]["keystone_id"] == CONQUEROR


def test_a_build_with_no_rune_data_reports_none_not_a_fabricated_page():
    rows = games("t", 6, 3, [(TRINITY, 11.0)])
    body = build_champion_builds(rows, runes=[])
    assert body["builds"][0]["runes"] is None


def test_an_incomplete_rune_row_is_skipped_not_treated_as_a_vote():
    rows = games("t", 6, 3, [(TRINITY, 11.0)])
    runes = [rune_row(f"t{i}", None, None, None, None) for i in range(5)]
    runes.append(rune_row("t5", ELECTROCUTE, DOMINATION, SORCERY, PAGE_A))

    body = build_champion_builds(rows, runes)

    runepage = body["builds"][0]["runes"]
    assert runepage["keystone_id"] == ELECTROCUTE
    # Only the one complete row counts toward the sample.
    assert runepage["games"] == 1


def test_the_whole_shape_matches_cluster_builds_minus_match_ids_plus_runes():
    rows = games("t", 6, 3, [(TRINITY, 11.0)])
    body = build_champion_builds(rows, runes=[])
    assert set(body) == {
        "games_with_items", "builds", "boots", "builds_differ_significantly",
    }
    assert set(body["builds"][0]) == {
        "core", "games", "wins", "win_rate", "ci95", "share", "preferred",
        "timeline", "runes",
    }
