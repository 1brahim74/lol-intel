import json
import re
from pathlib import Path

import openpyxl


ROOT = Path(__file__).resolve().parents[1]
champions = json.loads((ROOT / "ddragon-champions.json").read_text(encoding="utf-8"))["data"]
items = json.loads((ROOT / "ddragon-items.json").read_text(encoding="utf-8"))["data"]
rune_styles = json.loads((ROOT / "ddragon-runes.json").read_text(encoding="utf-8"))
laning_facts = json.loads(
    (ROOT / "src" / "lol_intel" / "counters" / "champion_laning_facts.json").read_text(encoding="utf-8")
)

# Three historical workbook rows were blank. These were researched against the
# current kits before export so the page never presents an empty opponent plan.
# Written in the same plain lane-talk as the workbook tips, and checked against
# the Data Dragon kit text rather than copied from a third-party source.
MISSING_REVIEWED_NOTES = {
    (31, 517): "Hold Rupture until he commits with Abscond or Abduct (his E). If it misses, don't let him finish the two-cast engage. At 6 remember Hijack lets him steal Feast, so don't fight at low HP.",
    (31, 48): "Keep trades short and never stand inside Frozen Domain after he lands Chomp. Save Rupture to stop him running you down. At 6 don't all-in while Subjugate can steal your tank stats.",
    (31, 23): "Don't spend Rupture before he commits his Spinning Slash. Back off while his fury is high, and never try to Feast through Undying Rage. Farm with Q and punish once his dash or ult is down.",
}


def key(value: str) -> str:
    return "".join(char for char in value.lower() if char.isalnum())


champion_ids = {key(item["name"]): int(item["key"]) for item in champions.values()}
champion_names_by_id = {int(item["key"]): item["name"] for item in champions.values()}
item_ids = {}
for item_id, item in items.items():
    normalized = key(item["name"])
    numeric_id = int(item_id)
    candidate_is_rift = bool(item.get("maps", {}).get("11"))
    existing_id = item_ids.get(normalized)
    existing_is_rift = bool(items.get(str(existing_id), {}).get("maps", {}).get("11"))
    # Data Dragon includes Arena duplicates with the same display name. Prefer
    # the normal Summoner's Rift version even when its numeric id is larger.
    if existing_id is None or (candidate_is_rift and not existing_is_rift) or (
        candidate_is_rift == existing_is_rift and numeric_id < existing_id
    ):
        item_ids[normalized] = numeric_id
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

BOOT_IDS = {3006, 3008, 3009, 3020, 3047, 3111, 3117, 3158, 3173}
HEALING_THREATS = {
    key(name)
    for name in (
        "Aatrox", "Briar", "Darius", "Dr. Mundo", "Fiora", "Gwen", "Illaoi",
        "Nasus", "Olaf", "Renekton", "Swain", "Sylas", "Trundle", "Tryndamere",
        "Vladimir", "Volibear", "Warwick", "Yone", "Zac",
    )
}
TANKS = {
    key(name)
    for name in (
        "Cho'Gath", "Dr. Mundo", "K'Sante", "Malphite", "Maokai", "Ornn", "Poppy",
        "Shen", "Singed", "Sion", "Skarner", "Tahm Kench", "Zac",
    )
}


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


def counted_rows(path: Path, *, role_in_file: bool = False):
    rows = {}
    if not path.exists():
        return rows
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = line.split("|")
        if role_in_file:
            role, champion_id, opponent_id, value, count, extra = parts
            pair = (role, int(champion_id), int(opponent_id))
            rows.setdefault(pair, []).append((int(count), int(value), float(extra)))
        else:
            champion_id, opponent_id, value, count = parts
            pair = (int(champion_id), int(opponent_id))
            rows.setdefault(pair, []).append((int(count), int(value)))
    return rows


high_items = {
    role: counted_rows(ROOT / f"high_{'top' if role == 'TOP' else 'mid'}_matchup_items.tsv")
    for role in ("TOP", "MIDDLE")
}
boot_timings = counted_rows(ROOT / "high_matchup_boot_timings.tsv", role_in_file=True)


