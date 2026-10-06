from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from lol_intel.counters.guides import GUIDE_TEXT_FILES, PAIR_TEXT_DIRS, matchup_guide

TEXT_DIR = Path(__file__).resolve().parents[1] / "src/lol_intel/counters/guide_text"
# Full ability names in prose are what the owner asked to remove; the rules
# are Q/W/E/R. These are names that appeared in the generated text.
BANNED = re.compile(r"The Darkin Blade|Infernal Chains|Umbral Dash|World Ender|Apprehend|Decimate|Noxian Guillotine|�")


def lane_notes(lane: str, raw: dict) -> list[dict]:
    notes = list(raw["notes"])
    pair_dir_name = PAIR_TEXT_DIRS.get(lane)
    pair_dir = TEXT_DIR / pair_dir_name if pair_dir_name else None
    if not pair_dir or not pair_dir.exists():
        return notes
    for pair_path in sorted(pair_dir.glob("*.json")):
        pair_raw = json.loads(pair_path.read_text(encoding="utf-8"))
        for enemy, text in pair_raw["notes"].items():
            notes.append({
                "you": int(pair_raw["you"]),
                "you_name": pair_raw["you_name"],
                "enemy": int(enemy),
                "enemy_name": raw["against"][enemy]["name"],
                "text": [text] if isinstance(text, str) else text,
            })
    return notes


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
    for note in lane_notes(raw["lane"], raw):
        pair = (note["you"], note["enemy"])
        assert pair not in seen, f"duplicate note for {pair}"
        seen.add(pair)
        assert note["text"] and all(line.strip() for line in note["text"])
        assert not any(BANNED.search(line) for line in note["text"])


def test_rewritten_opponents_carry_lane_notes_and_others_do_not():
    garen_vs_jax = matchup_guide("TOP", 86, 24)
    assert garen_vs_jax["lane_notes"]["against"].startswith("Jax's E dodges")
    assert garen_vs_jax["lane_notes"]["notes"]

    # A lane without a text file keeps its generated plan.
    mid_key = next(
        key
        for key in json.loads(
            (TEXT_DIR.parent / "matchup_guides.json").read_text(encoding="utf-8")
        )
        if key.startswith("MIDDLE:")
    )
    _, champion, enemy = mid_key.split(":")
    if not (TEXT_DIR / "middle.json").exists():
        assert "lane_notes" not in matchup_guide("MIDDLE", int(champion), int(enemy))


@pytest.mark.parametrize(("lane", "filename"), sorted(GUIDE_TEXT_FILES.items()))
def test_every_opponent_with_a_guide_has_written_text(lane, filename):
    guides = json.loads((TEXT_DIR.parent / "matchup_guides.json").read_text(encoding="utf-8"))
    raw = json.loads((TEXT_DIR / filename).read_text(encoding="utf-8"))
    enemies = {key.split(":")[2] for key in guides if key.startswith(f"{lane}:")}
    assert enemies <= set(raw["against"])
    pairs = {tuple(map(int, key.split(":")[1:])) for key in guides if key.startswith(f"{lane}:")}
    for note in lane_notes(lane, raw):
        assert (note["you"], note["enemy"]) in pairs, (note["you_name"], note["enemy_name"])
        assert not any("?" in line for line in note["text"]), note["you_name"]


def test_middle_expansion_has_guides_and_handwritten_opponent_text():
    guides = json.loads((TEXT_DIR.parent / "matchup_guides.json").read_text(encoding="utf-8"))
    raw = json.loads((TEXT_DIR / "middle.json").read_text(encoding="utf-8"))
    champion_ids = {int(enemy) for enemy in raw["against"]}
    expansion_ids = {10, 31, 75, 86, 96, 236, 887}
    assert expansion_ids <= champion_ids

    middle_pairs = {
        tuple(map(int, guide_key.split(":")[1:]))
        for guide_key in guides
        if guide_key.startswith("MIDDLE:")
    }
    expected_pairs = {
        (champion_id, opponent_id)
        for champion_id in champion_ids
        for opponent_id in champion_ids
        if champion_id != opponent_id
    }
    assert expected_pairs <= middle_pairs

    for champion_id, opponent_id in expected_pairs:
        if not ({champion_id, opponent_id} & expansion_ids):
            continue
        guide = guides[f"MIDDLE:{champion_id}:{opponent_id}"]
        assert len(guide["items"]) >= 2
        assert guide["boots_item"]["id"]
        assert guide["runes"]["primary"]
        assert len(guide["runes"]["primary_runes"]) == 3
        assert len(guide["runes"]["secondary"]) == 2

    middle_written_pairs = {
        (note["you"], note["enemy"])
        for note in lane_notes("MIDDLE", raw)
    }
    assert middle_written_pairs == expected_pairs
