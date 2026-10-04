"use client";

import { TriangleAlert } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { InfoTooltip } from "@/components/InfoTooltip";
import { SiteNav } from "@/components/SiteNav";
import {
  SegmentedRadio,
  type SegmentedOption,
} from "@/components/counters/SegmentedRadio";
import { TierListTable } from "@/components/tierlist/TierListTable";
import {
  Alert,
  AlertAction,
  AlertDescription,
  AlertTitle,
} from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import {
  getTierList,
  type CounterRole,
  type TierListBand,
  type TierListRegion,
  type TierListResponse,
} from "@/lib/api";
import { fetchChampionNames, type ChampionNameMap } from "@/lib/champions";
import { bandLabel, BAND_LABELS, BAND_ORDER, BAND_TIERS } from "@/lib/counters";
import { describeError } from "@/lib/errorMessages";
import { formatDateTime, roleLabel } from "@/lib/format";

const ROLE_OPTIONS: readonly SegmentedOption<CounterRole>[] = [
  { value: "TOP", label: "Top", hint: "the solo lane" },
  { value: "MIDDLE", label: "Middle", hint: "the mid lane" },
];

const BAND_OPTIONS: readonly SegmentedOption<TierListBand>[] = [
  { value: "ALL", label: "All ranks", hint: "Gold through Challenger" },
  ...BAND_ORDER.map((band) => ({
    value: band,
    label: BAND_LABELS[band],
    hint: BAND_TIERS[band],
  })),
];

function tierListBandLabel(band: TierListBand): string {
  return band === "ALL" ? "All ranks" : bandLabel(band);
}

const SORT_OPTIONS: readonly SegmentedOption<"win_rate" | "delta">[] = [
  { value: "win_rate", label: "Win rate", hint: "this patch, highest first" },
  { value: "delta", label: "Patch change", hint: "biggest gainers first" },
];

/**
 * All four servers, pooled first because that is the existing, familiar
 * default. SEA is Singapore's platform (sg2).
 */
const REGION_OPTIONS: readonly SegmentedOption<TierListRegion>[] = [
  { value: "ALL", label: "All servers", hint: "EUW + KR pooled" },
  { value: "EUW", label: "EUW", hint: "Europe West only" },
  { value: "KR", label: "KR", hint: "Korea only" },
  { value: "SEA", label: "SEA", hint: "Singapore only" },
];

type Phase = "loading" | "done" | "error";

type Outcome =
  | { requestKey: string; status: "done"; data: TierListResponse }
  | { requestKey: string; status: "error"; error: unknown };

function TierListSkeleton() {
  return (
    <div aria-hidden="true" className="space-y-2">
      <p role="status" className="sr-only">
        Loading the tier list…
      </p>
      <Skeleton className="h-6 w-64 motion-reduce:animate-none" />
      {[0, 1, 2, 3, 4, 5].map((index) => (
        <Skeleton
          key={index}
          className="h-12 w-full motion-reduce:animate-none"
        />
      ))}
    </div>
  );
}

function TierListErrorAlert({
  error,
  onRetry,
}: {
  error: unknown;
  onRetry: () => void;
}) {
  const friendly = describeError(error);
  return (
    <Alert variant="destructive">
      <TriangleAlert aria-hidden="true" />
      <AlertTitle>{friendly.title}</AlertTitle>
      <AlertDescription>
        <p>{friendly.description}</p>
        <p className="mt-2">
          Your role and skill band are still selected. Asking again repeats
          exactly this request.
        </p>
      </AlertDescription>
      <AlertAction>
        <Button variant="outline" size="sm" onClick={onRetry}>
          Try again
        </Button>
      </AlertAction>
    </Alert>
  );
}