def champion_rune_rows():
    rows = {}
    source = ROOT / "high_champion_runes.tsv"
    if not source.exists():
        return rows
    for line in source.read_text(encoding="utf-8").splitlines():
        role, champion_id, keystone_id, primary_style, sub_style, packed_ids, count = line.split("|")
        rows.setdefault((role, int(champion_id)), []).append(
            (int(count), int(keystone_id), int(primary_style), int(sub_style), packed_ids)
        )
    return rows


def champion_item_rows():
    rows = {}
    source = ROOT / "high_champion_items.tsv"
    if not source.exists():
        return rows
    for line in source.read_text(encoding="utf-8").splitlines():
        role, champion_id, item_id, count = line.split("|")
        rows.setdefault((role, int(champion_id)), []).append((int(count), int(item_id)))
    return rows


def pair_difficulty_rows():
    rows = {}
    source = ROOT / "high_pair_difficulty.tsv"
    if not source.exists():
        return rows
    for line in source.read_text(encoding="utf-8").splitlines():
        role, champion_id, opponent_id, count, win_rate = line.split("|")
        rows[(role, int(champion_id), int(opponent_id))] = (int(count), float(win_rate))
    return rows


high_champion_runes = champion_rune_rows()
high_champion_items = champion_item_rows()
high_pair_difficulties = pair_difficulty_rows()


def text(row, columns, name):
    index = columns.get(name)
    return "" if index is None or row[index] is None else str(row[index])


def first_sentence(value: str, *, limit: int = 220) -> str:
    """A compact, display-safe explanation from Riot's static text."""
    value = re.sub(r"<[^>]+>", "", value)
    value = re.sub(r"\{\{[^}]+\}\}", "", value)
    value = re.sub(r"\s+", " ", value).strip()
    sentence = re.split(r"(?<=[.!?])\s+", value, maxsplit=1)[0]
    return sentence[:limit].rstrip(" ,;") + ("…" if len(sentence) > limit else "")


STAT_LABELS = {
    "FlatPhysicalDamageMod": "attack damage",
    "FlatMagicDamageMod": "ability power",
    "FlatHPPoolMod": "health",
    "FlatMPPoolMod": "mana",
    "FlatArmorMod": "armor",
    "FlatSpellBlockMod": "magic resistance",
    "PercentAttackSpeedMod": "attack speed",
    "FlatCritChanceMod": "critical strike chance",
    "PercentLifeStealMod": "life steal",
}


def item_stat_summary(item_id: int | None) -> str:
    data = items.get(str(item_id), {}) if item_id else {}
    stats = []
    for field, label in STAT_LABELS.items():
        value = data.get("stats", {}).get(field, 0)
        if not value:
            continue
        shown = f"{value * 100:g}%" if field.startswith("Percent") or field == "FlatCritChanceMod" else f"{value:g}"
        stats.append(f"{shown} {label}")
    # Data Dragon's plaintext is deliberately short, but includes item passives
    # where a naked stat list would not explain the spike.
    passive = first_sentence(data.get("plaintext", ""), limit=130)
    parts = []
    if stats:
        parts.append("It adds " + ", ".join(stats) + ".")
    if passive:
        parts.append(passive.rstrip(".") + ".")
    return " ".join(parts) or "It is a completed-item stat and passive spike."


