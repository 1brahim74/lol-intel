"use client";

import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip as RechartsTooltip,
  XAxis,
  YAxis,
  type TooltipContentProps,
} from "recharts";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { RankHistoryPoint } from "@/lib/api";
import { formatDateTime, rankLabel } from "@/lib/format";

// Same order and 400-LP span as the API's ladder score (viewer/rank.py).
const TIERS = ["Iron", "Bronze", "Silver", "Gold", "Plat", "Emerald", "Diamond", "Master+"];
const TIER_SPAN = 400;

function PointTooltip(props: TooltipContentProps) {
  const point = props.active ? (props.payload?.[0]?.payload as RankHistoryPoint | undefined) : undefined;
  if (!point) return null;
  return (
    <div className="rounded-md border bg-popover px-3 py-2 text-xs text-popover-foreground shadow-md">
      <div className="font-medium">{rankLabel(point)}</div>
      <div className="text-muted-foreground">{formatDateTime(point.captured_at)}</div>
    </div>
  );
}

/** Solo/Duo rank over time, from the snapshots taken while tracking is on. */
export function RankHistoryChart({ points }: { points: RankHistoryPoint[] }) {
  if (points.length < 2) return null;
  const scores = points.map((point) => point.score);
  // Whole tiers around the line, so the tier ticks always frame it.
  const low = Math.floor(Math.min(...scores) / TIER_SPAN) * TIER_SPAN;
  const high = Math.max(Math.ceil(Math.max(...scores) / TIER_SPAN) * TIER_SPAN, low + TIER_SPAN);
  const ticks: number[] = [];
  for (let value = low; value <= high; value += TIER_SPAN) ticks.push(value);
  const data = points.map((point) => ({ ...point, time: Date.parse(point.captured_at) }));

  return (
    <Card>
      <CardHeader>
        <CardTitle>Solo/Duo rank</CardTitle>
      </CardHeader>
      <CardContent>
        <div className="h-48 w-full">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={data} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
              <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" vertical={false} />
              <XAxis
                dataKey="time"
                type="number"
                scale="time"
                domain={["dataMin", "dataMax"]}
                tickFormatter={(value: number) =>
                  new Date(value).toLocaleDateString(undefined, { month: "short", day: "numeric" })
                }
                tickLine={false}
                axisLine={false}
                tickMargin={6}
                minTickGap={24}
              />
              <YAxis
                domain={[low, high]}
                ticks={ticks}
                tickFormatter={(value: number) => TIERS[Math.min(TIERS.length - 1, value / TIER_SPAN)] ?? ""}
                tickLine={false}
                axisLine={false}
                // Wide enough for the longest label, "Diamond" / "Master+".
                width={68}
              />
              <RechartsTooltip content={(props) => <PointTooltip {...props} />} />
              <Line
                type="stepAfter"
                dataKey="score"
                stroke="var(--primary)"
                strokeWidth={2}
                dot={false}
                activeDot={{ r: 4 }}
                isAnimationActive={false}
              />
            </LineChart>
          </ResponsiveContainer>
        </div>
      </CardContent>
    </Card>
  );
}
