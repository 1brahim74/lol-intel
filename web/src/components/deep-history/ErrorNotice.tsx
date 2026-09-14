"use client";

import { AlertCircle } from "lucide-react";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { describeError } from "@/lib/errorMessages";

/** Renders any API/network failure from its stable code, never its message. */
export function ErrorNotice({ error }: { error: unknown }) {
  const { title, description } = describeError(error);

  return (
    <Alert variant="destructive">
      <AlertCircle />
      <AlertTitle>{title}</AlertTitle>
      <AlertDescription>{description}</AlertDescription>
    </Alert>
  );
}