def champion_laning_plan(
    *,
    owner_id: int,
    opponent: str,
    difficulty: str | None,
    guide_items: list[dict],
    boots: str,
    boots_timing: dict | None,
    enemy_note: str,
) -> dict:
    """Create a structured lane plan from current kit facts and reviewed notes.

    Difficulty says how the pair tends to begin, not that a player wins every
    fight. The exact ability/cooldown interaction remains in `enemy_note`, which
    is reviewed per pair in the workbooks.
    """
    fact = laning_facts["champions"].get(str(owner_id), {})
    owner = fact.get("name", "Your champion")
    basic = fact.get("basic", [])
    first_tool = basic[0] if basic else {"name": "first basic ability", "detail": ""}
    all_basics = ", ".join(ability["name"] for ability in basic) or "your basic abilities"
    ultimate = fact.get("ultimate", {"name": "ultimate", "detail": ""})

    if difficulty == "Easy":
        early = (
            f"You are favored, so contest the level-2 race when the wave lets you get there first. "
            f"Use {first_tool['name']} for one clean trade, then reset before {opponent} can turn it into a long fight. "
            "Favored does not mean every all-in is free: keep the minion wave and major cooldowns even."
        )
        mid = (
            f"Levels 3–5: you have {all_basics}. Look for repeatable short trades after {opponent}'s answer is spent; "
            "do not chase a low-value hit through a large enemy wave."
        )
    elif difficulty == "Hard":
        early = (
            f"Levels 1–2: do not take an equal-health all-in just because {first_tool['name']} is available. "
            f"Last-hit safely, use it to take a short return trade, and give up space rather than letting {opponent} start a full combo."
        )
        mid = (
            f"Levels 3–5: {all_basics} give you a complete pattern, but this is still a defensive lane at neutral health. "
            "Trade only after the enemy's key answer is down, after they use it on the wave, or when you have a clear wave, health, or jungle advantage."
        )
    else:
        early = (
            f"Levels 1–2: the lane is even. Fight for level 2 only if you reach it first, then use {first_tool['name']} for a short trade. "
            f"If {opponent} reaches the level first, back up until the experience is even."
        )
        mid = (
            f"Levels 3–5: {all_basics} give you your full basic pattern. "
            "Neither side wins every equal trade, so start only after the enemy's key cooldown is spent or when they must last-hit."
        )

    level_six = (
        f"Level 6+: {ultimate['name']} is your new all-in tool. {first_sentence(ultimate.get('detail', ''), limit=175)} "
        "Use the level-6 window when your ultimate is ready and the enemy cannot answer with their major cooldown; otherwise keep playing the earlier trade rule."
    )
    spikes = [
        {"label": "Level 3", "detail": f"This is your first complete basic-ability window: {all_basics}. It gives you a full trade pattern instead of a single-spell exchange."},
        {"label": "Level 6", "detail": level_six},
    ]
    first_item = next((item for item in guide_items if item.get("id")), None)
    if first_item:
        spikes.append({
            "label": f"First item: {first_item['name']}",
            "detail": f"This is the first reliable item power spike. {item_stat_summary(first_item['id'])} Buy it before forcing the longer trades this matchup asks for.",
        })
    if boots_timing:
        spikes.append({
            "label": f"Boots: {boots}",
            "detail": f"High-rank players usually complete these {boots_timing['priority']} (median {boots_timing['median_minute']:.1f} minutes). This timing matters because movement and the boot's defensive or offensive stat change how reliably you can enter and leave trades.",
        })
    return {
        "summary": f"{owner} into {opponent}: {difficulty or 'unrated'} lane. The reviewed opponent interaction below decides the exact trigger; the level windows tell you when to look for it.",
        "windows": [
            {"label": "Levels 1–2", "detail": early},
            {"label": "Levels 3–5", "detail": mid},
            {"label": "Level 6+", "detail": level_six},
        ],
        "spikes": spikes,
        "enemy_answer": enemy_note,
        "source": f"Reviewed matchup note plus Riot Data Dragon {laning_facts['version']}",
    }


def anti_heal_recommendation(owner: str, opponent: str, note: str, core: str):
    lowered = note.lower()
    negative = (
        "not buy", "not needed", "not essential", "not very effective", "low early sustain",
        "low sustain", "optional", "reassess",
    )
    positive = (
        "bramble", "executioner", "oblivion", "anti-heal", "grievous", "healing changes",
        "healing decides", "becomes important", "buy after", "required",
    )
    if key(opponent) not in HEALING_THREATS or any(token in lowered for token in negative):
        return "", None
    if not any(token in lowered for token in positive):
        return "", None
    if "bramble" in lowered:
        item_name = "Bramble Vest"
    elif "executioner" in lowered:
        item_name = "Executioner's Calling"
    elif "oblivion" in lowered:
        item_name = "Oblivion Orb"
    else:
        core_lower = core.lower()
        if any(token in core_lower for token in ("malignance", "blackfire", "lich bane", "shadowflame", "rabadon", "luden", "stormsurge")):
            item_name = "Oblivion Orb"
        elif key(owner) in TANKS:
            item_name = "Bramble Vest"
        else:
            item_name = "Executioner's Calling"
    item = {"name": item_name, "id": item_ids.get(key(item_name))}
    guidance = f"Consider {item_name} after your first major component if {opponent}'s healing is deciding extended trades."
    return guidance, item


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
        "primary_style": styles_by_id.get(rune_style_by_id.get(runes.get(primary_name, {}).get("id"))),
        "primary_runes": [],
        "secondary_style": styles.get(secondary_tree) if secondary_tree else None,
        "secondary": [runes[name] for name in secondary_names if name in runes],
    }


