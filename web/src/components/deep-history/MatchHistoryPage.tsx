"use client";

import { useEffect, useRef, useState } from "react";

import { SiteNav } from "@/components/SiteNav";
import { ErrorNotice } from "@/components/deep-history/ErrorNotice";
import { HistoryView } from "@/components/deep-history/HistoryView";
import { JobProgress } from "@/components/deep-history/JobProgress";
import { LookupForm } from "@/components/deep-history/LookupForm";
import { NoRankedGames } from "@/components/deep-history/NoRankedGames";
import {
  Card,
  CardContent,
  CardHeader,
} from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import {
  ApiError,
  LookupStalledError,
  NetworkError,
  getHistory,
  getJob,
  startLookup,
  type JobStatusResponse,
  type PlayerHistory,
} from "@/lib/api";
import {
  fetchChampionNames,
  type ChampionNameMap,
} from "@/lib/champions";
import type { GameModeFilter } from "@/lib/gameModes";
import { RIOT_ID_REASON_MESSAGE, playerPath, validateRiotId } from "@/lib/riotId";

const POLL_INTERVAL_MS = 1500;
const FAST_POLL_INTERVAL_MS = 400;
const FAST_POLLS = 6;
const REMEMBERED_RIOT_ID_KEY = "laninglab-remembered-riot-id-v1";

/**
 * Give up when a job's `status` and `completed` have not changed for this long.
 * Not an absolute cap: a legitimate full-history lookup can run for ~20 min at
 * Riot's rate limit without ever stalling.
 */
export const STALL_TIMEOUT_MS = 180_000;

/** Consecutive transient poll failures tolerated before surfacing the error. */
export const MAX_CONSECUTIVE_POLL_FAILURES = 3;

type Phase = "idle" | "starting" | "polling" | "loading" | "done" | "error";

function sleep(ms: number) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function LookupSkeleton() {
  return (
    <Card>
      <CardHeader>
        <Skeleton className="h-5 w-44" />
      </CardHeader>
      <CardContent className="space-y-3">
        <Skeleton className="h-2 w-full" />
        <Skeleton className="h-4 w-28" />
      </CardContent>
    </Card>
  );
}

/**
 * Same outline as the finished history (header panel, side column, match
 * list), so the results replace it in place instead of pushing the page around.
 */
function ResultsPlaceholder() {
  return (
    <div className="space-y-5" aria-hidden="true">
      <Skeleton className="h-40 w-full rounded-xl" />
      <div className="grid gap-5 lg:grid-cols-[minmax(0,23rem)_minmax(0,1fr)] lg:items-start">
        <div className="order-2 space-y-5 lg:order-1">
          <Skeleton className="h-44 w-full rounded-xl" />
          <Skeleton className="h-72 w-full rounded-xl" />
        </div>
        <div className="order-1 space-y-3 lg:order-2">
          <Skeleton className="h-11 w-full rounded-xl" />
          {Array.from({ length: 6 }, (_, index) => (
            <Skeleton key={index} className="h-24 w-full rounded-md" />
          ))}
        </div>
      </div>
    </div>
  );
}

/**
 * The match-history lookup. On a player link ("/player/Name-TAG") it starts
 * with that Riot ID and looks it up straight away; every lookup puts its
 * player link in the address bar so it can be copied and shared.
 */
