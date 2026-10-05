"use client";

import { type FormEvent } from "react";
import Link from "next/link";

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
        <CardTitle>Look up a Riot ID</CardTitle>
        <CardDescription>
          Enter one Riot ID. Laning Lab fetches your recent games in every
          mode (Ranked, Normal, ARAM, ARAM Mayhem, Arena and more) from Riot and
          stores only the fields needed for this report.
        </CardDescription>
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
                placeholder="gameName#tagLine"
                autoComplete="off"
                autoCapitalize="off"
                spellCheck={false}
                aria-invalid={validationMessage ? true : undefined}
                aria-describedby="riot-id-hint riot-id-privacy"
              />
              <p
                id="riot-id-hint"
                className={validationMessage ? "text-xs text-destructive" : "text-xs text-muted-foreground"}
              >
                {validationMessage ?? "Use gameName#tagLine, for example Faker#KR1."}
              </p>
            </div>
            <Button className="sm:mt-6" type="submit" disabled={busy || value.trim().length === 0}>
              {busy ? "Working…" : "Build report"}
            </Button>
          </div>

          <fieldset className="grid gap-3 border-t border-border pt-4 text-sm sm:grid-cols-2">
            <label className="flex cursor-pointer items-start gap-2.5">
              <input type="checkbox" checked={fullHistory} onChange={(event) => onFullHistoryChange(event.target.checked)} className="mt-0.5 size-4 accent-primary" />
              <span><span className="font-medium text-foreground">Fetch extended history</span><span className="mt-0.5 block text-xs leading-5 text-muted-foreground">Up to 100 ranked games instead of 40. This takes longer.</span></span>
            </label>
            <label className="flex cursor-pointer items-start gap-2.5">
              <input type="checkbox" checked={rememberRiotId} onChange={(event) => onRememberRiotIdChange(event.target.checked)} className="mt-0.5 size-4 accent-primary" />
              <span><span className="font-medium text-foreground">Remember this Riot ID</span><span className="mt-0.5 block text-xs leading-5 text-muted-foreground">Saves the ID in this browser only. It does not sign you in.</span></span>
            </label>
          </fieldset>
          <p id="riot-id-privacy" className="text-xs leading-5 text-muted-foreground">
            By submitting, you ask Laning Lab to retrieve this player&apos;s public game data for the report. See the <Link href="/privacy" className="text-foreground underline underline-offset-4">privacy policy</Link> and <Link href="/data-rights" className="text-foreground underline underline-offset-4">data controls</Link>.
          </p>
        </form>
      </CardContent>
    </Card>
  );
}
