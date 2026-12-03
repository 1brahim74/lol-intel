import json
from pathlib import Path

import pytest

from lol_intel.crawler.timeline import LANING_CAP_S, LaneKill, parse_timeline

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.mark.parametrize(
    ("filename", "role", "expected_end"),
    [
        ("timeline_LOW_EUW1_7963243107.json", "TOP", 652),
        ("timeline_MID_EUW1_7969134794.json", "TOP", 608),
        ("timeline_HIGH_EUW1_7969390917.json", "TOP", LANING_CAP_S),
    ],
)
def test_all_fixtures_parse_and_compute_laning_end(filename, role, expected_end):
    timeline = json.loads((FIXTURES / filename).read_text())
    rows = parse_timeline(timeline, {1: role, 2: "MIDDLE", 3: "TOP", 4: "MIDDLE"})

    assert rows.item_events
    assert rows.laning_end_s[1] == expected_end
    assert all(row.participant_id > 0 for row in rows.item_events)


def test_ghost_purchases_and_item_undo_are_filtered_or_resolved():
    timeline = json.loads(
        (FIXTURES / "timeline_LOW_EUW1_7963243107.json").read_text()
    )
    rows = parse_timeline(timeline, {1: "TOP", 2: "MIDDLE", 3: "TOP", 4: "MIDDLE"})

    assert all(row.participant_id != 0 for row in rows.item_events)
    assert len(rows.item_events) < sum(
        event.get("type") == "ITEM_PURCHASED"
        for frame in timeline["info"]["frames"]
        for event in frame["events"]
        if event.get("participantId") in {1, 2, 3, 4}
    )


def test_match_id_is_set_even_when_no_items_exist():
    """The store must not derive match_id from item_events[0].

    Laner ids that match nothing in a particular timeline are rare but valid,
    and lane-end values still need a canonical match id.
    """
    timeline = json.loads(
        (FIXTURES / "timeline_LOW_EUW1_7963243107.json").read_text()
    )
    # No real participant has these ids, so no item row survives the
    # laner-membership filter -- but laning_end_s still gets computed.
    rows = parse_timeline(timeline, {97: "TOP", 98: "MIDDLE"})

    assert rows.item_events == ()
    assert rows.match_id  # present regardless
    assert rows.laning_end_s  # still computed for the (unmatched) laners


class TestMatchIdIsTheCanonicalId:
    """Regression: every Corpus B row was written with a match_id that joined
    to nothing.

    `info.gameId` is a bare number (7963243107); `metadata.matchId` is the
    canonical platform-prefixed id ("EUW1_7963243107") that crawl_queue, match
    and lane_matchup all key on. The original precedence was
    `info.gameId or metadata.matchId`, and gameId is always truthy, so the bare
    number always won. Result on live data: 4,784 timeline_frame rows, 9,210
    lane_event rows and 3,387 item_event rows all orphaned, and
    UPDATE_LANING_END matching zero rows so laning_end_s stayed NULL.

    Nothing errored. Every write succeeded -- against a key nothing else uses.
    The earlier test here asserted only that match_id was *truthy*, which this
    bug satisfies perfectly. Assert the value, not its presence.
    """

    def test_match_id_is_the_platform_prefixed_id_not_the_bare_game_id(self):
        raw = json.loads((FIXTURES / "timeline_LOW_EUW1_7963243107.json").read_text())
        assert raw["info"]["gameId"] == 7963243107          # the trap
        assert raw["metadata"]["matchId"] == "EUW1_7963243107"

        rows = parse_timeline(raw, {1: "TOP", 2: "MIDDLE", 3: "TOP", 4: "MIDDLE"})

        assert rows.match_id == "EUW1_7963243107"
        assert rows.match_id != "7963243107"

    def test_every_row_carries_the_canonical_id(self):
        raw = json.loads((FIXTURES / "timeline_LOW_EUW1_7963243107.json").read_text())
        rows = parse_timeline(raw, {1: "TOP", 2: "MIDDLE", 3: "TOP", 4: "MIDDLE"})

        for row in rows.item_events:
            assert row.match_id == "EUW1_7963243107"

    def test_caller_supplied_match_id_wins(self):
        """process_batch knows the id it fetched by; that beats anything parsed
        out of the payload."""
        raw = json.loads((FIXTURES / "timeline_LOW_EUW1_7963243107.json").read_text())

        rows = parse_timeline(
            raw, {1: "TOP", 2: "MIDDLE"}, match_id="EUW1_OVERRIDE"
        )

        assert rows.match_id == "EUW1_OVERRIDE"
        assert all(r.match_id == "EUW1_OVERRIDE" for r in rows.item_events)


