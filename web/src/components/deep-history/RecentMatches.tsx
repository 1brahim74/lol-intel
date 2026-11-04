"use client";

import { useEffect, useRef, useState } from "react";

import { ChampionIcon } from "@/components/ChampionIcon";
import { Button } from "@/components/ui/button";
import { getMatchDetail, type MatchDetail, type MatchParticipant, type RecentMatch } from "@/lib/api";
import { championName, type ChampionNameMap } from "@/lib/champions";
import { ChevronDown } from "lucide-react";

import { formatDateTime, roleLabel, timeAgo } from "@/lib/format";
import { itemIconUrl, itemName, runeIcon, spellIcon } from "@/lib/game-assets";
import { modeHasRoles, modeLabel } from "@/lib/gameModes";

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

function ItemSlots({ itemIds, size }: { itemIds: number[]; size: 20 | 22 | 24 | 28 | 32 }) {
  // Six build slots, plus the trinket when Riot reports a seventh item.
  const slots = Array.from({ length: Math.max(6, itemIds.length) }, (_, index) => itemIds[index] ?? null);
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
            <h3 className={team.win ? "font-semibold text-blue-400" : "font-semibold text-red-400"}>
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
      <td className="w-32 px-3 py-2 tabular-nums"><p>{formatCompact(participant.damage_to_champions)}</p><div className="mt-1 h-1.5 bg-muted"><div className={won ? "h-full bg-blue-500" : "h-full bg-red-500"} style={{ width: `${Math.max(3, (participant.damage_to_champions / maxDamage) * 100)}%` }} /></div></td>
      {showGold ? <td className="px-3 py-2 text-right tabular-nums">{formatCompact(participant.gold_earned)}</td> : null}
      {showCs ? <td className="px-3 py-2 text-right tabular-nums">{participant.total_cs}</td> : null}
      {showVision ? <td className="px-3 py-2 text-right tabular-nums">{participant.vision_score}</td> : null}
      <td className="px-4 py-2"><ItemSlots itemIds={participant.item_ids} size={24} /></td>
    </tr>
  );
}

function kdaLabel(match: Pick<RecentMatch, "kills" | "deaths" | "assists">): string {
  return match.deaths === 0 ? "Perfect KDA" : `${ratio(match)}:1 KDA`;
}

