"use client";

import { useEffect, useRef, useState } from "react";

import { ChampionIcon } from "@/components/ChampionIcon";
import { Button } from "@/components/ui/button";
import { getMatchDetail, type MatchDetail, type MatchParticipant, type RecentMatch } from "@/lib/api";
import { championName, type ChampionNameMap } from "@/lib/champions";
import { formatDateTime, roleLabel } from "@/lib/format";
import { itemIconUrl, itemName } from "@/lib/game-assets";
import { modeHasRoles, modeLabel, modeShortLabel } from "@/lib/gameModes";

import { ShowMoreButton } from "./ShowMoreButton";

function duration(seconds: number): string {
  const minutes = Math.floor(seconds / 60);
  return `${minutes}:${String(seconds % 60).padStart(2, "0")}`;
}

function ratio(match: Pick<RecentMatch, "kills" | "deaths" | "assists">): string {
  if (match.deaths === 0) return "Perfect";
  return ((match.kills + match.assists) / match.deaths).toFixed(2);
}

function formatCompact(value: number): string {
  return value >= 1000 ? `${(value / 1000).toFixed(1)}k` : String(value);
}

function ItemSlots({ itemIds, size }: { itemIds: number[]; size: 20 | 22 | 24 | 28 }) {
  const slots = Array.from({ length: 6 }, (_, index) => itemIds[index] ?? null);
  return (
    <div className="flex gap-1" aria-label="Final items">
      {slots.map((itemId, index) =>
        itemId ? (
          // eslint-disable-next-line @next/next/no-img-element -- small Riot CDN asset.
          <img
            key={`${itemId}-${index}`}
            src={itemIconUrl(itemId)}
            alt={itemName(itemId)}
            title={itemName(itemId)}
            width={size}
            height={size}
            loading="lazy"
            className="rounded-sm border border-border bg-muted"
          />
        ) : (
          <span
            key={`empty-${index}`}
            aria-hidden="true"
            className="rounded-sm border border-border bg-muted/40"
            style={{ width: size, height: size }}
          />
        )
      )}
    </div>
  );
}

function Scoreboard({ detail, championNames }: { detail: MatchDetail; championNames: ChampionNameMap }) {
  const participants = detail.teams.flatMap((team) => team.participants);
  const maxDamage = Math.max(1, ...participants.map((participant) => participant.damage_to_champions));
  const arena = detail.mode === "arena";
  const showCs = !arena;
  const showGold = participants.some((participant) => participant.gold_earned > 0);
  const showVision = modeHasRoles(detail.mode);

  return (
    <div className="border-t border-border bg-black/40">
      <div className="border-b border-border px-4 py-3">
        <p className="data-label">Post-game scoreboard</p>
        <p className="mt-1 text-xs text-muted-foreground">Fetched on demand from Riot. Other players in this panel are not written to player-history storage.</p>
      </div>
      {detail.teams.map((team) => (
        <section key={team.team_id} aria-label={`${team.win ? "Winning" : "Losing"} team`}>
          <div className="flex items-center justify-between border-b border-border px-4 py-2">
            <h3 className={team.win ? "font-semibold text-emerald-400" : "font-semibold text-rose-400"}>
              {arena && team.placement ? placeLabel(team.placement) : team.win ? "Victory" : "Defeat"}
            </h3>
            <span className="text-xs text-muted-foreground">
              {arena ? (team.win ? "Top four" : "Eliminated") : team.team_id === 100 ? "Blue side" : team.team_id === 200 ? "Red side" : `Team ${team.team_id}`}
            </span>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[760px] text-xs">
              <thead className="text-left text-muted-foreground">
                <tr className="border-b border-border">
                  <th className="px-4 py-2 font-medium">Player</th>
                  <th className="px-3 py-2 font-medium">KDA</th>
                  <th className="px-3 py-2 font-medium">Damage</th>
                  {showGold ? <th className="px-3 py-2 text-right font-medium">Gold</th> : null}
                  {showCs ? <th className="px-3 py-2 text-right font-medium">CS</th> : null}
                  {showVision ? <th className="px-3 py-2 text-right font-medium">Vision</th> : null}
                  <th className="px-4 py-2 font-medium">Final items</th>
                </tr>
              </thead>
              <tbody>
                {team.participants.map((participant, index) => (
                  <ScoreboardRow key={`${participant.champion_id}-${index}`} participant={participant} championNames={championNames} maxDamage={maxDamage} won={team.win} showGold={showGold} showCs={showCs} showVision={showVision} />
                ))}
              </tbody>
            </table>
          </div>
        </section>
      ))}
    </div>
  );
}

function placeLabel(place: number): string {
  const suffix = place % 100 >= 11 && place % 100 <= 13 ? "th" : ({ 1: "st", 2: "nd", 3: "rd" } as Record<number, string>)[place % 10] ?? "th";
  return `${place}${suffix} place`;
}

