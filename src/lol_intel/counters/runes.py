"""Riot static rune classification, shipped rather than fetched.

Contract 4.3 reports a build's most common keystone and rune trees as bare ids
straight off `lane_matchup` (`keystone_id`, `primary_style`, `sub_style`), and
an id on its own is unreadable. That knowledge is Riot static data, not corpus
data, so it is generated once by `scripts/build_rune_meta.py` and committed as
JSON beside this module -- the same arrangement `items.py` uses, and for the
same reason: an endpoint must not make a network call to answer a request.

Unknown ids resolve to `f"Rune {id}"` rather than raising. A new patch can
introduce a rune before anyone regenerates the file, and a build page with one
unlabelled rune is a far better outcome than a 500.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def _meta() -> dict[str, dict[str, object]]:
    path = Path(__file__).with_name("rune_meta.json")
    return json.loads(path.read_text(encoding="utf-8"))["runes"]


def rune_name(rune_id: int) -> str:
    """Riot's display name, or `Rune <id>` for an id we do not know."""
    entry = _meta().get(str(int(rune_id)))
    name = (entry or {}).get("name")
    return str(name) if name else f"Rune {int(rune_id)}"