def full_perk_row(role: str, champion_id: int, opponent_id: int, keystone_id: int | None = None):
    for perk_count, packed_ids in sorted(high_perks[role].get((champion_id, opponent_id), ()), reverse=True):
        rune_ids = [int(value) for value in packed_ids.strip("{}").split(",")]
        known_ids = [rune_id for rune_id in rune_ids if rune_id in runes_by_id]
        if keystone_id is not None and keystone_id not in known_ids:
            continue
        primary_id = rune_style_by_id.get(keystone_id) if keystone_id is not None else None
        if primary_id is None and known_ids:
            primary_id = rune_style_by_id.get(known_ids[0])
        primary = [runes_by_id[rune_id] for rune_id in known_ids if rune_style_by_id.get(rune_id) == primary_id and rune_id != keystone_id]
        secondary_ids = [rune_style_by_id.get(rune_id) for rune_id in known_ids if rune_style_by_id.get(rune_id) != primary_id]
        secondary_id = max(set(secondary_ids), key=secondary_ids.count) if secondary_ids else None
        secondary = [runes_by_id[rune_id] for rune_id in known_ids if rune_style_by_id.get(rune_id) == secondary_id]
        if len(primary) >= 3 and len(secondary) >= 2:
            return perk_count, primary[:3], styles_by_id.get(secondary_id), secondary[:2]
    return None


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

    full = full_perk_row(role, champion_id, opponent_id, keystone["id"])
    if full:
        perk_count, primary_runes, inferred_secondary_style, secondary = full
        if perk_count >= HIGH_RUNE_MIN_SAMPLE:
            return {
                "primary": keystone,
                "primary_style": styles_by_id.get(rune_style_by_id.get(keystone["id"])),
                "primary_runes": primary_runes,
                "secondary_style": inferred_secondary_style or secondary_style,
                "secondary": secondary,
                "source": "high_pair",
                "sample_n": perk_count,
            }
    return None


def champion_rune_plan(role: str, champion_id: int):
    """The champion's most-played complete rune page."""
    for count, keystone_id, primary_id, secondary_id, packed_ids in sorted(
        high_champion_runes.get((role, champion_id), ()), reverse=True
    ):
        rune_ids = [int(value) for value in packed_ids.strip("{}").split(",")]
        primary_runes = [
            runes_by_id[rune_id]
            for rune_id in rune_ids
            if rune_id in runes_by_id
            and rune_style_by_id.get(rune_id) == primary_id
            and rune_id != keystone_id
        ]
        secondary_runes = [
            runes_by_id[rune_id]
            for rune_id in rune_ids
            if rune_id in runes_by_id and rune_style_by_id.get(rune_id) == secondary_id
        ]
        if keystone_id in runes_by_id and len(primary_runes) >= 3 and len(secondary_runes) >= 2:
            return {
                "primary": runes_by_id[keystone_id],
                "primary_style": styles_by_id.get(primary_id),
                "primary_runes": primary_runes[:3],
                "secondary_style": styles_by_id.get(secondary_id),
                "secondary": secondary_runes[:2],
                "sample_n": count,
                "source": "high_champion_override",
            }
    return None


