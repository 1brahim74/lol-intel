from __future__ import annotations

import math

from lol_intel.counters.models import (
    AgreementCounts,
    BandRow,
    ChampionRow,
    MatchupRow,
    MatchupSampleRow,
    RawMatchupSampleRow,
    SourceBands,
)
from lol_intel.counters.models import ChampionPatchBandRow
from lol_intel.counters.serve import (
    _gap_lower_bound,
    build_champion_builds_response,
    build_counters_response,
    build_item_timeline_response,
    build_provisional_matchup_response,
    build_tier_list_response,
)


class FakeStore:
    """The six reads serve.py needs, answered from hand-written lists."""

    def __init__(
        self,
        *,
        patch="16.17",
        champions=(),
        matchups=(),
        samples=(),
        raw_samples=(),
        pair_ready=(),
        purchases=(),
        pair_games=0,
        agreement=AgreementCounts(16, 15),
        previous_patch=None,
        band_rows_by_patch=None,
        champion_purchases=(),
        champion_runes=(),
        champion_games=0,
    ):
        self.patch = patch
        self.champions = list(champions)
        self.matchups = list(matchups)
        self.samples = list(samples)
        self.raw_samples = list(raw_samples)
        self.pair_ready = list(pair_ready)
        self.purchases = list(purchases)
        self.pair_games = pair_games
        self.agreement = agreement
        self.previous_patch = previous_patch
        self.band_rows_by_patch = band_rows_by_patch or {}
        self.last_region = None
        self._champion_purchases = list(champion_purchases)
        self._champion_runes = list(champion_runes)
        self.champion_games = champion_games

    def serving_patch(self):
        return self.patch

    def agreement_counts(self, patch, role):
        return self.agreement

    def champion_rows(self, patch, role):
        return self.champions

    def matchup_rows(self, patch, role, enemy_champion_id):
        return self.matchups

    def matchup_sample_rows(self, patch, role, enemy_champion_id):
        return self.samples

    def raw_matchup_sample_rows(self, patch, role, champion_id, opponent_id):
        return self.raw_samples

    def pair_ready_opponent_ids(self, patch, role):
        return self.pair_ready

    def pair_band_games(self, patch, role, champion_id, opponent_id, band):
        return self.pair_games

    def pair_purchases(self, patch, role, champion_id, opponent_id):
        return self.purchases

    def pair_summoners(self, patch, role, champion_id, opponent_id):
        return getattr(self, "summoners", [])

    def champion_purchases(self, patch, role, champion_id):
        return self._champion_purchases

    def champion_runes(self, patch, role, champion_id):
        return self._champion_runes

    def champion_band_games(self, patch, role, champion_id, band):
        return self.champion_games

    def previous_serving_patch(self, patch):
        return self.previous_patch

    def champion_band_rows(self, patch, role, band, region="ALL"):
        self.last_region = region
        return self.band_rows_by_patch.get(patch, ())


def bands(low, mid, high, *, n=2_000, ci95=0.02, source="MAJOR"):
    return SourceBands(
        source,
        (
            BandRow("LOW", n, low, ci95),
            BandRow("MID", n, mid, ci95),
            BandRow("HIGH", n, high, ci95),
        ),
    )


def champion(champion_id, low, mid, high, *, poolable=True, n=2_000, ci95=0.02):
    return ChampionRow(champion_id, poolable, bands(low, mid, high, n=n, ci95=ci95))


def matchup(champion_id, low, mid, high, *, n=2_000, ci95=0.02):
    return MatchupRow(champion_id, True, bands(low, mid, high, n=n, ci95=ci95))


def build(champions, matchups, *, viewer_band="LOW", agreement=AgreementCounts(16, 15), patch="16.17"):
    return build_counters_response(
        FakeStore(
            patch=patch, champions=champions, matchups=matchups, agreement=agreement
        ),
        role="TOP",
        band=viewer_band,
        enemy_champion_id=58,
    )


