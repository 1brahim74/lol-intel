"""Cache every rune icon referenced by the matchup guides."""

from __future__ import annotations

import json
from pathlib import Path
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
GUIDES = ROOT / "src" / "lol_intel" / "counters" / "matchup_guides.json"
OUTPUT = ROOT / "web" / "public" / "rune-art"
BASE_URL = "https://ddragon.leagueoflegends.com/cdn/img/"


def main() -> None:
    guides = json.loads(GUIDES.read_text(encoding="utf-8"))
    assets = {}
    for guide in guides.values():
        plan = guide.get("runes", {})
        for asset in [
            plan.get("primary_style"),
            plan.get("primary"),
            *plan.get("primary_runes", ()),
            plan.get("secondary_style"),
            *plan.get("secondary", ()),
        ]:
            if asset:
                assets[int(asset["id"])] = asset["icon"]

    OUTPUT.mkdir(parents=True, exist_ok=True)
    for rune_id, icon in assets.items():
        destination = OUTPUT / f"{rune_id}.png"
        if destination.exists():
            continue
        request = Request(BASE_URL + icon, headers={"User-Agent": "CounterFinder/1.0 rune-art cache"})
        with urlopen(request, timeout=30) as response:
            payload = response.read()
        if not payload.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError(f"Expected PNG for rune {rune_id}")
        destination.write_bytes(payload)
    print(f"Cached {len(assets)} rune images.")


if __name__ == "__main__":
    main()
