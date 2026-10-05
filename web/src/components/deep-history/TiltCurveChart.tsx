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
import type { TiltCurveBucket } from "@/lib/api";
import { formatGames, formatPercent } from "@/lib/format";

function CurveTooltip(props: TooltipContentProps) {
  const { active, payload } = props;
  if (!active || !payload || payload.length === 0) return null;

  const point = payload[0]?.payload as TiltCurveBucket | undefined;
  if (!point) return null;

  return (
    <div className="rounded-md border bg-popover px-3 py-2 text-xs text-popover-foreground shadow-md">
      <div className="font-medium">Game {point.game_index} of the session</div>
      <div className="text-muted-foreground">
        {formatPercent(point.win_rate)} win rate ({formatGames(point.games)})
      </div>
      <div className="text-muted-foreground">{point.wins} wins</div>
    </div>
  );
}

/**
 * Win rate by position within a session. `game_index` is 1-based; a session is
 * consecutive games less than 45 minutes apart, decided by the backend.
 */
export function TiltCurveChart({ data }: { data: TiltCurveBucket[] }) {
  const points = [...data].sort((a, b) => a.game_index - b.game_index);

  return (
    <Card>
      <CardHeader>
        <CardTitle>Tilt curve</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        <p className="text-sm text-muted-foreground">
          Win rate by position within a session. A session is consecutive games
          less than 45 minutes apart.
        </p>
        <div className="h-64 w-full">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart
              data={points}
              margin={{ top: 8, right: 16, bottom: 8, left: 0 }}
            >
              <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" />
              <XAxis
                dataKey="game_index"
                tickLine={false}
                axisLine={false}
                tickMargin={6}
                // Tall enough for the tick numbers and the axis title below
                // them, so the title no longer sits on top of the ticks.
                height={46}
                label={{
                  value: "Game number in session",
                  position: "insideBottom",
                  offset: 0,
                }}
              />
              <YAxis
                domain={[0, 1]}
                tickFormatter={(value: number) =>
                  `${Math.round(value * 100)}%`
                }
                tickLine={false}
                axisLine={false}
                tickMargin={8}
                width={44}
              />
              <RechartsTooltip content={(props) => <CurveTooltip {...props} />} />
              <Line
                type="monotone"
                dataKey="win_rate"
                stroke="var(--primary)"
                strokeWidth={2}
                dot={{ r: 3 }}
                activeDot={{ r: 5 }}
                isAnimationActive={false}
              />
            </LineChart>
          </ResponsiveContainer>
        </div>
        <ul className="grid gap-1 text-xs text-muted-foreground sm:grid-cols-2">
          {points.map((point) => (
            <li key={point.game_index} className="tabular-nums">
              Game {point.game_index}: {formatPercent(point.win_rate)} win rate (
              {formatGames(point.games)})
            </li>
          ))}
        </ul>
      </CardContent>
    </Card>
  );
}
