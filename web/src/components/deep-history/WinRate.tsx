import { cn } from "cn";

import { formatGames, formatPercent } from "@/lib/format";

/**
 * A win rate that always carries its sample size. Every statistic on the page
 * renders through this component (master plan §7: sample size is part of the
 * value, not decoration).
 */
export function WinRate({
  winRate,
  games,
  className,
  stacked = false,
}: {
  winRate: number;
  games: number;
  className?: string;
  /** Put the sample under the rate, for narrow columns. It is still shown. */
  stacked?: boolean;
}) {
  if (stacked) {
    return (
      <span className={cn("inline-flex flex-col items-end leading-tight tabular-nums", className)}>
        <span className="font-medium">{formatPercent(winRate)}</span>
        <span className="text-xs text-muted-foreground">({formatGames(games)})</span>
      </span>
    );
  }
  return (
    <span className={cn("tabular-nums", className)}>
      <span className="font-medium">{formatPercent(winRate)}</span>{" "}
      <span className="text-xs text-muted-foreground">
        ({formatGames(games)})
      </span>
    </span>
  );
}
