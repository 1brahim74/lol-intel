"use client";

import { useEffect, useState } from "react";

import { getLevelDuels, type CounterRole, type LevelDuel, type LevelDuelsResponse } from "@/lib/api";

// Blue for you, red for the enemy: League's own side colours, and a pair that
// stays distinct under every common colour-vision deficiency (validated
// against the dark card surface; emerald/rose did not).
const YOU = "#3b82f6";
const ENEMY = "#ef4444";
const MAX_LEVEL = 13;

function percent(part: number, whole: number): number {
  return whole === 0 ? 0 : Math.round((part / whole) * 100);
}

function Row({ duel, you, enemy }: { duel: LevelDuel; you: string; enemy: string }) {
  const share = percent(duel.wins, duel.fights);
  const verdict = !duel.enough
    ? duel.fights === 0
      ? "No fights recorded yet"
      : `Not enough fights yet (${duel.fights})`
    : share === 50
      ? `Even · ${duel.fights} fights`
      : `${share > 50 ? you : enemy} ${Math.max(share, 100 - share)}% · ${duel.fights} fights`;
  const tooltip = duel.enough
    ? `Level ${duel.level}: ${you} won ${duel.wins}, ${enemy} won ${duel.losses} of ${duel.fights} same-level solo fights`
    : `Level ${duel.level}: ${duel.fights} same-level solo fights so far`;

  return (
    <li className="grid grid-cols-[2.5rem_1fr_minmax(8.5rem,auto)] items-center gap-3 rounded-sm px-1 py-1 hover:bg-foreground/5" title={tooltip}>
      <span className="text-xs tabular-nums text-muted-foreground">Lv {duel.level}</span>
      <div className="relative h-2.5">
        {duel.enough ? (
          <div className="flex h-full gap-0.5">
            {duel.wins > 0 ? <div className="h-full rounded-l-sm" style={{ width: `${share}%`, background: YOU }} /> : null}
            {duel.losses > 0 ? <div className="h-full flex-1 rounded-r-sm" style={{ background: ENEMY }} /> : null}
          </div>
        ) : (
          <div className="h-full rounded-sm bg-muted" />
        )}
        <div aria-hidden className="absolute inset-y-[-3px] left-1/2 w-px bg-foreground/40" />
      </div>
      <span className={`text-xs tabular-nums ${duel.enough ? "text-foreground" : "text-muted-foreground"}`}>{verdict}</span>
    </li>
  );
}

export function LevelDuelChart({
  role,
  championId,
  enemyChampionId,
  championName,
  enemyName,
}: {
  role: CounterRole;
  championId: number;
  enemyChampionId: number;
  championName: string;
  enemyName: string;
}) {
  const [data, setData] = useState<LevelDuelsResponse | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    getLevelDuels(enemyChampionId, { role, championId }, controller.signal)
      .then(setData)
      .catch(() => setFailed(true));
    return () => controller.abort();
  }, [role, championId, enemyChampionId]);

  if (failed) return null;
  if (!data) return <p className="text-xs text-muted-foreground">Loading level fights…</p>;

  const byLevel = new Map(data.levels.map((duel) => [duel.level, duel]));
  const top = Math.min(MAX_LEVEL, Math.max(6, ...data.levels.map((duel) => duel.level)));
  const rows: LevelDuel[] = Array.from({ length: top }, (_, index) => {
    const level = index + 1;
    return byLevel.get(level) ?? { level, wins: 0, losses: 0, fights: 0, enough: false };
  });
  const anyEnough = rows.some((duel) => duel.enough);
  const patchCount = data.patches.length;
  const patchLabel = data.patches.join(", ");

  return (
    <div>
      <p className="text-xs font-medium uppercase text-muted-foreground">Who wins the 1v1, by level</p>
      <p className="mt-1 text-xs leading-5 text-muted-foreground">
        Solo kills between these two laners while both were the same level, from {data.games.toLocaleString()} analysed games
        {patchCount > 0 ? ` across ${patchCount} ${patchCount === 1 ? "patch" : "patches"} (${patchLabel}).` : "."}
      </p>
      <div className="mt-2 flex items-center gap-4 text-xs text-muted-foreground">
        <span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-sm" style={{ background: YOU }} />{championName}</span>
        <span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-sm" style={{ background: ENEMY }} />{enemyName}</span>
      </div>
      {anyEnough ? null : (
        <p className="mt-2 text-xs leading-5 text-muted-foreground">
          Still collecting fights. A level shows a winner once it has {data.minimum_fights} same-level solo kills.
        </p>
      )}
      <ol className="mt-2 grid gap-0.5" aria-label={`Same-level solo fights between ${championName} and ${enemyName}`}>
        {rows.map((duel) => <Row key={duel.level} duel={duel} you={championName} enemy={enemyName} />)}
      </ol>
    </div>
  );
}
