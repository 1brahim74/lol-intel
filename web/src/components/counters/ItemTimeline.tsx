"use client";

import { useEffect, useState } from "react";

import { InfoTooltip } from "@/components/InfoTooltip";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import {
  getMatchupItems,
  type CounterRole,
  type MatchupBootOption,
  type MatchupBuild,
  type MatchupBuildStep,
  type MatchupGuideItem,
  type MatchupItemsResponse,
  type MatchupSummoner,
} from "@/lib/api";
import { spellIcon } from "@/lib/game-assets";
import { EUW_KR_NOTE, formatCi95, formatSample } from "@/lib/counters";
import { formatGames, formatPercent } from "@/lib/format";

/**
 * The measured high-elo builds for one pair (contract §4.1).
 *
 * The backend groups games by their first legendary item BEFORE averaging, so
 * every block is internally coherent: it is the games that actually opened the
 * same way, measured only against each other. Up to three builds are shown,
 * most played first; `builds_differ_significantly` decides whether one may be
 * led with, and no build is called the best just because it is the most played.
 *
 * Fetching is lazy — the parent only mounts this when the guide is opened — and
 * session-cached by (role, champion, opponent) so collapsing and reopening, or
 * returning to the same pair, never asks the API twice.
 */

/** One or more steps whose median minute floors to the same game minute. */
export interface BuildCell {
  minute: number;
  steps: MatchupBuildStep[];
}

/**
 * Group adjacent steps into whole minutes. The API sends them ordered by
 * `median_minute`, so a recall that bought several things shares a cell and the
 * strip reads the way the build does.
 */
export function groupStepsByMinute(steps: readonly MatchupBuildStep[]): BuildCell[] {
  const cells: BuildCell[] = [];
  for (const step of steps) {
    const minute = Math.floor(step.median_minute);
    const current = cells[cells.length - 1];
    if (current && current.minute === minute) {
      current.steps.push(step);
    } else {
      cells.push({ minute, steps: [step] });
    }
  }
  return cells;
}

/** Session cache keyed by (role, champion, opponent). The pending map dedupes a
 * second mount that asks for a key whose first request is still open. */
const timelineCache = new Map<string, MatchupItemsResponse>();
const timelineRequests = new Map<string, Promise<MatchupItemsResponse>>();

function timelineKey(
  role: CounterRole,
  championId: number,
  enemyChampionId: number
): string {
  return `${role}|${championId}|${enemyChampionId}`;
}

function loadTimeline(
  enemyChampionId: number,
  role: CounterRole,
  championId: number
): Promise<MatchupItemsResponse> {
  const key = timelineKey(role, championId, enemyChampionId);
  const cached = timelineCache.get(key);
  if (cached) return Promise.resolve(cached);

  const pending = timelineRequests.get(key);
  if (pending) return pending;

  const request = getMatchupItems(enemyChampionId, { role, championId })
    .then((response) => {
      timelineCache.set(key, response);
      timelineRequests.delete(key);
      return response;
    })
    .catch((error: unknown) => {
      timelineRequests.delete(key);
      throw error;
    });

  timelineRequests.set(key, request);
  return request;
}

/** A decimal game minute, e.g. `14.3m`. */
function formatMinute(minute: number): string {
  return `${minute.toFixed(1)}m`;
}

/**
 * The full measured sentence behind one timeline step, used by its tooltip. The
 * share and the games are shown as text too; this repeats them with the timing
 * for anyone who hovers.
 */
function describeStep(
  step: MatchupBuildStep,
  buildGames: number,
  names: Record<string, string>,
  showStats: boolean
): string {
  if (!showStats) {
    return `${itemName(names, step.item_id)}: median ${formatMinute(
      step.median_minute
    )}.`;
  }
  return `${itemName(names, step.item_id)}: bought in ${formatSample(
    step.games
  )} of this build's ${formatGames(buildGames)} (${formatPercent(
    step.share
  )}); median ${formatMinute(step.median_minute)}.`;
}

/**
 * Names arrive with the response (contract 4.1), keyed by id as a string. A
 * missing id falls back to its number rather than to an empty label: "Item
 * 3078" is poor, but an unlabelled image is worse.
 */
