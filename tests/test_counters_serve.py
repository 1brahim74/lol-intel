from __future__ import annotations

import math

from lol_intel.counters.models import (
    AgreementCounts,
    BandRow,
    ChampionRow,
    MatchupRow,
    MatchupSampleRow,
    SourceBands,
)
from lol_intel.counters.serve import (
    _gap_lower_bound,
    build_counters_response,
    build_item_timeline_response,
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
        pair_ready=(),
        timeline=(),
        pair_games=0,
        build=None,
        purchases=(),
        agreement=AgreementCounts(16, 15),
    ):
        self.patch = patch
        self.champions = list(champions)
        self.matchups = list(matchups)
        self.samples = list(samples)
        self.pair_ready = list(pair_ready)
        self.timeline = list(timeline)
        self.pair_games = pair_games
        self.build = build
        self.purchases = list(purchases)
        self.agreement = agreement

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

    def pair_ready_opponent_ids(self, patch, role):
        return self.pair_ready

    def item_timeline_rows(self, patch, role, champion_id, opponent_id):
        return self.timeline

    def pair_band_games(self, patch, role, champion_id, opponent_id, band):
        return self.pair_games

    def best_high_build(self, patch, role, champion_id, opponent_id):
        return self.build

    def build_purchases(self, match_id, participant_id):
        return self.purchases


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


def test_a_pair_missing_one_band_is_suppressed_not_zero_filled():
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
    assert response["suppressed_matchups"] == 1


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


# ------------------------------------------ item purchase timeline (4.1) --
def timeline_row(item_id, games, median_minute, *, p25=None, p75=None):
    """An ItemTimelineRow in minutes, because that is how the test reads."""
    from lol_intel.counters.models import ItemTimelineRow

    return ItemTimelineRow(
        item_id=item_id,
        games=games,
        median_ms=int(median_minute * 60_000),
        p25_ms=int((p25 if p25 is not None else median_minute) * 60_000),
        p75_ms=int((p75 if p75 is not None else median_minute) * 60_000),
    )


def request_timeline(store, **kwargs):
    return build_item_timeline_response(
        store, role="TOP", champion_id=54, enemy_champion_id=126, **kwargs
    )


def test_the_timeline_is_ordered_by_timing_and_carries_its_samples():
    store = FakeStore(
        pair_games=48,
        timeline=[
            timeline_row(3078, 24, 19.4, p25=16.8, p75=22.1),
            timeline_row(1055, 44, 1.4, p25=1.2, p75=2.0),
        ],
    )
    body = request_timeline(store)
    assert [step["item_id"] for step in body["steps"]] == [1055, 3078]
    first = body["steps"][0]
    assert first["median_minute"] == 1.4
    assert (first["p25_minute"], first["p75_minute"]) == (1.2, 2.0)
    # Sample size travels with every statistic (master plan section 7).
    assert first["games"] == 44
    assert first["pick_rate"] == 0.917
    assert body["band"] == "HIGH"
    assert body["pair_games"] == 48


def test_a_pair_under_highs_floor_gets_no_build_path():
    # 24 games is under High's floor of 25. The floor that governs the win rates
    # governs this too; the body still reports how short it is.
    store = FakeStore(pair_games=24, timeline=[timeline_row(1055, 20, 1.4)])
    body = request_timeline(store)
    assert body["steps"] == []
    assert body["pair_games"] == 24
    assert body["minimum_sample"] == 25


def test_an_unplayed_pair_is_an_empty_answer_not_an_error():
    body = request_timeline(FakeStore(pair_games=0, timeline=[]))
    assert body["pair_games"] == 0
    assert body["steps"] == []


def test_rare_purchases_are_not_a_build_path():
    store = FakeStore(
        pair_games=100,
        timeline=[
            timeline_row(1055, 90, 1.4),   # 90% -> kept
            timeline_row(2055, 14, 5.0),   # 14% -> under the share threshold
            timeline_row(3006, 4, 8.0),    # 4 games -> under the games floor
        ],
    )
    assert [step["item_id"] for step in request_timeline(store)["steps"]] == [1055]


def test_no_served_patch_is_an_empty_body_rather_than_a_guess():
    body = request_timeline(FakeStore(patch=None, pair_games=48))
    assert body["patch"] is None
    assert body["steps"] == []


