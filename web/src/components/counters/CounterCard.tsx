"use client";

import { InfoTooltip } from "@/components/InfoTooltip";
import { StatTable } from "@/components/counters/StatTable";
import { MatchupGuide } from "@/components/counters/MatchupGuide";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type {
  BaselineSource,
  CounterBand,
  CounterCandidate,
  CounterRole,
  GapProfile,
} from "@/lib/api";
import { ChampionIcon } from "@/components/ChampionIcon";
import { championName, type ChampionNameMap } from "@/lib/champions";
import {
  formatCi95,
  formatSample,
  formatSignedPoints,
  gapCi95,
} from "@/lib/counters";
import { formatPercent } from "@/lib/format";

/** The basis a row is served on, said in the viewer's words. */
function BaselineBadge({
  source,
  regionSensitive,
}: {
  source: BaselineSource;
  regionSensitive: boolean;
}) {
  if (regionSensitive) {
    return (
      <>
        <Badge variant="destructive">Region-sensitive</Badge>
        <InfoTooltip label="What region-sensitive means">
          Practical equivalence was not established in at least one band, so
          this champion is served from EUW only. The regional difference may be
          over the 5 percentage-point margin or the available interval may be
          too wide to establish pooling safely.
        </InfoTooltip>
      </>
    );
  }

  if (source === "MAJOR") {
    return (
      <>
        <Badge variant="outline">Pooled EUW + KR</Badge>
        <InfoTooltip label="What pooled means">
          EUW and KR agree in every band — the whole 95% interval on their
          difference sits inside a 5 percentage-point margin — so their games
          are pooled. Pooling is what makes these intervals as tight as they
          are.
        </InfoTooltip>
      </>
    );
  }

  if (source === "POLICY") {
    return <Badge variant="outline">Policy regional pool</Badge>;
  }

  return (
    <>
      <Badge variant="outline">EUW only · no verdict</Badge>
      <InfoTooltip label="Why this row has no verdict">
        There was not enough ranked sample in both regions to compare them, so
        this champion is served from EUW alone. That is an absence of evidence,
        not a regional finding.
      </InfoTooltip>
    </>
  );
}

/**
 * One derived figure with its interval, the two bands it subtracts, and the
 * thinnest sample behind it. The gap is a difference of win rates rather than a
 * win rate of its own, so it is written in points and its interval is stated as
 * combined from the two inputs.
 */
function GapFigure({
  label,
  profile,
}: {
  label: string;
  profile: GapProfile;
}) {
  const ci95 = gapCi95(profile);

  return (
    <div className="rounded-lg border bg-muted/30 px-3 py-2">
      <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
        <span className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
          {label}
        </span>
        <span className="text-lg font-semibold tabular-nums">
          {formatSignedPoints(profile.gap)}
        </span>
        <span className="text-xs text-muted-foreground tabular-nums">
          95% CI ±{(ci95 * 100).toFixed(1)} pp
        </span>
        <InfoTooltip label="What Executability Gap means">
          This compares how often this champion wins in High elo with how often
          it wins in Low elo. A positive number means it wins more often at
          High elo; a negative number means it wins less often. It does not say
          how strong the champion is overall. The ± figure is the likely range
          around this comparison.
        </InfoTooltip>
      </div>
      <p className="mt-1 text-xs text-muted-foreground">
        High {formatPercent(profile.wr_high.win_rate)}{" "}
        {formatCi95(profile.wr_high.ci95)} on{" "}
        {formatSample(profile.wr_high.n)} games, minus Low{" "}
        {formatPercent(profile.wr_low.win_rate)}{" "}
        {formatCi95(profile.wr_low.ci95)} on{" "}
        {formatSample(profile.wr_low.n)} games. Thinnest band behind this
        figure: {formatSample(profile.n_min_band)} games.
      </p>
      <p className="mt-1 text-xs text-muted-foreground">
        Curve:{" "}
        {profile.monotonic
          ? "rises from Low to High without dipping past the intervals."
          : "does not rise smoothly — at least one band sits below the band beneath it by more than its interval allows."}
      </p>
    </div>
  );
}

export function CounterCard({
  candidate,
  enemyName,
  enemyChampionId,
  role,
  emphasis,
  names,
}: {
  candidate: CounterCandidate;
  enemyName: string;
  enemyChampionId: number;
  role: CounterRole;
  emphasis: CounterBand;
  names: ChampionNameMap;
}) {
  const name = championName(names, candidate.champion_id);
  const pairSectionId = `pair-gap-${candidate.champion_id}`;
  const matchup = candidate.matchup;
  const hasPairResult = matchup !== null;
  const showPairGap = hasPairResult && candidate.baseline_source !== "POLICY";

  return (
    <Card>
      <CardHeader className="gap-2">
        <CardTitle className="flex flex-wrap items-center gap-2">
          <span className="flex items-center gap-2">
            <ChampionIcon
              championId={candidate.champion_id}
              champions={names}
              size={28}
            />
            {name}
          </span>
          <BaselineBadge
            source={candidate.baseline_source}
            regionSensitive={candidate.region_sensitive}
          />
          {candidate.matchup_difficulty ? (
            <Badge variant="secondary">{candidate.matchup_difficulty}</Badge>
          ) : null}
          {candidate.trap_badge ? (
            <>
              <Badge variant="secondary">Trap</Badge>
              <InfoTooltip label="What the trap badge means">
                This pair wins more than 3 points more in High than in Low even
                at the lower end of the gap&apos;s 95% interval, the curve does
                not dip, and every pair band has at least 1,000 games. It is a
                finding about the pair, not about the champion overall.
              </InfoTooltip>
            </>
          ) : null}
        </CardTitle>
      </CardHeader>

      <CardContent className="space-y-6">
        <section aria-labelledby={pairSectionId} className="space-y-2">
          <h3 id={pairSectionId} className="text-sm font-medium tracking-tight">
            {showPairGap
              ? `Pair gap — against ${enemyName}`
              : hasPairResult
                ? `Pair result — against ${enemyName}`
                : `Matchup guide — against ${enemyName}`}
          </h3>

          {hasPairResult ? (
            <>
              <p className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                <span>How {name} performs when laning directly against {enemyName}.</span>
                {matchup!.reliable ? <Badge variant="outline">Pair sample: reliable</Badge> : <Badge variant="secondary">Pair sample: thin</Badge>}
              </p>
              <StatTable profile={matchup!} emphasis={emphasis} caption={`Pair-level bands for ${name} against ${enemyName}.`} />
              {showPairGap ? (
                <GapFigure label="Executability gap (this pair)" profile={matchup!} />
              ) : (
                <p className="text-xs text-muted-foreground">
                  Pair win rates are shown, but the gap is withheld because its
                  Low, Mid, and High inputs use different data windows.
                </p>
              )}
            </>
          ) : (
            <div className="rounded-lg border border-dashed px-3 py-2">
              <p className="text-sm font-medium">Direct pair gap is not available for this matchup window</p>
              <p className="mt-1 text-xs text-muted-foreground">
                The available Low, Mid, and High records use different collection windows, or this pair does not yet clear its sample floor. The guide below comes from the matchup spreadsheet.
              </p>
            </div>
          )}
          <MatchupGuide role={role} championId={candidate.champion_id} enemyChampionId={enemyChampionId} />
        </section>
      </CardContent>
    </Card>
  );
}
