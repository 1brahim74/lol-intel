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
