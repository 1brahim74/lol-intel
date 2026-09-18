"use client";

import type { CountersResponse } from "@/lib/api";
import { PERCENTAGE_POINT_NOTE, formatSample } from "@/lib/counters";

/**
 * The honest ledger under the table: which patch, which basis each row came
 * from, what the agreement pass rate does and does not count, and what was
 * withheld. Suppressed champions are counted here and never listed, because a
 * champion under the floor has no number to show.
 */
export function CountersFooter({ data }: { data: CountersResponse }) {
  const { counters } = data;
  const withheldPairs = counters.filter(
    (candidate) => candidate.selected_matchup === null
  ).length;

  return (
    <section
      aria-label="How to read this table"
      className="space-y-3 rounded-xl border bg-muted/30 px-4 py-3 text-xs text-muted-foreground"
    >
      <h2 className="text-sm font-medium text-foreground">
        How to read this table
      </h2>

      {data.patch !== null ? (
        <p>
          <span className="font-medium text-foreground">
            Patch {data.patch}.
          </span>{" "}
          Low uses up to five patches from EUW, KR, NA, EUNE, and Singapore.
          Mid uses up to three patches from EUW and KR. High uses the newest
          EUW/KR patch only.
        </p>
      ) : null}

      <p>
        <span className="font-medium text-foreground">Different windows.</span>{" "}
        The page keeps each band on its own policy rather than mixing all
        regions into High elo. Low and Mid gain coverage; High remains the
        most current signal.
      </p>

      <p>
        <span className="font-medium text-foreground">What is withheld.</span>{" "}
        {data.suppressed_matchups} candidate
        {data.suppressed_matchups === 1 ? " has" : "s have"} pair data
        below the selected band floor: Low {formatSample(data.minimum_samples.low)},
        Mid {formatSample(data.minimum_samples.mid)}, High {formatSample(data.minimum_samples.high)}.
        Those candidates can still use their reviewed matchup guide, while the
        specific pair figure stays withheld. Champions whose own data misses
        the floor in any band do not appear. The response currently shows{" "}
        {withheldPairs} pair{withheldPairs === 1 ? "" : "s"} without a selected-band result.
      </p>

      <p>
        <span className="font-medium text-foreground">Order.</span> Available
        pair gaps come first, from largest to smallest. When a pair gap is not
        available, the selected-band win rate and reviewed matchup difficulty
        are used. The normal recommendation list hides hard matchups and direct
        win rates below 51%; choosing your champion shows its guide anyway.
      </p>

      <p>
        <span className="font-medium text-foreground">What this does not say.</span>{" "}
        These are win rates over many games, not a prediction for one lane, and
        they say nothing about any champion or pair below the sample floor. A
        high gap is not a recommendation: whether a champion fits what you can
        play is not in this data. {PERCENTAGE_POINT_NOTE}
      </p>
    </section>
  );
}
