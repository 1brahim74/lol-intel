"""Top and mid champion-page tips (counters/champion_tips.py and its endpoint)."""

from __future__ import annotations

import json

import pytest

from lol_intel.counters.champion_tips import TIPS_PATHS, champion_tips
from lol_intel.counters.jungle_guides import TIP_SECTIONS
from lol_intel.counters.roster import CHAMPION_IDS
from tests.test_counters_api import FakeCounterStore, make_client
from tests.test_guide_text import BANNED

DARIUS, AHRI = 122, 103


@pytest.mark.parametrize("role,minimum", [("TOP", 45), ("MIDDLE", 40)])
def test_lane_tips_cover_every_section_and_follow_the_writing_rules(role, minimum):
    raw = json.loads(TIPS_PATHS[role].read_text(encoding="utf-8"))
    assert raw["lane"] == role and raw["checked_against_patch"]
    assert len(raw["champions"]) >= minimum
    for key, entry in raw["champions"].items():
        assert int(key) in CHAMPION_IDS, entry["name"]
        for section in TIP_SECTIONS:
            lines = entry[section]
            assert 1 <= len(lines) <= 3, (entry["name"], section)
            assert all(line.strip() and not BANNED.search(line) for line in lines), entry["name"]


def test_tips_are_per_lane():
    assert champion_tips("TOP", DARIUS)["strengths"]
    assert champion_tips("MIDDLE", AHRI)["strengths"]
    assert champion_tips("MIDDLE", DARIUS) is None
    assert champion_tips("JUNGLE", DARIUS) is None


def test_the_endpoint_serves_tips_and_validates_the_role():
    with make_client(FakeCounterStore()) as http:
        ok = http.get(f"/api/v1/counters/champion-tips?role=TOP&champion_id={DARIUS}")
        missing = http.get(f"/api/v1/counters/champion-tips?role=MIDDLE&champion_id={DARIUS}")
        bad_role = http.get(f"/api/v1/counters/champion-tips?role=JUNGLE&champion_id={DARIUS}")

    assert ok.status_code == 200
    assert ok.json()["tips"]["struggles"]
    assert ok.json()["tips_checked_against_patch"] == "26.23"
    assert missing.status_code == 200 and missing.json()["tips"] is None
    assert bad_role.status_code == 400