def spreadsheet_or_thin_rune_plan(role: str, champion_id: int, opponent_id: int, keystone: str, secondary: str):
    plan = spreadsheet_rune_plan(keystone, secondary)
    keystone_id = plan["primary"]["id"] if plan["primary"] else None
    full = full_perk_row(role, champion_id, opponent_id, keystone_id)
    if full:
        perk_count, primary_runes, secondary_style, secondary_runes = full
        plan["primary_runes"] = primary_runes
        if len(plan["secondary"]) < 2:
            plan["secondary_style"] = secondary_style
            plan["secondary"] = secondary_runes
        plan["sample_n"] = perk_count
        plan["source"] = "spreadsheet_with_pair_fill"
    if len(plan["primary_runes"]) < 3 or len(plan["secondary"]) < 2:
        wanted_keystone = plan["primary"]["id"] if plan["primary"] else None
        wanted_secondary = plan["secondary_style"]["id"] if plan["secondary_style"] else None
        champion_rows = sorted(high_champion_runes.get((role, champion_id), ()), reverse=True)
        exact_rows = [row for row in champion_rows if wanted_keystone is None or row[1] == wanted_keystone]
        primary_style_id = plan["primary_style"]["id"] if plan.get("primary_style") else None
        compatible_rows = [row for row in champion_rows if row[2] == primary_style_id]
        for count, keystone_id, primary_id, secondary_id, packed_ids in [*exact_rows, *compatible_rows]:
            rune_ids = [int(value) for value in packed_ids.strip("{}").split(",")]
            primary_runes = [
                runes_by_id[rune_id] for rune_id in rune_ids
                if rune_id in runes_by_id and rune_style_by_id.get(rune_id) == primary_id and rune_id != keystone_id
            ]
            secondary_runes = [
                runes_by_id[rune_id] for rune_id in rune_ids
                if rune_id in runes_by_id and rune_style_by_id.get(rune_id) == secondary_id
            ]
            if len(plan["primary_runes"]) < 3 and len(primary_runes) >= 3:
                plan["primary_runes"] = primary_runes[:3]
                plan["primary_style"] = styles_by_id.get(primary_id)
            if len(plan["secondary"]) < 2 and len(secondary_runes) >= 2 and (wanted_secondary is None or wanted_secondary == secondary_id):
                plan["secondary"] = secondary_runes[:2]
                plan["secondary_style"] = styles_by_id.get(secondary_id)
            if len(plan["primary_runes"]) >= 3 and len(plan["secondary"]) >= 2:
                plan["sample_n"] = max(plan.get("sample_n") or 0, count)
                plan["source"] = "spreadsheet_with_champion_fill"
                break
    if len(plan["primary_runes"]) < 3 or len(plan["secondary"]) < 2:
        champion_rows = sorted(high_champion_runes.get((role, champion_id), ()), reverse=True)
        if champion_rows:
            count, keystone_id, primary_id, secondary_id, packed_ids = champion_rows[0]
            rune_ids = [int(value) for value in packed_ids.strip("{}").split(",")]
            primary_runes = [
                runes_by_id[rune_id] for rune_id in rune_ids
                if rune_id in runes_by_id and rune_style_by_id.get(rune_id) == primary_id and rune_id != keystone_id
            ]
            secondary_runes = [
                runes_by_id[rune_id] for rune_id in rune_ids
                if rune_id in runes_by_id and rune_style_by_id.get(rune_id) == secondary_id
            ]
            if keystone_id in runes_by_id and len(primary_runes) >= 3 and len(secondary_runes) >= 2:
                plan = {
                    "primary": runes_by_id[keystone_id],
                    "primary_style": styles_by_id.get(primary_id),
                    "primary_runes": primary_runes[:3],
                    "secondary_style": styles_by_id.get(secondary_id),
                    "secondary": secondary_runes[:2],
                    "sample_n": count,
                    "source": "high_champion_override",
                }
    if "source" not in plan:
        plan["sample_n"] = None
        plan["source"] = "spreadsheet"
    return plan


def completed_items_from_rows(rows):
    choices = []
    for count, item_id in sorted(rows, reverse=True):
        data = items.get(str(item_id), {})
        gold = int(data.get("gold", {}).get("total", 0))
        if item_id in BOOT_IDS or gold < 2000 or data.get("into") or not data.get("maps", {}).get("11"):
            continue
        name = data.get("name")
        if name and all(choice["id"] != item_id for choice in choices):
            choices.append({"name": name, "id": item_id, "sample_n": count})
        if len(choices) == 3:
            break
    return choices


