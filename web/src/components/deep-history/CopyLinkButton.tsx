"use client";

import { useState } from "react";

import { Button } from "@/components/ui/button";
import { playerPath, validateRiotId } from "@/lib/riotId";

/** Copies this player's link; posting it shows the share card as a preview. */
export function CopyLinkButton({ riotId }: { riotId: string }) {
  const [copied, setCopied] = useState(false);
  const parsed = validateRiotId(riotId);
  if (!parsed.ok) return null;

  async function copy() {
    if (!parsed.ok) return;
    const url = `${window.location.origin}${playerPath(parsed.gameName, parsed.tagLine)}`;
    try {
      await navigator.clipboard.writeText(url);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      window.prompt("Copy this link", url);
    }
  }

  return (
    <Button type="button" variant="outline" size="sm" onClick={() => void copy()} aria-live="polite">
      {copied ? "Link copied" : "Copy link"}
    </Button>
  );
}
