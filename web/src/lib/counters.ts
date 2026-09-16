/**
 * Presentation helpers for the Counter Finder.
 *
 * Formatting and wording only. Nothing here decides whether a number may be
 * shown: the contract's sample floors, reliability gate and badge rule are
 * applied in the API, and this module must not soften, re-rank or filter them.
 */

import type { BandStat, CounterBand, GapProfile } from "@/lib/api";

export const BAND_ORDER: readonly CounterBand[] = ["LOW", "MID", "HIGH"];

export const BAND_LABELS: Record<CounterBand, string> = {
  LOW: "Low",
  MID: "Mid",
  HIGH: "High",
};

/** The rank groups each band is built from (master plan §5.1.1). */
export const BAND_TIERS: Record<CounterBand, string> = {
  LOW: "Gold–Platinum",
  MID: "Emerald–Diamond",
  HIGH: "Master and above",
};

/** Never name a band without the ranks behind it. */
export function bandLabel(band: CounterBand): string {
  return `${BAND_LABELS[band]} (${BAND_TIERS[band]})`;
}

export function formatSample(n: number): string {
  return n.toLocaleString("en-US");
}

/** `ci95` arrives as an interval half-width, so it is always written as a ±. */
export function formatCi95(ci95: number): string {
  return `±${(ci95 * 100).toFixed(1)}%`;
}

/** A gap is a difference of win rates, so it is counted in points, not %. */
export function formatSignedPoints(gap: number): string {
  const magnitude = Math.abs(gap * 100).toFixed(1);
  return `${gap < 0 ? "−" : "+"}${magnitude} pp`;
}

export function statForBand(
  profile: GapProfile,
  band: CounterBand
): BandStat {
  if (band === "LOW") return profile.wr_low;
  if (band === "MID") return profile.wr_mid;
  return profile.wr_high;
}

/**
 * The gap's own 95% interval, combined from the two intervals it subtracts.
 *
 * The gap is High minus Low, and the two bands are disjoint sets of games, so
 * the variances add: `sqrt(high.ci² + low.ci²)` is the difference's half-width
 * under that independence. The page states the assumption rather than implying
 * a tighter number than the inputs support.
 */
export function gapCi95(profile: GapProfile): number {
  return Math.sqrt(profile.wr_high.ci95 ** 2 + profile.wr_low.ci95 ** 2);
}

export const PERCENTAGE_POINT_NOTE =
  "pp = percentage points. A 3 pp gap is three points of win rate, not three percent.";

export const EUW_KR_NOTE =
  "EUW is Europe West and KR is Korea: the two regions the counter corpus has full ranked samples for.";
