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

export interface PlayerHistory {
  puuid: string;
  route: string;
  generated_at: string;
  game_count: number;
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

export interface CounterCandidate {
  champion_id: number;
  baseline_source: BaselineSource;
  /** True only for an explicit non-poolable verdict. A fallback is not a finding. */
  region_sensitive: boolean;
  champion: GapProfile;
  /** null means pair data was suppressed, not that the champion is weak. */
  matchup: MatchupProfile | null;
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
 * One step on the measured high-elo purchase timeline (contract §4.1). Timing
 * is the FIRST purchase of that item within a game, in decimal minutes from
 * game start; `games` counts games that bought the item at all.
 *
 * `recipe` lists the component ids a completed/boots item is built from, so a
 * cell can show its parts. It is `[]` for every other kind.
 */
export interface MatchupItemStep {
  item_id: number;
  kind: MatchupItemKind;
  recipe: number[];
  games: number;
  pick_rate: number;
  median_minute: number;
  p25_minute: number;
  p75_minute: number;
}

/**
 * The rank tier of the player whose real game the build came from (contract
 * §4.1). `null` means "Master+ and no finer": about half of High lane rows
 * belong to players the crawler never seeded, and that is an honest label
 * rather than a reason to hide the build.
 */
export type MatchupBuildTier = "CHALLENGER" | "GRANDMASTER" | "MASTER" | null;

/**
 * One purchase inside the single real game's build path (contract §4.1).
 * `minute` is decimal minutes from game start, and `recipe` lists the component
 * ids a `completed`/`boots` item is built from (`[]` for every other kind).
 */
export interface MatchupBuildPurchase {
  item_id: number;
  minute: number;
  kind: MatchupItemKind;
  recipe: number[];
}

/**
 * One real game's purchase order — the primary answer of contract §4.1. It is
 * an instance, not an average, so it carries no win rate; it also carries no
 * puuid or summoner name, by construction. `purchases` is in the order they
 * happened.
 */
export interface MatchupBuild {
  tier: MatchupBuildTier;
  /** Riot platform code, e.g. `"euw1"`. */
  platform: string;
  win: boolean;
  game_duration_s: number;
  purchases: MatchupBuildPurchase[];
}

/**
 * The high-elo item purchase timeline for one pair (contract §4.1). High is the
 * only band served here, deliberately: it is the single-patch, two-region band,
 * so the numbers describe one patch's meta rather than a cross-patch average.
 * `build` is one real game's order; `steps` is the aggregate, demoted to
 * context.
 */
export interface MatchupItemsResponse {
  patch: string;
  refreshed_at: string | null;
  role: CounterRole;
  champion_id: number;
  enemy_champion_id: number;
  /** Contract §4.1: always `"HIGH"`. Low and Mid build paths are not served. */
  band: "HIGH";
  pair_games: number;
  minimum_sample: number;
  steps: MatchupItemStep[];
  /** One real game for this pair, or `null` when none has been recorded. */
  build: MatchupBuild | null;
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

/** GET /api/v1/players/{puuid}/history?tz_offset_minutes=… */
export async function getHistory(
  puuid: string,
  tzOffsetMinutes: number
): Promise<PlayerHistory> {
  if (IS_MOCK) return mockGetHistory(puuid);
  return request<PlayerHistory>(
    `/players/${encodeURIComponent(puuid)}/history?tz_offset_minutes=${encodeURIComponent(
      String(tzOffsetMinutes)
    )}`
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

function mockGetHistory(puuid: string): PlayerHistory {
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
      no_ranked_games: true,
      other_queue_games: job.otherQueueGames,
      tilt_curve: [],
      by_champion: [],
      by_role: [],
      by_hour: [],
    };
  }

  return {
    puuid,
    route: "europe",
    generated_at: new Date().toISOString(),
    game_count: 150,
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
    ],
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
      // Residue 1 of `champion_id % 4`: reaches the diverged timeline fixture,
      // so the "no common completed path" state is one click from the pooled
      // counters screen (enemy champion 7).
      championId: 41,
      poolable: true,
      champion: [0.474, 0.501, 0.526, 11000, 10000, 8500],
      matchup: [0.479, 0.496, 0.514, 1500, 1350, 1150],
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
// High-elo item timeline fixtures (contract §4.1)
//
// `champion_id % 4` selects one of the four states, so a single counters
// fixture whose candidates span the residues shows the primary answer (one real
// Grandmaster build), a `tier: null` build, a below-floor pair whose build is
// served while `steps` stays empty, and a never-played pair whose `build` is
// null. The timeline is High only; `minimum_sample` is High's 25-game floor.
// ---------------------------------------------------------------------------

const MOCK_ITEM_MINIMUM_SAMPLE = 25;

/** The four timeline states the UI has to render. */
type MockTimelineScenario =
  | "healthy"
  | "diverged"
  | "below-floor"
  | "never-played";

/**
 * One state per remainder of `champion_id % 4`. The pooled counters fixture
 * (enemy champion 7) holds all four at once: 84 is healthy, 41 is diverged,
 * 103 is below the floor, and 266 has never been recorded.
 */
function mockTimelineScenarioFor(championId: number): MockTimelineScenario {
  const residue = Math.abs(Math.trunc(championId)) % 4;
  if (residue === 0) return "healthy";
  if (residue === 1) return "diverged";
  if (residue === 2) return "never-played";
  return "below-floor";
}

/**
 * A full Darius-style build: nine `completed`/`boots` steps plus the components,
 * potions and wards a real game also buys. Ordered by `median_minute` the way
 * the API sends it. Youmuu's Ghostblade (11.1) and Stridebreaker (11.6) share a
 * whole minute on purpose, so the grouping rule is visible offline and the
 * demoted steps carry their `kind` so the page can move them behind the
 * disclosure. Medians deliberately include low pick rates (31%, 17%) because
 * builds diverge; those are honest and must stay visible.
 */
const MOCK_HEALTHY_TIMELINE_STEPS: readonly MatchupItemStep[] = [
  { item_id: 3340, kind: "trinket", recipe: [], games: 30, pick_rate: 0.625, median_minute: 0.2, p25_minute: 0.1, p75_minute: 0.4 },
  { item_id: 2003, kind: "consumable", recipe: [], games: 44, pick_rate: 0.917, median_minute: 0.5, p25_minute: 0.3, p75_minute: 1.1 },
  { item_id: 1055, kind: "completed", recipe: [], games: 46, pick_rate: 0.958, median_minute: 0.9, p25_minute: 0.7, p75_minute: 1.4 },
  { item_id: 1036, kind: "component", recipe: [], games: 35, pick_rate: 0.729, median_minute: 1.2, p25_minute: 0.9, p75_minute: 1.8 },
  { item_id: 1028, kind: "component", recipe: [], games: 30, pick_rate: 0.625, median_minute: 1.6, p25_minute: 1.2, p75_minute: 2.4 },
  { item_id: 2031, kind: "consumable", recipe: [], games: 28, pick_rate: 0.583, median_minute: 1.8, p25_minute: 1.3, p75_minute: 2.7 },
  { item_id: 2055, kind: "consumable", recipe: [], games: 20, pick_rate: 0.417, median_minute: 3.4, p25_minute: 2.1, p75_minute: 5.2 },
  { item_id: 1001, kind: "boots", recipe: [], games: 40, pick_rate: 0.833, median_minute: 4.2, p25_minute: 3.4, p75_minute: 5.6 },
  { item_id: 3134, kind: "component", recipe: [], games: 26, pick_rate: 0.542, median_minute: 6.3, p25_minute: 5.1, p75_minute: 7.9 },
  { item_id: 3047, kind: "boots", recipe: [1001, 1029], games: 33, pick_rate: 0.688, median_minute: 10.8, p25_minute: 9.2, p75_minute: 12.6 },
  { item_id: 3142, kind: "completed", recipe: [3134, 6690, 1036], games: 22, pick_rate: 0.458, median_minute: 11.1, p25_minute: 9.8, p75_minute: 12.9 },
  { item_id: 6631, kind: "completed", recipe: [3077, 3044, 1042], games: 25, pick_rate: 0.521, median_minute: 11.6, p25_minute: 10.2, p75_minute: 13.4 },
  { item_id: 3161, kind: "completed", recipe: [1037, 2021, 1028], games: 20, pick_rate: 0.417, median_minute: 15.4, p25_minute: 13.7, p75_minute: 17.6 },
  { item_id: 3071, kind: "completed", recipe: [3044, 3067, 1037], games: 15, pick_rate: 0.313, median_minute: 17.2, p25_minute: 15.1, p75_minute: 19.8 },
  { item_id: 3742, kind: "completed", recipe: [3066, 1028, 1031], games: 12, pick_rate: 0.25, median_minute: 20.8, p25_minute: 18.3, p75_minute: 23.4 },
  { item_id: 3053, kind: "completed", recipe: [1037, 2021, 1028], games: 9, pick_rate: 0.188, median_minute: 22.2, p25_minute: 19.9, p75_minute: 25.1 },
];

/**
 * The "no common completed path" answer: the pair clears High's floor and the
 * purchase gate lets steps through, but only components, potions and wards
 * survive the API's thresholds. The page must say the build diverged and still
 * offer these demoted steps, never an empty strip with no explanation.
 */
const MOCK_DIVERGED_TIMELINE_STEPS: readonly MatchupItemStep[] = [
  { item_id: 2003, kind: "consumable", recipe: [], games: 34, pick_rate: 0.85, median_minute: 0.6, p25_minute: 0.4, p75_minute: 1.2 },
  { item_id: 1036, kind: "component", recipe: [], games: 31, pick_rate: 0.775, median_minute: 1.3, p25_minute: 1.1, p75_minute: 1.9 },
  { item_id: 1028, kind: "component", recipe: [], games: 24, pick_rate: 0.6, median_minute: 3.1, p25_minute: 2.2, p75_minute: 4.6 },
  { item_id: 2031, kind: "consumable", recipe: [], games: 18, pick_rate: 0.45, median_minute: 4.4, p25_minute: 3.1, p75_minute: 6.2 },
  { item_id: 2055, kind: "consumable", recipe: [], games: 14, pick_rate: 0.35, median_minute: 7.2, p25_minute: 5.4, p75_minute: 9.8 },
  { item_id: 3340, kind: "trinket", recipe: [], games: 11, pick_rate: 0.275, median_minute: 12.6, p25_minute: 9.7, p75_minute: 16.3 },
];

/**
 * The healthy primary answer: one real Grandmaster game, purchases in the order
 * they happened. Components and consumables are interleaved with the completed
 * items on purpose — a recall can buy several things, so whole minutes carry
 * more than one icon, and the strip must render that order rather than a blended
 * path. The game buys a piece of Youmuu's (3134) and then a piece of
 * Stridebreaker (3077), which is exactly the divergence from the guide core the
 * aggregate used to smear together.
 */
const MOCK_GRANDMASTER_BUILD: MatchupBuild = {
  tier: "GRANDMASTER",
  platform: "euw1",
  win: true,
  game_duration_s: 1834,
  purchases: [
    { item_id: 3340, minute: 0.1, kind: "trinket", recipe: [] },
    { item_id: 2003, minute: 0.4, kind: "consumable", recipe: [] },
    { item_id: 1036, minute: 1.2, kind: "component", recipe: [] },
    { item_id: 3134, minute: 3.3, kind: "component", recipe: [] },
    { item_id: 1001, minute: 4.2, kind: "boots", recipe: [] },
    { item_id: 3142, minute: 6.1, kind: "completed", recipe: [3134, 6690, 1036] },
    { item_id: 3077, minute: 7.1, kind: "component", recipe: [] },
    { item_id: 2003, minute: 7.4, kind: "consumable", recipe: [] },
    { item_id: 3044, minute: 9.0, kind: "component", recipe: [] },
    { item_id: 1028, minute: 9.3, kind: "component", recipe: [] },
    { item_id: 3047, minute: 10.8, kind: "boots", recipe: [1001, 1029] },
    { item_id: 6631, minute: 11.6, kind: "completed", recipe: [3077, 3044, 1042] },
    { item_id: 1037, minute: 13.1, kind: "component", recipe: [] },
    { item_id: 2021, minute: 13.7, kind: "component", recipe: [] },
    { item_id: 2031, minute: 14.4, kind: "consumable", recipe: [] },
    { item_id: 3161, minute: 15.4, kind: "completed", recipe: [1037, 2021, 1028] },
    { item_id: 3071, minute: 17.2, kind: "completed", recipe: [3044, 3067, 1037] },
    { item_id: 3742, minute: 20.8, kind: "completed", recipe: [3066, 1028, 1031] },
    { item_id: 3053, minute: 22.2, kind: "completed", recipe: [1037, 2021, 1028] },
  ],
};

/**
 * A build whose player the crawler never seeded: `tier` is `null`, so the page
 * says "Master+ (rank not recorded)" rather than guessing a tier. Its steps
 * only reach components and consumables, so the aggregate has no completed path
 * while the real game still reads as a sequence.
 */
const MOCK_UNRANKED_BUILD: MatchupBuild = {
  tier: null,
  platform: "kr",
  win: false,
  game_duration_s: 1578,
  purchases: [
    { item_id: 3340, minute: 0.2, kind: "trinket", recipe: [] },
    { item_id: 2003, minute: 0.6, kind: "consumable", recipe: [] },
    { item_id: 1036, minute: 1.5, kind: "component", recipe: [] },
    { item_id: 1028, minute: 3.2, kind: "component", recipe: [] },
    { item_id: 1001, minute: 4.6, kind: "boots", recipe: [] },
    { item_id: 2031, minute: 5.1, kind: "consumable", recipe: [] },
    { item_id: 1037, minute: 7.3, kind: "component", recipe: [] },
    { item_id: 3077, minute: 8.9, kind: "component", recipe: [] },
    { item_id: 2055, minute: 11.4, kind: "consumable", recipe: [] },
    { item_id: 2021, minute: 13.2, kind: "component", recipe: [] },
    { item_id: 3044, minute: 16.1, kind: "component", recipe: [] },
    { item_id: 3067, minute: 19.5, kind: "component", recipe: [] },
    { item_id: 3340, minute: 24.8, kind: "trinket", recipe: [] },
  ],
};

/**
 * The below-floor case: High has too few games for the aggregate, so `steps` is
 * empty and the page must not draw a rate — but one real game is an instance,
 * so its build is still served and shown.
 */
const MOCK_BELOW_FLOOR_BUILD: MatchupBuild = {
  tier: "MASTER",
  platform: "na1",
  win: true,
  game_duration_s: 1211,
  purchases: [
    { item_id: 3340, minute: 0.1, kind: "trinket", recipe: [] },
    { item_id: 2003, minute: 0.4, kind: "consumable", recipe: [] },
    { item_id: 1036, minute: 1.3, kind: "component", recipe: [] },
    { item_id: 1001, minute: 4.4, kind: "boots", recipe: [] },
    { item_id: 3134, minute: 6.0, kind: "component", recipe: [] },
    { item_id: 3142, minute: 6.4, kind: "completed", recipe: [3134, 6690, 1036] },
    { item_id: 3077, minute: 9.8, kind: "component", recipe: [] },
    { item_id: 6631, minute: 12.1, kind: "completed", recipe: [3077, 3044, 1042] },
  ],
};

function mockGetMatchupItems(
  enemyChampionId: number,
  role: CounterRole,
  championId: number
): MatchupItemsResponse {
  const scenario = mockTimelineScenarioFor(championId);
  const base = {
    patch: MOCK_COUNTER_PATCH,
    refreshed_at: "2026-01-01T00:00:00Z",
    role,
    champion_id: championId,
    enemy_champion_id: enemyChampionId,
    band: "HIGH" as const,
    minimum_sample: MOCK_ITEM_MINIMUM_SAMPLE,
  };

  if (scenario === "never-played") {
    return { ...base, pair_games: 0, steps: [], build: null };
  }
  if (scenario === "below-floor") {
    return {
      ...base,
      pair_games: MOCK_ITEM_MINIMUM_SAMPLE - 7,
      steps: [],
      build: MOCK_BELOW_FLOOR_BUILD,
    };
  }
  if (scenario === "diverged") {
    return {
      ...base,
      pair_games: 40,
      steps: [...MOCK_DIVERGED_TIMELINE_STEPS],
      build: MOCK_UNRANKED_BUILD,
    };
  }
  return {
    ...base,
    pair_games: 48,
    steps: [...MOCK_HEALTHY_TIMELINE_STEPS],
    build: MOCK_GRANDMASTER_BUILD,
  };
}
