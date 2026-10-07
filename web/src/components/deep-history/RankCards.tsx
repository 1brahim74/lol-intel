"use client";

import { useState, useSyncExternalStore } from "react";

import { Button } from "@/components/ui/button";
import { hasRankToken, setRankTracking, IS_MOCK, type PlayerRank, type RankEntry } from "@/lib/api";

const TIER_COLOURS: Record<string, string> = {
  IRON: "text-stone-400",
  BRONZE: "text-orange-400",
  SILVER: "text-slate-300",
  GOLD: "text-yellow-400",
  PLATINUM: "text-teal-300",
  EMERALD: "text-green-400",
  DIAMOND: "text-sky-300",
  MASTER: "text-fuchsia-400",
  GRANDMASTER: "text-red-400",
  CHALLENGER: "text-amber-300",
};

const subscribeNever = () => () => {};

function titleCase(value: string): string {
  return value.charAt(0) + value.slice(1).toLowerCase();
}

function RankCard({ label, entry }: { label: string; entry: RankEntry | null }) {
  if (!entry) {
    return (
      <div className="px-4 py-3">
        <p className="data-label">{label}</p>
        <p className="mt-1 text-sm font-semibold text-muted-foreground">Unranked</p>
      </div>
    );
  }
  const games = entry.wins + entry.losses;
  const winRate = games > 0 ? Math.round((entry.wins / games) * 100) : 0;
  return (
    <div className="px-4 py-3">
      <p className="data-label">{label}</p>
      <p className={`mt-1 text-lg font-semibold ${TIER_COLOURS[entry.tier] ?? "text-foreground"}`}>
        {titleCase(entry.tier)}
        {entry.division ? ` ${entry.division}` : ""}
      </p>
      <p className="text-xs tabular-nums text-muted-foreground">
        {entry.lp} LP · {entry.wins}W {entry.losses}L · {winRate}% win rate
      </p>
    </div>
  );
}

/** Current Solo/Duo and Flex rank, fetched from Riot when the history opens. */
export function RankCards({
  rank,
  puuid,
  tracking,
}: {
  rank: PlayerRank | null;
  puuid: string;
  tracking: boolean;
}) {
  const [on, setOn] = useState(tracking);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Tracking started from another browser can only be stopped from there.
  // Read on the client only (false while rendering on the server); it is
  // re-read whenever `on` changes, which is when the token appears or goes.
  const canStop = useSyncExternalStore(
    subscribeNever,
    () => IS_MOCK || hasRankToken(puuid),
    () => false
  );

  async function toggle() {
    setBusy(true);
    setError(null);
    try {
      setOn(await setRankTracking(puuid, !on));
    } catch {
      setError("Could not change tracking. Please try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="data-panel divide-y divide-border" aria-label="Current rank">
      {rank ? (
        <>
          <RankCard label="Ranked Solo/Duo" entry={rank.solo} />
          <RankCard label="Ranked Flex" entry={rank.flex} />
        </>
      ) : (
        <p className="px-4 py-3 text-sm text-muted-foreground">Rank is unavailable right now.</p>
      )}
      <div className="space-y-2 px-4 py-3">
        {on && !canStop ? null : (
          <Button type="button" size="sm" variant={on ? "outline" : "default"} disabled={busy} onClick={() => void toggle()}>
            {on ? "Stop tracking my rank" : "Track my rank"}
          </Button>
        )}
        <p className="text-xs text-muted-foreground">
          {on && !canStop
            ? "Rank tracking is on for this player, started in another browser. It can only be stopped from that browser."
            : on
            ? "Tracking is on. We check your rank about every 10 minutes, so LP change appears on ranked games even when this page is closed. It switches itself off after 30 days without a visit from this browser. Stopping deletes what we saved."
            : "While on, we check your rank about every 10 minutes so ranked games can show LP change. Off by default; stop any time."}
        </p>
        {error ? <p role="alert" className="text-xs text-destructive">{error}</p> : null}
      </div>
    </section>
  );
}