def test_mid_and_high_viewers_keep_low_as_gap_input():
    rows = [champion(1, 0.40, 0.50, 0.60)]
    for viewer_band in ("MID", "HIGH"):
        body = build(rows, [], viewer_band=viewer_band)["counters"][0]
        assert body["champion"]["wr_low"]["win_rate"] == 0.4
        assert body["champion"]["gap"] == 0.2


def test_a_champion_missing_a_band_is_dropped_entirely():
    thin = ChampionRow(
        1,
        True,
        SourceBands(
            "MAJOR",
            (BandRow("LOW", 500, 0.40, 0.02), BandRow("HIGH", 500, 0.60, 0.02)),
        ),
    )
    response = build([thin], [])
    assert response["counters"] == []
    # Nothing was suppressed: the champion never made it onto the page, so it is
    # not a candidate whose pair data is missing.
    assert response["suppressed_matchups"] == 0


def test_a_champion_below_the_sample_floor_is_dropped_even_with_three_bands():
    response = build([champion(1, 0.40, 0.50, 0.60, n=149)], [])
    assert response["counters"] == []


def test_thin_pair_is_present_as_null_and_counted_as_suppressed():
    response = build(
        [champion(1, 0.40, 0.50, 0.60), champion(2, 0.45, 0.50, 0.55)],
        [matchup(1, 0.40, 0.50, 0.60, n=149)],
    )
    # The thin pair is withheld, so both rows use the selected LOW champion
    # rate and the 45% candidate correctly comes before the 40% candidate.
    assert [row["champion_id"] for row in response["counters"]] == [2, 1]
    assert response["counters"][1]["matchup"] is None
    assert response["counters"][1]["trap_badge"] is False
    assert response["suppressed_matchups"] == 2


def test_a_pair_missing_one_band_keeps_its_selected_band_result():
    pair = MatchupRow(
        1,
        True,
        SourceBands(
            "MAJOR",
            (BandRow("LOW", 2_000, 0.40, 0.02), BandRow("HIGH", 2_000, 0.60, 0.02)),
        ),
    )
    response = build([champion(1, 0.40, 0.50, 0.60)], [pair])
    assert response["counters"][0]["matchup"] is None
    assert response["counters"][0]["selected_matchup"]["n"] == 2_000
    assert response["suppressed_matchups"] == 0


def test_selected_band_pair_result_is_shown_without_waiting_for_other_bands():
    pair = MatchupRow(
        1,
        True,
        SourceBands(
            "POLICY",
            (
                BandRow("LOW", 391, 0.465, 0.049),
                BandRow("MID", 141, 0.511, 0.082),
                BandRow("HIGH", 15, 0.2, 0.202),
            ),
        ),
    )
    low = build([champion(1, 0.40, 0.50, 0.60)], [pair], viewer_band="LOW")
    mid = build([champion(1, 0.40, 0.50, 0.60)], [pair], viewer_band="MID")
    high = build([champion(1, 0.40, 0.50, 0.60)], [pair], viewer_band="HIGH")

    assert low["counters"][0]["matchup"] is None
    assert low["counters"][0]["selected_matchup"] == {
        "win_rate": 0.465,
        "n": 391,
        "ci95": 0.049,
        "floor": 150,
    }
    assert mid["counters"][0]["selected_matchup"]["n"] == 141
    assert mid["counters"][0]["selected_matchup"]["floor"] == 75
    assert high["counters"][0]["selected_matchup"] is None


def test_selected_band_pair_results_sort_ahead_of_champion_wide_fallbacks():
    partial_pair = MatchupRow(
        1,
        True,
        SourceBands("MAJOR", (BandRow("LOW", 200, 0.53, 0.05),)),
    )
    response = build(
        [champion(1, 0.40, 0.50, 0.60), champion(2, 0.60, 0.50, 0.60)],
        [partial_pair],
        viewer_band="LOW",
    )
    assert [row["champion_id"] for row in response["counters"]] == [1, 2]


def test_enemy_champion_is_never_listed_as_its_own_counter():
    response = build_counters_response(
        FakeStore(champions=[champion(58, 0.40, 0.50, 0.60), champion(1, 0.4, 0.5, 0.6)]),
        role="TOP",
        band="LOW",
        enemy_champion_id=58,
    )
    assert [row["champion_id"] for row in response["counters"]] == [1]


