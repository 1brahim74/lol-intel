"""Jungle champion pages (counters/jungle_guides.py and its endpoint)."""

from __future__ import annotations

from lol_intel.counters.jungle_guides import MIN_MATCHUP_GAMES, JungleMatchupRow, build_jungle_matchups
from tests.test_counters_api import FakeCounterStore, make_client

LILLIA, TALON, BRIAR, LEE, CHO = 876, 91, 233, 64, 31


def test_only_pairs_whose_interval_clears_the_champions_own_average_are_listed():
    rows = [
        JungleMatchupRow(LILLIA, TALON, 4_000, 1_720),   # 43%: clearly below
        JungleMatchupRow(LILLIA, LEE, 6_000, 3_300),     # 55%: clearly above
        JungleMatchupRow(LILLIA, BRIAR, 600, 306),       # 51%: inside the noise
        JungleMatchupRow(LILLIA, CHO, MIN_MATCHUP_GAMES - 1, 100),  # under the floor
        JungleMatchupRow(LEE, LILLIA, 6_000, 2_700),     # another champion's row
    ]

    guide = build_jungle_matchups(rows, LILLIA)

    assert guide["games"] == 4_000 + 6_000 + 600 + MIN_MATCHUP_GAMES - 1
    assert [m["enemy_champion_id"] for m in guide["hardest"]] == [TALON]
    assert [m["enemy_champion_id"] for m in guide["best"]] == [LEE]
    talon = guide["hardest"][0]
    assert talon["delta"] == round(talon["win_rate"] - guide["win_rate"], 3)


def test_a_champion_without_data_has_empty_lists():
    guide = build_jungle_matchups([], LILLIA)

    assert guide == {"games": 0, "win_rate": 0.0, "hardest": [], "best": []}


def test_the_endpoint_returns_matchups_and_rejects_unknown_champions():
    store = FakeCounterStore()
    store.jungle_rows = [JungleMatchupRow(LILLIA, TALON, 4_000, 1_720), JungleMatchupRow(LILLIA, LEE, 6_000, 3_300)]
    with make_client(store) as http:
        ok = http.get(f"/api/v1/counters/jungle-guide?champion_id={LILLIA}")
        unknown = http.get("/api/v1/counters/jungle-guide?champion_id=999999")

    assert ok.status_code == 200
    body = ok.json()
    assert body["champion_id"] == LILLIA and body["patches"] == ["16.23", "16.22", "16.21"]
    assert body["minimum_games"] == MIN_MATCHUP_GAMES
    assert body["hardest"][0]["enemy_champion_id"] == TALON
    assert "tips" in body
    assert unknown.status_code in (400, 404)


def test_jungle_tips_cover_every_section_and_follow_the_writing_rules():
    import json
    from pathlib import Path

    from lol_intel.counters.jungle_guides import TIP_SECTIONS, TIPS_PATH, jungle_tips
    from lol_intel.counters.roster import CHAMPION_IDS
    from tests.test_guide_text import BANNED

    raw = json.loads(Path(TIPS_PATH).read_text(encoding="utf-8"))
    assert raw["lane"] == "JUNGLE" and raw["checked_against_patch"]
    assert len(raw["champions"]) >= 60
    for key, entry in raw["champions"].items():
        assert int(key) in CHAMPION_IDS, entry["name"]
        for section in TIP_SECTIONS:
            lines = entry[section]
            assert 1 <= len(lines) <= 3, (entry["name"], section)
            assert all(line.strip() and not BANNED.search(line) for line in lines), entry["name"]
    assert jungle_tips(876)["strengths"]  # Lillia
    assert jungle_tips(999999) is None
