"""Write web/src/data/spells.json and runes.json from Data Dragon.

Match rows carry summoner spell and rune ids; this maps them to icon files so
the history cards can draw them. Usage: python scripts/generate_spell_rune_data.py [version]
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "web" / "src" / "data"
CHAMPIONS = DATA / "champions.json"


def fetch(url: str):
    with urlopen(url, timeout=30) as response:
        return json.load(response)


def main() -> None:
    version = (
        sys.argv[1]
        if len(sys.argv) > 1
        else json.loads(CHAMPIONS.read_text(encoding="utf-8"))["version"]
    )
    base = f"https://ddragon.leagueoflegends.com/cdn/{version}/data/en_US"

    spells = {
        int(spell["key"]): {"name": spell["name"], "image": spell["image"]["full"]}
        for spell in fetch(f"{base}/summoner.json")["data"].values()
    }
    runes: dict[int, dict[str, str]] = {}
    for style in fetch(f"{base}/runesReforged.json"):
        for slot in style["slots"]:
            for rune in slot["runes"]:
                runes[int(rune["id"])] = {"name": rune["name"], "icon": rune["icon"]}

    for name, payload in (("spells", spells), ("runes", runes)):
        path = DATA / f"{name}.json"
        path.write_text(
            json.dumps(
                {"version": version, "items": dict(sorted(payload.items()))},
                ensure_ascii=False,
                indent=0,
            )
            + "\n",
            encoding="utf-8",
            newline="\n",
        )
        print(f"{len(payload)} {name} for patch {version} -> {path}")


if __name__ == "__main__":
    main()