export function itemName(names: Record<string, string>, itemId: number): string {
  return names[String(itemId)] ?? `Item ${itemId}`;
}

export function ItemArt({
  itemId,
  className = "h-10 w-10 rounded-md ring-1 ring-foreground/15",
  label,
}: {
  itemId: number;
  className?: string;
  label?: string;
}) {
  return (
    // eslint-disable-next-line @next/next/no-img-element
    <img
      className={className}
      src={`/item-art/${itemId}.png`}
      alt={label ?? `Item ${itemId}`}
      title={label}
      onError={(event) => {
        event.currentTarget.onerror = null;
        event.currentTarget.src = "/item-art/missing.svg";
      }}
    />
  );
}

function ScopeLine({ caption }: { caption: string }) {
  return (
    <p className="flex flex-wrap items-center gap-1 text-xs tabular-nums text-muted-foreground">
      {caption}
      <InfoTooltip label="What the build scope means">
        {EUW_KR_NOTE} High is the single-patch, two-region band; Low and Mid
        purchase paths are not served.
      </InfoTooltip>
    </p>
  );
}

function TimelineSkeleton() {
  return (
    <div className="mt-2">
      <p role="status" className="text-xs text-muted-foreground">
        Loading measured builds…
      </p>
      <div aria-hidden="true" className="mt-2 flex gap-2 overflow-hidden">
        {[0, 1, 2, 3].map((index) => (
          <Skeleton
            key={index}
            className="h-24 w-20 shrink-0 motion-reduce:animate-none"
          />
        ))}
      </div>
    </div>
  );
}

/** One finished build item or tier-two boot on the route. */
function TimelineItem({
  step,
  buildGames,
  names,
  showStats,
}: {
  step: MatchupBuildStep;
  buildGames: number;
  names: Record<string, string>;
  showStats: boolean;
}) {
  return (
    <div className="flex items-end gap-1">
      <ItemArt
        itemId={step.item_id}
        label={describeStep(step, buildGames, names, showStats)}
        className="h-9 w-9 rounded-md ring-1 ring-foreground/15"
      />
    </div>
  );
}

/**
 * One timestamp in the build diagram. The diagram intentionally has no
 * horizontal carousel: purchase moments wrap onto a new line on narrow cards,
 * keeping the entire route visible without a separate interaction.
 */
export function TimelineMoment({
  cell,
  buildGames,
  names,
  showStats,
}: {
  cell: BuildCell;
  buildGames: number;
  names: Record<string, string>;
  showStats: boolean;
}) {
  return (
    <div className="flex min-w-11 flex-col items-center gap-1">
      <div className="flex items-end gap-1">
        {cell.steps.map((step, index) => (
          <TimelineItem
            key={`${step.item_id}-${index}`}
            step={step}
            buildGames={buildGames}
            names={names}
            showStats={showStats}
          />
        ))}
      </div>
      <span className="text-[11px] font-semibold tabular-nums text-muted-foreground">
        {cell.minute}m
      </span>
    </div>
  );
}

/**
 * A build's own median purchase order. The API has already reduced it to the
 * starter, one tier-two boot, three completed core items, and the components
 * that lead into them. Keeping those components is essential: the order tells
 * a player what to buy on each recall, not merely the eventual inventory.
 */
