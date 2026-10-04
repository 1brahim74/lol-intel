"use client";

import { useEffect, useState } from "react";

import { InfoTooltip } from "@/components/InfoTooltip";
import {
  BuildCell,
  ItemArt,
  TimelineMoment,
  groupStepsByMinute,
  itemName,
} from "@/components/counters/ItemTimeline";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import {
  getChampionBuilds,
  type ChampionBuild,
  type ChampionBuildsResponse,
  type CounterRole,
} from "@/lib/api";
import { formatCi95, formatSample } from "@/lib/counters";
import { formatGames, formatPercent } from "@/lib/format";

/**
 * A champion's own measured builds, high elo, any lane opponent (contract
 * §4.3), opened from a tier-list row.
 *
 * Deliberately built on the exact same visual pieces `ItemTimeline` (the
 * Counter Finder's build card) uses -- `ItemArt`, the minute-cell strip,
 * `groupStepsByMinute` -- imported rather than re-implemented, so a champion's
 * builds here and a pair's builds there never drift into looking like two
 * different features. The one thing this view has that the pair view does
 * not is runes: each build's own measured keystone and rune trees, shown
 * directly beneath its item strip.
 */

/** One rune icon, `/rune-art/{id}.png`, exactly `MatchupGuide`'s own `Rune`. */
function RuneIcon({
  runeId,
  names,
  tree = false,
}: {
  runeId: number;
  names: Record<string, string>;
  tree?: boolean;
}) {
  const name = names[String(runeId)] ?? `Rune ${runeId}`;
  return (
    <div className="flex min-w-14 flex-col items-center gap-1 text-center text-[11px] text-muted-foreground">
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        className={
          tree
            ? "h-8 w-8 object-contain opacity-80"
            : "h-9 w-9 rounded-full ring-1 ring-foreground/15"
        }
        src={`/rune-art/${runeId}.png`}
        alt={name}
      />
      <span>{name}</span>
    </div>
  );
}

/**
 * A build's rune page: the primary tree (keystone plus its three minor
 * runes) and the secondary tree (its two), each headed by its own style icon.
 * `rune_ids` is always four primary selections then two secondary, Riot's own
 * fixed page order -- the same split `keystone_id`/`primary_style`/
 * `sub_style` describe, just spelled out as the full page.
 */
function BuildRunes({
  build,
  names,
}: {
  build: ChampionBuild;
  names: Record<string, string>;
}) {
  const runes = build.runes;
  if (runes === null) {
    return (
      <p className="mt-3 text-xs text-muted-foreground">
        No rune page was measured for this build.
      </p>
    );
  }
  const primaryMinor = runes.rune_ids.slice(1, 4);
  const secondaryMinor = runes.rune_ids.slice(4, 6);

  return (
    <div className="mt-3 space-y-2">
      <p className="flex flex-wrap items-center gap-1 text-xs font-medium uppercase text-muted-foreground">
        Runes for this build
        <InfoTooltip label="How this build's rune page is chosen">
          The keystone and both trees most common among this build&apos;s own
          measured games ({formatSample(runes.games)} of {formatGames(build.games)}
          , {formatPercent(runes.share)}) -- never assembled from a different
          build&apos;s games.
        </InfoTooltip>
      </p>
      <div className="grid gap-3 rounded-lg border bg-background/40 p-3 sm:grid-cols-2">
        <div>
          <p className="mb-2 text-xs font-medium text-muted-foreground">
            Primary · {names[String(runes.primary_style)] ?? "tree"}
          </p>
          <div className="flex flex-wrap items-start gap-3">
            <RuneIcon runeId={runes.primary_style} names={names} tree />
            <RuneIcon runeId={runes.keystone_id} names={names} />
            {primaryMinor.map((runeId) => (
              <RuneIcon key={runeId} runeId={runeId} names={names} />
            ))}
          </div>
        </div>
        <div>
          <p className="mb-2 text-xs font-medium text-muted-foreground">
            Secondary · {names[String(runes.sub_style)] ?? "tree"}
          </p>
          <div className="flex flex-wrap items-start gap-3">
            <RuneIcon runeId={runes.sub_style} names={names} tree />
            {secondaryMinor.map((runeId) => (
              <RuneIcon key={runeId} runeId={runeId} names={names} />
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}

/** One build's item strip, exactly `ItemTimeline`'s own `BuildStrip`, minus
 * the anti-heal splice a pair guide can make and this champion-wide view has
 * no reviewed guide to source one from. */
function BuildItemStrip({
  build,
  names,
}: {
  build: ChampionBuild;
  names: Record<string, string>;
}) {
  const cells: BuildCell[] = groupStepsByMinute(build.timeline);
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
            <span aria-hidden="true" className="text-base leading-none text-muted-foreground/70">
              ›
            </span>
          ) : null}
          <TimelineMoment
            cell={cell}
            buildGames={build.games}
            names={names}
            showStats={false}
          />
        </li>
      ))}
    </ol>
  );
}

