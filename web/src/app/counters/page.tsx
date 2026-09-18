"use client";

import { useEffect, useMemo, useRef, useState } from "react";

import { ChampionIcon } from "@/components/ChampionIcon";
import { InfoTooltip } from "@/components/InfoTooltip";
import { SiteNav } from "@/components/SiteNav";
import { ChampionPicker } from "@/components/counters/ChampionPicker";
import { CounterCard } from "@/components/counters/CounterCard";
import { isPriorityLanePick } from "@/lib/counter-pools";
import { CountersEmpty } from "@/components/counters/CountersEmpty";
import { CountersError } from "@/components/counters/CountersError";
import { CountersFooter } from "@/components/counters/CountersFooter";
import {
  SegmentedRadio,
  type SegmentedOption,
} from "@/components/counters/SegmentedRadio";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import {
  IS_MOCK,
  MOCK_SCENARIO_CHAMPION_IDS,
  getCounterShortcuts,
  getCounters,
  recordUnavailableChampionRequest,
  type CounterBand,
  type CounterRole,
  type CountersResponse,
} from "@/lib/api";
import {
  championName,
  fetchChampionNames,
  type ChampionNameMap,
} from "@/lib/champions";
import {
  BAND_LABELS,
  BAND_ORDER,
  BAND_TIERS,
} from "@/lib/counters";
import { roleLabel } from "@/lib/format";

/** The two roles the laning corpus has data for. Jungle is not offered. */
const ROLE_OPTIONS: readonly SegmentedOption<CounterRole>[] = [
  { value: "TOP", label: "Top", hint: "the solo lane" },
  { value: "MIDDLE", label: "Middle", hint: "the mid lane" },
];

/** Built from BAND_ORDER so the ladder can never be rendered out of order. */
const BAND_OPTIONS: readonly SegmentedOption<CounterBand>[] = BAND_ORDER.map(
  (band) => ({
    value: band,
    label: BAND_LABELS[band],
    hint: BAND_TIERS[band],
  })
);

type Phase = "idle" | "loading" | "done" | "error";

/**
 * The last settled ask, tagged with the question it answered. The tag is what
 * makes the phase derivable below: a reply that answers a question the viewer
 * has already moved past is not the answer to this one.
 */
type Outcome =
  | { requestKey: string; status: "done"; data: CountersResponse }
  | { requestKey: string; status: "error"; error: unknown };

function ShortcutButton({
  championId,
  label,
  names,
  onSelect,
}: {
  championId: number;
  label?: string;
  names: ChampionNameMap;
  onSelect: (championId: number) => void;
}) {
  return (
    <Button
      type="button"
      variant="outline"
      size="xs"
      title={`Champion id ${championId}`}
      onClick={() => onSelect(championId)}
    >
      <ChampionIcon
        championId={championId}
        champions={names}
        size={18}
        className="mr-1.5"
      />
      {label ? `${label} · ` : ""}
      {championName(names, championId)}
    </Button>
  );
}

function CountersSkeleton({ label }: { label: string }) {
  return (
    <div className="space-y-4">
      <p role="status" className="text-sm text-muted-foreground">
        {label}
      </p>
      <div aria-hidden="true" className="space-y-4">
        <Skeleton className="h-6 w-56 motion-reduce:animate-none" />
        <Skeleton className="h-4 w-full max-w-md motion-reduce:animate-none" />
        {[0, 1].map((index) => (
          <Card key={index}>
            <CardHeader>
              <Skeleton className="h-5 w-40 motion-reduce:animate-none" />
            </CardHeader>
            <CardContent className="space-y-3">
              <Skeleton className="h-24 w-full motion-reduce:animate-none" />
              <Skeleton className="h-12 w-full motion-reduce:animate-none" />
            </CardContent>
          </Card>
        ))}
      </div>
    </div>
  );
}

function formatRefreshTime(value: string): string {
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return "an unknown time";
  return `${parsed.toISOString().slice(0, 16).replace("T", " ")} UTC`;
}

