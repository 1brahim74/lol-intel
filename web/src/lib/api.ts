/**
 * Typed client for the three endpoints in `docs/API_CONTRACT.md`.
 *
 * - Every type below mirrors the contract JSON exactly (field names, status
 *   unions, error codes). Do not add fields here that the contract does not
 *   define.
 * - Every non-2xx response is parsed as the contract's error body and surfaced
 *   with its `error` code. Callers branch on `error`, never on `message`.
 * - Set `NEXT_PUBLIC_API_MOCK=1` to run the whole page with no backend: the
 *   functions below then return fixtures, including a job that advances
 *   QUEUED -> RUNNING -> DONE across polls.
 */

import { validateRiotId } from "@/lib/riotId";
import type { GameModeFilter, GameModeKey } from "@/lib/gameModes";

// ---------------------------------------------------------------------------
// Contract types
// ---------------------------------------------------------------------------

/** `status` is exactly one of these (SPRINT_3_PLAN.md S3-C). */
export type JobStatus = "QUEUED" | "RUNNING" | "DONE" | "FAILED";

/** Stable machine codes from the contract's error table. */
export type ApiErrorCode =
  | "invalid_riot_id"
  | "invalid_request"
  | "account_not_found"
  | "job_not_found"
  | "player_not_found"
  | "forbidden"
  | "riot_unavailable"
  | "internal_error";

export interface ApiErrorBody {
  error: ApiErrorCode;
  message: string;
}

export interface StartLookupRequest {
  riot_id: string;
  /** Optional opt-in to the full history. Defaults to false. */
  full_history?: boolean;
}

export interface StartLookupResponse {
  job_id: string;
  puuid: string;
  /** Contract shows `"QUEUED"` here. */
  status: JobStatus;
}

export interface JobStatusResponse {
  job_id: string;
  puuid: string;
  status: JobStatus;
  total: number;
  completed: number;
  /** One of the stable codes on FAILED, otherwise `null`. */
  error: ApiErrorCode | null;
}

export interface TiltCurveBucket {
  game_index: number;
  games: number;
  wins: number;
  win_rate: number;
}

export interface ChampionBucket {
  champion_id: number;
  games: number;
  wins: number;
  win_rate: number;
}

/** Riot's `teamPosition` strings, or `UNKNOWN` when Riot left it empty. */
export type Role = "TOP" | "JUNGLE" | "MIDDLE" | "BOTTOM" | "UTILITY" | "UNKNOWN";

export interface RoleBucket {
  role: Role;
  games: number;
  wins: number;
  win_rate: number;
}

export interface HourBucket {
  hour: number;
  games: number;
  wins: number;
  win_rate: number;
}

export interface RecentMatch {
  match_id: string;
  platform: string;
  champion_id: number;
  role: Role;
  /** Riot queue id, and the mode it belongs to (null for a mode this site does not track). */
  queue_id: number;
  mode: GameModeKey | null;
  win: boolean;
  /** LP gained or lost, only for ranked games of a player who opted in to tracking, and only when it can be stated exactly. */
  lp_change?: number | null;
  /** Set instead of `lp_change` when the game moved the player to another tier. */
  rank_event?: "promoted" | "demoted" | null;
  game_start: string;
  game_duration_s: number;
  kills: number;
  deaths: number;
  assists: number;
  total_cs: number;
  vision_score: number;
  gold_earned: number;
  champion_level: number;
  item_ids: number[];
  summoner_spell_ids: number[];
  rune_ids: number[];
}

export interface MatchParticipant {
  puuid: string | null;
  riot_id: string | null;
  is_viewer: boolean;
  champion_id: number;
  champion_level: number;
  role: Role;
  kills: number;
  deaths: number;
  assists: number;
  damage_to_champions: number;
  gold_earned: number;
  total_cs: number;
  vision_score: number;
  item_ids: number[];
  summoner_spell_ids: number[];
  rune_ids: number[];
}

export interface MatchTeam {
  team_id: number;
  win: boolean;
  /** Finishing place of an Arena duo; null in two-sided modes. */
  placement: number | null;
  participants: MatchParticipant[];
}

export interface MatchDetail {
  match_id: string;
  game_start: string;
  game_duration_s: number;
  queue_id: number;
  mode: GameModeKey | null;
  teams: MatchTeam[];
}

export interface RankEntry {
  tier: string;
  /** Null for Master and above, which have a single ladder. */
  division: string | null;
  lp: number;
  wins: number;
  losses: number;
  hot_streak: boolean;
}

/** Current ranked standing; null when Riot could not be asked. Not stored. */
export interface PlayerRank {
  solo: RankEntry | null;
  flex: RankEntry | null;
}

export interface PlayerHistory {
  puuid: string;
  route: string;
  generated_at: string;
  /** Games in the selected mode (every tracked mode when `mode` is "all"). */
  game_count: number;
  mode: GameModeFilter;
  /** Games per mode across the whole history, whatever the filter. */
  mode_counts: Record<GameModeFilter, number>;
  no_ranked_games: boolean;
  /**
   * Only meaningful when `no_ranked_games` is true (contract §3): `true` means
   * the account has Normal/ARAM/Flex games but nothing in Ranked Solo/Duo,
   * the only queue Deep History analyses; `false` means Riot returned no games
   * at all. Always `false` when ranked games exist.
   */
  other_queue_games: boolean;
  tilt_curve: TiltCurveBucket[];
  by_champion: ChampionBucket[];
  by_role: RoleBucket[];
  by_hour: HourBucket[];
  recent_matches: RecentMatch[];
  rank: PlayerRank | null;
  /** True once the player pressed "Track my rank". */
  rank_tracking: boolean;
  /** Solo/Duo rank over time while tracking, oldest first; empty otherwise. */
  rank_history: RankHistoryPoint[];
}

export interface RankHistoryPoint {
  captured_at: string;
  tier: string;
  /** Null for Master and above. */
  division: string | null;
  lp: number;
  /** Position on the whole ladder: 400 per tier, Iron IV 0 LP = 0. */
  score: number;
}

// ---------------------------------------------------------------------------
// Counter Finder (contract §4)
// ---------------------------------------------------------------------------

/** The three skill bands, in load-bearing LOW < MID < HIGH order. */
export type CounterBand = "LOW" | "MID" | "HIGH";

/**
 * The Counter Finder answers for Top and Middle only. `lane_matchup` carries no
 * other role by construction, so a Jungle request is invalid rather than empty.
 */
export type CounterRole = "TOP" | "MIDDLE";
/** The tier list also ranks junglers; counters, builds and guides stay lane-only. */
export type TierListRole = CounterRole | "JUNGLE";

/** `MAJOR` is the pooled EUW + KR baseline; `EUW` is the fallback basis. */
export type BaselineSource = "MAJOR" | "EUW" | "POLICY";

/** One win rate. `ci95` is the half-width of the 95% interval, shown as a ±. */
export interface BandStat {
  win_rate: number;
  n: number;
  ci95: number;
}

/** One champion's (or one pair's) three bands plus the Executability Gap. */
export interface GapProfile {
  wr_low: BandStat;
  wr_mid: BandStat;
  wr_high: BandStat;
  /** `wr_high.win_rate - wr_low.win_rate`, as a proportion. */
  gap: number;
  /** True when the curve from Low to High does not dip beyond its intervals. */
  monotonic: boolean;
  /** The thinnest band behind this row: the honest sample size. */
  n_min_band: number;
}

/**
 * L2 pair data. `reliable` is false when any band is under 1000 games: the
 * numbers are still real and still shown, but no claim may rest on them, and no
 * trap badge can appear. Distinct from `matchup === null`, which means the pair
 * data was withheld entirely.
 */
export interface MatchupProfile extends GapProfile {
  reliable: boolean;
}

/**
 * The pair's raw per-band game counts, present whenever the pair has at least
 * one game — including when `matchup` is null, so a viewer can see how far the
 * pair is from the floor. Counts only; the contract never sends a win rate from
 * below the floor. `null` only when the pair has no games at all.
 */
export interface MatchupSample {
  low: number;
  mid: number;
  high: number;
}

/** The requested band's earned direct result when the other bands are still filling. */
export interface SelectedMatchupStat extends BandStat {
  floor: number;
}

export interface ProvisionalPairBand {
  wins: number;
  games: number;
  /** Null when the pair has no games in this skill band. */
  win_rate: number | null;
  floor: number;
}

/** A viewer-requested under-floor result. It is never used to rank counters. */
export interface ProvisionalMatchupResponse {
  patch: string | null;
  role: CounterRole;
  champion_id: number;
  enemy_champion_id: number;
  available: boolean;
  bands: {
    low: ProvisionalPairBand;
    mid: ProvisionalPairBand;
    high: ProvisionalPairBand;
  };
  /** High minus Low when both bands have games; otherwise null. */
  gap: number | null;
}

export interface CounterCandidate {
  champion_id: number;
  baseline_source: BaselineSource;
  /** True only for an explicit non-poolable verdict. A fallback is not a finding. */
  region_sensitive: boolean;
  champion: GapProfile;
  /** null means pair data was suppressed, not that the champion is weak. */
  matchup: MatchupProfile | null;
  /**
   * A verified result for the currently selected band. It is present once that
   * band's own floor clears, even if the remaining bands cannot yet form an
   * Executability Gap.
   */
  selected_matchup: SelectedMatchupStat | null;
  /**
   * Per-band pair game counts. Present even when `matchup` is null; `null` only
   * when the pair has no games at all on the served patch.
   */
  matchup_sample: MatchupSample | null;
  /** A direct-pair grouping used to make counter lists easier to scan. */
  matchup_difficulty: "Easy" | "Skill / balanced" | "Hard" | null;
  trap_badge: boolean;
}

export interface CounterAgreement {
  /** Only champions that got a verdict; the untested never sat the test. */
  compared_champions: number;
  poolable_champions: number;
  /** null when no champion had a verdict to compare. */
  pass_rate: number | null;
}

export interface CountersResponse {
  /** null when no patch has qualified for serving yet. */
  patch: string | null;
  /** UTC time when every counter aggregate last finished refreshing. */
  refreshed_at: string | null;
  role: CounterRole;
  enemy_champion_id: number;
  /** The band the viewer asked for. It changes emphasis only. */
  viewer_band: CounterBand;
  agreement: CounterAgreement;
  minimum_sample: number;
  /** The explicit display floor for each differently-sized band corpus. */
  minimum_samples: MatchupSample;
  reliable_matchup_sample: number;
  counters: CounterCandidate[];
  suppressed_matchups: number;
}

/**
 * How the backend labels a measured step (contract §4.1). The build a reader
 * recognises is `completed` plus `boots`; `component`, `consumable` and
 * `trinket` are what a real game also buys on the way there, and the page
 * demotes them rather than deleting them.
 */
export type MatchupItemKind =
  | "completed"
  | "boots"
  | "component"
  | "consumable"
  | "trinket";

/**
 * One item on a clustered build's measured timeline (contract §4.1). It is the
 * share of that build's own games that bought the item, and the sample behind
 * that share; timing is the FIRST purchase, as a median in decimal minutes.
 */
