"""Generate the item classification the purchase timeline is grouped by.

The measured timeline (contract 4.1) reads every `ITEM_PURCHASED` event, which
is the truth and also unreadable: a real Darius game buys Long Sword, Phage,
Ruby Crystal, three potions and two wards on the way to the three items a player
would call the build. Grouping needs to know which ids are completed items,
which are their components, and which are consumables -- and that lives in Riot
static data, not in our corpus.

Written to `src/lol_intel/counters/item_meta.json` and shipped with the image,
for the same reason `matchup_guides.json` is: the API must classify an id without
a network call on the request path.

Classification, and the one rule that is not obvious:

  consumable  `consumed`, or tagged Consumable -- potions, refillables, Control
              Wards. Bought repeatedly, never part of a build path.
  trinket     tagged Trinket, or free -- the ward slot, not a purchase.
  boots       tagged Boots, WHATEVER `into` says. Tier-2 boots (Plated
              Steelcaps, Swifties) now upgrade further, so they carry an `into`
              and a naive "no into means completed" rule files them as
              components -- which would drop the boots step out of every build.
  completed   nothing to build into, and purchasable -- Youmuu's, Dead Man's
              Plate, and also Doran's items, which are finished items a lane
              opens with rather than components of anything.
  component   everything with an `into`: the parts.

`recipe` is the item's own `from` list, so a completed item's cell can show the
components that went into it the way a build page does.

`gold` is the item's total cost, and it is there for one reason: `kind` cannot
tell a starter from a legendary. Doran's Blade and Trinity Force are both
finished items that build into nothing, so grouping a matchup's games by "first
completed item" puts every top-lane game in one bucket. Cost separates them --
starters and the ARAM Guardian's line stop at 950, build items start at 2200 --
and it does so without excluding Muramana, Seraph's Embrace or Fimbulwinter,
which are legendary items with no recipe at all.

Usage:

    python scripts/build_item_meta.py                # fetch the latest patch
    python scripts/build_item_meta.py --source ddragon-items.json
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "src" / "lol_intel" / "counters" / "item_meta.json"
VERSIONS_URL = "https://ddragon.leagueoflegends.com/api/versions.json"
ITEMS_URL = "https://ddragon.leagueoflegends.com/cdn/{version}/data/en_US/item.json"


def fetch(url: str) -> Any:
    request = Request(url, headers={"User-Agent": "CounterFinder/1.0 item-meta"})
    with urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def classify(entry: dict[str, Any]) -> str:
    tags = entry.get("tags") or []
    gold = entry.get("gold") or {}
    if entry.get("consumed") or "Consumable" in tags:
        return "consumable"
    if "Trinket" in tags or not gold.get("total"):
        return "trinket"
    if "Boots" in tags:
        # Before `into`, deliberately: tier-2 boots upgrade further in this
        # patch, and treating them as components hides the boots step.
        return "boots"
    if entry.get("into"):
        return "component"
    return "completed"


def build(payload: dict[str, Any]) -> dict[str, Any]:
    items: dict[str, Any] = {}
    for raw_id, entry in (payload.get("data") or {}).items():
        if not raw_id.isdigit():
            continue
        items[raw_id] = {
            "name": entry.get("name") or f"Item {raw_id}",
            "kind": classify(entry),
            "gold": int((entry.get("gold") or {}).get("total") or 0),
            "recipe": [
                int(part)
                for part in (entry.get("from") or [])
                if str(part).isdigit()
            ],
        }
    return {"version": payload.get("version"), "items": items}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source",
        help="local Data Dragon item.json; omit to fetch the latest patch",
    )
    args = parser.parse_args()

    if args.source:
        payload = json.loads(Path(args.source).read_text(encoding="utf-8"))
    else:
        versions = fetch(VERSIONS_URL)
        payload = fetch(ITEMS_URL.format(version=versions[0]))

    meta = build(payload)
    OUTPUT.write_text(
        json.dumps(meta, indent=1, sort_keys=True) + "\n", encoding="utf-8"
    )
    counts: dict[str, int] = {}
    for item in meta["items"].values():
        counts[item["kind"]] = counts.get(item["kind"], 0) + 1
    print(f"wrote {OUTPUT.relative_to(ROOT)} for patch {meta['version']}")
    print(f"{len(meta['items'])} items: " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))


if __name__ == "__main__":
    main()
