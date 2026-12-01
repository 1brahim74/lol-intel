from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from lol_intel.viewer.rank import (
    ladder_score,
    rank_history,
    InMemoryRankStore,
    RankSnapshot,
    hash_token,
    lp_changes,
    rank_events,
)

T0 = datetime(2026, 10, 1, 12, 0, tzinfo=timezone.utc)


def snap(minutes, lp, wins, losses, tier="GOLD", division="IV", queue="solo"):
    return RankSnapshot(queue, T0 + timedelta(minutes=minutes), tier, division, lp, wins, losses)


def game(match_id, start_minute, win, queue_id=420, duration=1800):
    return SimpleNamespace(
        match_id=match_id,
        queue_id=queue_id,
        win=win,
        game_start=T0 + timedelta(minutes=start_minute),
        game_duration_s=duration,
    )


def test_one_game_between_snapshots_gets_the_lp_difference():
    snaps = [snap(0, 40, 10, 10), snap(60, 59, 11, 10)]

    assert lp_changes([game("g", 10, True)], snaps) == {"g": 19}


def test_a_loss_is_a_negative_change():
    snaps = [snap(0, 40, 10, 10), snap(60, 21, 10, 11)]

    assert lp_changes([game("g", 10, False)], snaps) == {"g": -19}


def test_several_games_in_the_gap_get_no_value():
    snaps = [snap(0, 40, 10, 10), snap(120, 70, 12, 10)]
    games = [game("a", 10, True), game("b", 50, True)]

    assert lp_changes(games, snaps) == {}


def test_a_division_change_inside_a_tier_is_a_plain_lp_difference():
    up = [snap(0, 90, 10, 10), snap(60, 12, 11, 10, division="III")]
    down = [snap(0, 6, 10, 10, division="III"), snap(60, 85, 10, 11)]

    assert lp_changes([game("g", 10, True)], up) == {"g": 22}
    assert lp_changes([game("g", 10, False)], down) == {"g": -21}


def test_a_tier_change_is_an_event_not_a_number():
    up = [snap(0, 95, 10, 10, division="I"), snap(60, 1, 11, 10, tier="PLATINUM")]
    down = [snap(0, 4, 10, 10, tier="PLATINUM"), snap(60, 75, 10, 11, division="I")]

    assert lp_changes([game("g", 10, True)], up) == {}
    assert rank_events([game("g", 10, True)], up) == {"g": "promoted"}
    assert rank_events([game("g", 10, False)], down) == {"g": "demoted"}


def test_master_to_grandmaster_is_still_an_lp_difference():
    snaps = [snap(0, 480, 10, 10, tier="MASTER", division="I"),
             snap(60, 502, 11, 10, tier="GRANDMASTER", division="I")]

    assert lp_changes([game("g", 10, True)], snaps) == {"g": 22}


def test_back_to_back_games_each_get_their_own_change():
    # Snapshots are stored only on change: one before the session, one after
    # each game. The second game starts before the first game's snapshot.
    snaps = [snap(0, 40, 10, 10), snap(42, 59, 11, 10), snap(77, 38, 11, 11)]
    games = [game("a", 5, True, duration=1800), game("b", 37, False, duration=1800)]

    assert lp_changes(games, snaps) == {"a": 19, "b": -21}


def test_a_remake_neither_takes_nor_blocks_a_change():
    snaps = [snap(0, 40, 10, 10), snap(70, 59, 11, 10)]
    games = [game("remake", 2, False, duration=200), game("g", 10, True)]

    assert lp_changes(games, snaps) == {"g": 19}


def test_a_result_that_disagrees_with_the_game_gets_no_value():
    snaps = [snap(0, 40, 10, 10), snap(60, 21, 10, 11)]

    assert lp_changes([game("g", 10, True)], snaps) == {}


def test_a_game_with_no_snapshot_on_one_side_gets_no_value():
    assert lp_changes([game("g", 10, True)], [snap(60, 59, 11, 10)]) == {}
    assert lp_changes([game("g", 10, True)], [snap(0, 40, 10, 10)]) == {}


def test_snapshot_taken_mid_game_does_not_count():
    snaps = [snap(0, 40, 10, 10), snap(20, 40, 10, 10), snap(60, 59, 11, 10)]

    assert lp_changes([game("g", 10, True)], snaps) == {"g": 19}


def test_result_must_agree_with_the_win_count():
    snaps = [snap(0, 40, 10, 10), snap(60, 59, 11, 10)]

    assert lp_changes([game("g", 10, False)], snaps) == {}


def test_only_ranked_queues_are_matched_to_their_own_ladder():
    snaps = [snap(0, 40, 10, 10), snap(60, 59, 11, 10)]

    assert lp_changes([game("aram", 10, True, queue_id=450)], snaps) == {}
    assert lp_changes([game("flex", 10, True, queue_id=440)], snaps) == {}


def test_unchanged_rank_is_not_saved_twice_and_stopping_forgets_everything():
    store = InMemoryRankStore()
    store.start_tracking("p", hash_token("t"))
    store.save_if_changed("p", snap(0, 40, 10, 10))
    store.save_if_changed("p", snap(5, 40, 10, 10))
    store.save_if_changed("p", snap(10, 59, 11, 10))

    assert len(store.snapshots("p")) == 2

    assert not store.stop_tracking("p", hash_token("wrong"))
    assert store.is_tracking("p")
    assert store.stop_tracking("p", hash_token("t"))

    assert not store.is_tracking("p")
    assert store.snapshots("p") == []


def test_the_ladder_score_is_one_line_through_divisions_and_tiers():
    assert ladder_score(snap(0, 0, 0, 0, tier="IRON", division="IV")) == 0
    assert ladder_score(snap(0, 99, 0, 0, tier="GOLD", division="IV")) == 3 * 400 + 99
    assert ladder_score(snap(0, 18, 0, 0, tier="GOLD", division="III")) == 3 * 400 + 118
    # Master and Challenger share the apex ladder: only LP matters there.
    assert ladder_score(snap(0, 250, 0, 0, tier="MASTER", division="I")) == 7 * 400 + 250
    assert ladder_score(snap(0, 900, 0, 0, tier="CHALLENGER", division="I")) == 7 * 400 + 900


def test_rank_history_is_solo_only_oldest_first_and_drops_unreadable_rows():
    rows = [
        snap(30, 40, 11, 10),
        snap(0, 20, 10, 10),
        snap(10, 5, 3, 3, queue="flex"),
        snap(20, 60, 11, 10, division="??"),
    ]

    points = rank_history(rows)

    assert [p["lp"] for p in points] == [20, 40]
    assert points[0]["captured_at"] < points[1]["captured_at"]
    assert points[0]["division"] == "IV" and points[0]["score"] == 3 * 400 + 20
