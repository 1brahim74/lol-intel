import { ChampionIcon } from "@/components/ChampionIcon";
import type { RecentMatch } from "@/lib/api";
import { championName, type ChampionNameMap } from "@/lib/champions";

function kda(kills: number, deaths: number, assists: number): string {
  return deaths === 0 ? "Perfect" : `${((kills + assists) / deaths).toFixed(2)}:1`;
}

const RING_RADIUS = 36;
const RING_LENGTH = 2 * Math.PI * RING_RADIUS;

/**
 * A strip above the match list summarising the games in view: win/loss ring,
 * average K/D/A, and the champions played most. It only describes the matches
 * shown below it, so the filter and the strip never disagree.
 */
export function RecentSummary({
  matches,
  championNames,
}: {
  matches: RecentMatch[];
  championNames: ChampionNameMap;
}) {
  if (matches.length === 0) return null;

  const games = matches.length;
  const wins = matches.filter((match) => match.win).length;
  const losses = games - wins;
  const winPercent = Math.round((wins / games) * 100);
  const total = matches.reduce(
    (sum, match) => ({
      kills: sum.kills + match.kills,
      deaths: sum.deaths + match.deaths,
      assists: sum.assists + match.assists,
    }),
    { kills: 0, deaths: 0, assists: 0 }
  );

  const byChampion = new Map<number, { games: number; wins: number; kills: number; deaths: number; assists: number }>();
  for (const match of matches) {
    const entry = byChampion.get(match.champion_id) ?? { games: 0, wins: 0, kills: 0, deaths: 0, assists: 0 };
    entry.games += 1;
    entry.wins += match.win ? 1 : 0;
    entry.kills += match.kills;
    entry.deaths += match.deaths;
    entry.assists += match.assists;
    byChampion.set(match.champion_id, entry);
  }
  const top = [...byChampion.entries()]
    .sort((a, b) => b[1].games - a[1].games || b[1].wins - a[1].wins)
    .slice(0, 3);

  const winLength = RING_LENGTH * (wins / games);

  return (
    <section
      aria-label="Summary of the games shown"
      className="data-panel grid items-center gap-x-8 gap-y-4 px-5 py-4 sm:grid-cols-[auto_auto_minmax(0,1fr)]"
    >
      <div className="flex items-center gap-4">
        <div className="relative size-24 shrink-0">
          <svg viewBox="0 0 100 100" className="size-full -rotate-90" role="img" aria-label={`${wins} wins and ${losses} losses`}>
            <circle cx="50" cy="50" r={RING_RADIUS} fill="none" strokeWidth="12" className="stroke-red-500" />
            <circle
              cx="50"
              cy="50"
              r={RING_RADIUS}
              fill="none"
              strokeWidth="12"
              className="stroke-blue-500"
              strokeDasharray={`${winLength} ${RING_LENGTH}`}
            />
          </svg>
          <span className="absolute inset-0 flex items-center justify-center text-lg font-semibold tabular-nums">{winPercent}%</span>
        </div>
        <div className="text-sm tabular-nums">
          <p className="data-label">Games shown</p>
          <p className="mt-1 font-semibold">{games}G <span className="text-blue-400">{wins}W</span> <span className="text-red-400">{losses}L</span></p>
        </div>
      </div>

      <div className="tabular-nums">
        <p className="data-label">Average</p>
        <p className="mt-1 text-sm text-muted-foreground">
          {(total.kills / games).toFixed(1)} / <span className="text-red-400">{(total.deaths / games).toFixed(1)}</span> / {(total.assists / games).toFixed(1)}
        </p>
        <p className="text-2xl font-semibold">{kda(total.kills, total.deaths, total.assists)} <span className="text-sm font-normal text-muted-foreground">KDA</span></p>
      </div>

      <div className="min-w-0">
        <p className="data-label">Most played here</p>
        <ul className="mt-2 grid gap-1.5">
          {top.map(([championId, entry]) => (
            <li key={championId} className="flex items-center gap-2 text-xs tabular-nums">
              <ChampionIcon championId={championId} champions={championNames} size={26} className="rounded-full" />
              <span className="min-w-0 flex-1 truncate font-medium text-foreground">{championName(championNames, championId)}</span>
              <span className="text-muted-foreground">
                {Math.round((entry.wins / entry.games) * 100)}% ({entry.wins}W {entry.games - entry.wins}L)
              </span>
              <span className="w-16 text-right text-muted-foreground">{kda(entry.kills, entry.deaths, entry.assists)} KDA</span>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}