export function TierListClient({
  initialData,
  initialNames,
}: {
  initialData: TierListResponse | null;
  initialNames: ChampionNameMap;
}) {
  const [role, setRole] = useState<CounterRole>("TOP");
  const [band, setBand] = useState<TierListBand>("HIGH");
  const [region, setRegion] = useState<TierListRegion>("ALL");
  const [sortBy, setSortBy] = useState<"win_rate" | "delta">("win_rate");
  const [names, setNames] = useState<ChampionNameMap>(initialNames);
  const [outcome, setOutcome] = useState<Outcome | null>(
    initialData
      ? { requestKey: "TOP|HIGH|ALL|0", status: "done", data: initialData }
      : null
  );
  const [attempt, setAttempt] = useState(0);

  const requestKey = [role, band, region, attempt].join("|");
  const runTokenRef = useRef(0);

  useEffect(() => {
    if (Object.keys(initialNames).length > 0) return;
    let active = true;
    void fetchChampionNames().then((map) => {
      if (active) setNames(map);
    });
    return () => {
      active = false;
    };
  }, [initialNames]);

  useEffect(() => {
    const controller = new AbortController();
    const token = ++runTokenRef.current;

    void (async () => {
      try {
        const result = await getTierList(role, band, region, controller.signal);
        if (runTokenRef.current !== token) return;
        setOutcome({ requestKey, status: "done", data: result });
      } catch (caught) {
        if (runTokenRef.current !== token || controller.signal.aborted) return;
        setOutcome({ requestKey, status: "error", error: caught });
      }
    })();

    return () => controller.abort();
  }, [role, band, region, attempt, requestKey]);

  const settled =
    outcome !== null && outcome.requestKey === requestKey ? outcome : null;
  const phase: Phase = settled?.status ?? "loading";
  const data = outcome !== null && outcome.status === "done" &&
    outcome.data.role === role && outcome.data.band === band &&
    outcome.data.region === region
    ? outcome.data
    : null;
  const isStale = phase === "loading" && data !== null;
  const error =
    settled !== null && settled.status === "error" ? settled.error : null;

  return (
    <main className="mx-auto flex w-full max-w-4xl flex-1 flex-col gap-6 px-4 py-10 sm:px-6 lg:py-14">
      <SiteNav />

      <header className="space-y-2">
        <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">
          Tier List
        </h1>
        <p className="max-w-2xl text-sm text-muted-foreground">
          Every champion&apos;s win rate for one lane and skill band, ranked,
          with how much it moved since the last patch.
          <InfoTooltip label="Why this reads differently from the Counter Finder" className="ml-1">
            The Counter Finder pools several patches together so Low and Mid
            have enough games to show at all. This page compares two single
            patches instead, on purpose, because pooling would hide or invent
            a patch-to-patch change. That also means fewer champions clear
            the floor here than on the Counter Finder for the same band.
          </InfoTooltip>
        </p>
      </header>

      <Card>
        <CardHeader className="space-y-4">
          <div className="space-y-2">
            <p id="tier-role-help" className="text-sm font-medium">
              Role
            </p>
            <SegmentedRadio
              legend="Role"
              helpId="tier-role-help"
              options={ROLE_OPTIONS}
              value={role}
              onChange={setRole}
            />
          </div>
          <div className="space-y-2">
            <p id="tier-band-help" className="text-sm font-medium">
              Skill band
            </p>
            <SegmentedRadio
              legend="Skill band"
              helpId="tier-band-help"
              options={BAND_OPTIONS}
              value={band}
              onChange={setBand}
            />
          </div>
          <div className="space-y-2">
            <p id="tier-region-help" className="text-sm font-medium">
              Server
            </p>
            <SegmentedRadio
              legend="Server"
              helpId="tier-region-help"
              options={REGION_OPTIONS}
              value={region}
              onChange={setRegion}
            />
            <p className="text-xs text-muted-foreground">
              A named server reads that platform&apos;s own games, unpooled.
              &quot;All servers&quot; is EUW and KR pooled together when they
              agree closely enough, the same basis the Counter Finder uses.
            </p>
          </div>
          <div className="space-y-2">
            <p id="tier-sort-help" className="text-sm font-medium">
              Sort by
            </p>
            <SegmentedRadio
              legend="Sort by"
              helpId="tier-sort-help"
              options={SORT_OPTIONS}
              value={sortBy}
              onChange={setSortBy}
            />
          </div>
        </CardHeader>
        <CardContent>
          {phase === "loading" && data === null ? <TierListSkeleton /> : null}
          {phase === "error" ? (
            <TierListErrorAlert
              error={error}
              onRetry={() => setAttempt((n) => n + 1)}
            />
          ) : null}
          {data ? (
            <div aria-busy={isStale} className="space-y-3">
              <div className="space-y-1">
                <p className="text-sm text-muted-foreground">
                  {roleLabel(data.role)} · {tierListBandLabel(data.band)} ·
                  patch{" "}
                  {data.patch ?? "none"}
                  {isStale ? (
                    <span className="ml-2 italic motion-reduce:not-italic">
                      updating…
                    </span>
                  ) : null}
                </p>
                <p className="text-xs text-muted-foreground">
                  {data.refreshed_at === null
                    ? "Stats are refreshing now; the update time will appear after the next completed refresh."
                    : `Stats last refreshed ${formatDateTime(data.refreshed_at)}.`}
                </p>
              </div>

              {data.patch === null ? (
                <p className="rounded-lg border border-dashed px-3 py-4 text-sm text-muted-foreground">
                  No patch has enough games yet to serve this list.
                </p>
              ) : data.champions.length === 0 ? (
                <p className="rounded-lg border border-dashed px-3 py-4 text-sm text-muted-foreground">
                  No champion has cleared the {data.minimum_sample}-game floor
                  for {tierListBandLabel(data.band)}{" "}
                  {roleLabel(data.role).toLowerCase()}{" "}
                  on patch {data.patch} yet.
                </p>
              ) : (
                <TierListTable
                  role={role}
                  entries={data.champions}
                  names={names}
                  sortBy={sortBy}
                  previousPatch={data.previous_patch}
                />
              )}
            </div>
          ) : null}
        </CardContent>
      </Card>

      <footer className="mt-auto border-t pt-4 text-xs text-muted-foreground">
        Laning Lab is an independent project and is not endorsed by or
        affiliated with Riot Games. Champion names and portraits come from
        Riot&apos;s public Data Dragon. Win rates come from ranked games only.
      </footer>
    </main>
  );
}
