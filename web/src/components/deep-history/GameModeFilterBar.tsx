"use client";

import { Button } from "@/components/ui/button";
import { GAME_MODE_FILTERS, type GameModeFilter } from "@/lib/gameModes";

/**
 * Buttons that narrow Deep History to one game mode. Counts come from the
 * whole fetched history, so a mode with no games is visibly empty instead of
 * silently missing, and picking a mode never changes the other buttons' counts.
 */
export function GameModeFilterBar({
  mode,
  counts,
  onChange,
  busy,
}: {
  mode: GameModeFilter;
  counts: Record<GameModeFilter, number>;
  onChange: (mode: GameModeFilter) => void;
  busy: boolean;
}) {
  return (
    <div className="border-t border-border px-5 py-4">
      <p className="data-label" id="game-mode-filter-label">Game mode</p>
      <div
        role="group"
        aria-labelledby="game-mode-filter-label"
        className="mt-2 flex flex-wrap gap-2"
      >
        {GAME_MODE_FILTERS.map(({ key, label }) => {
          const count = counts[key] ?? 0;
          const selected = key === mode;
          // "Other modes" only appears when the player actually has such games.
          if (key === "other" && count === 0 && !selected) return null;
          const empty = count === 0 && !selected;
          return (
            <Button
              key={key}
              type="button"
              size="sm"
              variant={selected ? "default" : "outline"}
              aria-pressed={selected}
              disabled={busy || empty}
              title={empty ? `No ${label} games in these results` : undefined}
              onClick={() => onChange(key)}
            >
              {label}
              <span className="ml-1.5 tabular-nums opacity-70">{count}</span>
            </Button>
          );
        })}
      </div>
      <p className="mt-2 text-xs text-muted-foreground">
        Counts cover the {counts.all} games collected for this player so far.
        Extended history collects more.
      </p>
    </div>
  );
}
