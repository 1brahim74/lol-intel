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

const VERSIONS_URL = "https://ddragon.leagueoflegends.com/api/versions.json";
const CDN_BASE = "https://ddragon.leagueoflegends.com/cdn";

function championDataUrl(version: string): string {
  return `${CDN_BASE}/${version}/data/en_US/champion.json`;
}

interface DataDragonChampion {
  id: string;
  key: string;
  name: string;
  image?: { full?: string };
}

interface DataDragonChampionResponse {
  data: Record<string, DataDragonChampion>;
}

export interface ChampionInfo {
  readonly name: string;
  /** Square portrait, or `null` when Data Dragon gave no usable filename. */
  readonly iconUrl: string | null;
}

/** Champion id -> name and portrait. Empty when Data Dragon was unreachable. */
export type ChampionNameMap = Readonly<Record<number, ChampionInfo>>;

/**
 * Fetch the latest Data Dragon champion list and index it by numeric key.
 * Returns an empty map on any failure, so callers always fall back safely.
 */
export async function fetchChampionNames(): Promise<ChampionNameMap> {
  try {
    const versionsResponse = await fetch(VERSIONS_URL);
    if (!versionsResponse.ok) return {};

    const versions: unknown = await versionsResponse.json();
    if (!Array.isArray(versions) || typeof versions[0] !== "string") return {};
    const version = versions[0];

    const championsResponse = await fetch(championDataUrl(version));
    if (!championsResponse.ok) return {};

    const payload = (await championsResponse.json()) as DataDragonChampionResponse;
    if (!payload || typeof payload !== "object" || !payload.data) return {};

    const map: Record<number, ChampionInfo> = {};
    for (const champion of Object.values(payload.data)) {
      const numericKey = Number(champion.key);
      if (!Number.isFinite(numericKey)) continue;
      // `image.full` is the canonical filename ("Ahri.png"); `id` is the same
      // stem for every champion Riot ships, so it is a safe fallback.
      const file = champion.image?.full ?? (champion.id ? `${champion.id}.png` : null);
      map[numericKey] = {
        name: champion.name,
        iconUrl: file ? `${CDN_BASE}/${version}/img/champion/${file}` : null,
      };
    }
    return map;
  } catch {
    return {};
  }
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
