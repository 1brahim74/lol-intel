import json
from pathlib import Path

import openpyxl


ROOT = Path(__file__).resolve().parents[1]
champions = json.loads((ROOT / "ddragon-champions.json").read_text(encoding="utf-8"))["data"]
items = json.loads((ROOT / "ddragon-items.json").read_text(encoding="utf-8"))["data"]
rune_styles = json.loads((ROOT / "ddragon-runes.json").read_text(encoding="utf-8"))


def key(value: str) -> str:
    return "".join(char for char in value.lower() if char.isalnum())


champion_ids = {key(item["name"]): int(item["key"]) for item in champions.values()}
item_ids = {key(item["name"]): int(item_id) for item_id, item in items.items()}
runes = {
    rune["name"]: {"id": int(rune["id"]), "name": rune["name"], "icon": rune["icon"]}
    for style in rune_styles
    for slot in style["slots"]
    for rune in slot["runes"]
}
styles = {
    style["name"]: {"id": int(style["id"]), "name": style["name"], "icon": style["icon"]}
    for style in rune_styles
}
runes_by_id = {asset["id"]: asset for asset in runes.values()}
styles_by_id = {asset["id"]: asset for asset in styles.values()}
rune_style_by_id = {
    int(rune["id"]): int(style["id"])
    for style in rune_styles
    for slot in style["slots"]
    for rune in slot["runes"]
}
HIGH_RUNE_MIN_SAMPLE = 5


def high_rune_rows(role: str, name: str):
    source = ROOT / f"high_{'top' if role == 'TOP' else 'mid'}_matchup_{name}.tsv"
    rows = {}
    for line in source.read_text(encoding="utf-8").splitlines():
        champion_id, opponent_id, value, count = line.split("|")
        rows.setdefault((int(champion_id), int(opponent_id)), []).append((int(count), value))
    return rows


high_keystones = {role: high_rune_rows(role, "keystones") for role in ("TOP", "MIDDLE")}
high_substyles = {role: high_rune_rows(role, "substyles") for role in ("TOP", "MIDDLE")}
high_perks = {role: high_rune_rows(role, "perks") for role in ("TOP", "MIDDLE")}


def text(row, columns, name):
    index = columns.get(name)
    return "" if index is None or row[index] is None else str(row[index])


def anti_heal_item(note: str, core: str):
    lowered = note.lower()
    if not any(token in lowered for token in ("bramble", "executioner", "oblivion", "anti-heal", "grievous", "healing decides", "sustain")):
        return None
    if "not buy by default" in lowered or "not needed" in lowered or "optional" in lowered:
        return None
    if "bramble" in lowered:
        return {"name": "Bramble Vest", "id": item_ids.get(key("Bramble Vest"))}
    if "executioner" in lowered:
        return {"name": "Executioner's Calling", "id": item_ids.get(key("Executioner's Calling"))}
    if "oblivion" in lowered:
        return {"name": "Oblivion Orb", "id": item_ids.get(key("Oblivion Orb"))}
    core_lower = core.lower()
    if any(token in core_lower for token in ("malignance", "blackfire", "lich bane", "shadowflame", "rabadon")):
        return {"name": "Oblivion Orb", "id": item_ids.get(key("Oblivion Orb"))}
    if any(token in core_lower for token in ("stridebreaker", "eclipse", "youmuu", "voltaic", "trinity")):
        return {"name": "Executioner's Calling", "id": item_ids.get(key("Executioner's Calling"))}
    return {"name": "Bramble Vest", "id": item_ids.get(key("Bramble Vest"))}


def without_sample(value: str) -> str:
    return value.split(" (n=")[0].strip()


def spreadsheet_rune_plan(keystone: str, secondary: str):
    primary_name = without_sample(keystone)
    secondary_tree = next((name for name in styles if f"{name}:" in secondary), None)
    secondary_names = []
    if secondary_tree:
        after_tree = secondary.split(f"{secondary_tree}:", 1)[1]
        secondary_names = [name.strip() for name in after_tree.split(",")]
    return {
        "primary": runes.get(primary_name),
        "secondary_style": styles.get(secondary_tree) if secondary_tree else None,
        "secondary": [runes[name] for name in secondary_names if name in runes],
    }