def _timeline(*events, outer_top_falls_ms=None):
    frame_events = list(events)
    if outer_top_falls_ms is not None:
        frame_events.append({
            "type": "BUILDING_KILL", "buildingType": "TOWER_BUILDING",
            "towerType": "OUTER_TURRET", "laneType": "TOP_LANE",
            "timestamp": outer_top_falls_ms,
        })
    frame_events.sort(key=lambda e: e["timestamp"])
    return {"metadata": {"matchId": "EUW1_1"}, "info": {"frames": [{"events": frame_events}]}}


def _level(pid, level, ms):
    return {"type": "LEVEL_UP", "participantId": pid, "level": level, "timestamp": ms}


def _kill(killer, victim, ms, assists=()):
    event = {"type": "CHAMPION_KILL", "killerId": killer, "victimId": victim, "timestamp": ms}
    if assists:
        event["assistingParticipantIds"] = list(assists)
    return event


class TestLaneKills:
    LANERS = {1: "TOP", 6: "TOP", 2: "MIDDLE", 7: "MIDDLE"}

    def test_records_levels_at_the_moment_of_each_lane_opponent_kill(self):
        rows = parse_timeline(_timeline(
            _level(1, 2, 60_000), _level(6, 2, 65_000), _level(1, 3, 120_000),
            _kill(1, 6, 130_000),
            _level(6, 3, 140_000),
            _kill(6, 1, 200_000, assists=(8,)),
        ), self.LANERS)

        assert rows.lane_kills[1] == (LaneKill(3, 2, True),)
        assert rows.lane_kills[6] == (LaneKill(3, 3, False),)
        # Laners who scored nothing still get an entry: processed, no kills.
        assert rows.lane_kills[2] == () and rows.lane_kills[7] == ()

    def test_ignores_kills_on_anyone_but_the_direct_lane_opponent(self):
        rows = parse_timeline(_timeline(
            _kill(1, 7, 100_000),  # top laner roams mid
            _kill(8, 1, 110_000),  # jungler kills top laner
            _kill(2, 7, 120_000),  # mid lane kill counts for mid
        ), self.LANERS)

        assert rows.lane_kills[1] == ()
        assert rows.lane_kills[2] == (LaneKill(1, 1, True),)

    def test_kills_after_the_lane_ends_are_not_lane_kills(self):
        rows = parse_timeline(_timeline(
            _kill(1, 6, 300_000),
            _kill(1, 6, 500_000),
            outer_top_falls_ms=400_000,
        ), self.LANERS)

        assert rows.laning_end_s[1] == 400
        assert len(rows.lane_kills[1]) == 1

    def test_same_team_laners_have_no_opponent(self):
        rows = parse_timeline(_timeline(_kill(1, 3, 100_000)), {1: "TOP", 3: "TOP"})

        assert rows.lane_kills == {1: (), 3: ()}


def test_extra_item_participants_keep_their_purchases_but_get_no_lane_values():
    timeline = json.loads(
        (FIXTURES / "timeline_LOW_EUW1_7963243107.json").read_text()
    )
    laners = {1: "TOP", 2: "MIDDLE", 3: "TOP", 4: "MIDDLE"}
    jungler = next(
        pid for pid in range(5, 11)
        if any(
            event.get("type") == "ITEM_PURCHASED" and event.get("participantId") == pid
            for frame in timeline["info"]["frames"]
            for event in frame["events"]
        )
    )

    plain = parse_timeline(timeline, laners)
    with_jungler = parse_timeline(timeline, laners, item_participants=[jungler])

    assert not any(row.participant_id == jungler for row in plain.item_events)
    assert any(row.participant_id == jungler for row in with_jungler.item_events)
    assert jungler not in with_jungler.laning_end_s
