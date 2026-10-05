// The game modes Deep History tracks. Mirrors src/lol_intel/viewer/queues.py;
// the server owns which queues belong to which mode, so this file only names
// them for the filter and the match rows.

export type GameModeKey =
  | "ranked_solo"
  | "ranked_flex"
  | "aram"
  | "aram_mayhem"
  | "arena";

export type GameModeFilter = "all" | GameModeKey;

export const GAME_MODE_FILTERS: ReadonlyArray<{
  key: GameModeFilter;
  label: string;
}> = [
  { key: "all", label: "All modes" },
  { key: "ranked_solo", label: "Ranked Solo/Duo" },
  { key: "ranked_flex", label: "Ranked Flex" },
  { key: "aram", label: "ARAM" },
  { key: "aram_mayhem", label: "ARAM Mayhem" },
  { key: "arena", label: "Arena" },
];

const LABELS = Object.fromEntries(
  GAME_MODE_FILTERS.map((mode) => [mode.key, mode.label])
) as Record<GameModeFilter, string>;

export function modeLabel(mode: GameModeFilter | null | undefined): string {
  return mode ? LABELS[mode] : "Other mode";
}

/** ARAM and Arena have no lanes, so a role label would only say "Unknown". */
export function modeHasRoles(mode: GameModeKey | null | undefined): boolean {
  return mode === "ranked_solo" || mode === "ranked_flex";
}

export function isGameModeFilter(value: string): value is GameModeFilter {
  return value in LABELS;
}
