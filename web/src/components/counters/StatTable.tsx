"use client";

import { cn } from "cn";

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
import type { CounterBand, GapProfile } from "@/lib/api";
import {
  BAND_LABELS,
  BAND_ORDER,
  BAND_TIERS,
  formatCi95,
  formatSample,
  statForBand,
} from "@/lib/counters";
import { formatPercent } from "@/lib/format";

/**
 * All three bands of one profile, always. Every number is on the same row as
 * the games behind it and its 95% interval, and the viewer's band is marked as
 * the emphasis rather than filtered in or out: Low is the baseline the
 * Executability Gap is measured from, so it can never be dropped.
 */
export function StatTable({
  profile,
  emphasis,
  caption,
}: {
  profile: GapProfile;
  emphasis: CounterBand;
  caption: string;
}) {
  return (
    <Table>
      <TableCaption className="mt-2 text-left text-xs">{caption}</TableCaption>
      <TableHeader>
        <TableRow>
          <TableHead scope="col">Skill band</TableHead>
          <TableHead scope="col" className="text-right">
            Win rate
          </TableHead>
          <TableHead scope="col" className="text-right">
            Games
          </TableHead>
          <TableHead scope="col" className="text-right">
            95% CI
          </TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {BAND_ORDER.map((band) => {
          const stat = statForBand(profile, band);
          const isEmphasis = band === emphasis;
          return (
            <TableRow
              key={band}
              className={cn(
                isEmphasis
                  ? "bg-muted/50 font-medium"
                  : "text-muted-foreground",
                "motion-reduce:transition-none"
              )}
            >
              <TableCell className="whitespace-normal">
                <span
                  className={cn(
                    "block",
                    isEmphasis ? "text-foreground" : undefined
                  )}
                >
                  {BAND_LABELS[band]}
                </span>
                <span className="block text-xs text-muted-foreground">
                  {BAND_TIERS[band]}
                </span>
                {isEmphasis ? (
                  <Badge variant="secondary" className="mt-1">
                    Emphasis
                  </Badge>
                ) : null}
              </TableCell>
              <TableCell className="text-right tabular-nums">
                {formatPercent(stat.win_rate)}
              </TableCell>
              <TableCell className="text-right tabular-nums">
                {formatSample(stat.n)}
              </TableCell>
              <TableCell className="text-right tabular-nums">
                {formatCi95(stat.ci95)}
              </TableCell>
            </TableRow>
          );
        })}
      </TableBody>
    </Table>
  );
}
