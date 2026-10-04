/**
 * Champion id -> name and portrait, from Data Dragon (Riot's public static data).
 *
 * The contract says `by_champion` returns `champion_id` only and that mapping
 * ids to names is the frontend's job, from Data Dragon — never from a Riot API
 * call. On any failure we fall back to `Champion {id}` and no portrait.
 *
 * The portrait costs no extra request: `champion.json` already carries the icon
 * filename next to the name, so both come out of the one fetch. The version is
 * captured with them because the icon URL is version-scoped.
 */

import championData from "@/data/champions.json";

const CDN_BASE = "https://ddragon.leagueoflegends.com/cdn";

export interface ChampionInfo {
  readonly name: string;
  /** Square portrait, or `null` when Data Dragon gave no usable filename. */
  readonly iconUrl: string | null;
}

/** Champion id -> name and portrait. Empty when Data Dragon was unreachable. */
export type ChampionNameMap = Readonly<Record<number, ChampionInfo>>;

/**
 * Return the Data Dragon snapshot bundled at build time. Runtime rendering no
 * longer depends on two third-party HTTP requests; the generator is rerun when
 * Riot adds a champion or publishes a new art version.
 */
export async function fetchChampionNames(): Promise<ChampionNameMap> {
  const map: Record<number, ChampionInfo> = {};
  for (const [key, champion] of Object.entries(championData.champions)) {
    map[Number(key)] = {
      name: champion.name,
      iconUrl: `${CDN_BASE}/${championData.version}/img/champion/${champion.image}`,
    };
  }
  return map;
}

/** Resolve a champion id to a display name, falling back to `Champion {id}`. */
export function championName(map: ChampionNameMap, championId: number): string {
  return map[championId]?.name ?? `Champion ${championId}`;
}

/** Resolve a champion id to its portrait URL, or `null` when unknown. */
export function championIconUrl(
  map: ChampionNameMap,
  championId: number
): string | null {
  return map[championId]?.iconUrl ?? null;
}

/** Stable, human-readable path segment used by indexable champion pages. */
export function championSlug(name: string): string {
  return name
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
}
