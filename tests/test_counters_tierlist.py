"""Offline tests for the tier list, hand-written like builds.py's own suite.

No database: `ChampionPatchBandRow` is the whole input, and the one property
this module exists to guarantee is that its delta compares two genuinely
single-patch numbers rather than two windows that mostly overlap.
"""

from __future__ import annotations

from lol_intel.counters.models import ChampionPatchBandRow
from lol_intel.counters.tierlist import build_tier_list


def row(champion_id, poolable, n, wins):
    return ChampionPatchBandRow(
        champion_id=champion_id,
        source="MAJOR" if poolable is True else "EUW",
        poolable=poolable,
        n=n,
        wins=wins,
        win_rate=wins / n,
        ci95=0.0,
    )


def test_ordered_by_win_rate_descending():
    current = [row(1, True, 1000, 480), row(2, True, 1000, 550), row(3, True, 1000, 500)]
    body = build_tier_list(current, [])
    assert [entry["champion_id"] for entry in body] == [2, 3, 1]


def test_ties_break_on_champion_id():
    current = [row(9, True, 100, 50), row(2, True, 100, 50)]
    body = build_tier_list(current, [])
    assert [entry["champion_id"] for entry in body] == [2, 9]


def test_a_champion_absent_last_patch_has_no_delta():
    current = [row(122, True, 500, 260)]
    body = build_tier_list(current, [])
    assert body[0]["previous"] is None
    assert body[0]["delta"] is None
    assert body[0]["delta_significant"] is None


def test_the_delta_is_the_win_rate_difference():
    current = [row(122, True, 1000, 530)]  # 0.53
    previous = [row(122, True, 1000, 510)]  # 0.51
    body = build_tier_list(current, previous)
    assert body[0]["delta"] == 0.02


def test_a_small_delta_at_small_samples_is_not_significant():
    # ~13 games either side of a coin flip is nowhere near enough to say the
    # rate moved -- the same order of magnitude builds.py's own docstring uses.
    current = [row(122, True, 13, 7)]
    previous = [row(122, True, 13, 6)]
    body = build_tier_list(current, previous)
    assert body[0]["delta_significant"] is False


def test_a_landslide_delta_at_real_samples_is_significant():
    current = [row(122, True, 2000, 1200)]  # 0.60
    previous = [row(122, True, 2000, 800)]  # 0.40
    body = build_tier_list(current, previous)
    assert body[0]["delta_significant"] is True


def test_source_and_region_sensitive_follow_the_poolable_verdict():
    current = [row(1, True, 100, 50), row(2, False, 100, 50), row(3, None, 100, 50)]
    body = {entry["champion_id"]: entry for entry in build_tier_list(current, [])}
    assert (body[1]["source"], body[1]["region_sensitive"]) == ("MAJOR", False)
    assert (body[2]["source"], body[2]["region_sensitive"]) == ("EUW", True)
    assert (body[3]["source"], body[3]["region_sensitive"]) == ("EUW", False)


def test_the_previous_entry_carries_its_own_basis_not_the_current_ones():
    # The agreement verdict is per patch: a champion can be pooled this patch
    # and not the last one, and the previous number has to say so itself.
    current = [row(122, True, 500, 260)]
    previous = [row(122, False, 500, 240)]
    body = build_tier_list(current, previous)
    assert body[0]["source"] == "MAJOR"
    assert body[0]["previous"]["source"] == "EUW"
    assert body[0]["previous"]["region_sensitive"] is True


def test_a_champion_only_in_the_previous_patch_is_not_in_the_list():
    # The list is scoped to who is playable now; a champion that dropped
    # below the floor this patch has nothing current to show.
    current = [row(122, True, 500, 260)]
    previous = [row(122, True, 500, 240), row(999, True, 500, 200)]
    body = build_tier_list(current, previous)
    assert [entry["champion_id"] for entry in body] == [122]


def test_empty_current_is_an_empty_list():
    assert build_tier_list([], []) == []


def test_a_single_region_row_trusts_its_own_source_unconditionally():
    # A named-region read (region != "ALL") has no agreement verdict at all,
    # so the row itself carries the literal region name and `poolable=None`;
    # `_entry` must never re-derive "EUW" from that None the way it would for
    # the pooled path.
    kr_row = ChampionPatchBandRow(
        champion_id=122, source="KR", poolable=None, n=400, wins=210,
        win_rate=0.525, ci95=0.05,
    )
    body = build_tier_list([kr_row], [])
    assert body[0]["source"] == "KR"
    assert body[0]["region_sensitive"] is False