def test_trap_badge_requires_pair_gap_monotonicity_and_reliability():
    champions = [champion(1, 0.40, 0.50, 0.60)]
    thin = build(champions, [matchup(1, 0.40, 0.50, 0.65, n=999)])
    non_monotonic = build(champions, [matchup(1, 0.40, 0.30, 0.65, n=1_000)])
    all_four = build(champions, [matchup(1, 0.40, 0.50, 0.65, n=1_000)])
    assert thin["counters"][0]["trap_badge"] is False
    assert non_monotonic["counters"][0]["trap_badge"] is False
    assert all_four["counters"][0]["trap_badge"] is True


def test_trap_badge_ignores_a_large_champion_gap_with_no_pair_data():
    # The champion-level gap is a different claim. It is shown, and it never
    # produces a trap badge, because a badge is a pair-level statement.
    response = build([champion(1, 0.30, 0.50, 0.70)], [])
    entry = response["counters"][0]
    assert entry["champion"]["gap"] == 0.4
    assert entry["matchup"] is None
    assert entry["trap_badge"] is False


def test_trap_badge_requires_the_gap_interval_to_clear_the_threshold():
    # A 5-point gap measured to +/-3 points is a gap of somewhere between -1 and
    # 11 points: monotonic, reliable, and still not a pair-level finding. The
    # point estimate clears 3%; the lower edge of the interval does not.
    wide = build(
        [champion(1, 0.40, 0.50, 0.60)],
        [matchup(1, 0.50, 0.525, 0.55, n=1_000, ci95=0.031)],
    )["counters"][0]
    assert wide["matchup"]["gap"] == 0.05
    assert wide["matchup"]["monotonic"] is True
    assert wide["matchup"]["reliable"] is True
    assert wide["trap_badge"] is False

    # The same gap with a tight interval clears the lower bound and earns the
    # badge, so the test above is failing on the interval and not on the gap.
    tight = build(
        [champion(1, 0.40, 0.50, 0.60)],
        [matchup(1, 0.50, 0.525, 0.55, n=20_000, ci95=0.005)],
    )["counters"][0]
    assert tight["trap_badge"] is True


def test_trap_badge_uses_the_unrounded_lower_bound_not_the_printed_gap():
    # Both pairs print a 0.031 gap and a +/-0.001 interval. The lower edge of
    # High minus Low is 0.03142 - sqrt(0.001^2 + 0.001^2) = 0.030006 for the
    # first and 0.029986 for the second, so only the first is over 3%. Deciding
    # the badge on the printed numbers would make them indistinguishable.
    just_over = build(
        [champion(1, 0.40, 0.50, 0.60)],
        [matchup(1, 0.40, 0.415, 0.43142, ci95=0.001)],
    )
    just_under = build(
        [champion(1, 0.40, 0.50, 0.60)],
        [matchup(1, 0.40, 0.415, 0.43140, ci95=0.001)],
    )
    assert just_over["counters"][0]["matchup"]["gap"] == 0.031
    assert just_under["counters"][0]["matchup"]["gap"] == 0.031
    assert just_over["counters"][0]["trap_badge"] is True
    assert just_under["counters"][0]["trap_badge"] is False


def test_trap_badge_does_not_weaken_the_existing_conditions():
    # The added lower-bound rule is strictly stronger, so each of the three
    # original disqualifiers must still withhold the badge on its own.
    champions = [champion(1, 0.40, 0.50, 0.60)]
    thin = build(champions, [matchup(1, 0.40, 0.50, 0.65, n=999)])
    non_monotonic = build(champions, [matchup(1, 0.40, 0.30, 0.65, n=1_000)])
    small_gap = build(champions, [matchup(1, 0.40, 0.42, 0.42, n=20_000, ci95=0.002)])
    assert thin["counters"][0]["trap_badge"] is False
    assert non_monotonic["counters"][0]["trap_badge"] is False
    assert small_gap["counters"][0]["trap_badge"] is False


