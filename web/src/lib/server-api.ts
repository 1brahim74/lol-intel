import "server-only";

import type {
  ChampionBuildsResponse,
  CounterBand,
  CounterShortcutsResponse,
  CounterRole,
  CountersResponse,
  TierListBand,
  TierListRegion,
  TierListResponse,
  TierListRole,
} from "@/lib/api";

const SERVER_API_BASE_URL = (
  process.env.INTERNAL_API_BASE_URL ??
  process.env.NEXT_PUBLIC_API_BASE_URL ??
  "http://localhost:8000"
).replace(/\/+$/, "");

// Aggregate reads are normally cached and fast, but the first read after an
// API restart can spend several seconds warming PostgreSQL pages. Keep the
// request bounded without turning that legitimate cold start into empty HTML.
const SERVER_REQUEST_TIMEOUT_MS = 20_000;

/**
 * Read the public tier-list snapshot for server rendering.
 *
 * Failure is deliberately non-fatal: the client page keeps its established
 * retry behaviour while the API restarts, whereas a healthy request receives
 * real champion rows in the first HTML response. Five minutes matches the
 * production materialised-view refresh cadence.
 */
export async function getServerTierList(
  role: TierListRole,
  band: TierListBand,
  region: TierListRegion
): Promise<TierListResponse | null> {
  const query = new URLSearchParams({ role, band, region });
  try {
    const response = await fetch(
      `${SERVER_API_BASE_URL}/api/v1/counters/tier-list?${query.toString()}`,
      {
        next: { revalidate: 300 },
        signal: AbortSignal.timeout(SERVER_REQUEST_TIMEOUT_MS),
      }
    );
    if (!response.ok) return null;
    return (await response.json()) as TierListResponse;
  } catch {
    return null;
  }
}

/** Read the opponent shortcuts that seed indexable counter pages. */
export async function getServerCounterShortcuts(
  role: CounterRole,
  band: CounterBand
): Promise<CounterShortcutsResponse | null> {
  const query = new URLSearchParams({ role, band });
  try {
    const response = await fetch(
      `${SERVER_API_BASE_URL}/api/v1/counters/shortcuts?${query.toString()}`,
      {
        next: { revalidate: 3600 },
        signal: AbortSignal.timeout(SERVER_REQUEST_TIMEOUT_MS),
      }
    );
    if (!response.ok) return null;
    return (await response.json()) as CounterShortcutsResponse;
  } catch {
    return null;
  }
}

/** Read one opponent's published counter candidates for server rendering. */
export async function getServerCounters(
  enemyChampionId: number,
  role: CounterRole,
  band: CounterBand
): Promise<CountersResponse | null> {
  const query = new URLSearchParams({ role, band });
  try {
    const response = await fetch(
      `${SERVER_API_BASE_URL}/api/v1/counters/${enemyChampionId}?${query.toString()}`,
      {
        next: { revalidate: 300 },
        signal: AbortSignal.timeout(SERVER_REQUEST_TIMEOUT_MS),
      }
    );
    if (!response.ok) return null;
    return (await response.json()) as CountersResponse;
  } catch {
    return null;
  }
}

/** Enemy champion ids whose counters page lists at least one pick (sitemap use). */
export async function getServerPublishedCounterIds(
  role: CounterRole
): Promise<number[] | null> {
  try {
    const response = await fetch(
      `${SERVER_API_BASE_URL}/api/v1/counters/published?${new URLSearchParams({ role }).toString()}`,
      {
        next: { revalidate: 1800 },
        signal: AbortSignal.timeout(SERVER_REQUEST_TIMEOUT_MS),
      }
    );
    if (!response.ok) return null;
    const body = (await response.json()) as { champion_ids?: number[]; ready?: boolean };
    // Before the refresh job has stored an answer, say "unknown", not "none".
    return body.ready && Array.isArray(body.champion_ids) ? body.champion_ids : null;
  } catch {
    return null;
  }
}

/** Read one champion's measured high-elo build and rune snapshot. */
export async function getServerChampionBuilds(
  role: TierListRole,
  championId: number
): Promise<ChampionBuildsResponse | null> {
  const query = new URLSearchParams({
    role,
    champion_id: String(championId),
  });
  try {
    const response = await fetch(
      `${SERVER_API_BASE_URL}/api/v1/counters/champion-builds?${query.toString()}`,
      {
        next: { revalidate: 300 },
        signal: AbortSignal.timeout(SERVER_REQUEST_TIMEOUT_MS),
      }
    );
    if (!response.ok) return null;
    return (await response.json()) as ChampionBuildsResponse;
  } catch {
    return null;
  }
}

export interface PlayerCard {
  game_name: string;
  tag_line: string;
  games: number;
  wins: number;
  losses: number;
  kda: number | null;
  main_role: string | null;
  top_champions: { champion_id: number; games: number; wins: number }[];
  solo_rank: { tier: string; division: string | null; lp: number; wins: number; losses: number } | null;
}

/**
 * Share-card numbers for a player someone already looked up, or null. The API
 * never starts a Riot lookup for this, so an unknown name gets a plain card.
 */
