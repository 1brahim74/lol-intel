"use client";

import { useEffect, useState } from "react";

import { InfoTooltip } from "@/components/InfoTooltip";
import { Skeleton } from "@/components/ui/skeleton";
import {
  getMatchupItems,
  type CounterRole,
  type MatchupBuild,
  type MatchupBuildPurchase,
  type MatchupBuildTier,
  type MatchupItemStep,
  type MatchupItemsResponse,
} from "@/lib/api";
import { EUW_KR_NOTE, formatSample } from "@/lib/counters";
import { formatPercent } from "@/lib/format";

/**
 * The measured high-elo purchase timeline for one pair (contract §4.1).
 *
 * The primary answer is `build`: ONE real game's purchase order, picked by rank
 * (Challenger, then Grandmaster, then Master, then unknown). It is an instance,
 * not an average — an average across games blends builds that never coexisted,
 * which is what made the aggregate read as a path nobody played. The header line
 * names whose game it is, and every purchase keeps its place in the sequence,
 * including the potions and wards.
 *
 * `steps` is the aggregate answer to "how often is each item bought, and when".
 * It stays in the response but is demoted into a collapsed disclosure beside the
 * one concrete build: useful context, misleading as a build path on its own.
 *
 * Fetching is lazy — the parent only mounts this when the guide is opened — and
 * session-cached by (role, champion, opponent) so collapsing and reopening, or
 * returning to the same pair, never asks the API twice.
 */

/** One or more purchases whose decimal minutes floor to the same game minute. */
interface BuildCell {
  minute: number;
  purchases: MatchupBuildPurchase[];
}

/**
 * Group adjacent purchases into whole minutes. The game sends them in the order
 * they happened, so a recall that bought several things shares a cell and the
 * strip reads the way the reference build does.
 */