def test_gap_lower_bound_subtracts_the_combined_band_intervals():
    # The bands are disjoint sets of games, so the difference's half-width is
    # sqrt(0.03^2 + 0.03^2): a 10-point gap reaches down to 5.76 points, and
    # 5.76 -- not 10 -- is what the badge compares against 3%.
    profile = bands(0.50, 0.52, 0.60, ci95=0.03)
    assert math.isclose(
        _gap_lower_bound(profile.by_band), 0.10 - math.hypot(0.03, 0.03)
    )


def test_monotonicity_allows_half_of_the_upper_bands_interval_as_slack():
    # wr_mid dips 0.009 below wr_low, and wr_mid has ci95 0.02 -> slack 0.01,
    # so this passes. A dip of 0.011 does not.
    passes = build([champion(1, 0.40, 0.391, 0.60)], [])
    fails = build([champion(1, 0.40, 0.389, 0.60)], [])
    assert passes["counters"][0]["champion"]["monotonic"] is True
    assert fails["counters"][0]["champion"]["monotonic"] is False


def test_region_source_and_sensitive_flag_follow_verdict():
    response = build(
        [
            champion(1, 0.40, 0.50, 0.60, poolable=False),
            champion(2, 0.40, 0.50, 0.60, poolable=None),
            champion(3, 0.40, 0.50, 0.60, poolable=True),
        ],
        [],
    )
    by_id = {row["champion_id"]: row for row in response["counters"]}
    assert by_id[1]["baseline_source"] == "EUW"
    assert by_id[1]["region_sensitive"] is True
    assert by_id[2]["baseline_source"] == "EUW"
    assert by_id[2]["region_sensitive"] is False
    assert by_id[3]["baseline_source"] == "MAJOR"
    assert by_id[3]["region_sensitive"] is False


def test_every_returned_statistic_has_n_and_ci95():
    counter = build([champion(1, 0.40, 0.50, 0.60)], [matchup(1, 0.45, 0.50, 0.60)])["counters"][0]
    for profile_name in ("champion", "matchup"):
        for statistic_name in ("wr_low", "wr_mid", "wr_high"):
            assert set(counter[profile_name][statistic_name]) == {"win_rate", "n", "ci95"}
            assert counter[profile_name][statistic_name]["n"] == 2_000
            assert counter[profile_name][statistic_name]["ci95"] == 0.02
    assert counter["champion"]["n_min_band"] == 2_000
    assert counter["matchup"]["n_min_band"] == 2_000


def test_pair_reliability_is_reported_per_pair_not_per_champion():
    # A pair over the 150 floor but under the 1000 reliability bar is shown with
    # its real numbers and reliable=false. Withholding the numbers would lose
    # information; badging them would make a pair-level claim from thin n.
    reliable_champion = champion(1, 0.40, 0.50, 0.60, n=5_000)
    thin_pair = build([reliable_champion], [matchup(1, 0.40, 0.45, 0.60, n=999)])["counters"][0]
    assert thin_pair["matchup"]["reliable"] is False
    assert thin_pair["matchup"]["wr_low"]["n"] == 999
    assert thin_pair["trap_badge"] is False

    reliable_pair = build([reliable_champion], [matchup(1, 0.40, 0.45, 0.60, n=1_000)])["counters"][0]
    assert reliable_pair["matchup"]["reliable"] is True
    assert reliable_pair["trap_badge"] is True


def test_ordering_uses_the_selected_band_and_does_not_depend_on_input_order():
    rows = [
        champion(3, 0.40, 0.50, 0.60),
        champion(1, 0.40, 0.50, 0.60),
        champion(4, 0.40, 0.50, 0.60),
        champion(2, 0.40, 0.50, 0.60),
    ]
    pairs = [matchup(4, 0.40, 0.65, 0.70), matchup(2, 0.50, 0.55, 0.70)]
    # Direct pair gaps rank first when available. The selected matchup band
    # breaks the tie, then rows without a pair gap use their selected-band rate.
    low = build(rows, pairs, viewer_band="LOW")
    mid = build(rows, pairs, viewer_band="MID")
    assert [row["champion_id"] for row in low["counters"]] == [4, 2, 1, 3]
    assert [row["champion_id"] for row in mid["counters"]] == [4, 2, 1, 3]


