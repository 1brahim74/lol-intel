"use client";

import { cn } from "cn";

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
  MatchupSample,
} from "@/lib/api";
import { ChampionIcon } from "@/components/ChampionIcon";
import { championName, type ChampionNameMap } from "@/lib/champions";
import {
  describeMatchupShortfall,
  formatCi95,
  formatMatchupSample,
  formatSample,
  formatSignedPoints,
  gapCi95,
} from "@/lib/counters";
import { formatPercent, roleLabel } from "@/lib/format";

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
  patch,
  minimumSample,
  reliableMatchupSample,
}: {
  candidate: CounterCandidate;
  enemyName: string;
  enemyChampionId: number;
  role: CounterRole;
  emphasis: CounterBand;
  names: ChampionNameMap;
  patch: string;
  minimumSample: MatchupSample;
  reliableMatchupSample: number;
}) {
  const name = championName(names, candidate.champion_id);
  const championSectionId = `champion-gap-${candidate.champion_id}`;
  const pairSectionId = `pair-gap-${candidate.champion_id}`;
  const matchup = candidate.matchup;
  const windowsDiffer = candidate.baseline_source === "POLICY";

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
        <section aria-labelledby={championSectionId} className="space-y-2">
          <h3
            id={championSectionId}
            className="text-sm font-medium tracking-tight"
          >
            Champion gap — lane-wide in {roleLabel(role)}
          </h3>
          <p className="text-xs text-muted-foreground">
            How {name} performs in {roleLabel(role)} against everyone on this
            patch. This is not the matchup number; the pair record is the
            section below.
          </p>
          <StatTable
            profile={candidate.champion}
            emphasis={emphasis}
            caption={`Champion-level bands for ${name} in ${roleLabel(role)}, patch ${patch}.`}
          />
          {windowsDiffer ? (
            <p className="text-xs text-muted-foreground">
              Executability Gap is withheld here because Low, Mid, and High use
              different patch windows. Their individual win rates remain shown
              above with their own game counts and intervals.
            </p>
          ) : (
            <GapFigure
              label="Executability gap (champion level)"
              profile={candidate.champion}
            />
          )}
        </section>

        <section aria-labelledby={pairSectionId} className="space-y-2">
          <h3 id={pairSectionId} className="text-sm font-medium tracking-tight">
            Pair gap — against {enemyName}
          </h3>

          {matchup === null ? (
            <div className="rounded-lg border border-dashed px-3 py-2">
              <p className="text-sm font-medium">Direct matchup data is still limited</p>
              <p className="mt-1 text-xs text-muted-foreground">
                {name} cleared the lane-wide floor, but this pair&apos;s own games do not clear the relevant band floor
                in all three bands, so direct win rates are withheld. The
                champion-level lane performance below is the best available
                fallback; it is not a head-to-head result.
              </p>
              {candidate.matchup_sample === null ? (
                <p className="mt-1 text-xs text-muted-foreground">
                  This pair has no games at all on this patch. An empty pair
                  record is a different fact from a pair sitting under the{" "}
                  listed below.
                </p>
              ) : (
                <>
                  <p className="mt-1 font-mono text-xs tabular-nums text-muted-foreground">
                    {formatMatchupSample(
                      candidate.matchup_sample,
                      minimumSample
                    )}
                  </p>
                  <p className="mt-1 text-xs text-muted-foreground">
                    This pair{" "}
                    {describeMatchupShortfall(
                      candidate.matchup_sample,
                      minimumSample
                    )}
                  </p>
                </>
              )}
              <p className="mt-1 text-xs text-muted-foreground">
                A withheld matchup is not evidence that {name} is weak here,
                and it is not the same as a pair we can show.
              </p>
            </div>
          ) : (
            <>
              <p className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                <span>
                  How {name} performs when laning directly against{" "}
                  {enemyName} on this patch. A different question from the
                  champion gap above.
                </span>
                {matchup.reliable ? (
                  <Badge variant="outline">Pair sample: reliable</Badge>
                ) : (
                  <Badge variant="secondary">Pair sample: thin</Badge>
                )}
              </p>
              <StatTable
                profile={matchup}
                emphasis={emphasis}
                caption={`Pair-level bands for ${name} against ${enemyName}, patch ${patch}.`}
              />
              {windowsDiffer ? null : (
                <GapFigure
                  label="Executability gap (this pair)"
                  profile={matchup}
                />
              )}
              <p
                className={cn(
                  "text-xs",
                  matchup.reliable
                    ? "text-muted-foreground"
                    : "text-destructive"
                )}
              >
                {matchup.reliable
                  ? `Every pair band has at least ${formatSample(reliableMatchupSample)} games, so these numbers can carry a claim.`
                  : `Not reliable yet: the thinnest pair band has ${formatSample(matchup.n_min_band)} games, under the ${formatSample(reliableMatchupSample)}-game bar. The figures above are what the corpus has, and nothing on this screen is claimed from them — which is also why no trap badge can appear.`}
              </p>
              <MatchupGuide
                role={role}
                championId={candidate.champion_id}
                enemyChampionId={enemyChampionId}
              />
            </>
          )}
        </section>
      </CardContent>
    </Card>
  );
}
