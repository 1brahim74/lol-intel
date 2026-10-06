from __future__ import annotations

import json
import pathlib

from lol_intel.counters.roster import CHAMPION_IDS

ROOT = pathlib.Path(__file__).resolve().parents[1]


def test_the_api_roster_matches_the_champions_the_web_app_offers():
    web = {
        int(key)
        for key in json.loads(
            (ROOT / "web/src/data/champions.json").read_text(encoding="utf-8")
        )["champions"]
    }

    assert CHAMPION_IDS == web
