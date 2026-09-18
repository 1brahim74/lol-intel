"use client";

import { useEffect, useState } from "react";

import { InfoTooltip } from "@/components/InfoTooltip";
import { Skeleton } from "@/components/ui/skeleton";
import {
  getMatchupItems,
  type CounterRole,
  type MatchupItemStep,
  type MatchupItemsResponse,
} from "@/lib/api";
import { EUW_KR_NOTE, formatSample } from "@/lib/counters";
import { formatPercent } from "@/lib/format";

/**
 * The measured high-elo purchase timeline for one pair (contract §4.1).
 *
 * It is a companion to, not a replacement for, the reviewed guide: every number
 * here is measured from item purchases in high-elo games for this exact
 * matchup, and the scope line says so rather than letting a reader assume the
 * two blocks share a source.
 *
 * Fetching is lazy — the parent only mounts this when the guide is opened — and
 * session-cached by (role, champion, opponent) so collapsing and reopening, or
 * returning to the same pair, never asks the API twice.
 */

/** One or more steps whose medians fall in the same whole minute. */
interface TimelineCell {
  minute: number;
  steps: MatchupItemStep[];
}

/**
 * Group adjacent steps into whole minutes. The grouping minute is the floor of
 * `median_minute` — the game minute a purchase happened in — which is also what
 * lets two items bought on the same recall share a cell.
 */
function groupStepsByMinute(
  steps: readonly MatchupItemStep[]
): TimelineCell[] {
  const cells: TimelineCell[] = [];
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

/**
 * Session cache keyed by (role, champion, opponent). The pending map dedupes a
 * second mount that asks for a key whose first request is still open.
 */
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

function ItemArt({ itemId }: { itemId: number }) {
  return (
    // eslint-disable-next-line @next/next/no-img-element
    <img
      className="h-10 w-10 rounded-md ring-1 ring-foreground/15"
      src={`/item-art/${itemId}.png`}
      alt={`Item ${itemId}`}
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

function TimelineCellView({
  cell,
  pairGames,
}: {
  cell: TimelineCell;
  pairGames: number;
}) {
  const detail = cell.steps
    .map(
      (step) =>
        `Item ${step.item_id}: first bought in ${formatSample(
          step.games
        )} of ${formatSample(pairGames)} pair games (${formatPercent(
          step.pick_rate
        )}); median ${formatMinute(step.median_minute)}, 25–75% ${formatMinuteRange(
          step
        )}.`
    )
    .join(" ");

  return (
    <div className="flex flex-col items-center gap-1 rounded-lg border bg-background/40 px-2 py-1.5">
      <div className="flex items-start gap-1.5">
        {cell.steps.map((step) => (
          <div
            key={step.item_id}
            className="flex w-16 flex-col items-center gap-0.5 text-center"
          >
            <ItemArt itemId={step.item_id} />
            <span className="text-[10px] tabular-nums text-muted-foreground">
              {formatPercent(step.pick_rate)}
            </span>
            <span className="text-[10px] tabular-nums text-muted-foreground">
              {formatSample(step.games)} games
            </span>
          </div>
        ))}
      </div>
      <span className="flex items-center gap-1 text-xs font-semibold tabular-nums">
        {cell.minute}m
        <InfoTooltip label={`Timing detail for minute ${cell.minute}`}>
          {detail}
        </InfoTooltip>
      </span>
    </div>
  );
}

function TimelineBody({ data }: { data: MatchupItemsResponse }) {
  const caption = `High elo (Master+), patch ${data.patch}, EUW + KR · ${formatSample(
    data.pair_games
  )} games`;

  // Never played on this patch: a 200, not an error, and not a thin sample.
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

  // Under High's floor: show how short the pair is, and that the win rates are
  // untouched. No build path is drawn from a handful of games.
  if (data.pair_games < data.minimum_sample) {
    return (
      <div className="mt-2">
        <ScopeLine caption={caption} />
        <p className="mt-2 text-xs text-muted-foreground">
          This pair has {formatSample(data.pair_games)} of the{" "}
          {formatSample(data.minimum_sample)} games High needs before a build
          path is drawn. The win rates above are unaffected.
        </p>
      </div>
    );
  }

  const cells = groupStepsByMinute(data.steps);

  // Defensive: a pair at the floor can still have no item above the purchase
  // gate. Calm text, never an error.
  if (cells.length === 0) {
    return (
      <div className="mt-2">
        <ScopeLine caption={caption} />
        <p className="mt-2 text-xs text-muted-foreground">
          No item cleared the purchase gate for this pair on this patch yet.
        </p>
      </div>
    );
  }

  return (
    <div className="mt-2">
      <ScopeLine caption={caption} />
      <div className="mt-2 overflow-x-auto pb-1">
        <ol className="flex w-max items-stretch gap-1">
          {cells.map((cell, index) => (
            <li
              key={`${cell.minute}-${cell.steps[0].item_id}`}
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
              <TimelineCellView cell={cell} pairGames={data.pair_games} />
            </li>
          ))}
        </ol>
      </div>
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
          Order and timing are measured from item purchases in high-elo games
          for this exact matchup. They are not taken from the reviewed guide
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