def test_pair_rows_rank_ahead_of_champions_with_no_pair_data():
    rows = [champion(1, 0.30, 0.50, 0.70), champion(2, 0.40, 0.50, 0.52)]
    response = build(rows, [matchup(2, 0.35, 0.40, 0.45)])
    assert [row["champion_id"] for row in response["counters"]] == [2, 1]
    assert response["suppressed_matchups"] == 1


def test_rows_without_pair_data_sort_by_the_selected_band_win_rate():
    rows = [
        champion(1, 0.51, 0.40, 0.60),
        champion(2, 0.57, 0.45, 0.50),
        champion(3, 0.53, 0.62, 0.55),
    ]
    low = build(rows, [], viewer_band="LOW")
    mid = build(rows, [], viewer_band="MID")
    assert [row["champion_id"] for row in low["counters"]] == [2, 3, 1]
    assert [row["champion_id"] for row in mid["counters"]] == [3, 2, 1]


def test_agreement_rounding_is_half_up_and_empty_is_null():
    half = build([champion(1, 0.40, 0.50, 0.60)], [], agreement=AgreementCounts(16, 1))
    two_thirds = build([champion(1, 0.40, 0.50, 0.60)], [], agreement=AgreementCounts(3, 2))
    empty = build([champion(1, 0.40, 0.50, 0.60)], [], agreement=AgreementCounts(0, 0))
    assert half["agreement"]["pass_rate"] == 0.063
    assert two_thirds["agreement"]["pass_rate"] == 0.667
    assert empty["agreement"] == {"compared_champions": 0, "poolable_champions": 0, "pass_rate": None}


def test_response_carries_the_documented_thresholds_and_echoes_the_request():
    response = build([], [], viewer_band="HIGH")
    assert response["minimum_sample"] == 150
    assert response["reliable_matchup_sample"] == 1000
    assert response["role"] == "TOP"
    assert response["viewer_band"] == "HIGH"
    assert response["enemy_champion_id"] == 58
    assert response["patch"] == "16.17"


def test_empty_patch_has_the_contract_empty_state():
    response = build_counters_response(
        FakeStore(patch=None, agreement=AgreementCounts(99, 99), champions=[champion(1, 0.4, 0.5, 0.6)]),
        role="MIDDLE",
        band="HIGH",
        enemy_champion_id=58,
    )
    assert response["patch"] is None
    assert response["counters"] == []
    assert response["suppressed_matchups"] == 0
    assert response["agreement"]["pass_rate"] is None
    assert response["agreement"]["compared_champions"] == 0


# --------------------------------------------- pair sample counts (0007) --
def sample_rows(champion_id, *, platform="euw1", low=0, mid=0, high=0):
    """Hand-written pair counts, skipping bands with no games recorded."""
    return [
        MatchupSampleRow(
            champion_id=champion_id, platform=platform, band=band, n=n
        )
        for band, n in (("LOW", low), ("MID", mid), ("HIGH", high))
        if n
    ]


def test_matchup_sample_is_reported_even_when_the_pair_itself_is_withheld():
    # The case that made the live page look broken: the pair is below the floor,
    # so no rate may be shown, but the counts explain why nothing is there.
    store = FakeStore(
        champions=[champion(54, 0.50, 0.52, 0.55)],
        matchups=[],
        samples=sample_rows(54, low=142, mid=98, high=61),
    )
    body = build_counters_response(
        store, role="TOP", band="LOW", enemy_champion_id=126
    )
    entry = body["counters"][0]
    assert entry["matchup"] is None
    assert entry["matchup_sample"] == {"low": 142, "mid": 98, "high": 61}
    assert body["suppressed_matchups"] == 1