export async function getServerPlayerCard(riotId: string): Promise<PlayerCard | null> {
  const query = new URLSearchParams({ riot_id: riotId });
  try {
    const response = await fetch(`${SERVER_API_BASE_URL}/api/v1/players/card?${query.toString()}`, {
      next: { revalidate: 300 },
      signal: AbortSignal.timeout(5_000),
    });
    if (!response.ok) return null;
    return (await response.json()) as PlayerCard;
  } catch {
    return null;
  }
}

export interface BotDuoSupport {
  support_id: number;
  n: number;
  win_rate: number;
  ci95: number;
  /** This pair's rate minus the ADC's rate with every support. */
  delta: number;
}

export interface BotDuosResponse {
  patches: string[];
  minimum_games: number;
  adcs: { adc_id: number; games: number; win_rate: number; supports: BotDuoSupport[] }[];
  refreshed_at?: string | null;
}

/** Best supports for each ADC; null while the API is unavailable. */
export async function getServerBotDuos(): Promise<BotDuosResponse | null> {
  try {
    const response = await fetch(`${SERVER_API_BASE_URL}/api/v1/counters/bot-duos`, {
      next: { revalidate: 300 },
      signal: AbortSignal.timeout(SERVER_REQUEST_TIMEOUT_MS),
    });
    if (!response.ok) return null;
    return (await response.json()) as BotDuosResponse;
  } catch {
    return null;
  }
}

export interface JungleMatchup {
  enemy_champion_id: number;
  n: number;
  win_rate: number;
  ci95: number;
  /** This matchup's rate minus the champion's own rate. */
  delta: number;
}

export interface JungleGuideResponse {
  champion_id: number;
  patches: string[];
  minimum_games: number;
  games: number;
  win_rate: number;
  hardest: JungleMatchup[];
  best: JungleMatchup[];
  tips: { strengths: string[]; weaknesses: string[]; wants: string[]; struggles: string[] } | null;
  tips_checked_against_patch: string | null;
  refreshed_at?: string | null;
}

/** A jungle champion page's matchups and tips; null while the API is unavailable. */
export async function getServerJungleGuide(championId: number): Promise<JungleGuideResponse | null> {
  const query = new URLSearchParams({ champion_id: String(championId) });
  try {
    const response = await fetch(`${SERVER_API_BASE_URL}/api/v1/counters/jungle-guide?${query.toString()}`, {
      next: { revalidate: 300 },
      signal: AbortSignal.timeout(SERVER_REQUEST_TIMEOUT_MS),
    });
    if (!response.ok) return null;
    return (await response.json()) as JungleGuideResponse;
  } catch {
    return null;
  }
}

export interface SupportPartner {
  adc_id: number;
  n: number;
  win_rate: number;
  ci95: number;
  /** This duo's rate minus the support's own rate. */
  delta: number;
}

export interface SupportGuideResponse extends JungleGuideResponse {
  partners: SupportPartner[];
}

/** A support champion page's lanes, ADC partners and tips; null while the API is unavailable. */
export async function getServerSupportGuide(championId: number): Promise<SupportGuideResponse | null> {
  const query = new URLSearchParams({ champion_id: String(championId) });
  try {
    const response = await fetch(`${SERVER_API_BASE_URL}/api/v1/counters/support-guide?${query.toString()}`, {
      next: { revalidate: 300 },
      signal: AbortSignal.timeout(SERVER_REQUEST_TIMEOUT_MS),
    });
    if (!response.ok) return null;
    return (await response.json()) as SupportGuideResponse;
  } catch {
    return null;
  }
}

/** Champion ids with hand-written support tips (sitemap use); null if unknown. */
export async function getServerSupportGuideIds(): Promise<number[] | null> {
  try {
    const response = await fetch(`${SERVER_API_BASE_URL}/api/v1/counters/support-guides`, {
      next: { revalidate: 3600 },
      signal: AbortSignal.timeout(SERVER_REQUEST_TIMEOUT_MS),
    });
    if (!response.ok) return null;
    const body = (await response.json()) as { champion_ids?: number[] };
    return Array.isArray(body.champion_ids) ? body.champion_ids : null;
  } catch {
    return null;
  }
}

export interface ChampionTipsResponse {
  role: CounterRole;
  champion_id: number;
  tips: { strengths: string[]; weaknesses: string[]; wants: string[]; struggles: string[] } | null;
  tips_checked_against_patch: string | null;
}

/** Hand-written tips for a top or mid champion page; null when unavailable. */
export async function getServerChampionTips(role: CounterRole, championId: number): Promise<ChampionTipsResponse | null> {
  const query = new URLSearchParams({ role, champion_id: String(championId) });
  try {
    const response = await fetch(`${SERVER_API_BASE_URL}/api/v1/counters/champion-tips?${query.toString()}`, {
      next: { revalidate: 3600 },
      signal: AbortSignal.timeout(SERVER_REQUEST_TIMEOUT_MS),
    });
    if (!response.ok) return null;
    return (await response.json()) as ChampionTipsResponse;
  } catch {
    return null;
  }
}