def completed_item_plan(role: str, champion_id: int, opponent_id: int):
    pair_choices = completed_items_from_rows(high_items[role].get((champion_id, opponent_id), ()))
    if len(pair_choices) >= 2:
        return pair_choices, "high_pair"
    champion_choices = completed_items_from_rows(high_champion_items.get((role, champion_id), ()))
    return champion_choices, "high_champion"


def item_asset(item_id: int | None, fallback_name: str = "Unknown item"):
    data = items.get(str(item_id), {}) if item_id else {}
    return {"name": data.get("name", fallback_name), "id": item_id}


def direct_recipe_components(item_id: int | None):
    """Immediate purchasable inputs for one completed Summoner's Rift item."""
    if item_id is None:
        return []
    item = items.get(str(item_id), {})
    component_ids = [
        int(component_id)
        for component_id in item.get("from", ())
        if items.get(str(component_id), {}).get("maps", {}).get("11")
    ]
    return [item_asset(component_id) for component_id in component_ids]


def component_path(items_for_guide, boots_item, anti_heal_item, source: str):
    """Build recipes for the selected high-rank core, plus any matchup purchase."""
    groups = []
    for index, item in enumerate(items_for_guide):
        if not item.get("id"):
            continue
        groups.append({
            "label": f"Core item {index + 1}",
            "target": item_asset(item["id"], item["name"]),
            "components": direct_recipe_components(item["id"]),
            "situational": False,
        })
    if boots_item.get("id"):
        groups.append({
            "label": "Boots",
            "target": item_asset(boots_item["id"], boots_item["name"]),
            "components": direct_recipe_components(boots_item["id"]),
            "situational": False,
        })
    if anti_heal_item and anti_heal_item.get("id"):
        groups.append({
            "label": "Situational anti-heal",
            "target": item_asset(anti_heal_item["id"], anti_heal_item["name"]),
            "components": direct_recipe_components(anti_heal_item["id"]),
            "situational": True,
        })
    return {"source": source, "groups": groups}


def boot_plan(role: str, champion_id: int, opponent_id: int, spreadsheet_boots: str):
    rows = sorted(boot_timings.get((role, champion_id, opponent_id), ()), reverse=True)
    spreadsheet_id = item_ids.get(key(spreadsheet_boots))
    selected = next((row for row in rows if row[1] == spreadsheet_id), rows[0] if rows else None)
    if selected:
        count, item_id, median_minute = selected
        data = items.get(str(item_id), {})
        name = data.get("name", spreadsheet_boots)
        priority = "early" if median_minute <= 10 else "around the first completed item" if median_minute <= 15 else "after the first completed item"
        return name, {"name": name, "id": item_id}, {"median_minute": median_minute, "sample_n": count, "priority": priority}
    return spreadsheet_boots, {"name": spreadsheet_boots, "id": spreadsheet_id}, None


def observed_boot_plan(role: str, champion_id: int, opponent_id: int):
    """Choose boots from pair data, falling back to the champion's own sample."""
    pair_rows = high_items[role].get((champion_id, opponent_id), ())
    champion_rows = high_champion_items.get((role, champion_id), ())
    rows = pair_rows if any(item_id in BOOT_IDS for _, item_id in pair_rows) else champion_rows
    selected = max(
        ((count, item_id) for count, item_id in rows if item_id in BOOT_IDS),
        default=None,
    )
    if selected is None:
        existing = next(
            (
                guide
                for guide_key, guide in guides.items()
                if guide_key.startswith(f"{role}:{champion_id}:")
                and guide.get("boots_item", {}).get("id")
            ),
            None,
        )
        if existing:
            return existing["boots"], existing["boots_item"], None
        return "Boots", {"name": "Boots", "id": None}, None
    _, item_id = selected
    return boot_plan(role, champion_id, opponent_id, items[str(item_id)]["name"])


def normalize_difficulty(value: str):
    lowered = value.lower()
    if any(token in lowered for token in ("hard", "unfav", "difficult")):
        return "Hard"
    if any(token in lowered for token in ("favored", "favour", "easy")):
        return "Easy"
    if value:
        return "Skill / balanced"
    return None