export function MatchHistoryPage({
  initialRiotId,
  children,
}: {
  initialRiotId?: string;
  /** Shown under the search box until a lookup starts (the home page's guide content). */
  children?: React.ReactNode;
}) {
  const [riotId, setRiotId] = useState(initialRiotId ?? "");
  const [validationMessage, setValidationMessage] = useState<string | null>(
    null
  );
  const [phase, setPhase] = useState<Phase>("idle");
  const [job, setJob] = useState<JobStatusResponse | null>(null);
  const [history, setHistory] = useState<PlayerHistory | null>(null);
  const [mode, setMode] = useState<GameModeFilter>("all");
  const [refreshing, setRefreshing] = useState(false);
  const [filterError, setFilterError] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [championNames, setChampionNames] = useState<ChampionNameMap>({});
  const [fullHistory, setFullHistory] = useState(false);
  const [rememberRiotId, setRememberRiotId] = useState(false);
  const [submittedRiotId, setSubmittedRiotId] = useState("");

  // Bumped whenever a new lookup starts or the component unmounts, so in-flight
  // work from a previous lookup is ignored.
  const runTokenRef = useRef(0);
  // History per mode for the player on screen. Filled by the first load and a
  // quiet prefetch of the other modes; cleared when a new lookup starts.
  const modeCacheRef = useRef(new Map<GameModeFilter, PlayerHistory>());

  useEffect(() => {
    let active = true;
    queueMicrotask(() => {
      if (!active) return;
      // A player link names the player to show; it wins over a remembered ID.
      if (initialRiotId) {
        void handleSubmit(initialRiotId, { fromLink: true });
        return;
      }
      try {
        const remembered = window.localStorage.getItem(REMEMBERED_RIOT_ID_KEY);
        if (remembered) {
          setRiotId(remembered);
          setRememberRiotId(true);
        }
      } catch {
        // Storage can be disabled; lookup remains fully usable without it.
      }
    });
    return () => { active = false; };
    // Runs once on arrival; handleSubmit reads the latest state itself.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    let active = true;
    void fetchChampionNames().then((names) => {
      if (active) setChampionNames(names);
    });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    return () => {
      runTokenRef.current += 1;
    };
  }, []);

  const busy =
    phase === "starting" || phase === "polling" || phase === "loading";

  async function loadHistory(puuid: string, token: number) {
    setPhase("loading");
    const tzOffsetMinutes = -new Date().getTimezoneOffset();
    // A new lookup always starts on every mode; the filter is a view of it.
    const data = await getHistory(puuid, tzOffsetMinutes, "all");
    if (runTokenRef.current !== token) return;
    modeCacheRef.current = new Map([["all", data]]);
    setMode("all");
    setFilterError(null);
    setHistory(data);
    setPhase("done");
    void prefetchModes(data, tzOffsetMinutes, token);
  }

  // One request per mode that has games, one at a time, after the page is
  // already showing. A failure is ignored: that mode just loads on click.
  async function prefetchModes(data: PlayerHistory, tzOffsetMinutes: number, token: number) {
    const modes = (Object.keys(data.mode_counts) as GameModeFilter[]).filter(
      (key) => key !== "all" && data.mode_counts[key] > 0
    );
    for (const key of modes) {
      if (runTokenRef.current !== token) return;
      if (modeCacheRef.current.has(key)) continue;
      try {
        const result = await getHistory(data.puuid, tzOffsetMinutes, key);
        if (runTokenRef.current !== token) return;
        modeCacheRef.current.set(key, result);
      } catch {
        // Not needed for the page to work; the click path fetches it again.
      }
    }
  }

  // The server applies the filter, so every chart and table follows it. The
  // previous results stay on screen (dimmed) until the new ones arrive.
  async function handleModeChange(next: GameModeFilter) {
    if (!history || next === mode || refreshing) return;
    const token = runTokenRef.current;
    const cached = modeCacheRef.current.get(next);
    if (cached) {
      setFilterError(null);
      setMode(next);
      setHistory(cached);
      return;
    }
    setRefreshing(true);
    setFilterError(null);
    try {
      const tzOffsetMinutes = -new Date().getTimezoneOffset();
      const data = await getHistory(history.puuid, tzOffsetMinutes, next);
      if (runTokenRef.current !== token) return;
      modeCacheRef.current.set(next, data);
      setMode(next);
      setHistory(data);
    } catch {
      if (runTokenRef.current !== token) return;
      setFilterError("Could not load that game mode right now. Try again in a moment.");
    } finally {
      if (runTokenRef.current === token) setRefreshing(false);
    }
  }

  async function handleSubmit(value: string = riotId, { fromLink = false } = {}) {
    const validation = validateRiotId(value);
    if (!validation.ok) {
      setValidationMessage(RIOT_ID_REASON_MESSAGE[validation.reason]);
      return;
    }

    setValidationMessage(null);
    const token = ++runTokenRef.current;
    setError(null);
    setHistory(null);
    modeCacheRef.current = new Map();
    setMode("all");
    setFilterError(null);
    setJob(null);
    setPhase("starting");
    setSubmittedRiotId(validation.normalized);
    // The address bar becomes this player's shareable link (no navigation).
    try {
      const path = playerPath(validation.gameName, validation.tagLine);
      if (window.location.pathname !== path) window.history.replaceState(null, "", path);
    } catch {
      // Purely cosmetic; the lookup does not depend on it.
    }
    // Opening someone's link must not touch the visitor's own remembered ID.
    if (!fromLink) {
      try {
        if (rememberRiotId) {
          window.localStorage.setItem(REMEMBERED_RIOT_ID_KEY, validation.normalized);
        } else {
          window.localStorage.removeItem(REMEMBERED_RIOT_ID_KEY);
        }
      } catch {
        // Remembering the ID is optional and must never block a lookup.
      }
    }

    try {
      const started = await startLookup(validation.normalized, fullHistory);
      if (runTokenRef.current !== token) return;

      const initialJob: JobStatusResponse = {
        job_id: started.job_id,
        puuid: started.puuid,
        status: started.status,
        total: 0,
        completed: 0,
        error: null,
      };
      setJob(initialJob);

      // The contract says a job may complete immediately, so never assume it
      // passes through RUNNING.
      if (started.status === "DONE") {
        await loadHistory(started.puuid, token);
        return;
      }
      if (started.status === "FAILED") {
        throw new ApiError(
          "internal_error",
          "The lookup failed before it started.",
          500
        );
      }

      setPhase("polling");

      // No-progress watchdog: `status` or `completed` must change within
      // STALL_TIMEOUT_MS. Transient poll failures (Fix 2) do not count as
      // progress, so they never reset this clock.
      let lastProgressAt = Date.now();
      let lastSignature = `${initialJob.status}:${initialJob.completed}`;
      let consecutiveFailures = 0;
      let polls = 0;

      while (runTokenRef.current === token) {
        polls += 1;
        let next: JobStatusResponse;
        try {
          next = await getJob(started.job_id);
        } catch (caught) {
          if (runTokenRef.current !== token) return;

          // A blip or a 5xx is retryable: the job is still running server-side.
          // A 4xx (e.g. job_not_found) cannot be fixed by retrying.
          const retryable =
            caught instanceof NetworkError ||
            (caught instanceof ApiError && caught.status >= 500);
          if (!retryable) throw caught;

          consecutiveFailures += 1;
          if (consecutiveFailures >= MAX_CONSECUTIVE_POLL_FAILURES) {
            throw caught;
          }

          if (Date.now() - lastProgressAt >= STALL_TIMEOUT_MS) {
            throw new LookupStalledError();
          }

          await sleep(POLL_INTERVAL_MS);
          continue;
        }

        if (runTokenRef.current !== token) return;
        consecutiveFailures = 0;
        setJob(next);

        const signature = `${next.status}:${next.completed}`;
        if (signature !== lastSignature) {
          lastSignature = signature;
          lastProgressAt = Date.now();
        }

        if (next.status === "DONE") {
          await loadHistory(next.puuid, token);
          return;
        }
        if (next.status === "FAILED") {
          throw new ApiError(
            next.error ?? "internal_error",
            "The lookup failed.",
            500
          );
        }

        if (Date.now() - lastProgressAt >= STALL_TIMEOUT_MS) {
          throw new LookupStalledError();
        }

        // A lookup of a player we already hold finishes in about a second, so
        // the first few checks come quickly before settling to the steady rate.
        await sleep(polls <= FAST_POLLS ? FAST_POLL_INTERVAL_MS : POLL_INTERVAL_MS);
      }
    } catch (caught) {
      if (runTokenRef.current !== token) return;
      setError(caught);
      setPhase("error");
    }
  }

  return (
    <main className="mx-auto flex w-full max-w-[90rem] flex-1 flex-col gap-6 px-4 py-8 sm:px-6 lg:py-10">
      <SiteNav />

      <header>
        <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">
          Match history
        </h1>
      </header>

      <div className="w-full max-w-3xl">
      <LookupForm
        value={riotId}
        onChange={(value) => {
          setRiotId(value);
          if (validationMessage) setValidationMessage(null);
        }}
        onSubmit={() => {
          void handleSubmit();
        }}
        busy={busy}
        validationMessage={validationMessage}
        fullHistory={fullHistory}
        onFullHistoryChange={setFullHistory}
        rememberRiotId={rememberRiotId}
        onRememberRiotIdChange={setRememberRiotId}
      />
      </div>

      {busy ? (
        <div className="space-y-5">
          <div className="w-full max-w-3xl">{job ? <JobProgress job={job} /> : <LookupSkeleton />}</div>
          <ResultsPlaceholder />
        </div>
      ) : null}

      {phase === "idle" ? children : null}

      {phase === "error" ? <ErrorNotice error={error} /> : null}

      {phase === "done" && history ? (
        history.no_ranked_games ? (
          <NoRankedGames otherQueueGames={history.other_queue_games} />
        ) : (
          <div className="space-y-4">
            <HistoryView
              history={history}
              championNames={championNames}
              riotId={submittedRiotId || riotId}
              mode={mode}
              onModeChange={(next) => void handleModeChange(next)}
              refreshing={refreshing}
              filterError={filterError}
            />
          </div>
        )
      ) : null}

    </main>
  );
}