export interface MatchupBuildStep {
  item_id: number;
  kind: MatchupItemKind;
  median_minute: number;
  /** Fraction of the build's games that bought this item. */
  share: number;
  /** Games behind `share`; never shown without it. */
  games: number;
}

/**
 * One clustered build for a pair (contract §4.1): the games whose first
 * legendary (non-starter, non-boots) item was the same, averaged only among themselves. `core`
 * is the cluster's first three legendary items in the order most of its games
 * bought them, so the card can name the build rather than only its opener.
 */
export interface MatchupBuild {
  core: number[];
  games: number;
  wins: number;
  win_rate: number;
  ci95: number;
  /** Fraction of `games_with_items` that took this build. */
  share: number;
  /** True only when `builds_differ_significantly` picks this build out. */
  preferred: boolean;
  timeline: MatchupBuildStep[];
}

/** One boot choice for the pair (contract §4.1), a decision separate from the
 * item core, with its own games and win rate. */
export interface MatchupBootOption {
  item_id: number;
  games: number;
  wins: number;
  win_rate: number;
  ci95: number;
}

/**
 * The high-elo builds for one pair (contract §4.1). High is the only band served
 * here, deliberately: it is the single-patch, two-region band, so the numbers
 * describe one patch's meta rather than a cross-patch average. Games are
 * grouped by their first legendary item before anything is averaged, so each build is
 * internally coherent. `games_with_items` is the base every rate here rests on
 * and is lower than `pair_games` whenever the timeline backfill is behind.
 */
/** One level of the same-level 1v1 chart (contract 4.4). */
export interface LevelDuel {
  level: number;
  /** Solo kills the requested champion scored at this level. */
  wins: number;
  losses: number;
  fights: number;
  /** At least `minimum_fights`; below it the split is not shown as a winner. */
  enough: boolean;
}

export interface LevelDuelsResponse {
  patch: string | null;
  /** The three-patch sample used by this chart, oldest first. */
  patches: string[];
  role: CounterRole;
  champion_id: number;
  enemy_champion_id: number;
  /** Pair games analysed since lane kills started being recorded. */
  games: number;
  minimum_fights: number;
  levels: LevelDuel[];
}

export interface MatchupSummoner {
  /** Riot summoner-spell ids, low to high. */
  spells: [number, number];
  games: number;
  share: number;
  win_rate: number;
}

export interface MatchupItemsResponse {
  /** `null` when no patch is served yet; every list below is then empty. */
  patch: string | null;
  refreshed_at: string | null;
  role: CounterRole;
  champion_id: number;
  enemy_champion_id: number;
  /** Contract §4.1: always `"HIGH"`. Low and Mid build paths are not served. */
  band: "HIGH";
  pair_games: number;
  /** Games that actually have timeline data: the base of every rate here. */
  games_with_items: number;
  minimum_sample: number;
  /** True only when the top two builds' intervals exclude zero difference. */
  builds_differ_significantly: boolean;
  /** At most three, ordered by `games` descending. */
  builds: MatchupBuild[];
  /** Up to three boot choices. */
  boots: MatchupBootOption[];
  /**
   * Every item id in this response, named. Item art is served by id, so
   * without this the page can only write "Item 3078" in a tooltip or an `alt`.
   * Keys are ids as strings; an id missing from it is one we cannot name.
   */
  names: Record<string, string>;
  /** Common summoner-spell pairs (25+ games each); absent or empty when thin. */
  summoners?: MatchupSummoner[];
}

export interface MatchupGuideItem {
  name: string;
  id: number | null;
}

export interface MatchupRuneAsset {
  id: number;
  name: string;
  icon: string;
}

export interface MatchupRunePlan {
  primary: MatchupRuneAsset | null;
  primary_style: MatchupRuneAsset | null;
  primary_runes: MatchupRuneAsset[];
  secondary_style: MatchupRuneAsset | null;
  secondary: MatchupRuneAsset[];
  source: "high_pair" | "spreadsheet" | "spreadsheet_with_pair_fill" | "spreadsheet_with_champion_fill" | "high_champion_override";
  sample_n: number | null;
}

export interface MatchupBootTiming {
  median_minute: number;
  sample_n: number;
  priority: string;
}

export interface MatchupComponentPathGroup {
  label: string;
  target: MatchupGuideItem;
  components: MatchupGuideItem[];
  situational: boolean;
}

export interface MatchupComponentPath {
  source: "high_pair" | "high_champion" | "spreadsheet";
  groups: MatchupComponentPathGroup[];
}

export interface MatchupLaningPlanEntry {
  label: string;
  detail: string;
}

export interface MatchupLaningPlan {
  summary: string;
  windows: MatchupLaningPlanEntry[];
  spikes: MatchupLaningPlanEntry[];
  enemy_answer: string;
  source: string;
}

export interface GuideItemGallery {
  items: MatchupGuideItem[];
}

export interface UnavailableChampionRequestResponse {
  champion_id: number;
  role: CounterRole;
  request_count: number;
}

export interface MatchupGuide {
  difficulty: "Easy" | "Skill / balanced" | "Hard" | null;
  keystone: string;
  secondary: string;
  runes: MatchupRunePlan;
  boots: string;
  boots_item: MatchupGuideItem;
  boots_timing: MatchupBootTiming | null;
  core: string;
  items: MatchupGuideItem[];
  anti_heal: string;
  anti_heal_item: MatchupGuideItem | null;
  component_path: MatchupComponentPath;
  tip: string;
  laning_plan: MatchupLaningPlan;
  /** Hand-written lane text; present once this opponent has been rewritten. */
  lane_notes?: {
    against: string;
    /** Interactions specific to this exact pair; often empty. */
    notes: string[];
  };
}

/**
 * The section 5.3 basis a tier-list entry's number is served on (contract
 * §4.2). Unlike the wider `BaselineSource`, this endpoint never serves the
 * `"POLICY"` reviewed fallback -- every row here comes straight off a
 * measured aggregate.
 */
export type TierListSource = "MAJOR" | "EUW" | "KR" | "SEA";

/**
 * The tier list's server filter (contract §4.2). `"ALL"` is the pooled/EUW-
 * fallback basis every entry's `source`/`region_sensitive` describe below;
 * a named server instead reads that one platform's own rows, unpooled, and
 * every entry's `source` is then that same server name.
 */
export type TierListRegion = "ALL" | "EUW" | "KR" | "SEA";

/** Tier-list-only band choice. Other counter endpoints still require one band. */
export type TierListBand = CounterBand | "ALL";

/**
 * One champion's win rate in one (patch, role, band) (contract §4.2). `source`
 * and `region_sensitive` are the same section 5.3 basis the Counter Finder
 * shows on every candidate, and can differ from the current entry's own
 * because the pooling verdict is decided per patch.
 */
export interface TierListStat {
  source: TierListSource;
  region_sensitive: boolean;
  n: number;
  wins: number;
  win_rate: number;
  ci95: number;
}

/**
 * One champion's tier-list row (contract §4.2). `previous` is `null` for a
 * champion with no row on `previous_patch` -- a new or reworked champion, or
 * one that did not clear the floor last patch -- and `delta`/
 * `delta_significant` are then `null` too, never a manufactured zero.
 */
export interface TierListEntry extends TierListStat {
  champion_id: number;
  previous: TierListStat | null;
  /** `win_rate - previous.win_rate`, rounded to 3 decimals. Can be negative. */
  delta: number | null;
  /**
   * True only when the 95% interval on the *difference* between the two win
   * rates excludes zero. Expect `false` for most champions on a patch that
   * just went live -- a fresh single patch's sample is small by construction.
   */
  delta_significant: boolean | null;
}

/**
 * Every champion's win rate in one role and band, ranked highest to lowest,
 * each carrying its patch-to-patch delta (contract §4.2).
 *
 * The one counters response that reads a genuinely single patch rather than
 * the served window: `patch` and `previous_patch` are each one real patch, so
 * a LOW or MID roster here is shorter than the equivalent Counter Finder one,
 * because fewer champions clear 150 single-patch games than clear the
 * windowed floor.
 */
export interface TierListResponse {
  /** `null` when nothing has been promoted yet; `champions` is then `[]`. */
  patch: string | null;
  /**
   * `null` either because no earlier patch is mature enough to compare
   * against, or (routinely) because `patch` itself has none -- every entry's
   * `previous` is then `null` too, for that reason rather than a database
   * error.
   */
  previous_patch: string | null;
  role: TierListRole;
  band: TierListBand;
  region: TierListRegion;
  minimum_sample: number;
  refreshed_at: string | null;
  champions: TierListEntry[];
}

/**
 * One build's measured rune page (contract §4.3): the keystone, both rune
 * trees and every minor rune most common **among that build's own games**,
 * never assembled field by field from different games. `null` on the build
 * itself when none of its games carry rune data at all.
 */
export interface ChampionBuildRunes {
  keystone_id: number;
  primary_style: number;
  sub_style: number;
  /** The whole ordered page: four primary selections, two secondary. */
  rune_ids: number[];
  /** Games behind this exact page, out of the build's own `games`. */
  games: number;
  share: number;
}

/**
 * One of a champion's measured builds, any lane opponent (contract §4.3).
 * Same shape `MatchupBuild` is, plus `runes` -- there is no `opponent`
 * anywhere on this type, and that absence is the point.
 */
export interface ChampionBuild {
  core: number[];
  games: number;
  wins: number;
  win_rate: number;
  ci95: number;
  share: number;
  preferred: boolean;
  timeline: MatchupBuildStep[];
  /** `null` when none of this build's games have readable rune data. */
  runes: ChampionBuildRunes | null;
}

/**
 * A champion's builds across the whole High band, any opponent, each
 * carrying its own runes (contract §4.3). Where `MatchupItemsResponse`
 * answers "what do people build in this matchup", this answers "what does
 * this champion build, full stop" -- what the tier list opens per champion.
 */
export interface ChampionBuildsResponse {
  patch: string | null;
  role: CounterRole;
  champion_id: number;
  band: "HIGH";
  /** This champion's own total High-band games, any opponent. */
  champion_games: number;
  games_with_items: number;
  minimum_sample: number;
  builds_differ_significantly: boolean;
  builds: ChampionBuild[];
  boots: MatchupBootOption[];
  names: Record<string, string>;
  /** Every rune id in this response, named -- the same reason `names` exists. */
  rune_names: Record<string, string>;
  refreshed_at: string | null;
}

/** Most-played shortcut choices for the currently selected lane and skill band. */
export interface CounterShortcutsResponse {
  patch: string | null;
  role: CounterRole;
  band: CounterBand;
  champion_ids: number[];
  /**
   * Enemy champion ids with at least one candidate whose pair clears the floor
   * in all three bands, so a pair gap can be shown. Per role, independent of
   * viewer band, and routinely empty early in a patch.
   */
  pair_ready_champion_ids: number[];
}

// ---------------------------------------------------------------------------
// Errors
// ---------------------------------------------------------------------------