function BuildStrip({
  build,
  names,
  showStats,
  antiHealItemId,
}: {
  build: MatchupBuild;
  names: Record<string, string>;
  showStats: boolean;
  antiHealItemId: number | null;
}) {
  const antiHealStep = antiHealItemId
    ? build.timeline.find((step) => step.item_id === antiHealItemId)
    : undefined;
  const route = [
    ...build.timeline,
    ...(antiHealStep ? [antiHealStep] : []),
  ]
    .filter(
      (step, index, steps) =>
        steps.findIndex((candidate) => candidate.item_id === step.item_id) === index
    )
    .sort(
      (left, right) =>
        left.median_minute - right.median_minute || left.item_id - right.item_id
    );
  const cells = groupStepsByMinute(route);

  if (cells.length === 0) {
    return (
      <p className="mt-2 text-xs text-muted-foreground">
        This build recorded no item purchases.
      </p>
    );
  }

  return (
    <ol
      aria-label="Median item purchase order"
      className="mt-3 flex flex-wrap items-start gap-x-2 gap-y-3 rounded-lg border border-border/70 bg-muted/20 px-3 py-3"
    >
        {cells.map((cell, index) => (
          <li key={`${cell.minute}-${index}`} className="flex items-center gap-2">
            {index > 0 ? (
              <span
                aria-hidden="true"
                className="text-base leading-none text-muted-foreground/70"
              >
                ›
              </span>
            ) : null}
            <TimelineMoment
              cell={cell}
              buildGames={build.games}
              names={names}
              showStats={showStats}
            />
          </li>
        ))}
    </ol>
  );
}

/** One clustered build: identity, its win rate with sample, and its timeline. */
function BuildBlock({
  build,
  names,
  showWinRates,
  antiHealItemId,
}: {
  build: MatchupBuild;
  names: Record<string, string>;
  showWinRates: boolean;
  antiHealItemId: number | null;
}) {
  return (
    <div className="rounded-lg border bg-background/40 p-3">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-2">
        {!showWinRates ? (
          <span className="text-xs font-medium tabular-nums text-muted-foreground">
            {build.games.toLocaleString()} Master+ games · {formatPercent(build.share)}
            {" "}of Master+ pair games
          </span>
        ) : null}
        {showWinRates && build.preferred ? (
          <Badge
            variant="secondary"
            className="bg-emerald-500/15 text-emerald-700 dark:text-emerald-400"
          >
            Higher win rate
          </Badge>
        ) : null}
        {showWinRates ? (
          <>
            <span className="text-sm font-semibold tabular-nums">
              {formatPercent(build.win_rate)}
            </span>
            <span className="text-xs tabular-nums text-muted-foreground">
              {formatCi95(build.ci95)}
            </span>
          </>
        ) : null}
        {showWinRates ? (
          <>
            <span className="text-xs tabular-nums text-muted-foreground">
              {formatGames(build.games)}
            </span>
            <span className="text-xs tabular-nums text-muted-foreground">
              · {formatPercent(build.share)} of games
            </span>
          </>
        ) : null}
        <InfoTooltip label="What one build block means">
          One build high-elo players took in this exact matchup: the games whose
          first legendary item was the same, measured only against each other.
          The diagram is this build&apos;s median purchase order.
        </InfoTooltip>
      </div>
      <BuildStrip
        build={build}
        names={names}
        showStats={showWinRates}
        antiHealItemId={antiHealItemId}
      />
    </div>
  );
}

