"use client";

import { type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";

/**
 * The only input on the page. Per the master plan §10 the user types exactly
 * one thing here: a Riot ID. No rank, region, role or match-ID fields.
 */
export function LookupForm({
  value,
  onChange,
  onSubmit,
  busy,
  validationMessage,
}: {
  value: string;
  onChange: (value: string) => void;
  onSubmit: () => void;
  busy: boolean;
  validationMessage: string | null;
}) {
  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    onSubmit();
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Look up a Riot ID</CardTitle>
        <CardDescription>
          Type your Riot ID and nothing else. Everything about your games is
          derived from it.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <form
          onSubmit={handleSubmit}
          className="flex flex-col gap-3 sm:flex-row sm:items-start"
        >
          <div className="flex-1 space-y-1.5">
            <label htmlFor="riot-id" className="sr-only">
              Riot ID
            </label>
            <Input
              id="riot-id"
              name="riot-id"
              value={value}
              onChange={(event) => onChange(event.target.value)}
              placeholder="gameName#tagLine"
              autoComplete="off"
              autoCapitalize="off"
              spellCheck={false}
              aria-invalid={validationMessage ? true : undefined}
              aria-describedby="riot-id-hint"
            />
            <p
              id="riot-id-hint"
              className={
                validationMessage
                  ? "text-xs text-destructive"
                  : "text-xs text-muted-foreground"
              }
            >
              {validationMessage ??
                "Use gameName#tagLine, for example Faker#KR1."}
            </p>
          </div>
          <Button type="submit" disabled={busy || value.trim().length === 0}>
            {busy ? "Working…" : "Look up"}
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}
