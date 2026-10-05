"use client";

import { useEffect, useRef, useState } from "react";

import { ChampionIcon } from "@/components/ChampionIcon";
import { Button } from "@/components/ui/button";
import { getMatchDetail, type MatchDetail, type MatchParticipant, type RecentMatch } from "@/lib/api";
import { championName, type ChampionNameMap } from "@/lib/champions";
import { formatDateTime, roleLabel } from "@/lib/format";
import { itemIconUrl } from "@/lib/game-assets";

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

function ItemSlots({ itemIds, size }: { itemIds: number[]; size: 24 | 28 }) {
  const slots = Array.from({ length: 6 }, (_, index) => itemIds[index] ?? null);
  return (
    <div className="flex gap-1" aria-label="Final items">
      {slots.map((itemId, index) =>
        itemId ? (
          // eslint-disable-next-line @next/next/no-img-element -- small Riot CDN asset.
          <img
            key={`${itemId}-${index}`}
            src={itemIconUrl(itemId)}
            alt={`League item ${itemId}`}
            title={`Item ${itemId}`}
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

  return (
    <div className="border-t border-border bg-[#0d1219]">
      <div className="border-b border-border px-4 py-3">
        <p className="data-label">Post-game scoreboard</p>
        <p className="mt-1 text-xs text-muted-foreground">Fetched on demand from Riot. Other players in this panel are not written to player-history storage.</p>
      </div>
      {detail.teams.map((team) => (
        <section key={team.team_id} aria-label={`${team.win ? "Winning" : "Losing"} team`}>
          <div className="flex items-center justify-between border-b border-border px-4 py-2">
            <h3 className={team.win ? "font-semibold text-[#7dd3a7]" : "font-semibold text-[#ff9a9a]"}>{team.win ? "Victory" : "Defeat"}</h3>
            <span className="text-xs text-muted-foreground">{team.team_id === 100 ? "Blue side" : team.team_id === 200 ? "Red side" : `Team ${team.team_id}`}</span>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[760px] text-xs">
              <thead className="text-left text-muted-foreground">
                <tr className="border-b border-border">
                  <th className="px-4 py-2 font-medium">Player</th>
                  <th className="px-3 py-2 font-medium">KDA</th>
                  <th className="px-3 py-2 font-medium">Damage</th>
                  <th className="px-3 py-2 text-right font-medium">Gold</th>
                  <th className="px-3 py-2 text-right font-medium">CS</th>
                  <th className="px-3 py-2 text-right font-medium">Vision</th>
                  <th className="px-4 py-2 font-medium">Final items</th>
                </tr>
              </thead>
              <tbody>
                {team.participants.map((participant, index) => (
                  <ScoreboardRow key={`${participant.champion_id}-${index}`} participant={participant} championNames={championNames} maxDamage={maxDamage} won={team.win} />
                ))}
              </tbody>
            </table>
          </div>
        </section>
      ))}
    </div>
  );
}

function ScoreboardRow({ participant, championNames, maxDamage, won }: { participant: MatchParticipant; championNames: ChampionNameMap; maxDamage: number; won: boolean }) {
  const name = championName(championNames, participant.champion_id);
  return (
    <tr className={participant.is_viewer ? "border-b border-border bg-[#1a3140]" : "border-b border-border last:border-b-0"}>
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
      <td className="px-3 py-2 text-right tabular-nums">{formatCompact(participant.gold_earned)}</td>
      <td className="px-3 py-2 text-right tabular-nums">{participant.total_cs}</td>
      <td className="px-3 py-2 text-right tabular-nums">{participant.vision_score}</td>
      <td className="px-4 py-2"><ItemSlots itemIds={participant.item_ids} size={24} /></td>
    </tr>
  );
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

  return (
    <section aria-labelledby="recent-matches-title" className="data-panel overflow-hidden">
      <div className="border-b border-border px-4 py-3">
        <h2 id="recent-matches-title" className="font-semibold">Recent ranked matches</h2>
        <p className="mt-1 text-xs text-muted-foreground">
          Ranked Solo/Duo only. LP changes appear only after verified rank snapshots are available.
        </p>
      </div>
      {matches.length === 0 ? (
        <p className="px-4 py-6 text-sm text-muted-foreground">
          Detailed rows will fill when these matches are refreshed.
        </p>
      ) : (
        <ol className="divide-y divide-border">
          {matches.map((match) => {
            const name = championName(championNames, match.champion_id);
            return (
              <li key={match.match_id}>
                <div className="grid gap-3 px-4 py-3 sm:grid-cols-[5rem_minmax(11rem,1fr)_minmax(10rem,1fr)_auto] sm:items-center">
                <div>
                  <p className={match.win ? "font-semibold text-[#7dd3a7]" : "font-semibold text-[#ff9a9a]"}>
                    {match.win ? "Victory" : "Defeat"}
                  </p>
                  <p className="mt-0.5 text-xs tabular-nums text-muted-foreground">{duration(match.game_duration_s)}</p>
                </div>
                <div className="flex items-center gap-3">
                  <ChampionIcon championId={match.champion_id} champions={championNames} size={40} />
                  <div className="min-w-0">
                    <p className="truncate font-semibold">{name}</p>
                    <p className="text-xs text-muted-foreground">{roleLabel(match.role)} · level {match.champion_level || "n/a"}</p>
                  </div>
                </div>
                <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-xs tabular-nums">
                  <div><dt className="inline text-muted-foreground">KDA </dt><dd className="inline text-foreground">{match.kills} / {match.deaths} / {match.assists}</dd></div>
                  <div><dt className="inline text-muted-foreground">Ratio </dt><dd className="inline text-foreground">{ratio(match)}</dd></div>
                  <div><dt className="inline text-muted-foreground">CS </dt><dd className="inline text-foreground">{match.total_cs}</dd></div>
                  <div><dt className="inline text-muted-foreground">Vision </dt><dd className="inline text-foreground">{match.vision_score}</dd></div>
                </dl>
                <div className="sm:max-w-48 sm:justify-self-end"><ItemSlots itemIds={match.item_ids} size={28} /></div>
                <div className="flex items-center justify-between gap-3 sm:col-span-4">
                  <p className="text-xs text-muted-foreground">{formatDateTime(match.game_start)} · {match.platform.toUpperCase()} · {match.match_id}</p>
                  <Button type="button" size="sm" variant="outline" aria-expanded={expanded === match.match_id} onClick={() => void toggle(match.match_id)}>
                    {expanded === match.match_id ? "Close scoreboard" : "View scoreboard"}
                  </Button>
                </div>
                </div>
                {expanded === match.match_id ? (
                  loading === match.match_id ? <p role="status" className="border-t border-border px-4 py-5 text-sm text-muted-foreground">Loading scoreboard…</p>
                  : details[match.match_id] ? <Scoreboard detail={details[match.match_id]} championNames={championNames} />
                  : error ? <p role="alert" className="border-t border-border px-4 py-5 text-sm text-destructive">{error}</p>
                  : null
                ) : null}
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}
