"""Offline tests for viewer history statistics."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from lol_intel.viewer.history import ViewerMatchRow
from lol_intel.viewer.stats import (
    by_champion,
    by_hour,
    by_role,
    build_history,
    tilt_curve,
    win_rate,
)

UTC = timezone.utc
START = datetime(2026, 9, 14, 0, 0, tzinfo=UTC)


def row(
    number: int,
    *,
    start: datetime | None = None,
    match_id: str | None = None,
    puuid: str = "player-1",
    champion_id: int = 1,
    role: str | None = "TOP",
    win: bool = False,
) -> ViewerMatchRow:
    return ViewerMatchRow(
        match_id=match_id or f"match-{number}",
        puuid=puuid,
        platform="EUW1",
        champion_id=champion_id,
        role=role,  # type: ignore[arg-type]
        win=win,
        game_start=start or (START + timedelta(minutes=number)),
        game_duration_s=1800,
    )


def test_session_boundaries_on_both_sides_of_45_minutes():
    rows = [
        row(1, start=START, win=True),
        row(2, start=START + timedelta(minutes=44, seconds=59), win=False),
        row(3, start=START + timedelta(minutes=89, seconds=59), win=True),
        row(4, start=START + timedelta(minutes=135), win=False),
    ]

    assert tilt_curve(rows) == [
        {"game_index": 1, "games": 3, "wins": 2, "win_rate": 0.667},
        {"game_index": 2, "games": 1, "wins": 0, "win_rate": 0.0},
    ]


def test_three_games_44_minutes_apart_stay_in_one_session():
    rows = [
        row(1, start=START),
        row(2, start=START + timedelta(minutes=44)),
        row(3, start=START + timedelta(minutes=88)),
    ]

    assert tilt_curve(rows) == [
        {"game_index": 1, "games": 1, "wins": 0, "win_rate": 0.0},
        {"game_index": 2, "games": 1, "wins": 0, "win_rate": 0.0},
        {"game_index": 3, "games": 1, "wins": 0, "win_rate": 0.0},
    ]


def test_unsorted_rows_and_equal_starts_are_deterministic():
    rows = [
        row(1, start=START, match_id="match-b", win=True),
        row(2, start=START, match_id="match-a", win=False),
        row(3, start=START + timedelta(minutes=1), win=True),
    ]

    expected = [
        {"game_index": 1, "games": 1, "wins": 0, "win_rate": 0.0},
        {"game_index": 2, "games": 1, "wins": 1, "win_rate": 1.0},
        {"game_index": 3, "games": 1, "wins": 1, "win_rate": 1.0},
    ]
    assert tilt_curve(rows) == expected
    assert tilt_curve(list(reversed(rows))) == expected


def test_tilt_aggregates_the_same_game_index_across_sessions():
    rows = [
        row(1, start=START, win=True),
        row(2, start=START + timedelta(minutes=10), win=False),
        row(3, start=START + timedelta(minutes=60), win=True),
        row(4, start=START + timedelta(minutes=70), win=True),
    ]

    assert tilt_curve(rows) == [
        {"game_index": 1, "games": 2, "wins": 2, "win_rate": 1.0},
        {"game_index": 2, "games": 2, "wins": 1, "win_rate": 0.5},
    ]


@pytest.mark.parametrize(
    ("wins", "games", "expected"),
    [
        (1, 16, 0.063),
        (2, 3, 0.667),
        (1, 3, 0.333),
        (0, 5, 0.0),
        (5, 5, 1.0),
    ],
)
def test_win_rate_uses_half_up_rounding(wins, games, expected):
    assert win_rate(wins, games) == expected


def test_win_rate_rejects_empty_sample():
    with pytest.raises(ValueError):
        win_rate(0, 0)


def test_split_ordering_and_unknown_roles():
    rows = [
        row(1, champion_id=2, role=None, win=True),
        row(2, champion_id=2, role="", win=False),
        row(3, champion_id=2, role="MIDDLE", win=True),
        row(4, champion_id=1, role="TOP", win=True),
        row(5, champion_id=1, role="TOP", win=False),
        row(6, champion_id=3, role="MIDDLE", win=True),
        row(7, champion_id=3, role="JUNGLE", win=False),
    ]

    assert by_champion(rows) == [
        {"champion_id": 2, "games": 3, "wins": 2, "win_rate": 0.667},
        {"champion_id": 1, "games": 2, "wins": 1, "win_rate": 0.5},
        {"champion_id": 3, "games": 2, "wins": 1, "win_rate": 0.5},
    ]
    assert by_role(rows) == [
        {"role": "MIDDLE", "games": 2, "wins": 2, "win_rate": 1.0},
        {"role": "TOP", "games": 2, "wins": 1, "win_rate": 0.5},
        {"role": "UNKNOWN", "games": 2, "wins": 1, "win_rate": 0.5},
        {"role": "JUNGLE", "games": 1, "wins": 0, "win_rate": 0.0},
    ]


def test_by_hour_is_ascending_and_applies_offsets():
    rows = [
        row(1, start=START.replace(hour=23, minute=40)),
        row(2, start=START.replace(hour=0, minute=30)),
        row(3, start=START.replace(hour=5, minute=0)),
    ]

    assert by_hour(rows, 330)[0]["hour"] == 5
    assert [bucket["hour"] for bucket in by_hour(rows, 0)] == [0, 5, 23]
    assert by_hour([rows[0]], 840)[0]["hour"] == 13
    assert by_hour([rows[2]], -720)[0]["hour"] == 17
    with pytest.raises(ValueError):
        by_hour(rows, -721)
    with pytest.raises(ValueError):
        by_hour(rows, 841)


def test_no_statistic_contains_an_empty_bucket():
    rows = [row(1, champion_id=7, role="TOP", start=START)]
    lists = [
        tilt_curve(rows),
        by_champion(rows),
        by_role(rows),
        by_hour(rows, 0),
    ]
    assert all(bucket["games"] > 0 for values in lists for bucket in values)


def test_build_history_empty_shape_and_validates_offset():
    generated_at = datetime(2026, 9, 14, 3, 10, tzinfo=UTC)
    result = build_history(
        "player-1",
        "europe",
        [],
        tz_offset_minutes=0,
        generated_at=generated_at,
    )

    assert result == {
        "puuid": "player-1",
        "route": "europe",
        "generated_at": "2026-09-14T03:10:00Z",
        "game_count": 0,
        "mode": "all",
        "mode_counts": {
            "all": 0, "ranked_solo": 0, "ranked_flex": 0, "normal": 0,
            "aram": 0, "arena": 0, "other": 0,
        },
        "no_ranked_games": True,
        "other_queue_games": False,
        "tilt_curve": [],
        "by_champion": [],
        "by_role": [],
        "by_hour": [],
        "recent_matches": [],
    }
    with pytest.raises(ValueError):
        build_history(
            "player-1",
            "europe",
            [],
            tz_offset_minutes=841,
            generated_at=generated_at,
        )


def test_build_history_rows_shape_format_and_puuid_validation():
    rows = [row(1, win=True), row(2, champion_id=2, role="MIDDLE")]
    generated_at = datetime(
        2026, 9, 14, 5, 10, 0, 999999, tzinfo=timezone(timedelta(hours=2))
    )
    result = build_history(
        "player-1",
        "asia",
        rows,
        tz_offset_minutes=0,
        generated_at=generated_at,
    )

    assert set(result) == {
        "puuid",
        "route",
        "generated_at",
        "game_count",
        "mode",
        "mode_counts",
        "no_ranked_games",
        "other_queue_games",
        "tilt_curve",
        "by_champion",
        "by_role",
        "by_hour",
        "recent_matches",
    }
    assert result["game_count"] == 2
    assert result["no_ranked_games"] is False
    assert result["other_queue_games"] is False
    assert result["generated_at"] == "2026-09-14T03:10:00Z"
    with pytest.raises(ValueError):
        build_history(
            "player-1",
            "asia",
            [row(3, puuid="another-player")],
            tz_offset_minutes=0,
            generated_at=generated_at,
        )


def test_build_history_rejects_naive_generated_at():
    with pytest.raises(ValueError):
        build_history(
            "player-1",
            "europe",
            [],
            tz_offset_minutes=0,
            generated_at=datetime(2026, 9, 14, 3, 10),
        )


def _mode_rows():
    from dataclasses import replace

    base = row(1, win=True)
    return [
        replace(base, match_id="r-1", queue_id=420, win=True),
        replace(base, match_id="r-2", queue_id=420, win=False),
        replace(base, match_id="f-1", queue_id=440, win=True),
        replace(base, match_id="a-1", queue_id=450, win=True, role="UNKNOWN"),
        replace(base, match_id="a-2", queue_id=450, win=False, role="UNKNOWN"),
        replace(base, match_id="a-3", queue_id=450, win=False, role="UNKNOWN"),
        replace(base, match_id="x-1", queue_id=1700, win=True, role="UNKNOWN"),
        replace(base, match_id="n-1", queue_id=400, win=True),
        replace(base, match_id="o-1", queue_id=900, win=False, role="UNKNOWN"),
    ]


def test_mode_counts_describe_the_full_history_whatever_the_filter():
    generated_at = datetime(2026, 9, 14, 3, 10, tzinfo=UTC)
    counts = {
        "all": 9, "ranked_solo": 2, "ranked_flex": 1, "normal": 1,
        "aram": 3, "arena": 1, "other": 1,
    }

    for mode in ("all", "aram", "arena", "ranked_flex"):
        result = build_history(
            "player-1", "europe", _mode_rows(),
            tz_offset_minutes=0, generated_at=generated_at, mode=mode,
        )
        assert result["mode_counts"] == counts
        assert result["mode"] == mode


def test_a_mode_filter_narrows_every_statistic_and_the_recent_matches():
    generated_at = datetime(2026, 9, 14, 3, 10, tzinfo=UTC)

    aram = build_history(
        "player-1", "europe", _mode_rows(),
        tz_offset_minutes=0, generated_at=generated_at, mode="aram",
    )

    assert aram["game_count"] == 3
    assert {match["mode"] for match in aram["recent_matches"]} == {"aram"}
    assert {match["queue_id"] for match in aram["recent_matches"]} == {450}
    assert sum(bucket["games"] for bucket in aram["by_role"]) == 3
    assert sum(bucket["wins"] for bucket in aram["by_role"]) == 1
    assert aram["no_ranked_games"] is False


def test_an_empty_mode_is_an_empty_filter_not_an_empty_account():
    generated_at = datetime(2026, 9, 14, 3, 10, tzinfo=UTC)

    ranked_only = [r for r in _mode_rows() if r.queue_id == 420]
    empty_mode = build_history(
        "player-1", "europe", ranked_only,
        tz_offset_minutes=0, generated_at=generated_at, mode="arena",
    )

    assert empty_mode["game_count"] == 0
    assert empty_mode["recent_matches"] == []
    assert empty_mode["no_ranked_games"] is False


def test_rows_without_a_queue_count_as_ranked_solo_and_unknown_modes_are_rejected():
    from types import SimpleNamespace

    generated_at = datetime(2026, 9, 14, 3, 10, tzinfo=UTC)
    legacy = [r for r in [row(1, win=True)]]
    legacy_row = SimpleNamespace(**{k: getattr(legacy[0], k) for k in legacy[0].__dataclass_fields__ if k != "queue_id"})

    result = build_history(
        "player-1", "europe", [legacy_row],
        tz_offset_minutes=0, generated_at=generated_at, mode="ranked_solo",
    )
    assert result["game_count"] == 1
    assert result["recent_matches"][0]["mode"] == "ranked_solo"

    with pytest.raises(ValueError):
        build_history(
            "player-1", "europe", [], tz_offset_minutes=0,
            generated_at=generated_at, mode="quickplay",
        )


def test_a_100_game_lookup_lists_every_game_newest_first():
    rows = [row(number) for number in range(100)]

    result = build_history(
        "player-1", "europe", rows, tz_offset_minutes=0, generated_at=START + timedelta(days=1)
    )

    listed = [match["match_id"] for match in result["recent_matches"]]
    assert len(listed) == 100
    assert listed[0] == "match-99" and listed[-1] == "match-0"