def test_matchup_sample_carries_only_the_three_band_counts():
    store = FakeStore(
        champions=[champion(54, 0.50, 0.52, 0.55)],
        samples=sample_rows(54, low=10, mid=10, high=10),
    )
    body = build_counters_response(
        store, role="TOP", band="LOW", enemy_champion_id=126
    )
    # No win rate, no interval, no gap: a rate under the floor is the noise the
    # floor exists to suppress, and this object must not be able to carry one.
    assert set(body["counters"][0]["matchup_sample"]) == {"low", "mid", "high"}


def test_an_euw_served_candidate_counts_only_euw_games():
    store = FakeStore(
        champions=[champion(54, 0.50, 0.52, 0.55, poolable=False)],
        samples=(
            sample_rows(54, platform="euw1", low=100, mid=90, high=80)
            + sample_rows(54, platform="kr", low=500, mid=500, high=500)
        ),
    )
    body = build_counters_response(
        store, role="TOP", band="LOW", enemy_champion_id=126
    )
    entry = body["counters"][0]
    assert entry["baseline_source"] == "EUW"
    # KR games are not on this candidate's basis, so counting them would show a
    # progress number no baseline on screen uses.
    assert entry["matchup_sample"] == {"low": 100, "mid": 90, "high": 80}


def test_a_pooled_candidate_sums_both_corpus_regions():
    store = FakeStore(
        champions=[champion(54, 0.50, 0.52, 0.55, poolable=True)],
        samples=(
            sample_rows(54, platform="euw1", low=100, mid=90, high=80)
            + sample_rows(54, platform="kr", low=500, mid=400, high=300)
        ),
    )
    body = build_counters_response(
        store, role="TOP", band="LOW", enemy_champion_id=126
    )
    entry = body["counters"][0]
    assert entry["baseline_source"] == "MAJOR"
    assert entry["matchup_sample"] == {"low": 600, "mid": 490, "high": 380}


def test_a_pair_with_no_games_at_all_has_no_sample():
    # "no games" and "not enough games" are different sentences and the page
    # says something different for each, so they cannot share a shape.
    store = FakeStore(champions=[champion(54, 0.50, 0.52, 0.55)], samples=[])
    body = build_counters_response(
        store, role="TOP", band="LOW", enemy_champion_id=126
    )
    assert body["counters"][0]["matchup_sample"] is None


def test_a_missing_band_counts_as_zero_rather_than_dropping_the_object():
    store = FakeStore(
        champions=[champion(54, 0.50, 0.52, 0.55)],
        samples=sample_rows(54, low=151),
    )
    body = build_counters_response(
        store, role="TOP", band="LOW", enemy_champion_id=126
    )
    assert body["counters"][0]["matchup_sample"] == {
        "low": 151,
        "mid": 0,
        "high": 0,
    }


def test_explicit_provisional_reveal_returns_raw_bands_and_the_pair_gap():
    store = FakeStore(
        champions=[champion(54, 0.50, 0.52, 0.55)],
        raw_samples=[
            RawMatchupSampleRow(54, "euw1", "LOW", 60, 33),
            RawMatchupSampleRow(54, "kr", "LOW", 40, 20),
            RawMatchupSampleRow(54, "euw1", "MID", 30, 18),
            RawMatchupSampleRow(54, "kr", "MID", 20, 8),
            RawMatchupSampleRow(54, "euw1", "HIGH", 12, 8),
            RawMatchupSampleRow(54, "kr", "HIGH", 8, 4),
        ],
    )

    body = build_provisional_matchup_response(
        store, role="TOP", champion_id=54, enemy_champion_id=126
    )

    assert body["available"] is True
    assert body["bands"]["low"] == {
        "wins": 53,
        "games": 100,
        "win_rate": 0.53,
        "floor": 150,
    }
    assert body["bands"]["mid"]["floor"] == 75
    assert body["bands"]["high"]["win_rate"] == 0.6
    assert body["gap"] == 0.07


