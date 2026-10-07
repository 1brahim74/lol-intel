"use client";

import { type FormEvent } from "react";
import Link from "next/link";

import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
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
  fullHistory,
  onFullHistoryChange,
  rememberRiotId,
  onRememberRiotIdChange,
}: {
  value: string;
  onChange: (value: string) => void;
  onSubmit: () => void;
  busy: boolean;
  validationMessage: string | null;
  fullHistory: boolean;
  onFullHistoryChange: (value: boolean) => void;
  rememberRiotId: boolean;
  onRememberRiotIdChange: (value: boolean) => void;
}) {
  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    onSubmit();
  }

  return (
    <Card className="border-t-2 border-t-primary">
      <CardHeader>
        <CardTitle>Find a player</CardTitle>
      </CardHeader>
      <CardContent>
        <form
          onSubmit={handleSubmit}
          className="space-y-4"
        >
          <div className="flex flex-col gap-3 sm:flex-row sm:items-start">
            <div className="flex-1 space-y-1.5">
              <label htmlFor="riot-id" className="text-sm font-semibold">Riot ID</label>
              <Input
                id="riot-id"
                name="riot-id"
                value={value}
                onChange={(event) => onChange(event.target.value)}
                placeholder="Name#TAG"
                autoComplete="off"
                autoCapitalize="off"
                spellCheck={false}
                aria-invalid={validationMessage ? true : undefined}
                aria-describedby={validationMessage ? "riot-id-hint" : undefined}
              />
              {validationMessage ? (
                <p id="riot-id-hint" className="text-xs text-destructive">
                  {validationMessage}
                </p>
              ) : null}
            </div>
            <Button className="sm:mt-6" type="submit" disabled={busy || value.trim().length === 0}>
              {busy ? "Working…" : "Build report"}
            </Button>
          </div>

          <fieldset className="grid gap-3 border-t border-border pt-4 text-sm sm:grid-cols-2">
            <label className="flex cursor-pointer items-start gap-2.5">
              <input type="checkbox" checked={fullHistory} onChange={(event) => onFullHistoryChange(event.target.checked)} className="mt-0.5 size-4 accent-primary" />
              <span><span className="font-medium text-foreground">100 games <span className="font-normal text-muted-foreground">(slower)</span></span></span>
            </label>
            <label className="flex cursor-pointer items-start gap-2.5">
              <input type="checkbox" checked={rememberRiotId} onChange={(event) => onRememberRiotIdChange(event.target.checked)} className="mt-0.5 size-4 accent-primary" />
              <span><span className="font-medium text-foreground">Remember me</span></span>
            </label>
          </fieldset>
          <p id="riot-id-privacy" className="text-xs leading-5 text-muted-foreground">
            Public Riot data only · <Link href="/privacy" className="text-foreground underline underline-offset-4">Privacy</Link>
          </p>
        </form>
      </CardContent>
    </Card>
  );
}
