from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from lol_intel.counters.guides import GUIDE_TEXT_FILES, matchup_guide

TEXT_DIR = Path(__file__).resolve().parents[1] / "src/lol_intel/counters/guide_text"
# Full ability names in prose are what the owner asked to remove; the rules
# are Q/W/E/R. These are names that appeared in the generated text.
BANNED = re.compile(r"The Darkin Blade|Infernal Chains|Umbral Dash|World Ender|Apprehend|Decimate|Noxian Guillotine|�")


@pytest.mark.parametrize("filename", sorted(GUIDE_TEXT_FILES.values()))
def test_lane_text_files_are_well_formed(filename):
    path = TEXT_DIR / filename
    if not path.exists():
        pytest.skip(f"{filename} not written yet")
    raw = json.loads(path.read_text(encoding="utf-8"))
    for enemy, entry in raw["against"].items():
        assert enemy.isdigit() and entry["name"] and entry["text"].strip()
        assert not BANNED.search(entry["text"]), entry["name"]
    seen = set()
    for note in raw["notes"]:
        pair = (note["you"], note["enemy"])
        assert pair not in seen, f"duplicate note for {pair}"
        seen.add(pair)
        assert note["text"] and all(line.strip() for line in note["text"])
        assert not any(BANNED.search(line) for line in note["text"])


def test_rewritten_opponents_carry_lane_notes_and_others_do_not():
    garen_vs_jax = matchup_guide("TOP", 86, 24)
    assert garen_vs_jax["lane_notes"]["against"].startswith("Jax's E dodges")
    assert garen_vs_jax["lane_notes"]["notes"]

    raw = json.loads((TEXT_DIR / "top.json").read_text(encoding="utf-8"))
    unwritten = next(
        int(key.split(":")[2])
        for key in json.loads(
            (TEXT_DIR.parent / "matchup_guides.json").read_text(encoding="utf-8")
        )
        if key.startswith("TOP:86:") and key.split(":")[2] not in raw["against"]
    )
    assert "lane_notes" not in matchup_guide("TOP", 86, unwritten)
