"use client";

import { useEffect, useRef, useState } from "react";

import { InfoTooltip } from "@/components/InfoTooltip";
import { SiteNav } from "@/components/SiteNav";
import {
  BandNoticeBanner,
  BaselineDisclosureBanner,
  LaningScopeBanner,
} from "@/components/banners";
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
import { RIOT_ID_REASON_MESSAGE, validateRiotId } from "@/lib/riotId";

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

export default function Home() {
  const [riotId, setRiotId] = useState("");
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

  useEffect(() => {
    let active = true;
    queueMicrotask(() => {
      if (!active) return;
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
  // The three-column results need more room than the lookup form does.
  const showingHistory =
    phase === "done" && history !== null && !history.no_ranked_games;

  async function loadHistory(puuid: string, token: number) {
    setPhase("loading");
    const tzOffsetMinutes = -new Date().getTimezoneOffset();
    // A new lookup always starts on every mode; the filter is a view of it.
    const data = await getHistory(puuid, tzOffsetMinutes, "all");
    if (runTokenRef.current !== token) return;
    setMode("all");
    setFilterError(null);
    setHistory(data);
    setPhase("done");
  }

  // The server applies the filter, so every chart and table follows it. The
  // previous results stay on screen (dimmed) until the new ones arrive.
  async function handleModeChange(next: GameModeFilter) {
    if (!history || next === mode || refreshing) return;
    const token = runTokenRef.current;
    setRefreshing(true);
    setFilterError(null);
    try {
      const tzOffsetMinutes = -new Date().getTimezoneOffset();
      const data = await getHistory(history.puuid, tzOffsetMinutes, next);
      if (runTokenRef.current !== token) return;
      setMode(next);
      setHistory(data);
    } catch {
      if (runTokenRef.current !== token) return;
      setFilterError("Could not load that game mode right now. Try again in a moment.");
    } finally {
      if (runTokenRef.current === token) setRefreshing(false);
    }
  }

  async function handleSubmit() {
    const validation = validateRiotId(riotId);
    if (!validation.ok) {
      setValidationMessage(RIOT_ID_REASON_MESSAGE[validation.reason]);
      return;
    }

    setValidationMessage(null);
    const token = ++runTokenRef.current;
    setError(null);
    setHistory(null);
    setMode("all");
    setFilterError(null);
    setJob(null);
    setPhase("starting");
    setSubmittedRiotId(validation.normalized);
    try {
      if (rememberRiotId) {
        window.localStorage.setItem(REMEMBERED_RIOT_ID_KEY, validation.normalized);
      } else {
        window.localStorage.removeItem(REMEMBERED_RIOT_ID_KEY);
      }
    } catch {
      // Remembering the ID is optional and must never block a lookup.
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
    <main className={`mx-auto flex w-full flex-1 flex-col gap-6 px-4 py-8 sm:px-6 lg:py-10 ${showingHistory ? "max-w-[90rem]" : "max-w-6xl"}`}>
      <SiteNav />

      <header className="space-y-2">
        <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">
          Player history with the evidence attached
        </h1>
        <p className="max-w-2xl text-sm text-muted-foreground">
          Enter a Riot ID to inspect recent matches in every game mode, with
          champion and role records, session trends, and time-of-day results.
          Filter by Ranked, Normal, ARAM or Arena at any time.
          Every aggregate keeps its sample visible.
          <InfoTooltip label="What this site asks for" className="ml-1">
            This page asks for exactly one thing: your Riot ID. Rank, region and
            role are all derived.
          </InfoTooltip>
        </p>
      </header>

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

      <div className="space-y-3">
        <BaselineDisclosureBanner />
        <BandNoticeBanner />
      </div>

      {busy ? job ? <JobProgress job={job} /> : <LookupSkeleton /> : null}

      {phase === "error" ? <ErrorNotice error={error} /> : null}

      {phase === "done" && history ? (
        history.no_ranked_games ? (
          <NoRankedGames otherQueueGames={history.other_queue_games} />
        ) : (
          <div className="space-y-4">
            <LaningScopeBanner />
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