/** Boots are a separate decision from the item core, with their own sample. */
function BootsRow({
  boots,
  names,
  showWinRates,
}: {
  boots: readonly MatchupBootOption[];
  names: Record<string, string>;
  showWinRates: boolean;
}) {
  if (boots.length === 0) return null;
  return (
    <div className="mt-3">
      <p className="flex flex-wrap items-center gap-1 text-xs font-medium uppercase text-muted-foreground">
        Boots, separate from the item core
        <InfoTooltip label="Why boots are a separate choice">
          Boots are chosen independently of the item core, so their games and
          win rates are counted on their own.
        </InfoTooltip>
      </p>
      <ul className="mt-2 flex flex-wrap gap-2">
        {boots.map((boot) => (
          <li
            key={boot.item_id}
            className="flex items-center gap-2 rounded-lg border bg-background/40 px-2 py-1.5"
          >
            <ItemArt
              itemId={boot.item_id}
              label={itemName(names, boot.item_id)}
              className="h-9 w-9 rounded-md ring-1 ring-foreground/15"
            />
            <div className="flex flex-col text-[11px] tabular-nums">
              <span className="text-muted-foreground">
                {itemName(names, boot.item_id)}
              </span>
              {showWinRates ? (
                <span className="font-semibold">
                  {formatPercent(boot.win_rate)}{" "}
                  <span className="font-normal text-muted-foreground">
                    {formatCi95(boot.ci95)}
                  </span>
                </span>
              ) : null}
              {showWinRates ? (
                <span className="text-muted-foreground">
                  {formatGames(boot.games)}
                </span>
              ) : null}
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}

/**
 * The reviewed workbook route is the dependable baseline for a valid guide.
 * It deliberately has no game count or win rate: those belong only to the
 * separate High-elo measurement above.
 */
function ReviewedBuild({ items }: { items: readonly MatchupGuideItem[] }) {
  if (items.length === 0) return null;

  return (
    <div className="mt-3 rounded-lg border bg-background/40 p-3">
      <p className="text-xs font-medium uppercase text-muted-foreground">
        Reviewed matchup build
      </p>
      <p className="mt-1 text-xs text-muted-foreground">
        This exact matchup has a reviewed build route. It is shown while the
        live High-elo pair sample is still too small for a measured timeline.
      </p>
      <ol
        aria-label="Reviewed matchup build order"
        className="mt-3 flex flex-wrap items-center gap-x-2 gap-y-3"
      >
        {items.map((item, index) => (
          <li key={`${item.id ?? item.name}-${index}`} className="flex items-center gap-2">
            {index > 0 ? (
              <span aria-hidden="true" className="text-base leading-none text-muted-foreground/70">
                ›
              </span>
            ) : null}
            <div className="flex w-20 flex-col items-center gap-1 text-center text-[11px] text-muted-foreground">
              {item.id ? (
                <ItemArt itemId={item.id} label={item.name} />
              ) : (
                <div className="flex h-10 w-10 items-center justify-center rounded-md bg-muted text-lg">?</div>
              )}
              <span>{item.name}</span>
            </div>
          </li>
        ))}
      </ol>
    </div>
  );
}

function TimelineBody({
  data,
  showWinRates,
  reviewedItems,
  antiHealItemId,
}: {
  data: MatchupItemsResponse;
  showWinRates: boolean;
  reviewedItems: readonly MatchupGuideItem[];
  antiHealItemId: number | null;
}) {
  // The patch is null before any is served; saying so beats printing the word
  // "null" into the scope line.
  const scope = data.patch
    ? `High elo (Master+), patch ${data.patch}, EUW + KR`
    : "High elo (Master+), EUW + KR";
  const caption = showWinRates
    ? `${scope} · ${formatSample(data.games_with_items)} of ${formatSample(
        data.pair_games
      )} games have item data`
    : `${scope} purchase route`;

  // A 200 with no games at all is not an error: the approved never-played line.
  if (data.pair_games === 0) {
    return (
      <div className="mt-2">
        <ScopeLine caption={caption} />
        <p className="mt-2 text-xs text-muted-foreground">
          This pair has not been recorded on this patch in high elo.
        </p>
      </div>
    );
  }

  const belowFloor = data.games_with_items < data.minimum_sample;
  // A repeating purchase route is still useful beneath the pair floor. Its
  // game count and usage share remain visible, but its win rate and any
  // preferred-build claim stay withheld until the sample is large enough.
  const builds = data.builds;
  const boots = data.boots;
  const showMeasuredWinRates = showWinRates && !belowFloor;
  // When the intervals separate, the build the API preferred leads the list;
  // otherwise the API's most-played-first order is kept.
  const orderedBuilds = data.builds_differ_significantly
    ? [...builds].sort((a, b) => Number(b.preferred) - Number(a.preferred))
    : builds;

  return (
    <div className="mt-2">
      <ScopeLine caption={caption} />
      {belowFloor ? (
        <p className="mt-2 text-xs text-amber-700 dark:text-amber-400">
          Small direct sample: this route comes from {formatSample(
            data.games_with_items
          )} of the {formatSample(
            data.minimum_sample
          )} High-elo pair games. It shows what those players bought, but does
          not claim which build wins more.
        </p>
      ) : null}
      {builds.length === 0 ? (
        <>
          <p className="mt-2 text-xs text-muted-foreground">
            No direct build repeated enough to form a route on this patch.
          </p>
          <ReviewedBuild items={reviewedItems} />
        </>
      ) : (
        <div className="mt-3 space-y-3">
          {showMeasuredWinRates && !data.builds_differ_significantly && builds.length >= 2 ? (
            <p className="text-xs text-muted-foreground">
              Win rates are about equal, so all are shown.
            </p>
          ) : null}
          {orderedBuilds.map((build, index) => (
            <BuildBlock
              key={`${build.core.join("-")}-${index}`}
              build={build}
              names={data.names}
              showWinRates={showMeasuredWinRates}
              antiHealItemId={antiHealItemId}
            />
          ))}
        </div>
      )}
      <BootsRow boots={boots} names={data.names} showWinRates={showMeasuredWinRates} />
      <SummonersRow options={data.summoners ?? []} />
    </div>
  );
}

/** The spell pairs players actually took into this matchup, most played first. */
function SummonersRow({ options }: { options: MatchupSummoner[] }) {
  if (options.length === 0) return null;
  return (
    <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-2 text-xs text-muted-foreground">
      <span className="font-medium text-foreground">Spells</span>
      {options.map((option) => {
        const icons = option.spells.map((id) => spellIcon(id));
        const label = icons.map((icon, index) => icon?.name ?? `Spell ${option.spells[index]}`).join(" + ");
        return (
          <span key={option.spells.join("-")} className="flex items-center gap-1.5" title={label}>
            {icons.map((icon, index) =>
              icon ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img
                  key={option.spells[index]}
                  src={icon.url}
                  alt={icon.name}
                  width={28}
                  height={28}
                  loading="lazy"
                  className="h-7 w-7 rounded-md ring-1 ring-foreground/15"
                />
              ) : (
                <span key={option.spells[index]}>{`Spell ${option.spells[index]}`}</span>
              ),
            )}
            <span className="tabular-nums">{Math.round(option.share * 100)}%</span>
          </span>
        );
      })}
    </div>
  );
}

type TimelineState =
  | { status: "loading" }
  | { status: "ready"; data: MatchupItemsResponse }
  | { status: "error" };

export function ItemTimeline({
  role,
  championId,
  enemyChampionId,
  emphasis,
  reviewedItems = [],
  antiHealItem = null,
}: {
  role: CounterRole;
  championId: number;
  enemyChampionId: number;
  emphasis: "LOW" | "MID" | "HIGH";
  reviewedItems?: readonly MatchupGuideItem[];
  antiHealItem?: MatchupGuideItem | null;
}) {
  const [state, setState] = useState<TimelineState>({ status: "loading" });
  const [attempt, setAttempt] = useState(0);

  // A card is keyed by (role, champion, opponent) upstream, so these props are
  // stable for this component's life; the deps still name every value used.
  useEffect(() => {
    let active = true;
    void loadTimeline(enemyChampionId, role, championId)
      .then((data) => {
        if (active) setState({ status: "ready", data });
      })
      .catch(() => {
        if (active) setState({ status: "error" });
      });
    return () => {
      active = false;
    };
  }, [role, championId, enemyChampionId, attempt]);

  const retry = () => {
    setState({ status: "loading" });
    setAttempt((value) => value + 1);
  };

  return (
    <div>
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <p className="text-xs font-medium uppercase text-muted-foreground">
          Build path
        </p>
        <InfoTooltip label="How the measured builds differ from the guide">
          When there is enough High-elo pair data, each block is one build
          players actually took in this exact matchup. If that sample is too
          small, the reviewed matchup build is shown instead without live
          statistics.
        </InfoTooltip>
      </div>
      {state.status === "loading" ? <TimelineSkeleton /> : null}
      {state.status === "error" ? (
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <p className="text-xs text-muted-foreground">
            The measured builds could not be loaded right now.
          </p>
          <Button size="xs" variant="outline" onClick={retry}>Retry builds</Button>
        </div>
      ) : null}
      {state.status === "ready" ? (
        <TimelineBody
          data={state.data}
          showWinRates={emphasis === "HIGH"}
          reviewedItems={reviewedItems}
          antiHealItemId={antiHealItem?.id ?? null}
        />
      ) : null}
    </div>
  );
}
