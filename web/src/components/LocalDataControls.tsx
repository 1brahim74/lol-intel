"use client";

import { useState } from "react";

import { Button } from "@/components/ui/button";
import { CONSENT_STORAGE_KEY } from "@/lib/privacy-consent";

const REMEMBERED_RIOT_ID_KEY = "laninglab-remembered-riot-id-v1";

export function LocalDataControls() {
  const [cleared, setCleared] = useState(false);

  function clear() {
    window.localStorage.removeItem(REMEMBERED_RIOT_ID_KEY);
    window.localStorage.removeItem(CONSENT_STORAGE_KEY);
    setCleared(true);
  }

  return (
    <div className="data-panel space-y-3 p-4">
      <h3 className="font-semibold text-foreground">Delete browser data now</h3>
      <p>This removes the remembered Riot ID and privacy choice from this browser. The privacy banner will ask again on the next page load. It keeps the key that lets this browser stop rank tracking you started, so press &ldquo;Stop tracking my rank&rdquo; on the player page first if you want it off now. Tracking also switches itself off after 30 days without a visit from this browser.</p>
      <Button type="button" variant="outline" onClick={clear}>Delete local data</Button>
      {cleared ? <p role="status" className="text-sm text-emerald-400">Local data deleted.</p> : null}
    </div>
  );
}
