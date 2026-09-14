import type { PlayerHistory } from "@/lib/api";
import type { ChampionNameMap } from "@/lib/champions";
import { formatDateTime, routeLabel } from "@/lib/format";

import { ChampionTable, HourTable, RoleTable } from "./SplitsTables";
import { TiltCurveChart } from "./TiltCurveChart";

/** Everything shown once a lookup is DONE and the history has been fetched. */
export function HistoryView({
  history,
  championNames,
}: {
  history: PlayerHistory;
  championNames: ChampionNameMap;
}) {
  return (
    <div className="space-y-6">
      <p className="text-sm text-muted-foreground">
        {history.game_count} ranked games · {routeLabel(history.route)} ·
        generated {formatDateTime(history.generated_at)}
      </p>

      <TiltCurveChart data={history.tilt_curve} />

      <div className="grid gap-6 lg:grid-cols-2">
        <ChampionTable
          buckets={history.by_champion}
          championNames={championNames}
        />
        <RoleTable buckets={history.by_role} />
      </div>

      <HourTable buckets={history.by_hour} />
    </div>
  );
}
