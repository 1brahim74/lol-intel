from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from lol_intel.viewer.rank import InMemoryRankStore, RankSnapshot, hash_token, lp_changes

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


def test_promotion_or_demotion_gets_no_value():
    snaps = [snap(0, 90, 10, 10), snap(60, 12, 11, 10, division="III")]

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