def guide_difficulty(role: str, champion_id: int, opponent_id: int, spreadsheet_value: str):
    normalized = normalize_difficulty(spreadsheet_value)
    if normalized:
        return normalized
    observed = high_pair_difficulties.get((role, champion_id, opponent_id))
    if observed and observed[0] >= HIGH_RUNE_MIN_SAMPLE:
        win_rate = observed[1]
        return "Easy" if win_rate >= 0.52 else "Hard" if win_rate < 0.48 else "Skill / balanced"
    return None


guides = {}


def add_guide(role: str, owner: str, opponent: str, row, columns):
    owner_id = champion_ids.get(key(owner))
    opponent_id = champion_ids.get(key(opponent))
    if owner_id is None or opponent_id is None or owner_id == opponent_id:
        return
    core = text(row, columns, "Most common completed-item core") or text(row, columns, "Core Build Adjustment")
    item_names = [part.strip() for part in core.split("->") if part.strip()]
    guide_items = [{"name": name, "id": item_ids.get(key(name))} for name in item_names]
    observed_items, observed_item_source = completed_item_plan(role, owner_id, opponent_id)
    item_source = "spreadsheet"
    if len([item for item in guide_items if item["id"]]) < 2 and len(observed_items) >= 2:
        guide_items = observed_items
        core = " -> ".join(item["name"] for item in guide_items)
        item_source = observed_item_source
    keystone = text(row, columns, "Keystone Rune")
    secondary = text(row, columns, "Secondary Rune Tree (key runes)")
    rune_plan = high_pair_rune_plan(role, owner_id, opponent_id) or spreadsheet_or_thin_rune_plan(
        role, owner_id, opponent_id, keystone, secondary
    )
    if (
        not rune_plan.get("primary")
        or len(rune_plan.get("primary_runes", ())) < 3
        or len(rune_plan.get("secondary", ())) < 2
    ):
        rune_plan = champion_rune_plan(role, owner_id) or rune_plan
    spreadsheet_boots = text(row, columns, "Most common boots") or text(row, columns, "Boots")
    boots, boots_item, boots_timing = boot_plan(role, owner_id, opponent_id, spreadsheet_boots)
    if not boots_item.get("id"):
        observed_boots = observed_boot_plan(role, owner_id, opponent_id)
        if observed_boots[1].get("id"):
            boots, boots_item, boots_timing = observed_boots
    anti_heal = text(row, columns, "Anti-Heal Timing") or text(row, columns, "Sustain/Defensive Item Note")
    anti_heal, anti_heal_item = anti_heal_recommendation(owner, opponent, anti_heal, core)
    difficulty = guide_difficulty(role, owner_id, opponent_id, text(row, columns, "Matchup Difficulty"))
    tip = (
        text(row, columns, "Detailed Laning Plan")
        or text(row, columns, "Key Laning Tip")
        or MISSING_REVIEWED_NOTES.get((owner_id, opponent_id), "")
    )
    guides[f"{role}:{owner_id}:{opponent_id}"] = {
        "difficulty": difficulty,
        "keystone": keystone,
        "secondary": secondary,
        "runes": rune_plan,
        "boots": boots,
        "boots_item": boots_item,
        "boots_timing": boots_timing,
        "core": core,
        "items": guide_items,
        "anti_heal": anti_heal,
        "anti_heal_item": anti_heal_item,
        "component_path": component_path(guide_items, boots_item, anti_heal_item, item_source),
        "tip": tip,
        "laning_plan": champion_laning_plan(
            owner_id=owner_id,
            opponent=opponent,
            difficulty=difficulty,
            guide_items=guide_items,
            boots=boots,
            boots_timing=boots_timing,
            enemy_note=tip,
        ),
    }