/** An error body returned by the API (non-2xx). */
export class ApiError extends Error {
  readonly code: ApiErrorCode;
  readonly status: number;

  constructor(code: ApiErrorCode, message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.code = code;
    this.status = status;
  }
}

/**
 * The request never reached the API (offline, DNS, CORS, connection refused).
 * This is a client-side condition, not one of the contract's HTTP error codes,
 * so it is kept as a distinct class and never encoded as an `ApiErrorCode`.
 */
export class NetworkError extends Error {
  constructor(message = "Could not reach the Laning Lab API.") {
    super(message);
    this.name = "NetworkError";
  }
}

/**
 * Polling stopped making progress: the job is still QUEUED/RUNNING but neither
 * `status` nor `completed` has changed for the stall timeout. Like
 * `NetworkError`, this is a client-side condition and never an `ApiErrorCode`.
 */
export class LookupStalledError extends Error {
  constructor(message = "The lookup stopped making progress.") {
    super(message);
    this.name = "LookupStalledError";
  }
}

// ---------------------------------------------------------------------------
// Configuration
// ---------------------------------------------------------------------------

const API_BASE_URL = (
  process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000"
).replace(/\/+$/, "");

const API_PREFIX = "/api/v1";

/**
 * A fetch has no timeout of its own, and polling only re-checks its retry and
 * stall rules after a request settles, so a hung connection would otherwise
 * freeze the lookup forever. Aborting turns it into a retryable NetworkError.
 */
const REQUEST_TIMEOUT_MS = 20_000;

export const IS_MOCK = process.env.NEXT_PUBLIC_API_MOCK === "1";

// ---------------------------------------------------------------------------
// Transport
// ---------------------------------------------------------------------------