function ScoreboardRow({ participant, championNames, maxDamage, won, showGold, showCs, showVision }: { participant: MatchParticipant; championNames: ChampionNameMap; maxDamage: number; won: boolean; showGold: boolean; showCs: boolean; showVision: boolean }) {
  const name = championName(championNames, participant.champion_id);
  return (
    <tr className={participant.is_viewer ? "border-b border-border bg-accent" : "border-b border-border last:border-b-0"}>
      <td className="px-4 py-2">
        <div className="flex items-center gap-2">
          <ChampionIcon championId={participant.champion_id} champions={championNames} size={34} />
          <div className="min-w-0">
            <p className="max-w-44 truncate font-semibold text-foreground">{participant.riot_id ?? name}</p>
            <p className="text-muted-foreground">{name} · level {participant.champion_level || "n/a"}{participant.is_viewer ? " · viewed player" : ""}</p>
          </div>
        </div>
      </td>
      <td className="px-3 py-2 tabular-nums"><p className="font-medium text-foreground">{participant.kills} / {participant.deaths} / {participant.assists}</p><p className="text-muted-foreground">{ratio(participant)} ratio</p></td>
      <td className="w-32 px-3 py-2 tabular-nums"><p>{formatCompact(participant.damage_to_champions)}</p><div className="mt-1 h-1.5 bg-muted"><div className={won ? "h-full bg-primary" : "h-full bg-destructive"} style={{ width: `${Math.max(3, (participant.damage_to_champions / maxDamage) * 100)}%` }} /></div></td>
      {showGold ? <td className="px-3 py-2 text-right tabular-nums">{formatCompact(participant.gold_earned)}</td> : null}
      {showCs ? <td className="px-3 py-2 text-right tabular-nums">{participant.total_cs}</td> : null}
      {showVision ? <td className="px-3 py-2 text-right tabular-nums">{participant.vision_score}</td> : null}
      <td className="px-4 py-2"><ItemSlots itemIds={participant.item_ids} size={24} /></td>
    </tr>
  );
}

// Show the newest few; the rest sit behind a button so a 20-game history does
// not push every chart off the screen.
const VISIBLE_MATCHES = 8;

function shortDate(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

export function RecentMatches({
  matches,
  championNames,
  puuid,
}: {
  matches: RecentMatch[];
  championNames: ChampionNameMap;
  puuid: string;
}) {
  const [expanded, setExpanded] = useState<string | null>(null);
  const [showAll, setShowAll] = useState(false);
  const [details, setDetails] = useState<Record<string, MatchDetail>>({});
  const [loading, setLoading] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => () => abortRef.current?.abort(), []);

  async function toggle(matchId: string) {
    if (expanded === matchId) {
      setExpanded(null);
      return;
    }
    setExpanded(matchId);
    setError(null);
    if (details[matchId]) return;
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    setLoading(matchId);
    try {
      const detail = await getMatchDetail(puuid, matchId, controller.signal);
      setDetails((current) => ({ ...current, [matchId]: detail }));
    } catch (caught) {
      if (!controller.signal.aborted) setError(caught instanceof Error ? caught.message : "Could not load this scoreboard.");
    } finally {
      if (!controller.signal.aborted) setLoading(null);
    }
  }

  const visible = showAll ? matches : matches.slice(0, VISIBLE_MATCHES);

  return (
    <section aria-labelledby="recent-matches-title" className="data-panel overflow-hidden">
      <div className="border-b border-border px-4 py-3">
        <h2 id="recent-matches-title" className="font-semibold">Recent matches</h2>
        <p className="mt-1 text-xs text-muted-foreground">
          Every game mode. LP changes appear only after verified rank snapshots are available.
        </p>
      </div>
      {matches.length === 0 ? (
        <p className="px-4 py-6 text-sm text-muted-foreground">
          Detailed rows will fill when these matches are refreshed.
        </p>
      ) : (
        <>
          <ol className="divide-y divide-border">
            {visible.map((match) => {
              const name = championName(championNames, match.champion_id);
              const open = expanded === match.match_id;
              return (
                <li key={match.match_id}>
                  <div
                    className={`flex flex-wrap items-center gap-x-3 gap-y-2 border-l-2 px-3 py-2 sm:flex-nowrap ${match.win ? "border-l-emerald-500" : "border-l-rose-500"}`}
                    title={`${modeLabel(match.mode)} · ${ratio(match)} KDA · ${match.platform.toUpperCase()} · ${match.match_id} · ${formatDateTime(match.game_start)}`}
                  >
                    <ChampionIcon championId={match.champion_id} champions={championNames} size={36} />
                    <div className="min-w-0 flex-1 basis-40">
                      <p className="truncate text-sm">
                        <span className="font-semibold">{name}</span>
                        <span className="text-xs text-muted-foreground">
                          {` ${modeShortLabel(match.mode)}`}
                          {modeHasRoles(match.mode) ? ` · ${roleLabel(match.role)}` : ""}
                        </span>
                      </p>
                      <p className="truncate text-xs text-muted-foreground">
                        <span className={match.win ? "text-emerald-400" : "text-rose-400"}>{match.win ? "Victory" : "Defeat"}</span>
                        {` · ${duration(match.game_duration_s)} · ${shortDate(match.game_start)}`}
                        {match.mode !== "arena" ? ` · ${match.total_cs} CS` : ""}
                      </p>
                    </div>
                    <p className="w-[4.5rem] shrink-0 text-right text-sm font-medium tabular-nums text-foreground">
                      {match.kills} / {match.deaths} / {match.assists}
                    </p>
                    <ItemSlots itemIds={match.item_ids} size={20} />
                    <Button type="button" size="xs" variant="outline" className="shrink-0" aria-expanded={open} onClick={() => void toggle(match.match_id)}>
                      {open ? "Close" : "Scoreboard"}
                    </Button>
                  </div>
                  {open ? (
                    loading === match.match_id ? <p role="status" className="border-t border-border px-4 py-5 text-sm text-muted-foreground">Loading scoreboard…</p>
                    : details[match.match_id] ? <Scoreboard detail={details[match.match_id]} championNames={championNames} />
                    : error ? <p role="alert" className="border-t border-border px-4 py-5 text-sm text-destructive">{error}</p>
                    : null
                  ) : null}
                </li>
              );
            })}
          </ol>
          <ShowMoreButton
            expanded={showAll}
            total={matches.length}
            limit={VISIBLE_MATCHES}
            noun="matches"
            onToggle={() => setShowAll((value) => !value)}
          />
        </>
      )}
    </section>
  );
}