def test_every_step_carries_its_item_classification():
    # 1055 Doran's Blade is a finished item a lane opens with; 1036 Long Sword is
    # a component; 2003 is a potion. The page groups on exactly this.
    store = FakeStore(
        pair_games=100,
        timeline=[
            timeline_row(1055, 80, 0.2),
            timeline_row(1036, 83, 5.4),
            timeline_row(2003, 88, 0.2),
            timeline_row(3047, 31, 10.8),
        ],
    )
    kinds = {
        step["item_id"]: step["kind"] for step in request_timeline(store)["steps"]
    }
    assert kinds[1055] == "completed"
    assert kinds[1036] == "component"
    assert kinds[2003] == "consumable"
    # Tier-2 boots upgrade further in this patch, so they carry an `into` and
    # would be filed as components by a naive rule -- which would drop the boots
    # step out of every build path.
    assert kinds[3047] == "boots"


def test_a_completed_item_carries_the_components_it_was_built_from():
    store = FakeStore(pair_games=100, timeline=[timeline_row(3142, 31, 11.1)])
    step = request_timeline(store)["steps"][0]
    # Youmuu's Ghostblade: Serrated Dirk + Rectrix + Long Sword.
    assert step["recipe"] == [3134, 6690, 1036]


def test_an_item_the_classification_has_never_seen_is_not_an_error():
    # A new patch can add an item before anyone regenerates item_meta.json. One
    # unlabelled step beats a 500.
    store = FakeStore(pair_games=100, timeline=[timeline_row(999999, 50, 7.0)])
    step = request_timeline(store)["steps"][0]
    assert step["kind"] == "other"
    assert step["recipe"] == []


# ---------------------------------- one real build, not a blended average --
def exemplar(tier="GRANDMASTER", *, win=True):
    from datetime import datetime, timezone

    from lol_intel.counters.models import BuildExemplar

    return BuildExemplar(
        match_id="EUW1_1",
        participant_id=1,
        tier=tier,
        platform="euw1",
        win=win,
        game_duration_s=1834,
        game_start=datetime(2026, 9, 17, 12, 0, tzinfo=timezone.utc),
    )


def purchase(item_id, minute):
    from lol_intel.counters.models import BuildPurchase

    return BuildPurchase(item_id=item_id, ts_ms=int(minute * 60_000))


def test_the_response_carries_one_real_build_in_purchase_order():
    # The point of the exemplar: an average interleaved Youmuu's and
    # Stridebreaker components, two builds that never occurred in one game.
    store = FakeStore(
        pair_games=35,
        build=exemplar("GRANDMASTER"),
        purchases=[
            purchase(1055, 0.2),
            purchase(1036, 5.4),
            purchase(3134, 9.1),
            purchase(3142, 11.1),
        ],
    )
    build = request_timeline(store)["build"]
    assert build["tier"] == "GRANDMASTER"
    assert build["win"] is True
    assert [p["item_id"] for p in build["purchases"]] == [1055, 1036, 3134, 3142]
    assert [p["minute"] for p in build["purchases"]] == [0.2, 5.4, 9.1, 11.1]
    # Each purchase is labelled, so the page can group parts under their item.
    kinds = {p["item_id"]: p["kind"] for p in build["purchases"]}
    assert kinds[3142] == "completed" and kinds[3134] == "component"


def test_the_build_never_carries_the_player_behind_it():
    # The page shows a build, not a person.
    store = FakeStore(
        pair_games=35, build=exemplar(), purchases=[purchase(1055, 0.2)]
    )
    build = request_timeline(store)["build"]
    assert set(build) == {
        "tier",
        "platform",
        "win",
        "game_duration_s",
        "purchases",
    }


def test_an_unknown_tier_is_reported_rather_than_hiding_the_build():
    # About half of High rows belong to players we never seeded. "Master+ and no
    # finer" is an honest answer; dropping the game is not.
    store = FakeStore(
        pair_games=35, build=exemplar(None), purchases=[purchase(1055, 0.2)]
    )
    assert request_timeline(store)["build"]["tier"] is None


def test_a_pair_with_no_games_has_no_build():
    assert request_timeline(FakeStore(pair_games=0))["build"] is None


def test_a_pair_below_the_floor_still_shows_one_real_build():
    # The floor keeps a RATE off a thin sample. One game is an instance, not a
    # rate, and for a rare matchup it is the most useful thing available -- so
    # `steps` stays withheld while `build` is served.
    store = FakeStore(
        pair_games=7, build=exemplar("CHALLENGER"), purchases=[purchase(1055, 0.2)]
    )
    body = request_timeline(store)
    assert body["steps"] == []
    assert body["build"]["tier"] == "CHALLENGER"