async function request<T>(
  path: string,
  init?: RequestInit,
  callerSignal?: AbortSignal
): Promise<T> {
  // Two aborts compose here: the request's own timeout, so nothing hangs
  // forever, and the caller's cancellation, so a superseded Counter Finder
  // selection stops holding the connection it no longer belongs to.
  const signal = callerSignal
    ? AbortSignal.any([AbortSignal.timeout(REQUEST_TIMEOUT_MS), callerSignal])
    : AbortSignal.timeout(REQUEST_TIMEOUT_MS);

  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${API_PREFIX}${path}`, {
      headers: { "Content-Type": "application/json" },
      cache: "no-store",
      ...init,
      signal,
    });
  } catch (cause) {
    throw new NetworkError(
      cause instanceof Error && cause.message
        ? `Could not reach the Laning Lab API: ${cause.message}`
        : undefined
    );
  }

  if (!response.ok) {
    let body: ApiErrorBody = {
      error: "internal_error",
      message: "Something went wrong. Please try again.",
    };
    try {
      const parsed: unknown = await response.json();
      if (
        parsed &&
        typeof parsed === "object" &&
        typeof (parsed as { error?: unknown }).error === "string"
      ) {
        body = {
          error: (parsed as { error: ApiErrorCode }).error,
          message:
            typeof (parsed as { message?: unknown }).message === "string"
              ? (parsed as { message: string }).message
              : body.message,
        };
      }
    } catch {
      // Non-JSON error body: keep the safe fallback above.
    }
    throw new ApiError(body.error, body.message, response.status);
  }

  try {
    return (await response.json()) as T;
  } catch {
    throw new ApiError(
      "internal_error",
      "The server returned an unreadable response.",
      response.status
    );
  }
}

// ---------------------------------------------------------------------------
// Public API
// ---------------------------------------------------------------------------

/** POST /api/v1/lookups */
export async function startLookup(
  riotId: string,
  fullHistory = false
): Promise<StartLookupResponse> {
  if (IS_MOCK) return mockStartLookup(riotId);
  const body: StartLookupRequest = { riot_id: riotId };
  if (fullHistory) body.full_history = true;
  return request<StartLookupResponse>("/lookups", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

/** GET /api/v1/jobs/{job_id} */
export async function getJob(jobId: string): Promise<JobStatusResponse> {
  if (IS_MOCK) return mockGetJob(jobId);
  return request<JobStatusResponse>(`/jobs/${encodeURIComponent(jobId)}`);
}

/** GET /api/v1/players/{puuid}/history?tz_offset_minutes=…&mode=… */
export async function getHistory(
  puuid: string,
  tzOffsetMinutes: number,
  mode: GameModeFilter = "all"
): Promise<PlayerHistory> {
  if (IS_MOCK) return mockGetHistory(puuid, mode);
  // The browser that started rank tracking proves it by sending its token; the
  // server only keeps tracking alive for visits that carry it.
  const token = readRankToken(puuid);
  return request<PlayerHistory>(
    `/players/${encodeURIComponent(puuid)}/history?tz_offset_minutes=${encodeURIComponent(
      String(tzOffsetMinutes)
    )}&mode=${encodeURIComponent(mode)}`,
    token
      ? { headers: { "Content-Type": "application/json", "X-Rank-Token": token } }
      : undefined
  );
}

/** GET /api/v1/counters/{enemy_champion_id}?role=…&band=… */
export async function getCounters(
  enemyChampionId: number,
  role: CounterRole,
  band: CounterBand,
  signal?: AbortSignal
): Promise<CountersResponse> {
  if (IS_MOCK) return mockGetCounters(enemyChampionId, role, band);
  const query = new URLSearchParams({ role, band });
  return request<CountersResponse>(
    `/counters/${encodeURIComponent(String(enemyChampionId))}?${query.toString()}`,
    undefined,
    signal
  );
}

/** GET /api/v1/counters/tier-list?role=...&band=... */
export async function getTierList(
  role: TierListRole,
  band: TierListBand,
  region: TierListRegion = "ALL",
  signal?: AbortSignal
): Promise<TierListResponse> {
  if (IS_MOCK) return mockGetTierList(role, band, region);
  const query = new URLSearchParams({ role, band, region });
  return request<TierListResponse>(
    `/counters/tier-list?${query.toString()}`,
    undefined,
    signal
  );
}

/** GET /api/v1/counters/champion-builds?role=...&champion_id=... */
export async function getChampionBuilds(
  role: CounterRole,
  championId: number,
  signal?: AbortSignal
): Promise<ChampionBuildsResponse> {
  if (IS_MOCK) return mockGetChampionBuilds(role, championId);
  const query = new URLSearchParams({ role, champion_id: String(championId) });
  return request<ChampionBuildsResponse>(
    `/counters/champion-builds?${query.toString()}`,
    undefined,
    signal
  );
}

/**
 * GET /api/v1/counters/{enemy_champion_id}/provisional?role=...&champion_id=...
 *
 * Fetched only after a viewer chooses to inspect a pair that did not clear its
 * display floor. Its raw rate and gap never affect ordering.
 */
export async function getProvisionalMatchup(
  enemyChampionId: number,
  { role, championId }: { role: CounterRole; championId: number },
  signal?: AbortSignal
): Promise<ProvisionalMatchupResponse> {
  if (IS_MOCK) return mockGetProvisionalMatchup(enemyChampionId, role, championId);
  const query = new URLSearchParams({
    role,
    champion_id: String(championId),
  });
  return request<ProvisionalMatchupResponse>(
    `/counters/${encodeURIComponent(
      String(enemyChampionId)
    )}/provisional?${query.toString()}`,
    undefined,
    signal
  );
}

/**
 * GET /api/v1/counters/{enemy_champion_id}/items?role=…&champion_id=…
 *
 * Kept separate from `getCounters` on purpose: the counters response already
 * carries 101 candidates, and a timeline per candidate would bloat it. This is
 * fetched lazily, only for a guide the viewer actually opened.
 */
export async function getMatchupItems(
  enemyChampionId: number,
  { role, championId }: { role: CounterRole; championId: number },
  signal?: AbortSignal
): Promise<MatchupItemsResponse> {
  if (IS_MOCK) return mockGetMatchupItems(enemyChampionId, role, championId);
  const query = new URLSearchParams({
    role,
    champion_id: String(championId),
  });
  return request<MatchupItemsResponse>(
    `/counters/${encodeURIComponent(
      String(enemyChampionId)
    )}/items?${query.toString()}`,
    undefined,
    signal
  );
}

/** GET /api/v1/counters/{enemy}/levels?role=…&champion_id=… — who wins the same-level 1v1. */
export async function getLevelDuels(
  enemyChampionId: number,
  { role, championId }: { role: CounterRole; championId: number },
  signal?: AbortSignal
): Promise<LevelDuelsResponse> {
  if (IS_MOCK) return mockGetLevelDuels(enemyChampionId, role, championId);
  const query = new URLSearchParams({ role, champion_id: String(championId) });
  return request<LevelDuelsResponse>(
    `/counters/${encodeURIComponent(String(enemyChampionId))}/levels?${query.toString()}`,
    undefined,
    signal
  );
}

export async function getMatchupGuide(
  championId: number,
  enemyChampionId: number,
  role: CounterRole,
  signal?: AbortSignal
): Promise<MatchupGuide> {
  if (IS_MOCK) throw new ApiError("internal_error", "Guides are unavailable in mock mode.", 500);
  return request<MatchupGuide>(
    `/counters/guides/${encodeURIComponent(String(championId))}/${encodeURIComponent(String(enemyChampionId))}?role=${encodeURIComponent(role)}`,
    undefined,
    signal
  );
}

/** Record demand when a selected champion has no served record in this lane. */
export async function recordUnavailableChampionRequest(
  championId: number,
  role: CounterRole,
  signal?: AbortSignal
): Promise<UnavailableChampionRequestResponse> {
  if (IS_MOCK) return { champion_id: championId, role, request_count: 1 };
  const query = new URLSearchParams({
    champion_id: String(championId),
    role,
  });
  return request<UnavailableChampionRequestResponse>(
    `/counters/unavailable-requests?${query.toString()}`,
    { method: "POST" },
    signal
  );
}

export async function getGuideItems(signal?: AbortSignal): Promise<GuideItemGallery> {
  if (IS_MOCK) return { items: [] };
  return request<GuideItemGallery>("/counters/guides/items", undefined, signal);
}

/** GET /api/v1/counters/shortcuts?role=…&band=… */
export async function getCounterShortcuts(
  role: CounterRole,
  band: CounterBand,
  signal?: AbortSignal
): Promise<CounterShortcutsResponse> {
  if (IS_MOCK) {
    return {
      patch: MOCK_COUNTER_PATCH,
      role,
      band,
      champion_ids:
        role === "TOP" ? [58, 266, 54, 36, 122, 14] : [103, 157, 84, 238, 13, 7],
      // TOP is non-empty so the pair-ready row is reachable offline; MIDDLE is
      // empty so the withheld explanation is reachable too.
      pair_ready_champion_ids: role === "TOP" ? [54, 266] : [],
    };
  }
  const query = new URLSearchParams({ role, band });
  return request<CounterShortcutsResponse>(
    `/counters/shortcuts?${query.toString()}`,
    undefined,
    signal
  );
}

// ---------------------------------------------------------------------------
// Mock mode (NEXT_PUBLIC_API_MOCK=1)
// ---------------------------------------------------------------------------

interface MockJob {
  jobId: string;
  puuid: string;
  total: number;
  /** How many times the job has been polled. */
  polls: number;
  riotId: string;
  noRankedGames: boolean;
  otherQueueGames: boolean;
  failWith: ApiErrorCode | null;
}

/** Session-scoped job store so a job advances across polls. */
const mockJobs = new Map<string, MockJob>();
let mockJobCounter = 0;

function mockStartLookup(riotId: string): StartLookupResponse {
  const validation = validateRiotId(riotId);
  if (!validation.ok) {
    throw new ApiError(
      "invalid_riot_id",
      "That Riot ID doesn't look right.",
      400
    );
  }

  // Deterministic hooks so every contract error path can be exercised offline.
  const gameName = validation.gameName.toLowerCase();
  if (gameName === "unknown") {
    throw new ApiError(
      "account_not_found",
      "No Riot account matches that Riot ID.",
      404
    );
  }

  mockJobCounter += 1;
  const jobId = `mock-job-${mockJobCounter}`;
  const puuid = `mock-puuid-${mockJobCounter}-${validation.gameName
    .toLowerCase()
    .replace(/[^a-z0-9]/g, "")}`;

  // `noranked` has other-queue games; `emptyaccount` has nothing at all.
  const noRankedGames = gameName === "noranked" || gameName === "emptyaccount";
  mockJobs.set(jobId, {
    jobId,
    puuid,
    total: noRankedGames ? 0 : 150,
    polls: 0,
    riotId: validation.normalized,
    noRankedGames,
    otherQueueGames: gameName === "noranked",
    failWith: gameName === "riotdown" ? "riot_unavailable" : null,
  });

  return { job_id: jobId, puuid, status: "QUEUED" };
}

function mockGetJob(jobId: string): JobStatusResponse {
  const job = mockJobs.get(jobId);
  if (!job) {
    throw new ApiError("job_not_found", "Unknown job.", 404);
  }

  const poll = job.polls;
  job.polls += 1;

  if (job.noRankedGames) {
    // total = 0: still walk QUEUED -> RUNNING -> DONE so the page can prove it
    // handles the empty progress case.
    if (poll === 0) {
      return { ...baseJob(job), status: "QUEUED", total: 0, completed: 0 };
    }
    if (poll === 1) {
      return { ...baseJob(job), status: "RUNNING", total: 0, completed: 0 };
    }
    return { ...baseJob(job), status: "DONE", total: 0, completed: 0 };
  }

  if (job.failWith && poll >= 2) {
    return {
      ...baseJob(job),
      status: "FAILED",
      total: job.total,
      completed: Math.floor(job.total / 2),
      error: job.failWith,
    };
  }

  if (poll === 0) {
    return { ...baseJob(job), status: "QUEUED", total: job.total, completed: 0 };
  }
  if (poll === 1) {
    return { ...baseJob(job), status: "RUNNING", total: job.total, completed: 42 };
  }
  if (poll === 2) {
    return {
      ...baseJob(job),
      status: "RUNNING",
      total: job.total,
      completed: 120,
    };
  }
  return { ...baseJob(job), status: "DONE", total: job.total, completed: job.total };
}

function baseJob(
  job: MockJob
): Pick<JobStatusResponse, "job_id" | "puuid"> & { error: null } {
  return { job_id: job.jobId, puuid: job.puuid, error: null };
}

function mockGetHistory(puuid: string, mode: GameModeFilter = "all"): PlayerHistory {
  const job = [...mockJobs.values()].find((j) => j.puuid === puuid);
  if (!job) {
    throw new ApiError(
      "player_not_found",
      "No completed lookup exists yet for that player.",
      404
    );
  }

  if (job.noRankedGames) {
    return {
      puuid,
      route: "europe",
      generated_at: new Date().toISOString(),
      game_count: 0,
      mode,
      mode_counts: { all: 0, ranked_solo: 0, ranked_flex: 0, normal: 0, aram: 0, arena: 0, other: 0 },
      no_ranked_games: true,
      other_queue_games: job.otherQueueGames,
      tilt_curve: [],
      by_champion: [],
      by_role: [],
      by_hour: [],
      recent_matches: [],
      rank: null,
      rank_tracking: false,
      rank_history: [],
    };
  }

  return {
    puuid,
    route: "europe",
    generated_at: new Date().toISOString(),
    game_count: mockModeCounts[mode],
    mode,
    mode_counts: mockModeCounts,
    no_ranked_games: false,
    other_queue_games: false,
    tilt_curve: [
      { game_index: 1, games: 150, wins: 78, win_rate: 0.52 },
      { game_index: 2, games: 118, wins: 60, win_rate: 0.508 },
      { game_index: 3, games: 96, wins: 44, win_rate: 0.458 },
      { game_index: 4, games: 74, wins: 35, win_rate: 0.473 },
      { game_index: 5, games: 55, wins: 24, win_rate: 0.436 },
      { game_index: 6, games: 39, wins: 19, win_rate: 0.487 },
      { game_index: 7, games: 21, wins: 8, win_rate: 0.381 },
    ],
    by_champion: [
      { champion_id: 103, games: 41, wins: 23, win_rate: 0.561 },
      { champion_id: 157, games: 28, wins: 13, win_rate: 0.464 },
      { champion_id: 64, games: 19, wins: 11, win_rate: 0.579 },
      { champion_id: 222, games: 14, wins: 6, win_rate: 0.429 },
      { champion_id: 412, games: 9, wins: 5, win_rate: 0.556 },
      ...Array.from({ length: 20 }, (_, index) => ({
        champion_id: 20 + index,
        games: 8 - Math.floor(index / 3),
        wins: 4 - Math.floor(index / 5),
        win_rate: 0.5,
      })),
    ],
    by_role: [
      { role: "MIDDLE", games: 74, wins: 41, win_rate: 0.554 },
      { role: "BOTTOM", games: 38, wins: 19, win_rate: 0.5 },
      { role: "UTILITY", games: 21, wins: 10, win_rate: 0.476 },
      { role: "JUNGLE", games: 12, wins: 6, win_rate: 0.5 },
      { role: "TOP", games: 5, wins: 2, win_rate: 0.4 },
    ],
    by_hour: [
      { hour: 9, games: 12, wins: 8, win_rate: 0.667 },
      { hour: 14, games: 18, wins: 9, win_rate: 0.5 },
      { hour: 20, games: 46, wins: 25, win_rate: 0.543 },
      { hour: 21, games: 38, wins: 17, win_rate: 0.447 },
      { hour: 22, games: 24, wins: 10, win_rate: 0.417 },
      { hour: 23, games: 12, wins: 5, win_rate: 0.417 },
      ...[0, 1, 11, 12, 15, 16, 17, 19].map((hour, index) => ({
        hour,
        games: 9 - index,
        wins: 4,
        win_rate: 0.45,
      })),
    ],
    recent_matches: mockRecentMatches.filter(
      (match) => mode === "all" || match.mode === mode
    ),
    rank: {
      solo: { tier: "GOLD", division: "IV", lp: 0, wins: 152, losses: 158, hot_streak: false },
      flex: { tier: "IRON", division: "II", lp: 81, wins: 6, losses: 9, hot_streak: false },
    },
    rank_tracking: mockRankTracking,
    rank_history: mockRankTracking ? MOCK_RANK_HISTORY : [],
  };
}

const mockModeCounts: Record<GameModeFilter, number> = {
  all: 150,
  ranked_solo: 118,
  ranked_flex: 6,
  normal: 12,
  aram: 12,
  arena: 2,
  other: 0,
};

const mockRecentMatches: RecentMatch[] = [
      {
        match_id: "EUW1_900003",
        platform: "euw1",
        champion_id: 64,
        role: "JUNGLE",
        queue_id: 400,
        mode: "normal",
        win: false,
        game_start: new Date(Date.now() - 10 * 60_000).toISOString(),
        game_duration_s: 1710,
        kills: 5,
        deaths: 7,
        assists: 9,
        total_cs: 141,
        vision_score: 19,
        gold_earned: 10950,
        champion_level: 15,
        item_ids: [6692, 3047, 3071, 3156, 3814, 3340],
        summoner_spell_ids: [4, 11],
        rune_ids: [],
      },
      {
        match_id: "EUW1_900002",
        platform: "euw1",
        champion_id: 222,
        role: "UNKNOWN",
        queue_id: 450,
        mode: "aram",
        win: true,
        game_start: new Date(Date.now() - 20 * 60_000).toISOString(),
        game_duration_s: 1320,
        kills: 21,
        deaths: 9,
        assists: 17,
        total_cs: 94,
        vision_score: 0,
        gold_earned: 14800,
        champion_level: 18,
        item_ids: [771001, 3031, 3094, 3085, 3006, 3036],
        summoner_spell_ids: [4, 32],
        rune_ids: [],
      },
      {
        match_id: "EUW1_900001",
        platform: "euw1",
        champion_id: 103,
        role: "MIDDLE",
        queue_id: 420,
        mode: "ranked_solo",
        win: true,
        game_start: new Date(Date.now() - 42 * 60_000).toISOString(),
        game_duration_s: 1894,
        kills: 8,
        deaths: 3,
        assists: 11,
        total_cs: 221,
        vision_score: 24,
        gold_earned: 13240,
        champion_level: 17,
        item_ids: [6655, 3020, 3100, 4645, 1058, 3340],
        summoner_spell_ids: [4, 14],
        rune_ids: [8112, 8139, 8140, 8105, 8237, 8210],
      },
      {
        match_id: "EUW1_900000",
        platform: "euw1",
        champion_id: 157,
        role: "MIDDLE",
        queue_id: 420,
        mode: "ranked_solo",
        win: false,
        game_start: new Date(Date.now() - 4 * 3_600_000).toISOString(),
        game_duration_s: 1688,
        kills: 4,
        deaths: 8,
        assists: 6,
        total_cs: 194,
        vision_score: 18,
        gold_earned: 10122,
        champion_level: 15,
        item_ids: [6673, 3006, 3031, 1042, 3340],
        summoner_spell_ids: [4, 14],
        rune_ids: [8008, 9111, 9104, 8299, 8451, 8444],
      },
      {
        match_id: "EUW1_ARENA_899",
        platform: "euw1",
        champion_id: 84,
        role: "UNKNOWN",
        queue_id: 1700,
        mode: "arena",
        win: true,
        game_start: new Date(Date.now() - 26 * 3_600_000).toISOString(),
        game_duration_s: 1210,
        kills: 14,
        deaths: 6,
        assists: 5,
        total_cs: 0,
        vision_score: 0,
        gold_earned: 0,
        champion_level: 16,
        item_ids: [223084, 2142, 3100, 3157, 6655, 3020],
        summoner_spell_ids: [4, 14],
        rune_ids: [],
      },
];

// Pad the mock to a realistic history so the compact list and its expand
// button can be previewed.
mockRecentMatches.push(
  ...Array.from({ length: 16 }, (_, index): RecentMatch => ({
    ...mockRecentMatches[index % 3 + 1],
    match_id: `EUW1_8${index}`,
    champion_id: 30 + index,
    win: index % 3 !== 0,
    game_start: new Date(Date.now() - (30 + index * 5) * 3_600_000).toISOString(),
  }))
);

export interface FeedbackInput {
  path: string;
  context?: string;
  message: string;
  contact?: string;
  /** Hidden honeypot field; always empty for a real visitor. */
  website?: string;
}

/** POST /api/v1/feedback ("Wrong? Tell me"). */
export async function sendFeedback(input: FeedbackInput): Promise<void> {
  if (IS_MOCK) return;
  const response = await fetch(`${API_BASE_URL}${API_PREFIX}/feedback`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
    cache: "no-store",
    signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
  });
  if (!response.ok) throw new ApiError("internal_error", "Could not send feedback.", response.status);
}

let mockRankTracking = false;

// Gold IV 40 LP down to Silver I, then up to Gold III, over a week.
const MOCK_RANK_HISTORY: RankHistoryPoint[] = [
  ["2026-10-01T18:00:00Z", "GOLD", "IV", 40, 1240],
  ["2026-10-02T19:00:00Z", "GOLD", "IV", 12, 1212],
  ["2026-10-03T20:00:00Z", "SILVER", "I", 75, 1175],
  ["2026-10-04T21:00:00Z", "GOLD", "IV", 18, 1218],
  ["2026-10-06T17:00:00Z", "GOLD", "IV", 86, 1286],
  ["2026-10-07T20:00:00Z", "GOLD", "III", 22, 1322],
].map(([captured_at, tier, division, lp, score]) => ({
  captured_at: captured_at as string,
  tier: tier as string,
  division: division as string,
  lp: lp as number,
  score: score as number,
}));

const rankTokenKey = (puuid: string) => `laninglab.rank-token.${puuid}`;

function readRankToken(puuid: string): string | null {
  try {
    return typeof window === "undefined"
      ? null
      : window.localStorage.getItem(rankTokenKey(puuid));
  } catch {
    return null;
  }
}

/** The stop-tracking token this browser was issued, if any. */
export function hasRankToken(puuid: string): boolean {
  return readRankToken(puuid) !== null;
}

/**
 * POST/DELETE /api/v1/players/{puuid}/rank-tracking. Starting returns a token
 * kept only in this browser; stopping must present it.
 */
export async function setRankTracking(puuid: string, enabled: boolean): Promise<boolean> {
  if (IS_MOCK) {
    mockRankTracking = enabled;
    return enabled;
  }
  const path = `/players/${encodeURIComponent(puuid)}/rank-tracking`;
  if (enabled) {
    const body = await request<{ rank_tracking: boolean; token: string | null }>(path, { method: "POST" });
    if (body.token) {
      try {
        window.localStorage.setItem(rankTokenKey(puuid), body.token);
      } catch {
        // Storage blocked: tracking runs, but this browser cannot stop it.
      }
    }
    return true;
  }
  let token = "";
  try {
    token = window.localStorage.getItem(rankTokenKey(puuid)) ?? "";
  } catch {
    // Falls through; the server will refuse the empty token.
  }
  await request<{ rank_tracking: boolean }>(path, {
    method: "DELETE",
    headers: { "Content-Type": "application/json", "X-Rank-Token": token },
  });
  try {
    window.localStorage.removeItem(rankTokenKey(puuid));
  } catch {
    // Nothing to clean up.
  }
  return false;
}

/** GET /api/v1/players/{puuid}/matches/{match_id} */
export async function getMatchDetail(
  puuid: string,
  matchId: string,
  signal?: AbortSignal
): Promise<MatchDetail> {
  if (IS_MOCK) return mockGetMatchDetail(matchId);
  return request<MatchDetail>(
    `/players/${encodeURIComponent(puuid)}/matches/${encodeURIComponent(matchId)}`,
    undefined,
    signal
  );
}

function mockGetMatchDetail(matchId: string): MatchDetail {
  if (matchId.includes("ARENA")) return mockArenaDetail(matchId);
  const champions = [103, 64, 157, 222, 412, 84, 238, 61, 112, 55];
  const makeTeam = (teamIndex: number): MatchTeam => {
    const won = teamIndex === 0;
    return {
      team_id: won ? 100 : 200,
      win: won,
      placement: null,
      participants: Array.from({ length: 5 }, (_, index) => {
        const absolute = teamIndex * 5 + index;
        const kills = won ? 4 + index * 2 : 2 + index;
        const deaths = won ? 2 + (index % 3) : 5 + (index % 4);
        return {
          puuid: absolute === 0 ? "mock-puuid" : null,
          riot_id: absolute === 0 ? "SamplePlayer#EUW" : `Player ${absolute + 1}#MOCK`,
          is_viewer: absolute === 0,
          champion_id: champions[absolute],
          champion_level: 15 + (absolute % 4),
          role: (["TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY"] as Role[])[index],
          kills,
          deaths,
          assists: 6 + index * 2,
          damage_to_champions: 18000 + absolute * 2300,
          gold_earned: 11000 + absolute * 640,
          total_cs: index === 4 ? 42 : 175 + absolute * 9,
          vision_score: index === 4 ? 38 : 12 + absolute,
          item_ids: [6655, 3020, 3100, 4645, 1058, 3340].slice(0, 4 + (absolute % 3)),
          summoner_spell_ids: [4, 14],
          rune_ids: [8112, 8139, 8140, 8105, 8237, 8210],
        };
      }),
    };
  };
  const aram = matchId === "EUW1_900002";
  return {
    match_id: matchId,
    game_start: new Date(Date.now() - 42 * 60_000).toISOString(),
    game_duration_s: 1894,
    queue_id: aram ? 450 : 420,
    mode: aram ? "aram" : "ranked_solo",
    teams: [makeTeam(0), makeTeam(1)],
  };
}

