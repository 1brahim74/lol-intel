import type { CounterRole } from "@/lib/api";
import type { ChampionNameMap } from "@/lib/champions";

/**
 * Curated lane pools for the Counter Finder. These control presentation only:
 * the API still returns every champion that cleared its statistical floor.
 * Names cover newly released champions whose Data Dragon numeric id may change
 * before this client is updated; known ids avoid a visual jump while names load.
 */
const TOP_IDS = new Set([
  2, 6, 8, 10, 14, 17, 19, 23, 24, 27, 31, 36, 39, 41, 43, 48, 54, 57,
  58, 62, 67, 72, 75, 77, 78, 79, 80, 82, 83, 84, 85, 86, 92, 98, 106, 107,
  114, 122, 126, 133, 150, 154, 157, 164, 223, 240, 266, 420, 516, 517,
  777, 799, 875, 887, 893, 897, 901,
]);

const MIDDLE_IDS = new Set([
  1, 3, 4, 7, 8, 10, 13, 18, 25, 31, 34, 38, 39, 42, 43, 44, 45, 50, 55,
  61, 63, 68, 69, 74, 75, 79, 80, 84, 86, 90, 91, 96, 99, 101, 103, 105,
  112, 115, 126, 127, 131, 134, 136, 142, 157, 161, 163, 166, 236, 238,
  245, 246, 268, 517, 518, 711, 777, 800, 887, 893, 901, 910, 950,
]);

const TOP_NAMES = new Set([
  "aatrox", "akali", "ambessa", "aurora", "camille", "cho'gath", "darius",
  "dr. mundo", "fiora", "gangplank", "garen", "gnar", "gragas", "gwen",
  "heimerdinger", "illaoi", "irelia", "jax", "jayce", "k'sante", "karma",
  "kayle", "kennen", "kled", "malphite", "maokai", "mordekaiser", "nasus",
  "olaf", "ornn", "pantheon", "poppy", "quinn", "renekton", "rengar", "riven",
  "rumble", "sett", "shen", "singed", "sion", "skarner", "smolder", "sylas",
  "tahm kench", "teemo", "trundle", "tryndamere", "twisted fate", "udyr", "urgot",
  "vayne", "vladimir", "volibear", "warwick", "wukong", "yasuo", "yone", "yorick",
  "zaahen", "zac",
]);

const MIDDLE_NAMES = new Set([
  "ahri", "akali", "akshan", "anivia", "annie", "aurelion sol", "aurora", "azir",
  "brand", "cassiopeia", "cho'gath", "corki", "diana", "ekko", "fizz", "galio",
  "garen", "gragas", "gwen", "heimerdinger", "hwei", "irelia", "jayce", "karma",
  "kassadin", "katarina", "kayle", "kog'maw", "leblanc", "lissandra", "locke",
  "lucian", "lux", "malphite", "malzahar", "mel", "morgana", "naafiri", "nasus",
  "neeko", "orianna", "pantheon", "qiyana", "rumble", "ryze", "smolder", "swain",
  "sylas", "syndra", "taliyah", "talon", "taric", "tristana", "twisted fate", "veigar",
  "vel'koz", "vex", "viktor", "vladimir", "xerath", "yasuo", "yone", "zed", "ziggs",
  "zoe",
]);

export function isPriorityLanePick(
  role: CounterRole,
  championId: number,
  champions: ChampionNameMap
): boolean {
  const ids = role === "TOP" ? TOP_IDS : MIDDLE_IDS;
  if (ids.has(championId)) return true;
  const name = champions[championId]?.name.toLocaleLowerCase();
  return name !== undefined && (role === "TOP" ? TOP_NAMES : MIDDLE_NAMES).has(name);
}
