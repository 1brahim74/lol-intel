/**
 * Presentation helpers for the Counter Finder.
 *
 * Formatting and wording only. Nothing here decides whether a number may be
 * shown: the contract's sample floors, reliability gate and badge rule are
 * applied in the API, and this module must not soften, re-rank or filter them.
 */

import type {
  BandStat,
  CounterBand,
  GapProfile,
  MatchupSample,
} from "@/lib/api";

export const BAND_ORDER: readonly CounterBand[] = ["LOW", "MID", "HIGH"];

export const BAND_LABELS: Record<CounterBand, string> = {
  LOW: "Low",
  MID: "Mid",
  HIGH: "High",
};

/** The rank groups each band is built from (master plan §5.1.1). */
export const BAND_TIERS: Record<CounterBand, string> = {
  LOW: "Gold to Platinum",
  MID: "Emerald to Diamond",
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

/**
 * The contract's per-band floor (§4). The API's `minimum_sample` is
 * authoritative and is used whenever a counters response has arrived; this is
 * only the fallback for the controls card, which renders before any such
 * response does.
 */
export const CONTRACT_MINIMUM_SAMPLE = 150;

/** One band's raw count out of a pair's `matchup_sample`. */
function sampleForBand(sample: MatchupSample, band: CounterBand): number {
  if (band === "LOW") return sample.low;
  if (band === "MID") return sample.mid;
  return sample.high;
}

/**
 * The pair's per-band game counts against the floor, written as
 * `Low 142 / 150 · Mid 98 / 150 · High 61 / 150`. Counts, not win rates: a
 * pair below the floor has no win rate to show, and the count is the fact that
 * explains why.
 */
export function formatMatchupSample(
  sample: MatchupSample,
  minimumSample: MatchupSample
): string {
  return BAND_ORDER.map(
    (band) =>
      `${BAND_LABELS[band]} ${formatSample(
        sampleForBand(sample, band)
      )} / ${formatSample(sampleForBand(minimumSample, band))}`
  ).join(" · ");
}

/**
 * What a withheld pair still needs before the floor lets its win rates show,
 * naming only the bands that are short: "needs 52 more games in Mid and 89 in
 * High on this patch". A band already at the floor is not missing anything and
 * is not mentioned.
 */
export function describeMatchupShortfall(
  sample: MatchupSample,
  minimumSample: MatchupSample
): string {
  const short = BAND_ORDER.map((band) => ({
    band,
    missing: sampleForBand(minimumSample, band) - sampleForBand(sample, band),
  })).filter((entry) => entry.missing > 0);

  if (short.length === 0) {
    // Not reachable for a pair the API withheld, but the wording must not
    // invent a shortfall the counts do not show.
    return "has no band below the floor.";
  }

  const [first, ...rest] = short;
  let text = `${formatSample(first.missing)} more ${
    first.missing === 1 ? "game" : "games"
  } in ${BAND_LABELS[first.band]}`;

  if (rest.length === 1) {
    text += ` and ${formatSample(rest[0].missing)} in ${
      BAND_LABELS[rest[0].band]
    }`;
  } else if (rest.length > 1) {
    const middle = rest
      .slice(0, -1)
      .map(
        (entry) =>
          `${formatSample(entry.missing)} in ${BAND_LABELS[entry.band]}`
      )
      .join(", ");
    const last = rest[rest.length - 1];
    text += `, ${middle} and ${formatSample(last.missing)} in ${
      BAND_LABELS[last.band]
    }`;
  }

  return `needs ${text} on this patch.`;
}