function mockArenaDetail(matchId: string): MatchDetail {
  const champions = [84, 103, 157, 222, 412, 238, 61, 112, 55, 64, 7, 99, 25, 90, 45, 134];
  return {
    match_id: matchId,
    game_start: new Date(Date.now() - 26 * 3_600_000).toISOString(),
    game_duration_s: 1210,
    queue_id: 1700,
    mode: "arena",
    teams: Array.from({ length: 8 }, (_, duo): MatchTeam => ({
      team_id: duo + 1,
      win: duo < 4,
      placement: duo + 1,
      participants: [0, 1].map((member) => {
        const absolute = duo * 2 + member;
        return {
          puuid: absolute === 0 ? "mock-puuid" : null,
          riot_id: absolute === 0 ? "SamplePlayer#EUW" : `Player ${absolute + 1}#MOCK`,
          is_viewer: absolute === 0,
          champion_id: champions[absolute],
          champion_level: 14 + (absolute % 4),
          role: "UNKNOWN" as Role,
          kills: 8 - duo,
          deaths: 3 + duo,
          assists: 4 + member * 3,
          damage_to_champions: 24000 - duo * 2100 - member * 900,
          gold_earned: 0,
          total_cs: 0,
          vision_score: 0,
          item_ids: [223084, 2142, 3100, 3157, 6655, 3020].slice(0, 4 + (absolute % 3)),
          summoner_spell_ids: [4, 14],
          rune_ids: [],
        };
      }),
    })),
  };
}

// ---------------------------------------------------------------------------
// Counter Finder fixtures
//
// Seven states the page has to render honestly, each reachable offline through
// a champion id. The fixtures derive `gap`, `monotonic`, `reliable` and
// `trap_badge` with the same rules the serving layer uses, so a fixture can
// never promise a badge the real rule would withhold.
// ---------------------------------------------------------------------------

/** One state per remainder of `enemy_champion_id % 7`. */
export type MockCounterScenario =
  | "pooled"
  | "region-sensitive"
  | "suppressed-pairs"
  | "unreliable-pairs"
  | "trap-pairs"
  | "mixed"
  | "empty";

const MOCK_COUNTER_SCENARIO_ORDER: readonly MockCounterScenario[] = [
  "pooled",
  "region-sensitive",
  "suppressed-pairs",
  "unreliable-pairs",
  "trap-pairs",
  "mixed",
  "empty",
];

/** The champion ids that reach each fixture state, for the picker's shortcuts. */
export const MOCK_SCENARIO_CHAMPION_IDS: readonly {
  scenario: MockCounterScenario;
  championId: number;
}[] = MOCK_COUNTER_SCENARIO_ORDER.map((scenario, index) => ({
  scenario,
  championId: MOCK_COUNTER_SCENARIO_ORDER.length + index,
}));

const MOCK_COUNTER_PATCH = "16.17";
const MOCK_MINIMUM_SAMPLE = 150;
const MOCK_RELIABLE_MATCHUP_SAMPLE = 1000;
/**
 * The contract's 1.96, and its 3% pair-gap badge threshold. The badge also
 * requires the lower 95% bound of High minus Low to clear the threshold, which
 * is why the mock combines the two half-widths rather than using the raw gap.
 */
const CI95_Z = 1.96;
const MOCK_TRAP_GAP_THRESHOLD = 0.03;

function mockRound3(value: number): number {
  return Math.round(value * 1000) / 1000;
}

function mockHalfWidth(winRate: number, n: number): number {
  return CI95_Z * Math.sqrt((winRate * (1 - winRate)) / n);
}

/** LOW/MID/HIGH win rates followed by the three sample sizes. */
type MockBandShape = readonly [number, number, number, number, number, number];

function mockStat(winRate: number, n: number): BandStat {
  return {
    win_rate: mockRound3(winRate),
    n,
    ci95: mockRound3(mockHalfWidth(winRate, n)),
  };
}

function mockProfile(shape: MockBandShape): GapProfile {
  const [low, mid, high, nLow, nMid, nHigh] = shape;
  // Monotonicity is decided on the unrounded proportions and intervals, the way
  // the serving layer decides it. Display rounding is for people.
  const monotonic =
    mid >= low - mockHalfWidth(mid, nMid) / 2 &&
    high >= mid - mockHalfWidth(high, nHigh) / 2;
  return {
    wr_low: mockStat(low, nLow),
    wr_mid: mockStat(mid, nMid),
    wr_high: mockStat(high, nHigh),
    gap: mockRound3(high - low),
    monotonic,
    n_min_band: Math.min(nLow, nMid, nHigh),
  };
}

interface MockCandidateSpec {
  championId: number;
  poolable: boolean | null;
  champion: MockBandShape;
  /** Present when the pair clears the floor and its profile is served. */
  matchup?: MockBandShape;
  /**
   * Counts for a pair that has games but does not clear the floor, so its
   * matchup is withheld. Absent means the pair has no games at all.
   */
  matchupSample?: MatchupSample;
}

