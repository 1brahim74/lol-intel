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

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${API_PREFIX}${path}`, {
      headers: { "Content-Type": "application/json" },
      cache: "no-store",
      signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
      ...init,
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
