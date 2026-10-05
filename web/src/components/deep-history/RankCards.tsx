import type { PlayerRank, RankEntry } from "@/lib/api";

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
export function RankCards({ rank }: { rank: PlayerRank | null }) {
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
    </section>
  );
}
