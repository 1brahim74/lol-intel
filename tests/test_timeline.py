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