def add_observed_guide(role: str, owner_id: int, opponent_id: int):
    """Add build metadata for a pair absent from the reviewed workbooks.

    This deliberately creates no matchup prose. The player-facing lane advice
    for these records comes from the separately maintained hand-written JSON.
    """
    guide_key = f"{role}:{owner_id}:{opponent_id}"
    if owner_id == opponent_id or guide_key in guides:
        return
    owner = champion_names_by_id.get(owner_id)
    opponent = champion_names_by_id.get(opponent_id)
    if owner is None or opponent is None:
        return

    guide_items, item_source = completed_item_plan(role, owner_id, opponent_id)
    core = " -> ".join(item["name"] for item in guide_items)
    rune_plan = (
        high_pair_rune_plan(role, owner_id, opponent_id)
        or champion_rune_plan(role, owner_id)
        or spreadsheet_or_thin_rune_plan(role, owner_id, opponent_id, "", "")
    )
    boots, boots_item, boots_timing = observed_boot_plan(role, owner_id, opponent_id)
    difficulty = guide_difficulty(role, owner_id, opponent_id, "")
    guides[guide_key] = {
        "difficulty": difficulty,
        "keystone": rune_plan["primary"]["name"] if rune_plan.get("primary") else "",
        "secondary": rune_plan["secondary_style"]["name"] if rune_plan.get("secondary_style") else "",
        "runes": rune_plan,
        "boots": boots,
        "boots_item": boots_item,
        "boots_timing": boots_timing,
        "core": core,
        "items": guide_items,
        "anti_heal": "",
        "anti_heal_item": None,
        "component_path": component_path(guide_items, boots_item, None, item_source),
        "tip": "",
        "laning_plan": champion_laning_plan(
            owner_id=owner_id,
            opponent=opponent,
            difficulty=difficulty,
            guide_items=guide_items,
            boots=boots,
            boots_timing=boots_timing,
            enemy_note="Use the hand-written lane note below.",
        ),
    }


def add_owner_sheet(sheet, role: str):
    owner = str(next(sheet.iter_rows(min_row=1, max_row=1, values_only=True))[0]).split(" vs. ")[0]
    if champion_ids.get(key(owner)) is None:
        return
    headers = next(sheet.iter_rows(min_row=3, max_row=3, values_only=True))
    columns = {str(value): index for index, value in enumerate(headers) if value}
    for row in sheet.iter_rows(min_row=4, values_only=True):
        if not row or not row[0] or "(mirror)" in str(row[0]):
            continue
        add_guide(role, owner, str(row[0]), row, columns)


def add_fixed_opponent_sheet(sheet, role: str, opponent: str):
    headers = next(sheet.iter_rows(min_row=3, max_row=3, values_only=True))
    columns = {str(value): index for index, value in enumerate(headers) if value}
    for row in sheet.iter_rows(min_row=4, values_only=True):
        if not row or not row[0] or "(mirror)" in str(row[0]):
            continue
        add_guide(role, str(row[0]), opponent, row, columns)


for folder, role in ((ROOT / "matchup toplane", "TOP"), (ROOT / "matchup midlane", "MIDDLE")):
    for workbook_path in folder.glob("*_matchup_cheatsheet.xlsx"):
        if workbook_path.name.startswith("~$"):
            continue
        workbook = openpyxl.load_workbook(workbook_path, read_only=True, data_only=True)
        add_owner_sheet(workbook.active, role)
        if role == "TOP" and workbook_path.stem == "varus_matchup_cheatsheet" and "Against Varus" in workbook.sheetnames:
            add_fixed_opponent_sheet(workbook["Against Varus"], role, "Varus")

# These champions cleared the mid-lane play-rate review after the original
# 58-champion workbook set was finished. High-rank pair data already exists for
# them, so fill only the build metadata here. Their tips remain hand-written in
# guide_text/middle.json.
MIDDLE_EXPANSION_IDS = {10, 31, 75, 86, 96, 236, 887}
middle_pool_ids = {
    int(part)
    for guide_key in guides
    if guide_key.startswith("MIDDLE:")
    for part in guide_key.split(":")[1:]
} | MIDDLE_EXPANSION_IDS
for owner_id in sorted(middle_pool_ids):
    for opponent_id in sorted(middle_pool_ids):
        if owner_id in MIDDLE_EXPANSION_IDS or opponent_id in MIDDLE_EXPANSION_IDS:
            add_observed_guide("MIDDLE", owner_id, opponent_id)

target = ROOT / "src" / "lol_intel" / "counters" / "matchup_guides.json"
target.write_text(json.dumps(guides, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
print(f"wrote {len(guides)} guides to {target}")
