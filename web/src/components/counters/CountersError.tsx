"use client";

import { TriangleAlert } from "lucide-react";

import {
  Alert,
  AlertAction,
  AlertDescription,
  AlertTitle,
} from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { describeError } from "@/lib/errorMessages";

/**
 * A failed request for counters, with the one action that can help. The copy
 * says what did not change, so nobody re-picks a champion thinking they lost it.
 */
export function CountersError({
  error,
  onRetry,
}: {
  error: unknown;
  onRetry: () => void;
}) {
  const friendly = describeError(error);

  return (
    <Alert variant="destructive">
      <TriangleAlert aria-hidden="true" />
      <AlertTitle>{friendly.title}</AlertTitle>
      <AlertDescription>
        <p>{friendly.description}</p>
        <p className="mt-2">
          Your champion, role and skill band are still selected. Asking again
          repeats exactly this request.
        </p>
      </AlertDescription>
      <AlertAction>
        <Button variant="outline" size="sm" onClick={onRetry}>
          Try again
        </Button>
      </AlertAction>
    </Alert>
  );
}
