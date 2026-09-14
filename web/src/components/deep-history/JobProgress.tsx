"use client";

import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import type { JobStatusResponse } from "@/lib/api";

/**
 * Progress uses `completed / total` straight from the contract. `total` may be
 * 0 while QUEUED, in which case the bar is indeterminate rather than dividing
 * by zero.
 */
export function JobProgress({ job }: { job: JobStatusResponse }) {
  const { total, completed, status } = job;
  const percent =
    total > 0 ? Math.min(100, Math.round((completed / total) * 100)) : null;

  return (
    <Card>
      <CardHeader>
        <CardTitle>Fetching your games</CardTitle>
        <CardDescription>
          {status === "QUEUED"
            ? "Your lookup is queued."
            : "This can take a moment for a full history."}
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-2">
        <Progress value={percent} aria-label="Lookup progress" />
        <p className="text-sm text-muted-foreground tabular-nums">
          {total > 0
            ? `${completed} of ${total} games`
            : "Preparing your match list…"}
        </p>
      </CardContent>
    </Card>
  );
}
