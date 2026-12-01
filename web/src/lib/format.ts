import type { Role } from "@/lib/api";

/** `win_rate` arrives as a 0..1 fraction rounded to 3 decimals. */
export function formatPercent(winRate: number): string {
  return `${(winRate * 100).toFixed(1)}%`;
}

/** Pluralised sample size, always shown beside a win rate. */
export function formatGames(games: number): string {
  return games === 1 ? "1 game" : `${games} games`;
}

/** Format an ISO-8601 UTC timestamp in the viewer's local time. */
export function formatDateTime(isoString: string): string {
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) return isoString;
  return date.toLocaleString(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  });
}

/** Local hour bucket label, e.g. `21:00`. */
export function formatHour(hour: number): string {
  return `${String(hour).padStart(2, "0")}:00`;
}

const ROLE_LABELS: Record<Role, string> = {
  TOP: "Top",
  JUNGLE: "Jungle",
  MIDDLE: "Middle",
  BOTTOM: "Bottom",
  UTILITY: "Utility",
  UNKNOWN: "No role (ARAM, Arena)",
};

export function roleLabel(role: Role): string {
  return ROLE_LABELS[role] ?? role;
}

/** Human label for a regional route code, e.g. `europe` -> `Europe`. */
export function routeLabel(route: string): string {
  if (!route) return "Unknown";
  return route.charAt(0).toUpperCase() + route.slice(1);
}

/** Relative age of a game, e.g. "7 hours ago". */
export function timeAgo(isoString: string, now: number = Date.now()): string {
  const then = new Date(isoString).getTime();
  if (Number.isNaN(then)) return "";
  const minutes = Math.max(0, Math.round((now - then) / 60_000));
  if (minutes < 1) return "Just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} hour${hours === 1 ? "" : "s"} ago`;
  const days = Math.floor(hours / 24);
  if (days < 30) return `${days} day${days === 1 ? "" : "s"} ago`;
  const months = Math.floor(days / 30);
  return `${months} month${months === 1 ? "" : "s"} ago`;
}

const SINGLE_LADDER_TIERS = new Set(["MASTER", "GRANDMASTER", "CHALLENGER"]);

/** "Gold II 45 LP"; Master and above have no division (Riot still sends "I"). */
export function rankLabel(rank: { tier: string; division: string | null; lp: number }): string {
  const tier = rank.tier.charAt(0) + rank.tier.slice(1).toLowerCase();
  const division = rank.division && !SINGLE_LADDER_TIERS.has(rank.tier) ? ` ${rank.division}` : "";
  return `${tier}${division} ${rank.lp} LP`;
}