function MatchCard({
  match,
  championNames,
  open,
  onToggle,
  children,
}: {
  match: RecentMatch;
  championNames: ChampionNameMap;
  open: boolean;
  onToggle: () => void;
  children: React.ReactNode;
}) {
  const name = championName(championNames, match.champion_id);
  const win = match.win;
  const minutes = Math.max(1, match.game_duration_s / 60);
  const keystone = runeIcon(match.rune_ids[0]);
  const spells = match.summoner_spell_ids.map((id) => spellIcon(id)).filter((icon) => icon !== null);
  const laneGame = modeHasRoles(match.mode);

  return (
    <div
      className={`overflow-hidden rounded-md border border-l-4 ${win ? "border-blue-500/30 border-l-blue-500 bg-blue-500/10" : "border-red-500/30 border-l-red-500 bg-red-500/10"}`}
      title={`${formatDateTime(match.game_start)} · ${match.platform.toUpperCase()} · ${match.match_id}`}
    >
      <div className="grid gap-x-5 gap-y-3 px-4 py-3 sm:grid-cols-[7rem_minmax(0,1fr)_auto]">
        <div className="text-xs leading-5">
          <p className={`font-semibold ${win ? "text-blue-400" : "text-red-400"}`}>{modeLabel(match.mode)}</p>
          <p className="text-muted-foreground">{timeAgo(match.game_start)}</p>
          <div className="my-1.5 h-px w-8 bg-border" aria-hidden="true" />
          <p className="font-semibold text-foreground">{win ? "Victory" : "Defeat"}</p>
          <p className="tabular-nums text-muted-foreground">{duration(match.game_duration_s)}</p>
          {typeof match.lp_change === "number" ? (
            <p className={`mt-1 font-semibold tabular-nums ${match.lp_change >= 0 ? "text-blue-400" : "text-red-400"}`}>
              {match.lp_change >= 0 ? "+" : "−"}{Math.abs(match.lp_change)} LP
            </p>
          ) : match.rank_event ? (
            <p className={`mt-1 font-semibold ${match.rank_event === "promoted" ? "text-blue-400" : "text-red-400"}`}>
              {match.rank_event === "promoted" ? "Promoted" : "Demoted"}
            </p>
          ) : null}
        </div>

        <div className="min-w-0 space-y-2.5">
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
            <div className="relative shrink-0">
              <ChampionIcon championId={match.champion_id} champions={championNames} size={56} className="rounded-full" />
              <span className="absolute -bottom-1 -right-1 rounded-full bg-background px-1.5 text-[10px] font-medium tabular-nums ring-1 ring-border">
                {match.champion_level || "?"}
              </span>
            </div>

            {spells.length > 0 || keystone ? (
              <div className="flex gap-1" aria-label="Summoner spells and keystone rune">
                <div className="flex flex-col gap-1">
                  {spells.map((icon) => (
                    // eslint-disable-next-line @next/next/no-img-element -- small Riot CDN asset.
                    <img key={icon.name} src={icon.url} alt={icon.name} title={icon.name} width={26} height={26} className="rounded-sm" />
                  ))}
                </div>
                {keystone ? (
                  // eslint-disable-next-line @next/next/no-img-element -- small Riot CDN asset.
                  <img src={keystone.url} alt={keystone.name} title={keystone.name} width={52} height={52} className="rounded-full bg-black/40 p-1" />
                ) : null}
              </div>
            ) : null}

            <div className="min-w-[8.5rem]">
              <p className="truncate text-xs text-muted-foreground">
                {name}
                {laneGame ? ` · ${roleLabel(match.role)}` : ""}
              </p>
              <p className="text-lg font-semibold tabular-nums leading-tight text-foreground">
                {match.kills} / <span className="text-red-400">{match.deaths}</span> / {match.assists}
              </p>
              <p className="text-xs tabular-nums text-muted-foreground">{kdaLabel(match)}</p>
            </div>

            <dl className="grid gap-0.5 text-xs tabular-nums">
              {match.mode !== "arena" ? (
                <div className="flex gap-1.5">
                  <dt className="text-muted-foreground">CS</dt>
                  <dd className="text-foreground">{match.total_cs} <span className="text-muted-foreground">({(match.total_cs / minutes).toFixed(1)}/min)</span></dd>
                </div>
              ) : null}
              {laneGame ? (
                <div className="flex gap-1.5">
                  <dt className="text-muted-foreground">Vision</dt>
                  <dd className="text-foreground">{match.vision_score}</dd>
                </div>
              ) : null}
              {match.gold_earned > 0 ? (
                <div className="flex gap-1.5">
                  <dt className="text-muted-foreground">Gold</dt>
                  <dd className="text-foreground">{formatCompact(match.gold_earned)}</dd>
                </div>
              ) : null}
            </dl>
          </div>
          <ItemSlots itemIds={match.item_ids} size={28} />
        </div>

        <div className="flex sm:items-center">
          <Button type="button" size="sm" variant="outline" aria-expanded={open} onClick={onToggle}>
            Scoreboard
            <ChevronDown className={`transition-transform ${open ? "rotate-180" : ""}`} aria-hidden="true" />
          </Button>
        </div>
      </div>
      {children}
    </div>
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
    <section aria-labelledby="recent-matches-title">
      <h2 id="recent-matches-title" className="sr-only">Recent matches</h2>
      {matches.length === 0 ? (
        <p className="data-panel px-4 py-6 text-sm text-muted-foreground">
          Detailed rows will fill when these matches are refreshed.
        </p>
      ) : (
        <ol className="space-y-2">
          {matches.map((match) => {
            const open = expanded === match.match_id;
            return (
              <li key={match.match_id}>
                <MatchCard match={match} championNames={championNames} open={open} onToggle={() => void toggle(match.match_id)}>
                  {open ? (
                    loading === match.match_id ? <p role="status" className="border-t border-border px-4 py-5 text-sm text-muted-foreground">Loading scoreboard…</p>
                    : details[match.match_id] ? <Scoreboard detail={details[match.match_id]} championNames={championNames} />
                    : error ? <p role="alert" className="border-t border-border px-4 py-5 text-sm text-destructive">{error}</p>
                    : null
                  ) : null}
                </MatchCard>
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}
