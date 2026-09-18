"""Read-only matchup guide data exported from the reviewed workbooks."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any


@lru_cache(maxsize=1)
def _guides() -> dict[str, dict[str, Any]]:
    path = Path(__file__).with_name("matchup_guides.json")
    return json.loads(path.read_text(encoding="utf-8"))


def matchup_guide(role: str, champion_id: int, opponent_id: int) -> dict[str, Any] | None:
    return _guides().get(f"{role}:{champion_id}:{opponent_id}")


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
