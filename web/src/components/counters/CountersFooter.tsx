"use client";

import { InfoTooltip } from "@/components/InfoTooltip";
import type { CountersResponse } from "@/lib/api";
import {
  EUW_KR_NOTE,
  PERCENTAGE_POINT_NOTE,
  formatSample,
} from "@/lib/counters";

function formatPassRate(passRate: number): string {
  return `${(passRate * 100).toFixed(1)}%`;
}

/**
 * The honest ledger under the table: which patch, which basis each row came
 * from, what the agreement pass rate does and does not count, and what was
 * withheld. Suppressed champions are counted here and never listed, because a
 * champion under the floor has no number to show.
 */
export function CountersFooter({ data }: { data: CountersResponse }) {
  const { agreement, counters } = data;
  const pooled = counters.filter(
    (candidate) => candidate.baseline_source === "MAJOR"
  ).length;
  const euwOnly = counters.length - pooled;
  const regionSensitive = counters.filter(
    (candidate) => candidate.region_sensitive
  ).length;
  const noVerdict = euwOnly - regionSensitive;
  const withheldPairs = counters.filter(
    (candidate) => candidate.matchup === null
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
          Every figure on this page comes from this one patch. Nothing here
          averages two patches together.
        </p>
      ) : null}

      <p>
        <span className="font-medium text-foreground">
          EUW and KR agreement.
        </span>{" "}
        {agreement.pass_rate === null
          ? "No champion had a full verdict on this patch yet, so there is no pass rate to report."
          : `${formatPassRate(agreement.pass_rate)} of champions with a verdict: ${agreement.poolable_champions} of ${agreement.compared_champions} agree with each other in EUW and KR within the 5 pp practical margin, so their games can be pooled. Champions without enough ranked sample in both regions never sat this test, so they are not counted in the denominator.`}
        <InfoTooltip label="What the agreement test is">
          {EUW_KR_NOTE} The two regions are compared band by band, and their
          games are pooled only when the whole 95% interval on the difference
          sits inside a 5 percentage-point margin. Otherwise practical
          equivalence was not established, so the champion is served from EUW
          only and flagged.
        </InfoTooltip>
      </p>

      <p>
        <span className="font-medium text-foreground">Basis of each row.</span>{" "}
        {pooled} pooled EUW + KR
        {euwOnly > 0
          ? `, ${euwOnly} served from EUW only — ${regionSensitive} without established practical equivalence, ${noVerdict} because there was no verdict at all`
          : ""}
        . A champion with no verdict is not presented as a regional finding.
      </p>

      <p>
        <span className="font-medium text-foreground">What is withheld.</span>{" "}
        {data.suppressed_matchups} candidate
        {data.suppressed_matchups === 1 ? " has" : "s have"} pair data
        below {formatSample(data.minimum_sample)} games in at least one band.
        Those candidates remain listed with their champion-wide profile, while
        the specific matchup figures are withheld. Champions whose own profile
        misses the floor in any band do not appear. The response currently shows{" "}
        {withheldPairs} withheld pair{withheldPairs === 1 ? "" : "s"}.
      </p>

      <p>
        <span className="font-medium text-foreground">Order.</span> Candidates
        with pair data come first, ordered by win rate in Low-ranked games, then
        by champion-level gap. Low is used for the ordering even when the
        emphasis is Mid or High, because Low is the baseline the Executability
        Gap is measured from.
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
