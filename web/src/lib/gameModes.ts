// The game modes Deep History shows. Mirrors src/lol_intel/viewer/queues.py;
// the server owns which queues belong to which mode, so this file only names
// them for the filter and the match rows. "other" holds any queue the server
// does not recognise, so no game is ever dropped.

export type GameModeKey =
  | "ranked_solo"
  | "ranked_flex"
  | "normal"
  | "aram"
  | "aram_mayhem"
  | "arena"
  | "other";

export type GameModeFilter = "all" | GameModeKey;

export const GAME_MODE_FILTERS: ReadonlyArray<{
  key: GameModeFilter;
  label: string;
}> = [
  { key: "all", label: "All modes" },
  { key: "ranked_solo", label: "Ranked Solo/Duo" },
  { key: "ranked_flex", label: "Ranked Flex" },
  { key: "normal", label: "Normal" },
  { key: "aram", label: "ARAM" },
  { key: "aram_mayhem", label: "ARAM Mayhem" },
  { key: "arena", label: "Arena" },
  { key: "other", label: "Other modes" },
];

const LABELS = Object.fromEntries(
  GAME_MODE_FILTERS.map((mode) => [mode.key, mode.label])
) as Record<GameModeFilter, string>;

export function modeLabel(mode: GameModeFilter | null | undefined): string {
  return mode ? LABELS[mode] : "Other modes";
}

/** Modes with lanes, where a role and a vision score mean something. */
export function modeHasRoles(mode: GameModeKey | null | undefined): boolean {
  return mode === "ranked_solo" || mode === "ranked_flex" || mode === "normal";
}

export function isGameModeFilter(value: string): value is GameModeFilter {
  return value in LABELS;
}
