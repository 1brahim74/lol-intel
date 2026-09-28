"""Cache every rune and style icon in `rune_meta.json`, not just guide ones.

`cache_guide_rune_art.py` only fetches what the reviewed matchup guides
happen to reference. Contract 4.3's champion builds compute their own modal
keystone and rune trees straight from measured games, so the icon they need
is not guaranteed to be one a guide ever picked -- this caches the whole rune
pool (67 ids: 5 styles, ~62 runes) instead, a small, one-time, bounded fetch.
"""

from __future__ import annotations

import json
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
META = ROOT / "src" / "lol_intel" / "counters" / "rune_meta.json"
OUTPUT = ROOT / "web" / "public" / "rune-art"
BASE_URL = "https://ddragon.leagueoflegends.com/cdn/img/"


def main() -> None:
    runes = json.loads(META.read_text(encoding="utf-8"))["runes"]
    OUTPUT.mkdir(parents=True, exist_ok=True)
    fetched = skipped = 0
    for rune_id, entry in runes.items():
        destination = OUTPUT / f"{rune_id}.png"
        if destination.exists():
            skipped += 1
            continue
        request = Request(
            BASE_URL + entry["icon"],
            headers={"User-Agent": "CounterFinder/1.0 rune-art cache"},
        )
        with urlopen(request, timeout=30) as response:
            payload = response.read()
        if not payload.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError(f"Expected PNG for rune {rune_id}")
        destination.write_bytes(payload)
        fetched += 1
    print(f"cached {fetched} new rune icons, {skipped} already present")


if __name__ == "__main__":
    main()
