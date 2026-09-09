import json
from pathlib import Path

import pytest

from lol_intel.crawler.timeline import LANING_CAP_S, parse_timeline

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

    assert rows.frames
    assert rows.item_events
    assert rows.laning_end_s[1] == expected_end
    assert all(row.participant_id > 0 for row in rows.frames + rows.item_events)
    assert len({(row.participant_id, row.minute) for row in rows.frames}) == len(rows.frames)


def test_ghost_events_and_item_undo_are_filtered_or_resolved():
    timeline = json.loads(
        (FIXTURES / "timeline_LOW_EUW1_7963243107.json").read_text()
    )
    rows = parse_timeline(timeline, {1: "TOP", 2: "MIDDLE", 3: "TOP", 4: "MIDDLE"})

    assert all(row.participant_id != 0 for row in rows.item_events)
    assert all(row.actor_id != 0 for row in rows.lane_events if row.actor_id is not None)
    assert len(rows.item_events) < sum(
        event.get("type") == "ITEM_PURCHASED"
        for frame in timeline["info"]["frames"]
        for event in frame["events"]
        if event.get("participantId") in {1, 2, 3, 4}
    )


def test_ward_actor_uses_creator_id():
    timeline = json.loads(
        (FIXTURES / "timeline_LOW_EUW1_7963243107.json").read_text()
    )
    rows = parse_timeline(timeline, {1: "TOP", 2: "MIDDLE", 3: "TOP", 4: "MIDDLE"})
    wards = [row for row in rows.lane_events if row.event_type == "WARD_PLACED"]

    assert wards
    assert any(row.actor_id is not None for row in wards)


def test_non_laner_participant_events_are_excluded():
    """The bug this pins down: the old filter kept an event whenever *anyone*
    was the actor, which is everyone, always. The LOW fixture has LEVEL_UP
    events from participants 5-10 (jungler/bot/support on both teams) -- none
    of those belong in a table meant to hold only the four tracked laners."""
    timeline = json.loads(
        (FIXTURES / "timeline_LOW_EUW1_7963243107.json").read_text()
    )
    laner_ids = {1, 2, 3, 4}
    rows = parse_timeline(timeline, {1: "TOP", 2: "MIDDLE", 3: "TOP", 4: "MIDDLE"})

    level_ups = [row for row in rows.lane_events if row.event_type == "LEVEL_UP"]
    assert level_ups  # the laners do level up in this fixture
    assert all(row.actor_id in laner_ids for row in level_ups)


def test_turret_plate_destroyed_is_captured_by_lane_not_by_actor():
    """Three things pinned down at once, all verified against the LOW
    fixture's real events:

    1. _actor_id() previously mapped this event type to `participantId`,
       which doesn't exist on it -- only `killerId` does -- so every plate
       silently vanished before this fix, regardless of who took it.
    2. A plate a *non-laner* takes in a tracked lane must still count
       (killerId=8, not one of {1,2,3,4}, on a MID_LANE plate).
    3. A plate in an *untracked* lane must never count, even when the
       killerId happens to collide with a tracked laner's id (killerId=4,
       one of our four laners here, on a BOT_LANE plate).
    """
    raw = json.loads((FIXTURES / "timeline_LOW_EUW1_7963243107.json").read_text())
    rows = parse_timeline(raw, {1: "TOP", 2: "MIDDLE", 3: "TOP", 4: "MIDDLE"})

    plates = [
        row for row in rows.lane_events if row.event_type == "TURRET_PLATE_DESTROYED"
    ]
    assert plates, "every real plate was being silently dropped before this fix"
    assert any(row.actor_id == 8 for row in plates), (
        "a non-laner's plate in a tracked lane must still be counted"
    )

    raw_plates_by_lane = {"TOP_LANE": 0, "MID_LANE": 0, "BOT_LANE": 0}
    for fr in raw["info"]["frames"]:
        for e in fr.get("events", ()):
            if e.get("type") == "TURRET_PLATE_DESTROYED":
                raw_plates_by_lane[e["laneType"]] += 1
    assert raw_plates_by_lane["BOT_LANE"] > 0  # the fixture has one to exclude

    # Exact count, not just "some excluded": every TOP/MID plate survives and
    # nothing else does, regardless of whose id happened to do the killing.
    assert len(plates) == raw_plates_by_lane["TOP_LANE"] + raw_plates_by_lane["MID_LANE"]


def test_match_id_is_set_even_when_no_frames_or_items_exist():
    """Regression: match_id used to be derived from frames[0]/item_events[0]
    at the point of use (in PgTimelineStore.save_timeline), which IndexErrors
    the moment both are empty. Laner ids that match nothing in this
    particular timeline is a real, if rare, case -- and laning_end_s is
    still computed unconditionally from `laners`, so there is always
    something that needs match_id even when frames/items have nothing."""
    timeline = json.loads(
        (FIXTURES / "timeline_LOW_EUW1_7963243107.json").read_text()
    )
    # No real participant has these ids, so no frame/item/lane_event survives
    # the laner-membership filter -- but laning_end_s still gets computed.
    rows = parse_timeline(timeline, {97: "TOP", 98: "MIDDLE"})

    assert rows.frames == ()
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

        for row in rows.frames:
            assert row.match_id == "EUW1_7963243107"
        for row in rows.item_events:
            assert row.match_id == "EUW1_7963243107"
        for row in rows.lane_events:
            assert row.match_id == "EUW1_7963243107"

    def test_caller_supplied_match_id_wins(self):
        """process_batch knows the id it fetched by; that beats anything parsed
        out of the payload."""
        raw = json.loads((FIXTURES / "timeline_LOW_EUW1_7963243107.json").read_text())

        rows = parse_timeline(
            raw, {1: "TOP", 2: "MIDDLE"}, match_id="EUW1_OVERRIDE"
        )

        assert rows.match_id == "EUW1_OVERRIDE"
        assert all(r.match_id == "EUW1_OVERRIDE" for r in rows.frames)
