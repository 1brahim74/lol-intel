"""Write web/src/data/items.json: every Data Dragon item id and its name.

Deep History shows final items from every game mode. Arena, ARAM and ARAM
Mayhem have items that exist nowhere on Summoner's Rift, so the table covers
items from all maps, not just the ones the matchup guides use. Icons are
fetched from Data Dragon by id; this file only supplies readable names for
tooltips and alt text.

Usage: python scripts/generate_item_names.py [version]
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "web" / "src" / "data" / "items.json"
CHAMPIONS = ROOT / "web" / "src" / "data" / "champions.json"


def fetch(url: str):
    with urlopen(url, timeout=30) as response:
        return json.load(response)


def main() -> None:
    version = (
        sys.argv[1]
        if len(sys.argv) > 1
        else json.loads(CHAMPIONS.read_text(encoding="utf-8"))["version"]
    )
    data = fetch(
        f"https://ddragon.leagueoflegends.com/cdn/{version}/data/en_US/item.json"
    )["data"]
    # Items with no map flag are retired; Riot can still return them for old
    # games, so keep their names too. Sorted so the file diffs cleanly.
    names = {
        int(item_id): item["name"].strip()
        for item_id, item in sorted(data.items(), key=lambda pair: int(pair[0]))
    }
    OUTPUT.write_text(
        json.dumps({"version": version, "items": names}, ensure_ascii=False, indent=0)
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(f"{len(names)} item names for patch {version} -> {OUTPUT}")


if __name__ == "__main__":
    main()
