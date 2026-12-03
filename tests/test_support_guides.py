"""Support champion pages (counters/support_guides.py and its endpoints)."""

from __future__ import annotations

from lol_intel.counters.bot_duos import DuoRow
from lol_intel.counters.jungle_guides import JungleMatchupRow
from lol_intel.counters.support_guides import MIN_MATCHUP_GAMES, build_support_partners
from tests.test_counters_api import FakeCounterStore, make_client

THRESH, LULU, LEONA, NAUTILUS = 412, 117, 89, 111
XAYAH, JINX, EZREAL, SIVIR = 498, 222, 81, 15


def test_only_partners_who_clearly_beat_the_supports_own_rate_are_listed():
    rows = [
        DuoRow(XAYAH, THRESH, 5_000, 2_800),                  # 56%: clearly above 50%
        DuoRow(JINX, THRESH, 600, 312),                       # 52%: inside the noise
        DuoRow(EZREAL, THRESH, 4_000, 1_880),                 # 47%: below
        DuoRow(SIVIR, THRESH, MIN_MATCHUP_GAMES - 1, 400),    # under the floor
        DuoRow(XAYAH, LULU, 5_000, 3_000),                    # another support
    ]

    partners = build_support_partners(rows, THRESH, 0.5)

    assert [p["adc_id"] for p in partners] == [XAYAH]
    assert partners[0]["delta"] == round(partners[0]["win_rate"] - 0.5, 3)


def test_the_endpoint_returns_lanes_partners_and_tips():
    store = FakeCounterStore()
    store.support_rows = [
        JungleMatchupRow(NAUTILUS, LEONA, 6_000, 2_700),  # 45%
        JungleMatchupRow(NAUTILUS, LULU, 6_000, 3_300),   # 55%
    ]
    store.duo_rows = [DuoRow(XAYAH, NAUTILUS, 5_000, 2_900)]
    with make_client(store) as http:
        ok = http.get(f"/api/v1/counters/support-guide?champion_id={NAUTILUS}")
        listed = http.get("/api/v1/counters/support-guides")
        unknown = http.get("/api/v1/counters/support-guide?champion_id=999999")

    assert ok.status_code == 200
    body = ok.json()
    assert body["champion_id"] == NAUTILUS and body["patches"] == ["16.23", "16.22", "16.21"]
    assert [m["enemy_champion_id"] for m in body["hardest"]] == [LEONA]
    assert [m["enemy_champion_id"] for m in body["best"]] == [LULU]
    assert [p["adc_id"] for p in body["partners"]] == [XAYAH]
    assert body["tips"]["strengths"]
    assert NAUTILUS in listed.json()["champion_ids"]
    assert unknown.status_code in (400, 404)


def test_support_tips_cover_every_section_and_follow_the_writing_rules():
    import json
    from pathlib import Path

    from lol_intel.counters.roster import CHAMPION_IDS
    from lol_intel.counters.support_guides import TIP_SECTIONS, TIPS_PATH, support_tips
    from tests.test_guide_text import BANNED

    raw = json.loads(Path(TIPS_PATH).read_text(encoding="utf-8"))
    assert raw["lane"] == "UTILITY" and raw["checked_against_patch"]
    assert len(raw["champions"]) >= 50
    for key, entry in raw["champions"].items():
        assert int(key) in CHAMPION_IDS, entry["name"]
        for section in TIP_SECTIONS:
            lines = entry[section]
            assert 1 <= len(lines) <= 3, (entry["name"], section)
            assert all(line.strip() and not BANNED.search(line) for line in lines), entry["name"]
    assert support_tips(THRESH)["struggles"]
    assert support_tips(999999) is None
