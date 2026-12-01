import type { PlayerHistory } from "@/lib/api";
import type { ChampionNameMap } from "@/lib/champions";
import { formatDateTime, routeLabel } from "@/lib/format";
import { modeLabel, type GameModeFilter } from "@/lib/gameModes";

import { CopyLinkButton } from "./CopyLinkButton";
import { GameModeFilterBar } from "./GameModeFilterBar";
import { ChampionTable, HourTable, RoleTable } from "./SplitsTables";
import { RankCards } from "./RankCards";
import { RankHistoryChart } from "./RankHistoryChart";
import { RecentMatches } from "./RecentMatches";
import { RecentSummary } from "./RecentSummary";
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
          <CopyLinkButton riotId={riotId} />
        </div>
        <dl className="grid grid-cols-3 divide-x divide-border">
          <div className="p-4"><dt className="data-label">{history.mode === "all" ? "Games" : `${modeLabel(history.mode)} games`}</dt><dd className="mt-1 text-2xl font-semibold tabular-nums">{history.game_count}</dd></div>
          <div className="p-4"><dt className="data-label">Record</dt><dd className="mt-1 text-2xl font-semibold tabular-nums">{wins}W {losses}L</dd></div>
          <div className="p-4"><dt className="data-label">Win rate</dt><dd className="mt-1 text-2xl font-semibold tabular-nums">{(winRate * 100).toFixed(1)}%</dd></div>
        </dl>
      </section>

      <div className="grid gap-5 lg:grid-cols-[minmax(0,23rem)_minmax(0,1fr)] lg:items-start">
        <aside className="order-2 min-w-0 space-y-5 lg:order-1">
          <RankCards key={history.puuid} rank={history.rank} puuid={history.puuid} tracking={history.rank_tracking} />
          {history.rank_tracking ? <RankHistoryChart points={history.rank_history ?? []} /> : null}
          {history.game_count > 0 ? (
            <div className={refreshing ? "space-y-5 opacity-60 transition-opacity" : "space-y-5 transition-opacity"}>
              <ChampionTable buckets={history.by_champion} championNames={championNames} />
              <RoleTable buckets={history.by_role} />
              <TiltCurveChart data={history.tilt_curve} />
              <HourTable buckets={history.by_hour} />
            </div>
          ) : null}
        </aside>

        <div className="order-1 min-w-0 space-y-3 lg:order-2">
          <GameModeFilterBar mode={mode} counts={history.mode_counts} onChange={onModeChange} busy={refreshing} />
          {filterError ? (
            <p role="alert" className="data-panel px-5 py-3 text-sm text-destructive">{filterError}</p>
          ) : null}
          {history.game_count === 0 ? (
            <section className="data-panel px-5 py-8 text-sm text-muted-foreground" role="status">
              No {modeLabel(history.mode)} games among the {history.mode_counts.all} games
              collected for this player so far. Pick another mode, or use extended history to
              look further back.
            </section>
          ) : (
            <div
              className={refreshing ? "space-y-3 opacity-60 transition-opacity" : "space-y-3 transition-opacity"}
              aria-busy={refreshing}
            >
              <RecentSummary matches={history.recent_matches} championNames={championNames} />
              <RecentMatches matches={history.recent_matches} championNames={championNames} puuid={history.puuid} />
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
