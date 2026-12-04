"""Hand-written "how this champion plays" tips for the top and mid champion pages.

Same four sections as the jungle and support pages. The lane files sit beside
the matchup text in guide_text/ (`top_tips.json`, `middle_tips.json`); a lane
or champion without an entry simply has no tips section.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from lol_intel.counters.jungle_guides import TIP_SECTIONS

TEXT_DIR = Path(__file__).with_name("guide_text")
TIPS_PATHS = {
    "TOP": TEXT_DIR / "top_tips.json",
    "MIDDLE": TEXT_DIR / "middle_tips.json",
}


@lru_cache(maxsize=None)
def _tips_file(role: str) -> dict[str, Any]:
    path = TIPS_PATHS.get(role)
    if path is None or not path.exists():
        return {"champions": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def champion_tips(role: str, champion_id: int) -> dict[str, list[str]] | None:
    entry = _tips_file(role)["champions"].get(str(int(champion_id)))
    if entry is None:
        return None
    return {section: list(entry.get(section, [])) for section in TIP_SECTIONS}


def build_champion_tips_response(role: str, champion_id: int) -> dict[str, Any]:
    return {
        "role": role,
        "champion_id": int(champion_id),
        "tips": champion_tips(role, champion_id),
        "tips_checked_against_patch": _tips_file(role).get("checked_against_patch"),
    }
