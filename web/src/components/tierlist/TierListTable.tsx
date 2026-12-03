"use client";

import Link from "next/link";

import { ChampionIcon } from "@/components/ChampionIcon";
import { InfoTooltip } from "@/components/InfoTooltip";
import { Badge } from "@/components/ui/badge";
import {
  Table,
  TableBody,
  TableCaption,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import type { TierListEntry, TierListRole } from "@/lib/api";
import {
  championName,
  championSlug,
  type ChampionNameMap,
} from "@/lib/champions";
import { formatCi95, formatSample, formatSignedPoints } from "@/lib/counters";
import { formatPercent } from "@/lib/format";
import { cn } from "cn";

export type TierListSort = "win_rate" | "delta";

/**
 * A champion's `delta` sign, coloured the way the rest of the site colours a
 * positive or negative finding -- emerald/rose at 15% fill, never a bare red
 * or green that would fail contrast in either theme.
 */
function DeltaCell({ entry }: { entry: TierListEntry }) {
  if (entry.previous === null || entry.delta === null) {
    return (
      <span className="text-xs text-muted-foreground">no prior patch</span>
    );
  }
  const positive = entry.delta > 0;
  const flat = entry.delta === 0;
  return (
    <span className="flex items-center justify-end gap-1.5 tabular-nums">
      <span
        className={cn(
          flat
            ? "text-muted-foreground"
            : positive
              ? "text-emerald-700 dark:text-emerald-400"
              : "text-rose-700 dark:text-rose-400"
        )}
      >
        {formatSignedPoints(entry.delta)}
      </span>
      {entry.delta_significant ? (
        <Badge
          variant="secondary"
          className={cn(
            "shrink-0",
            positive
              ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-400"
              : "bg-rose-500/15 text-rose-700 dark:text-rose-400"
          )}
        >
          {positive ? "up" : "down"}
        </Badge>
      ) : null}
    </span>
  );
}

/**
 * The tier list itself: every champion the API served for this role and band,
 * in the order the caller sorted them.
 *
 * `sortBy` only decides the order -- the numbers themselves, the floor and the
 * "which patch is which" labelling are all the API's decision, never
 * re-derived here.
 */
export function TierListTable({
  role,
  entries,
  names,
  sortBy,
  previousPatch,
}: {
  role: TierListRole;
  entries: readonly TierListEntry[];
  names: ChampionNameMap;
  sortBy: TierListSort;
  previousPatch: string | null;
}) {
  const ordered = [...entries].sort((a, b) => {
    if (sortBy === "win_rate") {
      return b.win_rate - a.win_rate || a.champion_id - b.champion_id;
    }
    // Patch-change sort: gainers first, no-prior-patch entries last -- there
    // is no change to rank when there is nothing to compare against.
    if (a.delta === null && b.delta === null) return a.champion_id - b.champion_id;
    if (a.delta === null) return 1;
    if (b.delta === null) return -1;
    return b.delta - a.delta || a.champion_id - b.champion_id;
  });

  return (
    <Table>
      <TableCaption className="mt-2 text-left text-xs">
        {previousPatch === null ? "No earlier patch to compare." : `Change vs patch ${previousPatch}.`}
        {" "}Tap a champion for its build.
      </TableCaption>
      <TableHeader>
        <TableRow>
          <TableHead scope="col">Champion</TableHead>
          <TableHead scope="col" className="text-right">
            Win rate
          </TableHead>
          <TableHead scope="col" className="text-right">
            Games
          </TableHead>
          <TableHead scope="col" className="text-right">
            95% CI
          </TableHead>
          <TableHead scope="col" className="text-right">
            <span className="inline-flex items-center gap-1">
              Change
              <InfoTooltip label="What counts as a real change">
                The interval on the difference between this patch and the
                last has to exclude zero before a move is marked
                &quot;up&quot; or &quot;down&quot;. A patch that just went
                live has a small sample, so most changes will not clear that
                bar yet -- that is the honest state, not a missing feature.
              </InfoTooltip>
            </span>
          </TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {ordered.map((entry, index) => {
          // Every row opens the champion's own page for this role, where its
          // builds, tips and matchups live.
          const name = championName(names, entry.champion_id);
          const href = `/champions/${championSlug(name)}/${role === "MIDDLE" ? "middle" : role.toLowerCase()}`;
          return (
            // The name link stretches over the whole row, so any click on the row opens the page.
            <TableRow key={entry.champion_id} className="relative cursor-pointer">
              <TableCell>
                <div className="flex items-center gap-2">
                  <span className="w-6 text-right text-xs text-muted-foreground tabular-nums">
                    {index + 1}
                  </span>
                  <ChampionIcon
                    championId={entry.champion_id}
                    champions={names}
                    size={28}
                  />
                  <Link
                    href={href}
                    className="rounded-sm font-medium underline-offset-4 after:absolute after:inset-0 after:content-[''] hover:underline focus-visible:outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
                  >
                    {name}
                  </Link>
                </div>
                {entry.region_sensitive ? (
                  <InfoTooltip label="Region-sensitive number" className="relative z-10 ml-1">
                    EUW and KR did not agree closely enough to pool for this
                    champion, so this rate is EUW only.
                  </InfoTooltip>
                ) : null}
              </TableCell>
              <TableCell className="text-right font-medium tabular-nums">
                {formatPercent(entry.win_rate)}
              </TableCell>
              <TableCell className="text-right text-muted-foreground tabular-nums">
                {formatSample(entry.n)}
              </TableCell>
              <TableCell className="text-right text-muted-foreground tabular-nums">
                {formatCi95(entry.ci95)}
              </TableCell>
              <TableCell className="text-right">
                <DeltaCell entry={entry} />
              </TableCell>
            </TableRow>
          );
        })}
      </TableBody>
    </Table>
  );
}