function mockCandidate(spec: MockCandidateSpec): CounterCandidate {
  const champion = mockProfile(spec.champion);
  let matchup: MatchupProfile | null = null;
  let trapBadge = false;

  // A served pair's counts are its own bands; a withheld pair carries explicit
  // counts, or null when it has no games at all on this patch.
  const matchupSample: MatchupSample | null = spec.matchup
    ? { low: spec.matchup[3], mid: spec.matchup[4], high: spec.matchup[5] }
    : (spec.matchupSample ?? null);

  if (spec.matchup) {
    const pair = mockProfile(spec.matchup);
    const reliable =
      spec.matchup[3] >= MOCK_RELIABLE_MATCHUP_SAMPLE &&
      spec.matchup[4] >= MOCK_RELIABLE_MATCHUP_SAMPLE &&
      spec.matchup[5] >= MOCK_RELIABLE_MATCHUP_SAMPLE;
    matchup = { ...pair, reliable };
    // The serving rule: the lower 95% bound of High minus Low has to clear the
    // threshold, not just the point estimate. The bands are disjoint sets of
    // games, so the half-widths add in quadrature.
    const pairLow = spec.matchup[0];
    const pairHigh = spec.matchup[2];
    const gapLowerBound =
      pairHigh -
      pairLow -
      Math.hypot(
        mockHalfWidth(pairHigh, spec.matchup[5]),
        mockHalfWidth(pairLow, spec.matchup[3])
      );
    trapBadge =
      pairHigh - pairLow > MOCK_TRAP_GAP_THRESHOLD &&
      gapLowerBound > MOCK_TRAP_GAP_THRESHOLD &&
      pair.monotonic &&
      reliable;
  }

  return {
    champion_id: spec.championId,
    // A missing verdict is served from EUW without being called a finding.
    baseline_source: spec.poolable === true ? "MAJOR" : "EUW",
    region_sensitive: spec.poolable === false,
    champion,
    matchup,
    selected_matchup: null,
    matchup_sample: matchupSample,
    matchup_difficulty: null,
    trap_badge: trapBadge,
  };
}

/** The contract's ordering: pair data first, by pair Low win rate, then gap. */
function mockSortCandidates(
  candidates: readonly CounterCandidate[]
): CounterCandidate[] {
  return [...candidates].sort((a, b) => {
    if ((a.matchup === null) !== (b.matchup === null)) {
      return a.matchup === null ? 1 : -1;
    }
    if (a.matchup && b.matchup) {
      const byPairLow = b.matchup.wr_low.win_rate - a.matchup.wr_low.win_rate;
      if (byPairLow !== 0) return byPairLow;
    }
    const byGap = b.champion.gap - a.champion.gap;
    if (byGap !== 0) return byGap;
    return a.champion_id - b.champion_id;
  });
}

type ServedMockScenario = Exclude<MockCounterScenario, "empty">;

const MOCK_SCENARIO_CANDIDATES: Record<
  ServedMockScenario,
  readonly MockCandidateSpec[]
> = {
  // Every champion on the pooled MAJOR basis, every pair reliable, no badge.
  pooled: [
    {
      championId: 266,
      poolable: true,
      champion: [0.482, 0.512, 0.545, 24000, 21000, 19000],
      matchup: [0.494, 0.502, 0.514, 3100, 2700, 2400],
    },
    {
      championId: 103,
      poolable: true,
      champion: [0.505, 0.521, 0.538, 19000, 17000, 15000],
      matchup: [0.512, 0.508, 0.529, 2200, 2000, 1800],
    },
    {
      championId: 84,
      poolable: true,
      champion: [0.498, 0.509, 0.517, 15000, 13000, 11000],
      matchup: [0.503, 0.511, 0.519, 1800, 1500, 1200],
    },
    {
      // Residue 5 of `champion_id % 6`: reaches the three-build fixture, so a
      // three-way "win rates do not separate" state is one click from the
      // pooled counters screen (enemy champion 7).
      championId: 41,
      poolable: true,
      champion: [0.474, 0.501, 0.526, 11000, 10000, 8500],
      matchup: [0.479, 0.496, 0.514, 1500, 1350, 1150],
    },
    {
      // Residue 3: the below-floor pair, whose builds and boots are withheld.
      championId: 75,
      poolable: true,
      champion: [0.501, 0.512, 0.52, 12500, 11500, 9500],
      matchup: [0.5, 0.505, 0.512, 900, 850, 800],
    },
    {
      // Residue 4: never played on this patch.
      championId: 58,
      poolable: true,
      champion: [0.49, 0.501, 0.512, 10500, 9500, 8000],
      matchup: [0.488, 0.499, 0.508, 1400, 1250, 1100],
    },
  ],
  // Two champions EUW and KR measurably disagree about, plus one with no
  // verdict at all, which is served from EUW and must not be flagged.
  "region-sensitive": [
    {
      championId: 157,
      poolable: false,
      champion: [0.47, 0.505, 0.552, 17000, 15000, 13000],
      matchup: [0.48, 0.494, 0.509, 1500, 1300, 1100],
    },
    {
      championId: 64,
      poolable: false,
      champion: [0.455, 0.47, 0.49, 12000, 11000, 9000],
      matchup: [0.44, 0.452, 0.463, 1200, 1100, 1050],
    },
    {
      championId: 105,
      poolable: null,
      champion: [0.49, 0.498, 0.503, 9000, 8000, 7000],
      matchup: [0.487, 0.494, 0.5, 1100, 1050, 1050],
    },
  ],
  // Champion rows that cleared the floor while their pair data did not.
  "suppressed-pairs": [
    {
      championId: 39,
      poolable: true,
      champion: [0.512, 0.523, 0.531, 16000, 14000, 12000],
      // Withheld but part-way: the counts show exactly what is missing.
      matchupSample: { low: 142, mid: 98, high: 61 },
    },
    {
      championId: 122,
      poolable: true,
      champion: [0.469, 0.488, 0.507, 11000, 10000, 8500],
      // No `matchupSample`: this pair has no games at all on this patch.
    },
    {
      championId: 92,
      poolable: false,
      champion: [0.503, 0.497, 0.512, 13000, 12000, 10000],
      matchup: [0.498, 0.505, 0.519, 1400, 1200, 1100],
    },
  ],
  // Pair data exists but is thin: one row has a wide, smooth pair gap that must
  // still carry no badge, because the sample cannot support the claim.
  "unreliable-pairs": [
    {
      championId: 54,
      poolable: true,
      champion: [0.49, 0.52, 0.556, 21000, 19000, 17000],
      matchup: [0.47, 0.512, 0.55, 420, 380, 340],
    },
    {
      championId: 75,
      poolable: true,
      champion: [0.501, 0.512, 0.52, 12500, 11500, 9500],
      matchup: [0.5, 0.505, 0.512, 900, 850, 800],
    },
    {
      championId: 517,
      poolable: null,
      champion: [0.478, 0.484, 0.489, 8000, 7500, 6500],
      matchup: [0.478, 0.49, 0.505, 640, 610, 590],
    },
  ],
  // Two earned badges, one pair that moves the opposite way from its champion,
  // and one wide pair gap that the sample gate withholds a badge from.
  "trap-pairs": [
    {
      championId: 86,
      poolable: true,
      champion: [0.5, 0.535, 0.578, 26000, 23000, 20000],
      matchup: [0.472, 0.512, 0.556, 3400, 3000, 2600],
    },
    {
      championId: 41,
      poolable: true,
      champion: [0.478, 0.505, 0.541, 14000, 12000, 10000],
      matchup: [0.48, 0.51, 0.545, 2600, 2300, 2000],
    },
    {
      championId: 24,
      poolable: true,
      champion: [0.515, 0.502, 0.531, 13000, 12000, 10000],
      matchup: [0.52, 0.522, 0.499, 1500, 1350, 1200],
    },
    {
      championId: 23,
      poolable: true,
      champion: [0.496, 0.522, 0.553, 15000, 14000, 12000],
      matchup: [0.49, 0.521, 0.552, 980, 900, 850],
    },
  ],
  // One of every state on one screen.
  mixed: [
    {
      championId: 1,
      poolable: true,
      champion: [0.5, 0.512, 0.523, 14000, 13000, 11000],
      matchup: [0.497, 0.505, 0.512, 1200, 1100, 1050],
    },
    {
      championId: 2,
      poolable: false,
      champion: [0.463, 0.492, 0.524, 10000, 9000, 8000],
    },
    {
      championId: 3,
      poolable: null,
      champion: [0.508, 0.513, 0.519, 9000, 8500, 7500],
      matchup: [0.505, 0.515, 0.531, 760, 700, 640],
    },
    {
      championId: 4,
      poolable: true,
      champion: [0.484, 0.51, 0.538, 16000, 15000, 13000],
      matchup: [0.489, 0.508, 0.531, 2400, 2100, 1800],
    },
  ],
};

const MOCK_SCENARIO_AGREEMENT: Record<ServedMockScenario, CounterAgreement> = {
  pooled: {
    compared_champions: 18,
    poolable_champions: 15,
    pass_rate: 0.833,
  },
  "region-sensitive": {
    compared_champions: 14,
    poolable_champions: 9,
    pass_rate: 0.643,
  },
  "suppressed-pairs": {
    compared_champions: 22,
    poolable_champions: 20,
    pass_rate: 0.909,
  },
  "unreliable-pairs": {
    compared_champions: 18,
    poolable_champions: 15,
    pass_rate: 0.833,
  },
  "trap-pairs": {
    compared_champions: 19,
    poolable_champions: 16,
    pass_rate: 0.842,
  },
  mixed: {
    compared_champions: 20,
    poolable_champions: 17,
    pass_rate: 0.85,
  },
};

function mockScenarioFor(enemyChampionId: number): MockCounterScenario {
  const index =
    Math.abs(Math.trunc(enemyChampionId)) % MOCK_COUNTER_SCENARIO_ORDER.length;
  return MOCK_COUNTER_SCENARIO_ORDER[index];
}

function mockGetCounters(
  enemyChampionId: number,
  role: CounterRole,
  band: CounterBand
): CountersResponse {
  const scenario = mockScenarioFor(enemyChampionId);

  if (scenario === "empty") {
    return {
      patch: null,
      role,
      enemy_champion_id: enemyChampionId,
      viewer_band: band,
      agreement: {
        compared_champions: 0,
        poolable_champions: 0,
        pass_rate: null,
      },
      minimum_sample: MOCK_MINIMUM_SAMPLE,
      minimum_samples: { low: 150, mid: 75, high: 25 },
      reliable_matchup_sample: MOCK_RELIABLE_MATCHUP_SAMPLE,
      counters: [],
      suppressed_matchups: 0,
      refreshed_at: "2026-01-01T00:00:00Z",
    };
  }

  const counters = mockSortCandidates(
    MOCK_SCENARIO_CANDIDATES[scenario].map(mockCandidate)
  );

  return {
    patch: MOCK_COUNTER_PATCH,
    refreshed_at: "2026-01-01T00:00:00Z",
    role,
    enemy_champion_id: enemyChampionId,
    viewer_band: band,
    agreement: MOCK_SCENARIO_AGREEMENT[scenario],
    minimum_sample: MOCK_MINIMUM_SAMPLE,
    minimum_samples: { low: 150, mid: 75, high: 25 },
    reliable_matchup_sample: MOCK_RELIABLE_MATCHUP_SAMPLE,
    counters,
    suppressed_matchups: counters.filter(
      (candidate) => candidate.matchup === null
    ).length,
  };
}