function groupPurchasesByMinute(
  purchases: readonly MatchupBuildPurchase[]
): BuildCell[] {
  const cells: BuildCell[] = [];
  for (const purchase of purchases) {
    const minute = Math.floor(purchase.minute);
    const current = cells[cells.length - 1];
    if (current && current.minute === minute) {
      current.purchases.push(purchase);
    } else {
      cells.push({ minute, purchases: [purchase] });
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

/** A step's 25–75% timing span, e.g. `12.0–15.9m`. */
function formatMinuteRange(step: MatchupItemStep): string {
  return `${step.p25_minute.toFixed(1)}–${step.p75_minute.toFixed(1)}m`;
}

/** The full measured sentence behind one aggregate step, used by its tooltip. */
function describeStep(step: MatchupItemStep, pairGames: number): string {
  const recipe =
    step.recipe.length > 0
      ? ` Built from ${step.recipe.length} component${
          step.recipe.length === 1 ? "" : "s"
        }.`
      : "";
  return `Item ${step.item_id}: first bought in ${formatSample(
    step.games
  )} of ${formatSample(pairGames)} pair games (${formatPercent(
    step.pick_rate
  )}); median ${formatMinute(step.median_minute)}, 25–75% ${formatMinuteRange(
    step
  )}.${recipe}`;
}

/** A `mm:ss` game length, e.g. `30:34`. */
function formatDuration(seconds: number): string {
  const total = Math.max(0, Math.round(seconds));
  const minutes = Math.floor(total / 60);
  const remainder = total % 60;
  return `${minutes}:${String(remainder).padStart(2, "0")}`;
}

const BUILD_TIER_LABELS: Record<Exclude<MatchupBuildTier, null>, string> = {
  CHALLENGER: "Challenger",
  GRANDMASTER: "Grandmaster",
  MASTER: "Master",
};

/**
 * The rank behind the build. `null` is not a missing value to hide: it means
 * Master+ with no finer rank recorded, which the contract treats as an honest
 * label.
 */
function buildTierLabel(tier: MatchupBuildTier): string {
  return tier === null ? "Master+ (rank not recorded)" : BUILD_TIER_LABELS[tier];
}

/**
 * Riot platform codes (e.g. `euw1`) to the region a reader knows. Unknown codes
 * fall back to the upper-cased code rather than being dropped.
 */
const PLATFORM_LABELS: Record<string, string> = {
  euw1: "EUW",
  eun1: "EUNE",
  na1: "NA",
  kr: "KR",
  jp1: "JP",
  br1: "BR",
  la1: "LAN",
  la2: "LAS",
  oc1: "OCE",
  tr1: "TR",
  ru: "RU",
};

function platformLabel(platform: string): string {
  const key = platform.trim().toLowerCase();
  return PLATFORM_LABELS[key] ?? platform.toUpperCase();
}

/**
 * The noise a strip de-emphasises without hiding: potions and wards stay in the
 * exact minute they were bought, but smaller and dimmer than the items that
 * define the build.
 */
function isNoise(purchase: MatchupBuildPurchase): boolean {
  return purchase.kind === "consumable" || purchase.kind === "trinket";
}

function describePurchase(purchase: MatchupBuildPurchase): string {
  const recipe =
    purchase.recipe.length > 0
      ? ` Built from ${purchase.recipe.length} component${
          purchase.recipe.length === 1 ? "" : "s"
        }.`
      : "";
  return `Item ${purchase.item_id} (${purchase.kind}) bought at ${purchase.minute.toFixed(
    1
  )}m.${recipe}`;
}

function ItemArt({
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
      <InfoTooltip label="What the timeline scope means">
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
        Loading measured timeline…
      </p>
      <div aria-hidden="true" className="mt-2 flex gap-2 overflow-hidden">
        {[0, 1, 2, 3].map((index) => (
          <Skeleton
            key={index}
            className="h-20 w-16 shrink-0 motion-reduce:animate-none"
          />
        ))}
      </div>
    </div>
  );
}

/** One recall: several icons when the game bought several things that minute. */
function BuildCellView({ cell }: { cell: BuildCell }) {
  return (
    <div className="flex flex-col items-center gap-1 rounded-lg border bg-background/40 px-2 py-1.5">
      <div className="flex items-center gap-1">
        {cell.purchases.map((purchase, index) => (
          <ItemArt
            key={`${purchase.item_id}-${index}`}
            itemId={purchase.item_id}
            label={describePurchase(purchase)}
            className={
              isNoise(purchase)
                ? "h-6 w-6 rounded ring-1 ring-foreground/10 opacity-60"
                : "h-10 w-10 rounded-md ring-1 ring-foreground/15"
            }
          />
        ))}
      </div>
      <span className="text-xs font-semibold tabular-nums">{cell.minute}m</span>
    </div>
  );
}

/**
 * The primary answer: one real game's purchase order, with a header that names
 * whose game it is. Never an average, and never a win rate — a single game is an
 * instance, not a statistic.
 */
function BuildStrip({ build }: { build: MatchupBuild }) {
  const cells = groupPurchasesByMinute(build.purchases);

  return (
    <div className="mt-2">
      <p className="flex flex-wrap items-center gap-x-1.5 text-xs tabular-nums">
        <span className="font-semibold text-foreground">
          {buildTierLabel(build.tier)}
        </span>
        <span aria-hidden="true" className="text-muted-foreground">
          ·
        </span>
        <span className="text-muted-foreground">
          {platformLabel(build.platform)}
        </span>
        <span aria-hidden="true" className="text-muted-foreground">
          ·
        </span>
        <span
          className={
            build.win
              ? "font-medium text-emerald-600 dark:text-emerald-400"
              : "font-medium text-rose-600 dark:text-rose-400"
          }
        >
          {build.win ? "win" : "loss"}
        </span>
        <span aria-hidden="true" className="text-muted-foreground">
          ·
        </span>
        <span className="text-muted-foreground">
          {formatDuration(build.game_duration_s)}
        </span>
        <InfoTooltip label="Where this build comes from">
          One real high-elo game for this exact matchup — the highest-ranked
          game on record for the pair, not an average across games. It carries
          no win rate: a single game is an instance, not a statistic. Potions
          and wards are shown smaller but stay in the minute they were bought.
        </InfoTooltip>
      </p>

      {cells.length === 0 ? (
        <p className="mt-2 text-xs text-muted-foreground">
          This game recorded no purchases.
        </p>
      ) : (
        <div className="mt-2 overflow-x-auto pb-1">
          <ol className="flex w-max items-stretch gap-1">
            {cells.map((cell, index) => (
              <li
                key={`${cell.minute}-${index}`}
                className="flex items-stretch gap-1"
              >
                {index > 0 ? (
                  <span
                    aria-hidden="true"
                    className="self-center text-muted-foreground"
                  >
                    ›
                  </span>
                ) : null}
                <BuildCellView cell={cell} />
              </li>
            ))}
          </ol>
        </div>
      )}
    </div>
  );
}

/**
 * The aggregate, demoted to context: how often each item appears across the
 * pair's games, with pick rate, games and the 25–75% timing range. Collapsed by
 * default so it cannot be mistaken for the build, but every sample size stays
 * visible one interaction away.
 */
function AggregateDisclosure({
  steps,
  pairGames,
}: {
  steps: readonly MatchupItemStep[];
  pairGames: number;
}) {
  if (steps.length === 0) return null;

  return (
    <details className="mt-3">
      <summary className="cursor-pointer text-xs text-muted-foreground hover:text-foreground">
        Aggregate: how often each item was bought across the pair&apos;s{" "}
        {formatSample(pairGames)} games ({steps.length} items)
      </summary>
      <ul className="mt-2 flex flex-wrap gap-1.5">
        {steps.map((step) => (
          <li
            key={step.item_id}
            className="flex items-center gap-1.5 rounded-md border bg-background/40 px-2 py-1"
          >
            <ItemArt
              itemId={step.item_id}
              label={`Item ${step.item_id} (${step.kind})`}
              className="h-6 w-6 rounded ring-1 ring-foreground/15"
            />
            <span className="text-[11px] tabular-nums">
              {formatPercent(step.pick_rate)}
            </span>
            <span className="text-[11px] tabular-nums text-muted-foreground">
              {formatSample(step.games)} games
            </span>
            <span className="text-[11px] tabular-nums text-muted-foreground">
              {formatMinuteRange(step)}
            </span>
            <InfoTooltip label={`Timing detail for item ${step.item_id}`}>
              {describeStep(step, pairGames)}
            </InfoTooltip>
          </li>
        ))}
      </ul>
    </details>
  );
}

function TimelineBody({ data }: { data: MatchupItemsResponse }) {
  const caption = `High elo (Master+), patch ${data.patch}, EUW + KR · ${formatSample(
    data.pair_games
  )} games`;

  const belowFloor =
    data.pair_games > 0 && data.pair_games < data.minimum_sample;

  // No High game at all on this patch: a 200, not an error. There is no build to
  // name and no aggregate to qualify.
  if (data.build === null) {
    return (
      <div className="mt-2">
        <ScopeLine caption={caption} />
        <p className="mt-2 text-xs text-muted-foreground">
          This pair has not been recorded on this patch in high elo.
        </p>
      </div>
    );
  }

  return (
    <div className="mt-2">
      <ScopeLine caption={caption} />
      <BuildStrip build={data.build} />

      {belowFloor ? (
        <p className="mt-2 text-xs text-muted-foreground">
          The build above is one real game, not an average. This pair has{" "}
          {formatSample(data.pair_games)} of the{" "}
          {formatSample(data.minimum_sample)} games High needs before a build
          path is drawn. The win rates above are unaffected. The item aggregate
          is withheld until the pair reaches the floor.
        </p>
      ) : null}

      {!belowFloor && data.steps.length === 0 ? (
        <p className="mt-2 text-xs text-muted-foreground">
          No item cleared the aggregate&apos;s purchase gate for this pair on
          this patch yet.
        </p>
      ) : null}

      <AggregateDisclosure steps={data.steps} pairGames={data.pair_games} />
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
}: {
  role: CounterRole;
  championId: number;
  enemyChampionId: number;
}) {
  const [state, setState] = useState<TimelineState>({ status: "loading" });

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
  }, [role, championId, enemyChampionId]);

  return (
    <div>
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <p className="text-xs font-medium uppercase text-muted-foreground">
          Measured purchase timeline
        </p>
        <InfoTooltip label="How the measured timeline differs from the guide">
          One real high-elo game&apos;s purchase order for this exact matchup is
          shown first, named by rank. The aggregate across the pair&apos;s games
          is collapsed beneath it. Neither is taken from the reviewed guide
          below.
        </InfoTooltip>
      </div>
      {state.status === "loading" ? <TimelineSkeleton /> : null}
      {state.status === "error" ? (
        <p className="mt-2 text-xs text-muted-foreground">
          The measured purchase timeline is not available right now.
        </p>
      ) : null}
      {state.status === "ready" ? <TimelineBody data={state.data} /> : null}
    </div>
  );
}