function BuildCard({
  build,
  names,
  runeNames,
}: {
  build: ChampionBuild;
  names: Record<string, string>;
  /** Rune ids -> names (`rune_names`); item names are a different map. */
  runeNames: Record<string, string>;
}) {
  return (
    <div className="rounded-lg border bg-background/40 p-3">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-2">
        <div className="flex items-end gap-1">
          {build.core.map((itemId, index) => (
            <ItemArt
              key={`${itemId}-${index}`}
              itemId={itemId}
              label={itemName(names, itemId)}
              className={
                index === 0
                  ? "h-11 w-11 rounded-md ring-1 ring-foreground/15"
                  : "h-9 w-9 rounded-md ring-1 ring-foreground/15"
              }
            />
          ))}
        </div>
        {build.preferred ? (
          <Badge
            variant="secondary"
            className="bg-emerald-500/15 text-emerald-700 dark:text-emerald-400"
          >
            Higher win rate
          </Badge>
        ) : null}
        <span className="text-sm font-semibold tabular-nums">
          {formatPercent(build.win_rate)}
        </span>
        <span className="text-xs tabular-nums text-muted-foreground">
          {formatCi95(build.ci95)}
        </span>
        <span className="text-xs tabular-nums text-muted-foreground">
          {formatGames(build.games)}
        </span>
        <span className="text-xs tabular-nums text-muted-foreground">
          · {formatPercent(build.share)} of games
        </span>
      </div>
      <BuildItemStrip build={build} names={names} />
      <BuildRunes build={build} names={runeNames} />
    </div>
  );
}

type PanelState =
  | { status: "loading" }
  | { status: "ready"; data: ChampionBuildsResponse }
  | { status: "error" };

/** Shared renderer for the expandable row and the indexable champion page. */
export function ChampionBuildDetails({
  data,
  className = "p-3",
}: {
  data: ChampionBuildsResponse;
  className?: string;
}) {
  const belowFloor = data.games_with_items < data.minimum_sample;
  const orderedBuilds = data.builds_differ_significantly
    ? [...data.builds].sort((a, b) => Number(b.preferred) - Number(a.preferred))
    : data.builds;

  return (
    <div className={`space-y-3 ${className}`}>
      <p className="text-xs tabular-nums text-muted-foreground">
        High elo (Master+), patch {data.patch ?? "none"} ·{" "}
        {formatSample(data.games_with_items)} of {formatSample(data.champion_games)}
        {" "}High-elo games have item data
      </p>
      {data.patch === null ? (
        <p className="text-xs text-muted-foreground">
          Nothing has been served for this champion yet.
        </p>
      ) : orderedBuilds.length === 0 ? (
        <p className="text-xs text-muted-foreground">
          No build repeated enough to form a route on this patch.
        </p>
      ) : (
        <>
          {belowFloor ? (
            <p className="text-xs text-amber-700 dark:text-amber-400">
              Small direct sample: this comes from {formatSample(data.games_with_items)}
              {" "}of the {formatSample(data.minimum_sample)} High-elo games this
              floor needs. It shows what those games bought, not which build
              wins more.
            </p>
          ) : !data.builds_differ_significantly && orderedBuilds.length >= 2 ? (
            <p className="text-xs text-muted-foreground">
              The win rates of these builds do not separate at this sample, so{" "}
              {orderedBuilds.length === 2 ? "both are" : "all are"} shown for
              that reason.
            </p>
          ) : null}
          {orderedBuilds.map((build, index) => (
            <BuildCard
              key={`${build.core.join("-")}-${index}`}
              build={build}
              names={data.names}
              runeNames={data.rune_names}
            />
          ))}
        </>
      )}
      {data.boots.length > 0 ? (
        <div>
          <p className="text-xs font-medium uppercase text-muted-foreground">
            Boots — separate from the item core
          </p>
          <ul className="mt-2 flex flex-wrap gap-2">
            {data.boots.map((boot) => (
              <li
                key={boot.item_id}
                className="flex items-center gap-2 rounded-lg border bg-background/40 px-2 py-1.5"
              >
                <ItemArt
                  itemId={boot.item_id}
                  label={itemName(data.names, boot.item_id)}
                  className="h-9 w-9 rounded-md ring-1 ring-foreground/15"
                />
                <div className="flex flex-col text-[11px] tabular-nums">
                  <span className="text-muted-foreground">
                    {itemName(data.names, boot.item_id)}
                  </span>
                  <span className="font-semibold">
                    {formatPercent(boot.win_rate)}{" "}
                    <span className="font-normal text-muted-foreground">
                      {formatCi95(boot.ci95)}
                    </span>
                  </span>
                  <span className="text-muted-foreground">
                    {formatGames(boot.games)}
                  </span>
                </div>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </div>
  );
}

export function ChampionBuildPanel({
  role,
  championId,
}: {
  role: CounterRole;
  championId: number;
}) {
  const [state, setState] = useState<PanelState>({ status: "loading" });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let active = true;
    const controller = new AbortController();
    void getChampionBuilds(role, championId, controller.signal)
      .then((data) => {
        if (active) setState({ status: "ready", data });
      })
      .catch(() => {
        if (active) setState({ status: "error" });
      });
    return () => {
      active = false;
      controller.abort();
    };
  }, [role, championId, attempt]);

  if (state.status === "loading") {
    return (
      <div className="space-y-2 p-3">
        <p role="status" className="text-xs text-muted-foreground">
          Loading measured builds…
        </p>
        <Skeleton className="h-24 w-full motion-reduce:animate-none" />
      </div>
    );
  }

  if (state.status === "error") {
    return (
      <div className="flex flex-wrap items-center gap-2 p-3">
        <p className="text-xs text-muted-foreground">
          The measured builds could not be loaded right now.
        </p>
        <Button
          size="xs"
          variant="outline"
          onClick={() => {
            setState({ status: "loading" });
            setAttempt((n) => n + 1);
          }}
        >
          Retry
        </Button>
      </div>
    );
  }

  return <ChampionBuildDetails data={state.data} />;
}
