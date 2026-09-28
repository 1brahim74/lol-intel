"""Generate the rune classification the champion builds endpoint names by.

Contract 4.3 reports a build's most common keystone and rune trees as bare ids
-- `keystone_id`, `primary_style`, `sub_style` -- because that is what
`lane_matchup` stores per game. An id on its own is unreadable, so this script
does for runes what `build_item_meta.py` already does for items: read Data
Dragon once, at generation time, and commit the name (and the icon path, for
`scripts/cache_all_rune_art.py` to fetch from) beside the id in
`rune_meta.json`, which ships with the API image. No network call happens on
the request path.

Every rune AND every style is recorded, keystone or not: `primary_style` and
`sub_style` are style ids (Domination, Sorcery, ...), not rune ids, and need
the same name lookup a keystone id does.

Usage:

    python scripts/build_rune_meta.py                # fetch the latest patch
    python scripts/build_rune_meta.py --source ddragon-runes.json
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "src" / "lol_intel" / "counters" / "rune_meta.json"
VERSIONS_URL = "https://ddragon.leagueoflegends.com/api/versions.json"
RUNES_URL = "https://ddragon.leagueoflegends.com/cdn/{version}/data/en_US/runesReforged.json"


def fetch(url: str) -> Any:
    request = Request(url, headers={"User-Agent": "CounterFinder/1.0 rune-meta"})
    with urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def build(styles: list[dict[str, Any]]) -> dict[str, Any]:
    runes: dict[str, Any] = {}
    for style in styles:
        runes[str(style["id"])] = {
            "name": style["name"],
            "icon": style["icon"],
            "style_id": int(style["id"]),
        }
        for slot in style["slots"]:
            for rune in slot["runes"]:
                runes[str(rune["id"])] = {
                    "name": rune["name"],
                    "icon": rune["icon"],
                    "style_id": int(style["id"]),
                }
    return {"runes": runes}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source",
        help="local Data Dragon runesReforged.json; omit to fetch the latest patch",
    )
    args = parser.parse_args()

    if args.source:
        styles = json.loads(Path(args.source).read_text(encoding="utf-8"))
    else:
        version = fetch(VERSIONS_URL)[0]
        styles = fetch(RUNES_URL.format(version=version))

    meta = build(styles)
    OUTPUT.write_text(
        json.dumps(meta, indent=1, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(f"wrote {OUTPUT.relative_to(ROOT)}: {len(meta['runes'])} runes and styles")


if __name__ == "__main__":
    main()