def high_pair_rune_plan(role: str, champion_id: int, opponent_id: int):
    pair = (champion_id, opponent_id)
    keystone_rows = high_keystones[role].get(pair, ())
    if not keystone_rows:
        return None
    keystone_count, keystone_id = max(keystone_rows)
    keystone = runes_by_id.get(int(keystone_id))
    if keystone is None or keystone_count < HIGH_RUNE_MIN_SAMPLE:
        return None

    style_rows = high_substyles[role].get(pair, ())
    if not style_rows:
        return None
    style_count, style_id = max(style_rows)
    secondary_style = styles_by_id.get(int(style_id))
    if secondary_style is None or style_count < HIGH_RUNE_MIN_SAMPLE:
        return None

    for perk_count, packed_ids in sorted(high_perks[role].get(pair, ()), reverse=True):
        if perk_count < HIGH_RUNE_MIN_SAMPLE:
            break
        rune_ids = [int(value) for value in packed_ids.strip("{}").split(",")]
        secondary = [runes_by_id[rune_id] for rune_id in rune_ids if rune_id in runes_by_id and rune_style_by_id.get(rune_id) == secondary_style["id"]]
        if len(secondary) >= 2:
            return {"primary": keystone, "secondary_style": secondary_style, "secondary": secondary[:2], "source": "high_pair"}
    return None


guides = {}
for folder, role in ((ROOT / "matchup toplane", "TOP"), (ROOT / "matchup midlane", "MIDDLE")):
    for workbook_path in folder.glob("*_matchup_cheatsheet.xlsx"):
        if workbook_path.name.startswith("~$"):
            continue
        sheet = openpyxl.load_workbook(workbook_path, read_only=True, data_only=True).active
        owner = str(next(sheet.iter_rows(min_row=1, max_row=1, values_only=True))[0]).split(" vs. ")[0]
        owner_id = champion_ids.get(key(owner))
        if owner_id is None:
            continue
        headers = next(sheet.iter_rows(min_row=3, max_row=3, values_only=True))
        columns = {str(value): index for index, value in enumerate(headers) if value}
        for row in sheet.iter_rows(min_row=4, values_only=True):
            if not row or not row[0] or "(mirror)" in str(row[0]):
                continue
            opponent_id = champion_ids.get(key(str(row[0])))
            if opponent_id is None:
                continue
            core = text(row, columns, "Most common completed-item core") or text(row, columns, "Core Build Adjustment")
            item_names = [part.strip() for part in core.split("->") if part.strip()]
            keystone = text(row, columns, "Keystone Rune")
            secondary = text(row, columns, "Secondary Rune Tree (key runes)")
            boots = text(row, columns, "Most common boots") or text(row, columns, "Boots")
            anti_heal = text(row, columns, "Anti-Heal Timing") or text(row, columns, "Sustain/Defensive Item Note")
            guides[f"{role}:{owner_id}:{opponent_id}"] = {
                "keystone": keystone,
                "secondary": secondary,
                "runes": high_pair_rune_plan(role, owner_id, opponent_id) or {**spreadsheet_rune_plan(keystone, secondary), "source": "spreadsheet"},
                "boots": boots,
                "boots_item": {"name": boots, "id": item_ids.get(key(boots))},
                "core": core,
                "items": [{"name": name, "id": item_ids.get(key(name))} for name in item_names],
                "anti_heal": anti_heal,
                "anti_heal_item": anti_heal_item(anti_heal, core),
                "tip": text(row, columns, "Detailed Laning Plan") or text(row, columns, "Key Laning Tip"),
            }

target = ROOT / "src" / "lol_intel" / "counters" / "matchup_guides.json"
target.write_text(json.dumps(guides, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
print(f"wrote {len(guides)} guides to {target}")
