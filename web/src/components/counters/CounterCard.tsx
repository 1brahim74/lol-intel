"use client";

import { useState } from "react";
import { InfoTooltip } from "@/components/InfoTooltip";
import { StatTable } from "@/components/counters/StatTable";
import { MatchupGuide } from "@/components/counters/MatchupGuide";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import type {
  BaselineSource,
  CounterBand,
  CounterCandidate,
  CounterRole,
  GapProfile,
  ProvisionalMatchupResponse,
} from "@/lib/api";
import { getProvisionalMatchup } from "@/lib/api";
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
          EUW and KR agree in every band. The whole 95% interval on their
          difference sits inside a 5 percentage-point margin, so their games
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
          : "does not rise smoothly. At least one band sits below the band beneath it by more than its interval allows."}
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
  const selectedMatchup = candidate.selected_matchup;
  const hasPairResult = matchup !== null;
  const hasSelectedResult = selectedMatchup !== null;
  const showPairGap = hasPairResult && candidate.baseline_source !== "POLICY";
  const [provisional, setProvisional] = useState<
    ProvisionalMatchupResponse | "loading" | "error" | null
  >(null);

  const revealProvisional = async () => {
    setProvisional("loading");
    try {
      setProvisional(await getProvisionalMatchup(enemyChampionId, {
        role,
        championId: candidate.champion_id,
      }));
    } catch {
      setProvisional("error");
    }
  };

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
              ? `Pair gap against ${enemyName}`
              : hasPairResult
                ? `Pair result against ${enemyName}`
                : hasSelectedResult
                  ? `Pair result against ${enemyName}`
                : `Matchup guide against ${enemyName}`}
          </h3>

          {hasPairResult ? (
            <>
              <StatTable profile={matchup!} emphasis={emphasis} caption={`Pair-level bands for ${name} against ${enemyName}.`} />
              {showPairGap ? (
                <GapFigure label="Executability gap (this pair)" profile={matchup!} />
              ) : (
                <p className="text-xs text-muted-foreground">
                  Pair win rates are shown, but the gap is withheld because its Low, Mid, and High inputs use different data windows.
                </p>
              )}
            </>
          ) : hasSelectedResult ? (
            <div className="rounded-lg border bg-muted/20 px-3 py-3">
              <p className="text-xs font-medium uppercase text-muted-foreground">
                {emphasis[0] + emphasis.slice(1).toLowerCase()} direct matchup result
              </p>
              <div className="mt-1 flex flex-wrap items-baseline gap-x-2 gap-y-1">
                <span className="text-lg font-semibold tabular-nums">
                  {formatPercent(selectedMatchup.win_rate)}
                </span>
                <span className="text-xs tabular-nums text-muted-foreground">
                  {formatSample(selectedMatchup.n)} games · {formatCi95(selectedMatchup.ci95)}
                </span>
              </div>
              <p className="mt-1 text-xs text-muted-foreground">
                This {emphasis.toLowerCase()} result clears its {selectedMatchup.floor}-game floor. The High-minus-Low Executability Gap will appear once every band clears its own floor.
              </p>
              {candidate.matchup_sample !== null ? (
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  className="mt-3"
                  disabled={provisional === "loading"}
                  onClick={() => void revealProvisional()}
                >
                  {provisional === "loading"
                    ? "Loading match data..."
                    : "Show other band data and provisional gap"}
                </Button>
              ) : null}
              {provisional === "error" ? (
                <p className="mt-2 text-xs text-destructive">
                  The other band data could not be loaded. Please try again.
                </p>
              ) : null}
              {provisional !== null &&
              provisional !== "loading" &&
              provisional !== "error" ? (
                <div className="mt-3 rounded-md border bg-background/60 p-3">
                  <div className="flex flex-wrap items-baseline justify-between gap-2">
                    <p className="text-sm font-medium">All-band raw pair data</p>
                    {provisional.gap !== null ? (
                      <span className="text-sm font-semibold tabular-nums">
                        Provisional High-minus-Low gap {formatSignedPoints(provisional.gap)}
                      </span>
                    ) : null}
                  </div>
                  <dl className="mt-3 grid gap-2 sm:grid-cols-3">
                    {(["low", "mid", "high"] as const).map((key) => {
                      const row = provisional.bands[key];
                      const label = key[0].toUpperCase() + key.slice(1);
                      return (
                        <div key={key} className="rounded border px-2 py-2 text-xs">
                          <dt className="font-medium">{label}</dt>
                          <dd className="mt-1 tabular-nums">
                            {row.games === 0 || row.win_rate === null
                              ? "No recorded games"
                              : `${row.wins} wins out of ${row.games} (${formatPercent(row.win_rate)})`}
                          </dd>
                          <dd className="mt-1 text-muted-foreground">Floor: {row.floor} games</dd>
                        </div>
                      );
                    })}
                  </dl>
                </div>
              ) : null}
            </div>
          ) : (
            <div className="rounded-lg border border-dashed px-3 py-3">
              <p className="text-sm font-medium">Direct pair gap is not available for this matchup window</p>
              <p className="mt-1 text-xs text-muted-foreground">
                This pair is below at least one sample floor. It is not used to rank recommendations, but you can inspect its raw record and provisional pair gap.
              </p>
              {candidate.matchup_sample !== null ? (
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  className="mt-3"
                  disabled={provisional === "loading"}
                  onClick={() => void revealProvisional()}
                >
                  {provisional === "loading"
                    ? "Loading match data..."
                    : "Show match data and win rate anyway"}
                </Button>
              ) : null}
              {provisional === "error" ? (
                <p className="mt-2 text-xs text-destructive">
                  The provisional matchup data could not be loaded. Please try again.
                </p>
              ) : null}
              {provisional !== null &&
              provisional !== "loading" &&
              provisional !== "error" ? (
                <div className="mt-3 rounded-md border bg-background/60 p-3">
                  <div className="flex flex-wrap items-baseline justify-between gap-2">
                    <p className="text-sm font-medium">Provisional pair data</p>
                    {provisional.gap !== null ? (
                      <span className="text-sm font-semibold tabular-nums">
                        Pair gap {formatSignedPoints(provisional.gap)}
                      </span>
                    ) : null}
                  </div>
                  <p className="mt-1 text-xs text-muted-foreground">
                    Raw wins and games from this pair. It remains below the stated floor and does not affect the counter list.
                  </p>
                  <dl className="mt-3 grid gap-2 sm:grid-cols-3">
                    {(["low", "mid", "high"] as const).map((key) => {
                      const row = provisional.bands[key];
                      const label = key[0].toUpperCase() + key.slice(1);
                      return (
                        <div key={key} className="rounded border px-2 py-2 text-xs">
                          <dt className="font-medium">{label}</dt>
                          <dd className="mt-1 tabular-nums">
                            {row.games === 0 || row.win_rate === null
                              ? "No recorded games"
                              : `${row.wins} wins out of ${row.games} (${formatPercent(row.win_rate)})`}
                          </dd>
                          <dd className="mt-1 text-muted-foreground">
                            Floor: {row.floor} games
                          </dd>
                        </div>
                      );
                    })}
                  </dl>
                </div>
              ) : null}
            </div>
          )}
          <MatchupGuide
            role={role}
            championId={candidate.champion_id}
            enemyChampionId={enemyChampionId}
            emphasis={emphasis}
            matchupDifficulty={candidate.matchup_difficulty}
            championName={name}
            enemyName={enemyName}
          />
        </section>
      </CardContent>
    </Card>
  );
}
