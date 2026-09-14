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
}: {
  winRate: number;
  games: number;
  className?: string;
}) {
  return (
    <span className={cn("tabular-nums", className)}>
      <span className="font-medium">{formatPercent(winRate)}</span>{" "}
      <span className="text-xs text-muted-foreground">
        ({formatGames(games)})
      </span>
    </span>
  );
}
