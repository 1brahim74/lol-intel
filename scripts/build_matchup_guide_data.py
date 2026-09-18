import json
from pathlib import Path

import openpyxl


ROOT = Path(__file__).resolve().parents[1]
champions = json.loads((ROOT / "ddragon-champions.json").read_text(encoding="utf-8"))["data"]
items = json.loads((ROOT / "ddragon-items.json").read_text(encoding="utf-8"))["data"]


def key(value: str) -> str:
    return "".join(char for char in value.lower() if char.isalnum())


champion_ids = {key(item["name"]): int(item["key"]) for item in champions.values()}
item_ids = {key(item["name"]): int(item_id) for item_id, item in items.items()}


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
            anti_heal = text(row, columns, "Anti-Heal Timing") or text(row, columns, "Sustain/Defensive Item Note")
            guides[f"{role}:{owner_id}:{opponent_id}"] = {
                "keystone": text(row, columns, "Keystone Rune"),
                "secondary": text(row, columns, "Secondary Rune Tree (key runes)"),
                "boots": text(row, columns, "Most common boots") or text(row, columns, "Boots"),
                "core": core,
                "items": [{"name": name, "id": item_ids.get(key(name))} for name in item_names],
                "anti_heal": anti_heal,
                "anti_heal_item": anti_heal_item(anti_heal, core),
                "tip": text(row, columns, "Detailed Laning Plan") or text(row, columns, "Key Laning Tip"),
            }

target = ROOT / "src" / "lol_intel" / "counters" / "matchup_guides.json"
target.write_text(json.dumps(guides, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
print(f"wrote {len(guides)} guides to {target}")
