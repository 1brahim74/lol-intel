import "server-only";

import type {
  CounterRole,
  TierListBand,
  TierListRegion,
  TierListResponse,
} from "@/lib/api";

const SERVER_API_BASE_URL = (
  process.env.INTERNAL_API_BASE_URL ??
  process.env.NEXT_PUBLIC_API_BASE_URL ??
  "http://localhost:8000"
).replace(/\/+$/, "");

/**
 * Read the public tier-list snapshot for server rendering.
 *
 * Failure is deliberately non-fatal: the client page keeps its established
 * retry behaviour while the API restarts, whereas a healthy request receives
 * real champion rows in the first HTML response. Five minutes matches the
 * production materialised-view refresh cadence.
 */
export async function getServerTierList(
  role: CounterRole,
  band: TierListBand,
  region: TierListRegion
): Promise<TierListResponse | null> {
  const query = new URLSearchParams({ role, band, region });
  try {
    const response = await fetch(
      `${SERVER_API_BASE_URL}/api/v1/counters/tier-list?${query.toString()}`,
      {
        next: { revalidate: 300 },
        signal: AbortSignal.timeout(8_000),
      }
    );
    if (!response.ok) return null;
    return (await response.json()) as TierListResponse;
  } catch {
    return null;
  }
}
