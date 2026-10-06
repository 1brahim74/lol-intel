"""Read-only matchup guide data: the workbook export plus hand-written lane text."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any


@lru_cache(maxsize=1)
def _guides() -> dict[str, dict[str, Any]]:
    path = Path(__file__).with_name("matchup_guides.json")
    return json.loads(path.read_text(encoding="utf-8"))


# Hand-written lane text, one tracked file per lane, kept apart from the
# generated guide export so rewriting a sentence never means rebuilding it.
GUIDE_TEXT_FILES = {"TOP": "top.json", "MIDDLE": "middle.json"}
PAIR_TEXT_DIRS = {"MIDDLE": "middle_pairs"}


@lru_cache(maxsize=None)
def _guide_text(role: str) -> tuple[dict[int, str], dict[tuple[int, int], list[str]]]:
    name = GUIDE_TEXT_FILES.get(role)
    path = Path(__file__).with_name("guide_text") / name if name else None
    if path is None or not path.exists():
        return {}, {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    against = {int(enemy): entry["text"] for enemy, entry in raw["against"].items()}
    notes = {(int(n["you"]), int(n["enemy"])): list(n["text"]) for n in raw["notes"]}
    pair_dir_name = PAIR_TEXT_DIRS.get(role)
    pair_dir = path.with_name(pair_dir_name) if pair_dir_name else None
    if pair_dir and pair_dir.exists():
        for pair_path in sorted(pair_dir.glob("*.json")):
            pair_raw = json.loads(pair_path.read_text(encoding="utf-8"))
            owner_id = int(pair_raw["you"])
            for enemy_id, text in pair_raw["notes"].items():
                pair = (owner_id, int(enemy_id))
                if pair in notes:
                    raise ValueError(f"Duplicate hand-written matchup note {pair} in {pair_path}")
                notes[pair] = [text] if isinstance(text, str) else list(text)
    return against, notes


def matchup_guide(role: str, champion_id: int, opponent_id: int) -> dict[str, Any] | None:
    guide = _guides().get(f"{role}:{champion_id}:{opponent_id}")
    if guide is None:
        return None
    against, notes = _guide_text(role)
    if opponent_id not in against:
        return guide
    # Present only for rewritten opponents; the web then shows this instead
    # of the generated laning plan.
    return {
        **guide,
        "lane_notes": {
            "against": against[opponent_id],
            "notes": notes.get((champion_id, opponent_id), []),
        },
    }


def guide_items() -> list[dict[str, Any]]:
    """Every distinct named item used by a reviewed matchup guide."""
    items: dict[str, dict[str, Any]] = {}
    for guide in _guides().values():
        for item in [
            *guide.get("items", ()),
            guide.get("boots_item"),
            guide.get("anti_heal_item"),
            *(
                item
                for group in guide.get("component_path", {}).get("groups", ())
                for item in [*group.get("components", ()), group.get("target")]
            ),
        ]:
            if item and item.get("id"):
                items[str(item["name"]).casefold()] = item
    return sorted(items.values(), key=lambda item: str(item["name"]).casefold())