// ---------------------------------------------------------------------------
// High-elo build fixtures (contract §4.1)
//
// `champion_id % 6` selects one of the six states the page has to render, so a
// single counters fixture whose candidates span the residues shows a normal
// two-build no-separation answer, a preferred build, a three-build answer, a
// pair with enough games but no build pattern, a below-floor pair, and a
// never-played pair. The build endpoint is High only; `minimum_sample` is High's
// 25-game floor.
// ---------------------------------------------------------------------------

const MOCK_BUILD_MINIMUM_SAMPLE = 25;

/** The six build states the UI has to render. */
type MockBuildScenario =
  | "separate"
  | "preferred"
  | "three-builds"
  | "no-pattern"
  | "below-floor"
  | "never-played";

/**
 * One state per remainder of `champion_id % 6`. The pooled counters fixture
 * (enemy champion 7) holds all six: 84 is `separate`, 103 is `preferred`, 41 is
 * `three-builds`, 266 is `no-pattern`, 75 is `below-floor`, and 58 has never
 * been recorded.
 */
function mockBuildScenarioFor(championId: number): MockBuildScenario {
  const residue = Math.abs(Math.trunc(championId)) % 6;
  if (residue === 0) return "separate";
  if (residue === 1) return "preferred";
  if (residue === 2) return "no-pattern";
  if (residue === 3) return "below-floor";
  if (residue === 4) return "never-played";
  return "three-builds";
}

/**
 * One build's measured timeline, ordered by `median_minute`. `share` is the
 * fraction of that build's games that bought the item and `games` is the count
 * behind it. Like the API, each build holds only its core items (at most
 * three) and one pair of boots, the things that fit in six slots.
 */
/**
 * The names the API ships beside the ids (contract 4.1). Held here too so the
 * offline mock labels its art the way the real response does -- a page that
 * reads "Item 6631" in dev and "Stridebreaker" in production hides exactly the
 * bugs this mock exists to catch.
 */
const MOCK_ITEM_NAMES: Record<string, string> = {
  "1001": "Boots",
  "1055": "Doran's Blade",
  "2003": "Health Potion",
  "2031": "Refillable Potion",
  "3006": "Berserker's Greaves",
  "3031": "Infinity Edge",
  "3047": "Plated Steelcaps",
  "3053": "Sterak's Gage",
  "3071": "Black Cleaver",
  "3072": "Bloodthirster",
  "3111": "Mercury's Treads",
  "3161": "Spear of Shojin",
  "3340": "Stealth Ward",
  "3742": "Dead Man's Plate",
  "6333": "Death's Dance",
  "6631": "Stridebreaker",
  "6672": "Kraken Slayer",
};

const MOCK_STRIDEBREAKER_BUILD_TIMELINE: MatchupBuildStep[] = [
  { item_id: 3047, kind: "boots", median_minute: 10.8, share: 0.692, games: 9 },
  { item_id: 6631, kind: "completed", median_minute: 11.6, share: 1, games: 13 },
  { item_id: 3161, kind: "completed", median_minute: 15.4, share: 0.615, games: 8 },
  { item_id: 3742, kind: "completed", median_minute: 20.8, share: 0.462, games: 6 },
];

const MOCK_CLEAVER_BUILD_TIMELINE: MatchupBuildStep[] = [
  { item_id: 3111, kind: "boots", median_minute: 10.2, share: 0.667, games: 8 },
  { item_id: 3071, kind: "completed", median_minute: 11.4, share: 1, games: 12 },
  { item_id: 3053, kind: "completed", median_minute: 15.9, share: 0.583, games: 7 },
  { item_id: 6333, kind: "completed", median_minute: 19.6, share: 0.417, games: 5 },
];

const MOCK_KRAKEN_BUILD_TIMELINE: MatchupBuildStep[] = [
  { item_id: 3006, kind: "boots", median_minute: 9.8, share: 0.625, games: 5 },
  { item_id: 6672, kind: "completed", median_minute: 12.3, share: 1, games: 8 },
  { item_id: 3031, kind: "completed", median_minute: 16.7, share: 0.625, games: 5 },
  { item_id: 3072, kind: "completed", median_minute: 21.4, share: 0.5, games: 4 },
];

/** Three boot choices, so the separate boots row reaches its three-option cap. */
const MOCK_BOOTS_THREE: MatchupBootOption[] = [
  { item_id: 3047, games: 11, wins: 6, win_rate: 0.545, ci95: 0.294 },
  { item_id: 3111, games: 8, wins: 4, win_rate: 0.5, ci95: 0.35 },
  { item_id: 3006, games: 5, wins: 2, win_rate: 0.4, ci95: 0.43 },
];

/**
 * A hand-written champion, one row per (role, band): current win rate and
 * sample, and the previous patch's, when the fixture wants a delta at all.
 * `null` for `previousWinRate` is the "no previous row" state, exercised for
 * one champion per role so the empty delta case is reachable offline.
 */
interface MockTierListChampion {
  championId: number;
  poolable: boolean | null;
  winRate: number;
  n: number;
  previousWinRate: number | null;
  previousN: number;
}

const MOCK_TIER_LIST: Record<CounterRole, Record<CounterBand, MockTierListChampion[]>> = {
  TOP: {
    HIGH: [
      { championId: 122, poolable: true, winRate: 0.548, n: 1840, previousWinRate: 0.512, previousN: 5210 },
      { championId: 86, poolable: true, winRate: 0.531, n: 2100, previousWinRate: 0.529, previousN: 5890 },
      { championId: 24, poolable: false, winRate: 0.517, n: 640, previousWinRate: 0.503, previousN: 1980 },
      { championId: 92, poolable: true, winRate: 0.505, n: 1500, previousWinRate: 0.512, previousN: 4100 },
      { championId: 875, poolable: true, winRate: 0.498, n: 980, previousWinRate: null, previousN: 0 },
      { championId: 54, poolable: true, winRate: 0.487, n: 2350, previousWinRate: 0.486, previousN: 6600 },
      { championId: 23, poolable: null, winRate: 0.469, n: 410, previousWinRate: 0.512, previousN: 1250 },
    ],
    MID: [
      { championId: 122, poolable: true, winRate: 0.532, n: 3600, previousWinRate: 0.519, previousN: 9200 },
      { championId: 86, poolable: true, winRate: 0.518, n: 4100, previousWinRate: 0.517, previousN: 9800 },
      { championId: 24, poolable: true, winRate: 0.509, n: 2200, previousWinRate: 0.501, previousN: 5400 },
      { championId: 92, poolable: true, winRate: 0.497, n: 3000, previousWinRate: 0.505, previousN: 7100 },
      { championId: 54, poolable: false, winRate: 0.489, n: 1600, previousWinRate: 0.492, previousN: 4300 },
      { championId: 23, poolable: true, winRate: 0.481, n: 1900, previousWinRate: 0.478, previousN: 4700 },
    ],
    LOW: [
      { championId: 86, poolable: true, winRate: 0.527, n: 8200, previousWinRate: 0.521, previousN: 21000 },
      { championId: 122, poolable: true, winRate: 0.515, n: 7600, previousWinRate: 0.508, previousN: 19500 },
      { championId: 24, poolable: true, winRate: 0.503, n: 4900, previousWinRate: 0.499, previousN: 12800 },
      { championId: 92, poolable: true, winRate: 0.494, n: 6100, previousWinRate: 0.496, previousN: 15200 },
      { championId: 54, poolable: true, winRate: 0.482, n: 5300, previousWinRate: 0.481, previousN: 13400 },
      { championId: 23, poolable: false, winRate: 0.471, n: 3200, previousWinRate: 0.505, previousN: 8600 },
    ],
  },
  MIDDLE: {
    HIGH: [
      { championId: 134, poolable: true, winRate: 0.537, n: 1760, previousWinRate: 0.516, previousN: 5210 },
      { championId: 112, poolable: true, winRate: 0.523, n: 2340, previousWinRate: 0.521, previousN: 6600 },
      { championId: 61, poolable: true, winRate: 0.512, n: 1420, previousWinRate: 0.529, previousN: 3900 },
      { championId: 238, poolable: false, winRate: 0.501, n: 820, previousWinRate: 0.494, previousN: 2100 },
      { championId: 103, poolable: true, winRate: 0.493, n: 1250, previousWinRate: null, previousN: 0 },
      { championId: 55, poolable: true, winRate: 0.478, n: 1980, previousWinRate: 0.481, previousN: 5300 },
    ],
    MID: [
      { championId: 134, poolable: true, winRate: 0.524, n: 3900, previousWinRate: 0.512, previousN: 9700 },
      { championId: 112, poolable: true, winRate: 0.516, n: 4400, previousWinRate: 0.514, previousN: 10600 },
      { championId: 61, poolable: true, winRate: 0.505, n: 2700, previousWinRate: 0.518, previousN: 6900 },
      { championId: 238, poolable: true, winRate: 0.496, n: 3300, previousWinRate: 0.492, previousN: 8100 },
      { championId: 55, poolable: false, winRate: 0.484, n: 2000, previousWinRate: 0.487, previousN: 5400 },
    ],
    LOW: [
      { championId: 112, poolable: true, winRate: 0.519, n: 9100, previousWinRate: 0.514, previousN: 22800 },
      { championId: 134, poolable: true, winRate: 0.511, n: 8300, previousWinRate: 0.503, previousN: 20500 },
      { championId: 61, poolable: true, winRate: 0.5, n: 6200, previousWinRate: 0.511, previousN: 15900 },
      { championId: 238, poolable: true, winRate: 0.492, n: 5400, previousWinRate: 0.489, previousN: 13700 },
      { championId: 55, poolable: true, winRate: 0.479, n: 4600, previousWinRate: 0.482, previousN: 11800 },
    ],
  },
};

/** Build the offline "All ranks" fixture with the same arithmetic as Postgres:
 * sum integer wins and games across bands, then divide exactly once. */
function mockAllRanksRoster(role: CounterRole): MockTierListChampion[] {
  const totals = new Map<
    number,
    {
      championId: number;
      sawPoolable: boolean;
      sawUnpoolable: boolean;
      n: number;
      wins: number;
      previousN: number;
      previousWins: number;
      bands: number;
    }
  >();

  for (const band of ["LOW", "MID", "HIGH"] as const) {
    for (const row of MOCK_TIER_LIST[role][band]) {
      const total = totals.get(row.championId) ?? {
        championId: row.championId,
        sawPoolable: false,
        sawUnpoolable: false,
        n: 0,
        wins: 0,
        previousN: 0,
        previousWins: 0,
        bands: 0,
      };
      total.bands += 1;
      total.sawPoolable ||= row.poolable === true;
      total.sawUnpoolable ||= row.poolable === false;
      total.n += row.n;
      total.wins += Math.round(row.winRate * row.n);
      if (row.previousWinRate !== null) {
        total.previousN += row.previousN;
        total.previousWins += Math.round(row.previousWinRate * row.previousN);
      }
      totals.set(row.championId, total);
    }
  }

  return Array.from(totals.values()).filter((total) => total.bands === 3).map((total) => ({
    championId: total.championId,
    poolable: total.sawUnpoolable
      ? false
      : total.sawPoolable
        ? true
        : null,
    winRate: total.wins / total.n,
    n: total.n,
    previousWinRate:
      total.previousN === 0 ? null : total.previousWins / total.previousN,
    previousN: total.previousN,
  }));
}

