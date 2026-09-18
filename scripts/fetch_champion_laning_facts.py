"""Fetch the current champion-kit facts used by the matchup-guide exporter.

The reviewed sheets own the matchup-specific judgement.  This file adds the
mechanics that explain *why* a level or item window matters, from Riot's
versioned Data Dragon champion payloads.  Keeping the fetched, reduced facts in
the repository makes a guide rebuild deterministic and keeps the API offline.
"""

from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]
VERSION = json.loads((ROOT / "ddragon-champions.json").read_text(encoding="utf-8"))["version"]
CHAMPIONS = json.loads((ROOT / "ddragon-champions.json").read_text(encoding="utf-8"))["data"]
GUIDES = json.loads((ROOT / "src" / "lol_intel" / "counters" / "matchup_guides.json").read_text(encoding="utf-8"))
TARGET = ROOT / "src" / "lol_intel" / "counters" / "champion_laning_facts.json"


def clean(value: str) -> str:
    value = re.sub(r"<[^>]+>", "", value)
    value = re.sub(r"\{\{[^}]+\}\}", "", value)
    return re.sub(r"\s+", " ", value).strip()


ids_needed = {int(key.split(":")[1]) for key in GUIDES}
names_needed = [
    champion["id"]
    for champion in CHAMPIONS.values()
    if int(champion["key"]) in ids_needed
]


def fetch(name: str) -> tuple[str, dict]:
    url = f"https://ddragon.leagueoflegends.com/cdn/{VERSION}/data/en_US/champion/{name}.json"
    with urlopen(url, timeout=30) as response:  # noqa: S310 - versioned Riot CDN
        champion = json.load(response)["data"][name]
    spells = champion["spells"]
    return str(champion["key"]), {
        "name": champion["name"],
        "passive": {"name": champion["passive"]["name"], "detail": clean(champion["passive"]["description"])},
        "basic": [
            {"name": spell["name"], "detail": clean(spell["description"])}
            for spell in spells[:3]
        ],
        "ultimate": {"name": spells[3]["name"], "detail": clean(spells[3]["description"])},
    }


with ThreadPoolExecutor(max_workers=8) as pool:
    facts = dict(pool.map(fetch, names_needed))

TARGET.write_text(
    json.dumps({"version": VERSION, "source": "Riot Data Dragon", "champions": facts}, ensure_ascii=False, separators=(",", ":")),
    encoding="utf-8",
)
print(f"wrote {len(facts)} champion facts for patch {VERSION} to {TARGET}")
