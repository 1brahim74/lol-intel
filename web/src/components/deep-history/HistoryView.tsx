import type { PlayerHistory } from "@/lib/api";
import type { ChampionNameMap } from "@/lib/champions";
import { formatDateTime, routeLabel } from "@/lib/format";
import { modeLabel, type GameModeFilter } from "@/lib/gameModes";

import { GameModeFilterBar } from "./GameModeFilterBar";
import { ChampionTable, HourTable, RoleTable } from "./SplitsTables";
import { RecentMatches } from "./RecentMatches";
import { TiltCurveChart } from "./TiltCurveChart";

/** Everything shown once a lookup is DONE and the history has been fetched. */
export function HistoryView({
  history,
  championNames,
  riotId,
  mode,
  onModeChange,
  refreshing,
  filterError,
}: {
  history: PlayerHistory;
  championNames: ChampionNameMap;
  riotId: string;
  mode: GameModeFilter;
  onModeChange: (mode: GameModeFilter) => void;
  refreshing: boolean;
  filterError: string | null;
}) {
  const wins = history.by_role.reduce((total, bucket) => total + bucket.wins, 0);
  const losses = Math.max(0, history.game_count - wins);
  const winRate = history.game_count > 0 ? wins / history.game_count : 0;

  return (
    <div className="space-y-5">
      <section className="data-panel overflow-hidden" aria-labelledby="player-heading">
        <div className="grid gap-5 border-b border-border px-5 py-5 md:grid-cols-[1fr_auto] md:items-end">
          <div>
            <p className="data-label">Player history</p>
            <h2 id="player-heading" className="mt-1 break-all text-2xl font-semibold tracking-tight sm:text-3xl">{riotId}</h2>
            <p className="mt-2 text-sm text-muted-foreground">
              {routeLabel(history.route)} · refreshed {formatDateTime(history.generated_at)}
            </p>
          </div>
          <p className="text-xs text-muted-foreground">Public lookup · no account login required</p>
        </div>
        <dl className="grid grid-cols-2 divide-x divide-y divide-border sm:grid-cols-4 sm:divide-y-0">
          <div className="p-4"><dt className="data-label">{history.mode === "all" ? "Games" : `${modeLabel(history.mode)} games`}</dt><dd className="mt-1 text-2xl font-semibold tabular-nums">{history.game_count}</dd></div>
          <div className="p-4"><dt className="data-label">Record</dt><dd className="mt-1 text-2xl font-semibold tabular-nums">{wins}W {losses}L</dd></div>
          <div className="p-4"><dt className="data-label">Win rate</dt><dd className="mt-1 text-2xl font-semibold tabular-nums">{(winRate * 100).toFixed(1)}%</dd></div>
          <div className="p-4"><dt className="data-label">Rank and LP</dt><dd className="mt-1 text-sm font-semibold">Not tracked yet</dd><p className="mt-1 text-xs text-muted-foreground">Requires verified snapshots</p></div>
        </dl>
        <GameModeFilterBar
          mode={mode}
          counts={history.mode_counts}
          onChange={onModeChange}
          busy={refreshing}
        />
        {filterError ? (
          <p role="alert" className="border-t border-border px-5 py-3 text-sm text-destructive">{filterError}</p>
        ) : null}
      </section>

      {history.game_count === 0 ? (
        <section className="data-panel px-5 py-8 text-sm text-muted-foreground" role="status">
          No {modeLabel(history.mode)} games among the {history.mode_counts.all} games
          collected for this player so far. Pick another mode, or use extended history to
          look further back.
        </section>
      ) : (
        <div
          className={refreshing ? "space-y-5 opacity-60 transition-opacity" : "space-y-5 transition-opacity"}
          aria-busy={refreshing}
        >
          {/* Matches sit in the middle with a chart column on each side. Below
              xl they stack with the matches first. */}
          <div className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_minmax(0,1.55fr)_minmax(0,1fr)] xl:items-start">
            <div className="order-2 min-w-0 space-y-5 xl:order-1">
              <TiltCurveChart data={history.tilt_curve} />
              <RoleTable buckets={history.by_role} />
            </div>
            <div className="order-1 min-w-0 xl:order-2">
              <RecentMatches matches={history.recent_matches} championNames={championNames} puuid={history.puuid} />
            </div>
            <div className="order-3 min-w-0 space-y-5">
              <ChampionTable
                buckets={history.by_champion}
                championNames={championNames}
              />
              <HourTable buckets={history.by_hour} />
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
