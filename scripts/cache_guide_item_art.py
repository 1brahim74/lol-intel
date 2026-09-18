"""Cache the HD artwork for every item used by the matchup guides."""

from __future__ import annotations

import json
from base64 import b64decode
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
GUIDES = ROOT / "src" / "lol_intel" / "counters" / "matchup_guides.json"
OUTPUT = ROOT / "web" / "public" / "item-art"
DDRAGON = "https://ddragon.leagueoflegends.com/cdn/16.18.1/img/item/{item_id}.png"
WIKI = "https://wiki.leagueoflegends.com/en-us/Special:Redirect/file/{filename}_item_HD.png?width=64"
PLACEHOLDER = b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")


def download(url: str) -> bytes:
    request = Request(url, headers={"User-Agent": "CounterFinder/1.0 item-art cache"})
    with urlopen(request, timeout=30) as response:
        payload = response.read()
        content_type = response.headers.get_content_type()
    if content_type != "image/png" or not payload.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError(f"Expected PNG from {url}, got {content_type}")
    return payload


def main() -> None:
    guides = json.loads(GUIDES.read_text(encoding="utf-8"))
    items: dict[int, str] = {}
    for guide in guides.values():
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
                items[int(item["id"])] = str(item["name"])

    OUTPUT.mkdir(parents=True, exist_ok=True)
    cached = fallback = unavailable = 0
    for item_id, name in sorted(items.items()):
        destination = OUTPUT / f"{item_id}.png"
        if destination.exists():
            continue
        filename = quote(name.replace(" ", "_"))
        try:
            destination.write_bytes(download(WIKI.format(filename=filename)))
            cached += 1
        except Exception as error:
            print(f"HD art unavailable for {name}: {error}; caching Data Dragon icon instead.")
            try:
                destination.write_bytes(download(DDRAGON.format(item_id=item_id)))
                fallback += 1
            except Exception:
                destination.write_bytes(PLACEHOLDER)
                unavailable += 1
    print(f"Cached {cached + fallback + unavailable} new item images ({cached} HD, {fallback} fallback, {unavailable} placeholders).")


if __name__ == "__main__":
    main()