export default function CountersPage() {
  const [enemyChampionId, setEnemyChampionId] = useState<number | null>(null);
  const [userChampionId, setUserChampionId] = useState<number | null>(null);
  const [role, setRole] = useState<CounterRole>("TOP");
  // Low is the default emphasis because the Executability Gap is anchored there.
  const [band, setBand] = useState<CounterBand>("LOW");
  const [pickPool, setPickPool] = useState<"META" | "OFF_META">("META");
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [names, setNames] = useState<ChampionNameMap>({});
  const [shortcuts, setShortcuts] = useState<{
    key: string;
    championIds: number[];
  } | null>(null);
  const [savedUnavailableKeys, setSavedUnavailableKeys] = useState<string[]>([]);

  // Enemy, role, emphasis and the retry count are the whole question. Nothing
  // else can change an answer, so this key is what a reply is checked against.
  const requestKey = [enemyChampionId ?? "none", role, band, attempt].join(
    "|"
  );
  const shortcutKey = [role, band].join("|");

  // Identifies the newest request. A response whose token is stale belongs to a
  // selection the viewer has already left and must not touch state.
  const runTokenRef = useRef(0);
  const unavailableRequestKeys = useRef(new Set<string>());

  useEffect(() => {
    let active = true;
    void fetchChampionNames().then((map) => {
      if (active) setNames(map);
    });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void getCounterShortcuts(role, band, controller.signal)
      .then((result) => {
        if (!controller.signal.aborted) {
          setShortcuts({
            key: shortcutKey,
            championIds: result.champion_ids,
          });
        }
      })
      .catch(() => {
        // Shortcut choices are a convenience; the champion search remains the
        // complete path when this small popularity request is unavailable.
      })
    return () => controller.abort();
  }, [role, band, shortcutKey]);

  const shortcutIds =
    shortcuts?.key === shortcutKey ? shortcuts.championIds : [];
  const shortcutsLoading = shortcuts?.key !== shortcutKey;

  useEffect(() => {
    if (enemyChampionId === null) return;

    const controller = new AbortController();
    const token = ++runTokenRef.current;

    void (async () => {
      try {
        const result = await getCounters(
          enemyChampionId,
          role,
          band,
          controller.signal
        );
        if (runTokenRef.current !== token) return;
        setOutcome({ requestKey, status: "done", data: result });
      } catch (caught) {
        // A cancelled request is not a failure: the viewer moved on, and the
        // request that replaced this one owns the screen now.
        if (runTokenRef.current !== token || controller.signal.aborted) return;
        setOutcome({ requestKey, status: "error", error: caught });
      }
    })();

    return () => controller.abort();
  }, [enemyChampionId, role, band, attempt, requestKey]);

  const championOptions = useMemo(() => {
    return Object.keys(names)
      .map(Number)
      .filter((championId) => Number.isFinite(championId))
      .sort((a, b) =>
        championName(names, a).localeCompare(championName(names, b))
      );
  }, [names]);

  const enemyName =
    enemyChampionId === null
      ? "the enemy champion"
      : championName(names, enemyChampionId);

  // Waiting is the default until a reply carrying this exact key has landed.
  const settled =
    outcome !== null && outcome.requestKey === requestKey ? outcome : null;
  const phase: Phase =
    enemyChampionId === null ? "idle" : (settled?.status ?? "loading");
  const error = settled !== null && settled.status === "error" ? settled.error : null;

  // The rows shown are the last ones that describe the same enemy and role, so
  // moving the emphasis alone asks a new question about rows already on screen
  // instead of blanking them. Reading the enemy and role back out of the reply
  // also covers the answer that lands after the viewer cleared the picker,
  // where there is no longer a pending request left to cancel.
  const data =
    outcome !== null &&
    outcome.status === "done" &&
    outcome.data.enemy_champion_id === enemyChampionId &&
    outcome.data.role === role
      ? outcome.data
      : null;

  const isStale = phase === "loading" && data !== null;
  const showResults = data !== null && (phase === "done" || isStale);
  const recommendationCandidates = data?.counters.filter((candidate) => {
    if (userChampionId !== null) return candidate.champion_id === userChampionId;
    const selected = candidate.selected_matchup ?? candidate.matchup?.[
      band === "LOW" ? "wr_low" : band === "MID" ? "wr_mid" : "wr_high"
    ];
    if (candidate.matchup_difficulty === "Hard") return false;
    if (selected === undefined) return true;
    // Easy remains a useful recommendation slightly below 51%; the review
    // label comes from the matchup guide, while the selected band decides the
    // numerical cutoff. Skill/balanced picks keep the stricter 51% bar.
    const minimumWinRate =
      candidate.matchup_difficulty === "Easy" ? 0.475 : 0.51;
    return selected.win_rate >= minimumWinRate;
  }) ?? [];
  const priorityCandidates = recommendationCandidates.filter((candidate) =>
    isPriorityLanePick(role, candidate.champion_id, names)
  );
  const offMetaCandidates = recommendationCandidates.filter((candidate) =>
    !isPriorityLanePick(role, candidate.champion_id, names)
  );
  const visibleCandidates =
    userChampionId !== null
      ? recommendationCandidates
      : pickPool === "META" ? priorityCandidates : offMetaCandidates;

  const userChampionUnavailable =
    data !== null &&
    userChampionId !== null &&
    !data.counters.some((candidate) => candidate.champion_id === userChampionId);

  // The request key is derived, not stored in the effect: an effect body may
  // not set state synchronously, and deriving means a role or champion change
  // simply stops matching an older saved key rather than needing a reset pass.
  const unavailableRequestKey =
    userChampionUnavailable && userChampionId !== null
      ? `${role}:${userChampionId}`
      : null;
  const unavailableRequestSaved =
    unavailableRequestKey !== null &&
    savedUnavailableKeys.includes(unavailableRequestKey);

  useEffect(() => {
    if (unavailableRequestKey === null || userChampionId === null) return;
    if (unavailableRequestKeys.current.has(unavailableRequestKey)) return;
    unavailableRequestKeys.current.add(unavailableRequestKey);
    const controller = new AbortController();
    void recordUnavailableChampionRequest(userChampionId, role, controller.signal)
      .then(() =>
        setSavedUnavailableKeys((keys) =>
          keys.includes(unavailableRequestKey)
            ? keys
            : [...keys, unavailableRequestKey]
        )
      )
      .catch(() => {
        // A missing request signal must not prevent the page from explaining
        // that this champion has no served record.
      });
    return () => controller.abort();
  }, [role, userChampionId, unavailableRequestKey]);
  const refreshTime =
    data?.refreshed_at === null || data?.refreshed_at === undefined
      ? null
      : formatRefreshTime(data.refreshed_at);

  return (
    <main className="mx-auto flex w-full max-w-4xl flex-1 flex-col gap-6 px-4 py-10 sm:px-6 lg:py-14">
      <SiteNav />

      <header className="space-y-2">
        <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">
          Counter Finder
        </h1>
        <p className="max-w-2xl text-sm text-muted-foreground">
          Choose the lane opponent to see favorable, practical answers for your
          selected skill band. Add your own champion when you want its matchup
          guide even if it is difficult or has a negative direct record.
          <InfoTooltip label="Where these numbers come from" className="ml-1">
            Low uses up to five patches from EUW, KR, NA, EUNE, and Singapore.
            Mid uses up to three EUW/KR patches. High uses the latest EUW/KR
            patch, so it stays current but may have a wider interval.
          </InfoTooltip>
        </p>
      </header>

      <Card>
        <CardHeader>
          <CardTitle>What are you laning into?</CardTitle>
          <CardDescription>
            Choose the opponent, lane, and skill band. Your champion is optional.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-5">
          <ChampionPicker
            key={`${enemyChampionId ?? "none"}:${
              enemyChampionId === null ? "" : championName(names, enemyChampionId)
            }`}
            options={championOptions}
            names={names}
            value={enemyChampionId}
            onChange={setEnemyChampionId}
          />

          <ChampionPicker
            key={`user:${userChampionId ?? "none"}`}
            options={championOptions}
            names={names}
            value={userChampionId}
            onChange={setUserChampionId}
            label="Your champion (optional)"
            inputId="user-champion"
          />

          <div className="space-y-2">
            <p id="counter-role-help" className="text-sm font-medium">
              Role
            </p>
            <SegmentedRadio
              legend="Role"
              helpId="counter-role-help"
              options={ROLE_OPTIONS}
              value={role}
              onChange={setRole}
            />
            <p className="text-xs text-muted-foreground">
              The role decides whose games are counted. Champion, role and enemy
              champion together are the whole question this page asks.
            </p>
          </div>

          <div className="space-y-2">
            <p id="counter-band-help" className="text-sm font-medium">
              Skill band to emphasise
            </p>
            <SegmentedRadio
              legend="Skill band to emphasise"
              helpId="counter-band-help"
              options={BAND_OPTIONS}
              value={band}
              onChange={setBand}
            />
            <p className="text-xs text-muted-foreground">
              This choice controls recommendation order and filtering. Limited
              direct records stay hidden until you choose to inspect them.
            </p>
          </div>

          <div className="space-y-2">
            <p className="text-sm font-medium">
              Most played {roleLabel(role)} opponents · {BAND_LABELS[band]}
            </p>
            <div className="flex flex-wrap gap-1">
              {shortcutIds.map((championId) => (
                <ShortcutButton
                  key={championId}
                  championId={championId}
                  names={names}
                  onSelect={setEnemyChampionId}
                />
              ))}
            </div>
            {shortcutsLoading ? (
              <p className="text-xs text-muted-foreground">Loading shortcuts…</p>
            ) : shortcutIds.length === 0 ? (
              <p className="text-xs text-muted-foreground">
                No shortcut data is available for this lane and band yet. Search
                for any champion above.
              </p>
            ) : null}
            {IS_MOCK ? (
              <div className="space-y-1 pt-1">
                <p className="text-xs text-muted-foreground">
                  Mock mode is on (NEXT_PUBLIC_API_MOCK=1). One shortcut per
                  fixture state, so every state this page renders is reachable
                  without a backend:
                </p>
                <div className="flex flex-wrap gap-1">
                  {MOCK_SCENARIO_CHAMPION_IDS.map(({ scenario, championId }) => (
                    <ShortcutButton
                      key={scenario}
                      championId={championId}
                      label={scenario}
                      names={names}
                      onSelect={setEnemyChampionId}
                    />
                  ))}
                </div>
              </div>
            ) : null}
          </div>

        </CardContent>
      </Card>

      {phase === "idle" ? (
        <Card>
          <CardHeader>
            <CardTitle>Choose an enemy champion to begin</CardTitle>
            <CardDescription>
              Nothing has been asked of the API yet. Pick a champion above, or
              use a shortcut.
            </CardDescription>
          </CardHeader>
        </Card>
      ) : null}

      {phase === "error" ? (
        <CountersError
          error={error}
          onRetry={() => setAttempt((n) => n + 1)}
        />
      ) : null}

      {phase === "loading" && data === null ? (
        <CountersSkeleton label={`Loading counters against ${enemyName}…`} />
      ) : null}

      {showResults && data ? (
        <section
          aria-labelledby="counter-results-heading"
          aria-busy={isStale}
          className="space-y-4"
        >
          <div className="space-y-1">
            <h2
              id="counter-results-heading"
              className="flex items-center gap-2 text-lg font-semibold tracking-tight"
            >
              {enemyChampionId === null ? null : (
                <ChampionIcon
                  championId={enemyChampionId}
                  champions={names}
                  size={28}
                />
              )}
              <span>
                {data.patch === null
                  ? `Nothing to serve against ${enemyName} yet`
                  : data.counters.length === 0
                    ? `No candidate cleared the floor against ${enemyName}`
                    : userChampionId !== null
                      ? `${championName(names, userChampionId)} against ${enemyName}`
                      : `${recommendationCandidates.length} recommended candidate${recommendationCandidates.length === 1 ? "" : "s"} against ${enemyName}`}
              </span>
            </h2>
            <p className="text-sm text-muted-foreground">
              {roleLabel(data.role)} · patch {data.patch ?? "none"} · emphasis{" "}
              {BAND_LABELS[band]} ({BAND_TIERS[band]}) · floor{" "}
              Low 150, Mid 75, and High 25 games
              {isStale ? (
                <span className="ml-2 italic motion-reduce:not-italic">
                  {data.viewer_band === band
                    ? "refreshing…"
                    : "updating emphasis…"}
                </span>
              ) : null}
            </p>
            <p className="text-xs text-muted-foreground">
              {refreshTime === null
                ? "Stats are refreshing now; the update time will appear after the next completed refresh."
                : `Stats last refreshed ${refreshTime}. New games are included every five minutes.`}
            </p>
          </div>

          {data.patch === null ? (
            <CountersEmpty variant="no-patch" />
          ) : data.counters.length === 0 ? (
            <CountersEmpty
              variant="no-rows"
              role={data.role}
              patch={data.patch}
              minimumSample={data.minimum_sample}
              suppressedMatchups={data.suppressed_matchups}
            />
          ) : (
            <section aria-labelledby="pick-pool-heading" className="space-y-3">
              <div>
                <h3 id="pick-pool-heading" className="text-base font-semibold">
                  {userChampionId !== null
                    ? `Your ${roleLabel(data.role).toLowerCase()} matchup`
                    : pickPool === "META" ? `${roleLabel(data.role)} picks` : "Off-meta picks"}
                </h3>
                <p className="text-sm text-muted-foreground">
                  {userChampionId !== null
                    ? "Your selected champion stays available even when the matchup is hard or its direct win rate is below 51%."
                    : "Recommendations exclude hard matchups. Easy matchups stay visible from 47.5%; other direct records need at least 51% in the selected skill band."}
                </p>
              </div>
              {userChampionId === null ? <div className="flex flex-wrap gap-2" aria-label="Champion pool">
                <Button
                  type="button"
                  size="sm"
                  variant={pickPool === "META" ? "default" : "outline"}
                  onClick={() => setPickPool("META")}
                >
                  Meta picks ({priorityCandidates.length})
                </Button>
                <Button
                  type="button"
                  size="sm"
                  variant={pickPool === "OFF_META" ? "default" : "outline"}
                  onClick={() => setPickPool("OFF_META")}
                >
                  Off-meta picks ({offMetaCandidates.length})
                </Button>
              </div> : null}
              {visibleCandidates.length === 0 ? (
                <p className="rounded-lg border border-dashed px-3 py-2 text-sm text-muted-foreground">
                  {userChampionId !== null
                    ? <>
                        {championName(names, userChampionId)} does not have a served {roleLabel(data.role).toLowerCase()} record yet.
                        {unavailableRequestSaved ? " This request has been saved to help prioritize coverage." : ""}
                      </>
                    : pickPool === "META"
                      ? `No recommended ${roleLabel(data.role).toLowerCase()} picks are available for these filters yet.`
                      : "No recommended off-meta picks are available for these filters."}
                </p>
              ) : (
                <ul className="space-y-4">
                  {visibleCandidates.map((candidate) => (
                    <li key={`${data.role}-${data.enemy_champion_id}-${candidate.champion_id}`}>
                      <CounterCard
                        candidate={candidate}
                        enemyName={enemyName}
                        enemyChampionId={data.enemy_champion_id}
                        role={data.role}
                        emphasis={band}
                        names={names}
                      />
                    </li>
                  ))}
                </ul>
              )}
            </section>
          )}

          <CountersFooter data={data} />
        </section>
      ) : null}

      <footer className="mt-auto border-t pt-4 text-xs text-muted-foreground">
        Laning Lab is an independent project and is not endorsed by or affiliated
        with Riot Games. Champion names and portraits come from Riot&apos;s public
        Data Dragon.
        Counter figures come from ranked games only.
      </footer>
    </main>
  );
}