# ------------------------------------------- clustered builds (4.1) --
def purchases_for(prefix, count, win_count, items):
    from lol_intel.counters.builds import PurchaseRow

    rows = []
    for index in range(count):
        for item_id, minute in items:
            rows.append(
                PurchaseRow(
                    match_id=f"{prefix}{index}",
                    win=index < win_count,
                    item_id=item_id,
                    ts_ms=int(minute * 60_000),
                )
            )
    return rows


def request_builds(store, **kwargs):
    return build_item_timeline_response(
        store, role="TOP", champion_id=122, enemy_champion_id=14, **kwargs
    )


def test_the_response_groups_the_matchup_into_builds():
    store = FakeStore(
        pair_games=35,
        purchases=(
            purchases_for("t", 13, 7, [(1055, 0.2), (3078, 11.0)])
            + purchases_for("s", 14, 7, [(1055, 0.2), (6631, 10.8)])
        ),
    )
    body = request_builds(store)
    assert body["band"] == "HIGH"
    assert body["games_with_items"] == 27
    assert [build["core"][0] for build in body["builds"]] == [6631, 3078]
    assert body["builds_differ_significantly"] is False


def test_both_game_counts_are_reported_because_rates_rest_on_one_of_them():
    # pair_games counts the matchup; games_with_items counts the games whose
    # timeline has actually been fetched, and every rate here divides by that.
    store = FakeStore(
        pair_games=35, purchases=purchases_for("g", 30, 15, [(3078, 11.0)])
    )
    body = request_builds(store)
    assert (body["pair_games"], body["games_with_items"]) == (35, 30)


def test_a_matchup_under_the_floor_keeps_a_repeating_route_without_outcome_claims():
    store = FakeStore(
        pair_games=20, purchases=purchases_for("g", 20, 10, [(3078, 11.0)])
    )
    body = request_builds(store)
    assert body["games_with_items"] == 20
    assert [build["core"] for build in body["builds"]] == [[3078]]
    assert body["boots"] == []
    assert body["names"]["3078"] == "Trinity Force"
    # The response cannot flag a small-sample route as preferred.
    assert body["builds_differ_significantly"] is False
    assert body["minimum_sample"] == 25


def test_no_served_patch_asks_the_store_for_nothing():
    body = request_builds(FakeStore(patch=None))
    assert body["patch"] is None
    assert body["builds"] == []


# --------------------------------------------------------------- tier list --
def champ_row(champion_id, wins, n, *, poolable=True):
    return ChampionPatchBandRow(
        champion_id=champion_id,
        source="MAJOR" if poolable is True else "EUW",
        poolable=poolable,
        n=n,
        wins=wins,
        win_rate=wins / n,
        ci95=0.02,
    )


def test_tier_list_has_no_served_patch_asks_the_store_for_nothing():
    body = build_tier_list_response(FakeStore(patch=None), role="TOP", band="HIGH")
    assert body == {
        "patch": None,
        "previous_patch": None,
        "role": "TOP",
        "band": "HIGH",
        "region": "ALL",
        "minimum_sample": 150,
        "champions": [],
    }


def test_tier_list_passes_the_requested_region_to_both_patch_reads():
    store = FakeStore(
        patch="16.19",
        previous_patch="16.18",
        band_rows_by_patch={"16.19": [champ_row(122, 100, 200)]},
    )
    body = build_tier_list_response(store, role="TOP", band="HIGH", region="KR")
    assert body["region"] == "KR"
    assert store.last_region == "KR"


def test_tier_list_reads_both_patches_and_diffs_them():
    store = FakeStore(
        patch="16.19",
        previous_patch="16.18",
        band_rows_by_patch={
            "16.19": [champ_row(122, 260, 500), champ_row(14, 240, 500)],
            "16.18": [champ_row(122, 220, 500)],
        },
    )
    body = build_tier_list_response(store, role="TOP", band="HIGH")
    assert (body["patch"], body["previous_patch"]) == ("16.19", "16.18")
    by_champ = {entry["champion_id"]: entry for entry in body["champions"]}
    assert by_champ[122]["previous"]["win_rate"] == 0.44
    # 14 has no row on 16.18 in this fixture: no delta, not an error.
    assert by_champ[14]["previous"] is None