function mockTierListStat(
  region: TierListRegion,
  poolable: boolean | null,
  winRate: number,
  n: number
): TierListStat {
  return {
    source: region !== "ALL" ? region : poolable === true ? "MAJOR" : "EUW",
    region_sensitive: region === "ALL" && poolable === false,
    n,
    wins: Math.round(winRate * n),
    win_rate: winRate,
    ci95: Math.round(1.96 * Math.sqrt((winRate * (1 - winRate)) / n) * 1000) / 1000,
  };
}

function mockGetTierList(
  role: TierListRole,
  band: TierListBand,
  region: TierListRegion
): TierListResponse {
  // Mock mode has no jungle roster of its own; the top list stands in for it.
  const laneRole: CounterRole = role === "JUNGLE" ? "TOP" : role;
  const roster =
    band === "ALL" ? mockAllRanksRoster(laneRole) : MOCK_TIER_LIST[laneRole][band];
  const champions: TierListEntry[] = roster
    .map((row) => {
      const current = mockTierListStat(region, row.poolable, row.winRate, row.n);
      const previous =
        row.previousWinRate === null
          ? null
          : mockTierListStat(region, row.poolable, row.previousWinRate, row.previousN);
      return {
        champion_id: row.championId,
        ...current,
        previous,
        delta:
          previous === null
            ? null
            : Math.round((current.win_rate - previous.win_rate) * 1000) / 1000,
        delta_significant:
          previous === null
            ? null
            : Math.abs(current.win_rate - previous.win_rate) >
              1.96 *
                Math.sqrt(
                  (current.win_rate * (1 - current.win_rate)) / current.n +
                    (previous.win_rate * (1 - previous.win_rate)) / previous.n
                ),
      };
    })
    .sort((a, b) => b.win_rate - a.win_rate || a.champion_id - b.champion_id);

  return {
    patch: MOCK_COUNTER_PATCH,
    previous_patch: "16.16",
    role,
    band,
    region,
    minimum_sample: MOCK_MINIMUM_SAMPLE,
    refreshed_at: "2026-01-01T00:00:00Z",
    champions,
  };
}

/** Two rune pages, reused across the mock's builds so the offline fixture
 * exercises "each build has its own page" the same way the live pair mock
 * exercises "each build has its own timeline". */
const MOCK_CONQUEROR_RUNES: ChampionBuildRunes = {
  keystone_id: 8010,
  primary_style: 8000,
  sub_style: 8100,
  rune_ids: [8010, 9111, 9104, 8299, 8410, 8242],
  games: 9,
  share: 0.75,
};

const MOCK_ELECTROCUTE_RUNES: ChampionBuildRunes = {
  keystone_id: 8112,
  primary_style: 8100,
  sub_style: 8200,
  rune_ids: [8112, 8126, 8139, 8106, 8234, 8236],
  games: 6,
  share: 0.5,
};

const MOCK_RUNE_NAMES: Record<string, string> = {
  "8010": "Conqueror",
  "8000": "Precision",
  "8100": "Domination",
  "8112": "Electrocute",
  "8200": "Sorcery",
  "9111": "Triumph",
  "9104": "Legend: Alacrity",
  "8299": "Last Stand",
  "8410": "Approach Velocity",
  "8242": "Unflinching",
  "8126": "Cheap Shot",
  "8139": "Treasure Hunter",
  "8106": "Ultimate Hunter",
  "8234": "Font of Life",
  "8236": "Bone Plating",
};

function mockGetChampionBuilds(
  role: CounterRole,
  championId: number
): ChampionBuildsResponse {
  return {
    patch: MOCK_COUNTER_PATCH,
    role,
    champion_id: championId,
    band: "HIGH",
    champion_games: 35,
    games_with_items: 31,
    minimum_sample: MOCK_MINIMUM_SAMPLE,
    builds_differ_significantly: false,
    builds: [
      {
        core: [6631, 3161, 3742],
        games: 13,
        wins: 7,
        win_rate: 0.538,
        ci95: 0.271,
        share: 0.419,
        preferred: false,
        timeline: MOCK_STRIDEBREAKER_BUILD_TIMELINE,
        runes: MOCK_CONQUEROR_RUNES,
      },
      {
        core: [3071, 3053, 6333],
        games: 12,
        wins: 6,
        win_rate: 0.5,
        ci95: 0.283,
        share: 0.387,
        preferred: false,
        timeline: MOCK_CLEAVER_BUILD_TIMELINE,
        runes: MOCK_ELECTROCUTE_RUNES,
      },
    ],
    boots: MOCK_BOOTS_THREE.slice(0, 2),
    names: MOCK_ITEM_NAMES,
    rune_names: MOCK_RUNE_NAMES,
    refreshed_at: "2026-01-01T00:00:00Z",
  };
}

function mockGetProvisionalMatchup(
  enemyChampionId: number,
  role: CounterRole,
  championId: number
): ProvisionalMatchupResponse {
  const games = 34 + (Math.abs(championId) % 19);
  const lowGames = Math.max(1, Math.round(games * 0.55));
  const lowWins = Math.round(lowGames * 0.53);
  const highGames = Math.max(1, games - lowGames);
  const highWins = Math.round(highGames * 0.58);
  const makeBand = (bandGames: number, bandWins: number, floor: number): ProvisionalPairBand => ({
    games: bandGames,
    wins: bandWins,
    win_rate: bandGames === 0 ? null : mockRound3(bandWins / bandGames),
    floor,
  });
  return {
    patch: MOCK_COUNTER_PATCH,
    role,
    champion_id: championId,
    enemy_champion_id: enemyChampionId,
    available: true,
    bands: {
      low: makeBand(lowGames, lowWins, 150),
      mid: makeBand(0, 0, 75),
      high: makeBand(highGames, highWins, 25),
    },
    gap: mockRound3(highWins / highGames - lowWins / lowGames),
  };
}

function mockGetLevelDuels(
  enemyChampionId: number,
  role: CounterRole,
  championId: number
): LevelDuelsResponse {
  const split: Array<[number, number]> = [[9, 13], [14, 10], [22, 9], [18, 11], [8, 6], [16, 21], [12, 17], [5, 9]];
  return {
    patch: "16.19",
    patches: ["16.17", "16.18", "16.19"],
    role,
    champion_id: championId,
    enemy_champion_id: enemyChampionId,
    games: 1840,
    minimum_fights: 20,
    levels: split.map(([wins, losses], index) => ({
      level: index + 1,
      wins,
      losses,
      fights: wins + losses,
      enough: wins + losses >= 20,
    })),
  };
}

function mockGetMatchupItems(
  enemyChampionId: number,
  role: CounterRole,
  championId: number
): MatchupItemsResponse {
  const scenario = mockBuildScenarioFor(championId);
  const base = {
    patch: MOCK_COUNTER_PATCH,
    refreshed_at: "2026-01-01T00:00:00Z",
    role,
    champion_id: championId,
    enemy_champion_id: enemyChampionId,
    band: "HIGH" as const,
    minimum_sample: MOCK_BUILD_MINIMUM_SAMPLE,
    names: MOCK_ITEM_NAMES,
  };

  if (scenario === "never-played") {
    return {
      ...base,
      pair_games: 0,
      games_with_items: 0,
      builds_differ_significantly: false,
      builds: [],
      boots: [],
    };
  }

  if (scenario === "below-floor") {
    return {
      ...base,
      pair_games: 20,
      games_with_items: MOCK_BUILD_MINIMUM_SAMPLE - 7,
      builds_differ_significantly: false,
      builds: [],
      boots: [],
    };
  }

  if (scenario === "no-pattern") {
    return {
      ...base,
      pair_games: 33,
      games_with_items: 30,
      builds_differ_significantly: false,
      builds: [],
      boots: MOCK_BOOTS_THREE,
    };
  }

  if (scenario === "preferred") {
    return {
      ...base,
      pair_games: 35,
      games_with_items: 31,
      builds_differ_significantly: true,
      builds: [
        {
          core: [6631, 3161, 3742],
          games: 14,
          wins: 9,
          win_rate: 0.643,
          ci95: 0.251,
          share: 0.452,
          preferred: true,
          timeline: MOCK_STRIDEBREAKER_BUILD_TIMELINE,
        },
        {
          core: [3071, 3053, 6333],
          games: 12,
          wins: 4,
          win_rate: 0.333,
          ci95: 0.267,
          share: 0.387,
          preferred: false,
          timeline: MOCK_CLEAVER_BUILD_TIMELINE,
        },
      ],
      boots: MOCK_BOOTS_THREE.slice(0, 2),
    };
  }

  if (scenario === "three-builds") {
    return {
      ...base,
      pair_games: 36,
      games_with_items: 31,
      builds_differ_significantly: false,
      builds: [
        {
          core: [6631, 3161, 3742],
          games: 10,
          wins: 5,
          win_rate: 0.5,
          ci95: 0.31,
          share: 0.323,
          preferred: false,
          timeline: MOCK_STRIDEBREAKER_BUILD_TIMELINE,
        },
        {
          core: [3071, 3053, 6333],
          games: 9,
          wins: 5,
          win_rate: 0.556,
          ci95: 0.327,
          share: 0.29,
          preferred: false,
          timeline: MOCK_CLEAVER_BUILD_TIMELINE,
        },
        {
          core: [6672, 3031, 3072],
          games: 8,
          wins: 3,
          win_rate: 0.375,
          ci95: 0.339,
          share: 0.258,
          preferred: false,
          timeline: MOCK_KRAKEN_BUILD_TIMELINE,
        },
      ],
      boots: MOCK_BOOTS_THREE,
    };
  }

  // "separate": the normal case — the top two builds' win rates do not
  // separate, so neither is preferred and both are shown.
  return {
    ...base,
    pair_games: 35,
    games_with_items: 31,
    builds_differ_significantly: false,
    builds: [
      {
        core: [6631, 3161, 3742],
        games: 13,
        wins: 7,
        win_rate: 0.538,
        ci95: 0.271,
        share: 0.419,
        preferred: false,
        timeline: MOCK_STRIDEBREAKER_BUILD_TIMELINE,
      },
      {
        core: [3071, 3053, 6333],
        games: 12,
        wins: 6,
        win_rate: 0.5,
        ci95: 0.283,
        share: 0.387,
        preferred: false,
        timeline: MOCK_CLEAVER_BUILD_TIMELINE,
      },
    ],
    boots: MOCK_BOOTS_THREE,
  };
}
