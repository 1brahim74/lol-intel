"""Riot static item classification, shipped rather than fetched.

The measured timeline (contract 4.1) is every `ITEM_PURCHASED` event for a pair,
which is the truth and also unreadable on its own: Darius into Sion buys 32
distinct items, 23 of them Long Swords, potions, wards and trinkets on the way
to the three a player would call the build. Labelling each id is what lets the
page show the build and demote the parts.

That knowledge is Riot static data, not corpus data, so it is generated once by
`scripts/build_item_meta.py` and committed as JSON beside this module -- the same
arrangement as `matchup_guides.json`, and for the same reason: an endpoint must
not make a network call to answer a request.

Unknown ids resolve to `"other"` with an empty recipe and no cost rather than
raising. A new
patch can introduce an item before anyone regenerates the file, and a build path
with one unlabelled step is a far better outcome than a 500.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

UNKNOWN_KIND = "other"


@lru_cache(maxsize=1)
def _meta() -> dict[str, Any]:
    path = Path(__file__).with_name("item_meta.json")
    return json.loads(path.read_text(encoding="utf-8"))


def item_meta_version() -> str | None:
    """The Data Dragon patch the classification was generated from."""
    version = _meta().get("version")
    return None if version is None else str(version)


def item_kind(item_id: int) -> str:
    """`completed`, `boots`, `component`, `consumable`, `trinket`, or `other`."""
    entry = _meta().get("items", {}).get(str(int(item_id)))
    if not entry:
        return UNKNOWN_KIND
    return str(entry.get("kind") or UNKNOWN_KIND)


def item_name(item_id: int) -> str:
    """Riot's display name, or `Item <id>` for an id we do not know.

    Item art is served by id, so the page has no other way to name a purchase:
    without this every tooltip and every `alt` reads "Item 3078", which is not
    a label a screen reader or a human can use.
    """
    entry = _meta().get("items", {}).get(str(int(item_id)))
    name = (entry or {}).get("name")
    return str(name) if name else f"Item {int(item_id)}"


def item_gold(item_id: int) -> int:
    """Total gold cost, 0 for an id we have no classification for.

    Cost is what separates a starter from a legendary: `kind` calls Doran's
    Blade and Trinity Force both `completed`, because both are finished items,
    and only the price says which one a build is named after.
    """
    entry = _meta().get("items", {}).get(str(int(item_id)))
    if not entry:
        return 0
    try:
        return int(entry.get("gold") or 0)
    except (TypeError, ValueError):
        return 0


def item_recipe(item_id: int) -> tuple[int, ...]:
    """Component ids this item is built from, empty when it has no recipe."""
    entry = _meta().get("items", {}).get(str(int(item_id)))
    if not entry:
        return ()
    return tuple(
        int(part) for part in (entry.get("recipe") or []) if str(part).isdigit()
    )