def test_tier_list_with_no_mature_previous_patch_still_serves_the_current_one():
    store = FakeStore(
        patch="16.19", previous_patch=None,
        band_rows_by_patch={"16.19": [champ_row(122, 260, 500)]},
    )
    body = build_tier_list_response(store, role="TOP", band="HIGH")
    assert body["previous_patch"] is None
    assert body["champions"][0]["previous"] is None


def test_tier_list_passes_through_the_requested_role_and_band():
    body = build_tier_list_response(FakeStore(patch="16.19"), role="MIDDLE", band="LOW")
    assert (body["role"], body["band"]) == ("MIDDLE", "LOW")


def test_tier_list_passes_all_ranks_to_both_patch_reads():
    store = FakeStore(
        patch="16.19",
        previous_patch="16.18",
        band_rows_by_patch={"16.19": [champ_row(122, 780, 1500)]},
    )
    body = build_tier_list_response(store, role="TOP", band="ALL", region="SEA")

    assert body["band"] == "ALL"
    assert body["region"] == "SEA"
    assert store.last_region == "SEA"


# ------------------------------------------ champion builds, high elo (4.3) --
def champion_purchases_for(prefix, count, win_count, items):
    from lol_intel.counters.builds import PurchaseRow

    rows = []
    for index in range(count):
        for item_id, minute in items:
            rows.append(
                PurchaseRow(
                    match_id=f"{prefix}{index}",
                    win=index < win_count,
                    item_id=item_id,
                    ts_ms=int(minute * 60_000),
                )
            )
    return rows


def champion_rune_row(match_id, keystone=8112, primary=8100, sub=8200):
    from lol_intel.counters.models import RuneRow

    return RuneRow(
        match_id=match_id, keystone_id=keystone, primary_style=primary,
        sub_style=sub, rune_ids=(keystone, 8126, 8139, 8106, 8234, 8236),
    )


def request_champion_builds(store, **kwargs):
    return build_champion_builds_response(
        store, role="TOP", champion_id=122, **kwargs
    )


def test_champion_builds_has_no_served_patch_asks_the_store_for_nothing():
    body = request_champion_builds(FakeStore(patch=None))
    assert body["patch"] is None
    assert body["builds"] == []
    assert body["band"] == "HIGH"


def test_champion_builds_reads_across_the_whole_champion_not_one_pair():
    rows = champion_purchases_for("g", 30, 15, [(3078, 11.0)])
    runes = [champion_rune_row(f"g{i}") for i in range(30)]
    store = FakeStore(
        champion_games=35, champion_purchases=rows, champion_runes=runes,
    )
    body = request_champion_builds(store)
    assert (body["champion_games"], body["games_with_items"]) == (35, 30)
    assert body["builds"][0]["core"] == [3078]
    assert body["builds"][0]["runes"]["keystone_id"] == 8112
    assert body["rune_names"]["8112"] == "Electrocute"


def test_champion_builds_below_floor_still_reports_the_route():
    # Mirrors build_item_timeline_response's own floor behaviour: a route
    # below the High floor is still shown, only the "differs significantly"
    # framing is withheld.
    rows = champion_purchases_for("g", 20, 10, [(3078, 11.0)])
    store = FakeStore(champion_games=20, champion_purchases=rows)
    body = request_champion_builds(store)
    assert body["games_with_items"] == 20
    assert body["builds"][0]["core"] == [3078]
    assert body["builds_differ_significantly"] is False
    assert body["minimum_sample"] == 25


def test_summoner_spells_list_the_common_pairs_and_hide_thin_ones():
    from lol_intel.counters.serve import _summoner_options

    rows = [(4, 14, 600, 330), (4, 12, 300, 150), (4, 7, 90, 40), (4, 3, 24, 20)]
    options = _summoner_options(rows)

    assert [o["spells"] for o in options] == [[4, 14], [4, 12], [4, 7]]
    assert options[0]["share"] == round(600 / 1014, 3)
    assert options[0]["win_rate"] == 0.55
    assert _summoner_options([(4, 14, 24, 12)]) == []
