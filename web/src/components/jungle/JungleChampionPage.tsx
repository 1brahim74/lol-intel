import Link from "next/link";

import { ChampionIcon } from "@/components/ChampionIcon";
import { FeedbackButton } from "@/components/FeedbackButton";
import { SideRailAds } from "@/components/ads/SideRailAds";
import { SiteNav } from "@/components/SiteNav";
import { ChampionBuildDetails } from "@/components/tierlist/ChampionBuildPanel";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import type { ChampionBuildsResponse, TierListResponse } from "@/lib/api";
import { championName, championSlug, type ChampionNameMap } from "@/lib/champions";
import { formatCi95, formatSample, formatSignedPoints } from "@/lib/counters";
import { formatPercent } from "@/lib/format";
import type { JungleGuideResponse, JungleMatchup } from "@/lib/server-api";

export const TIP_SECTIONS = [
  ["strengths", "Strong at"],
  ["weaknesses", "Weak at"],
  ["wants", "Wants on the team"],
  ["struggles", "Struggles against"],
] as const;

export function patchRange(patches: string[]): string {
  const sorted = [...patches].sort((a, b) => a.localeCompare(b, undefined, { numeric: true }));
  if (sorted.length === 0) return "recent patches";
  return sorted.length === 1 ? `patch ${sorted[0]}` : `patches ${sorted[0]}–${sorted[sorted.length - 1]}`;
}

export function MatchupList({
  title,
  matchups,
  names,
  role = "jungle",
}: {
  title: string;
  matchups: JungleMatchup[];
  names: ChampionNameMap;
  role?: "jungle" | "support";
}) {
  return (
    <div className="space-y-2">
      <h3 className="text-sm font-semibold">{title}</h3>
      {matchups.length === 0 ? (
        <p className="text-sm text-muted-foreground">None clear enough to call yet.</p>
      ) : (
        <ul className="space-y-2">
          {matchups.map((matchup) => {
            const enemy = championName(names, matchup.enemy_champion_id);
            return (
              <li key={matchup.enemy_champion_id} className="flex items-center gap-3">
                <ChampionIcon championId={matchup.enemy_champion_id} champions={names} size={28} />
                <Link href={`/champions/${championSlug(enemy)}/${role}`} className="font-medium underline-offset-4 hover:underline">
                  {enemy}
                </Link>
                <span className="ml-auto text-right text-xs tabular-nums text-muted-foreground">
                  {formatPercent(matchup.win_rate)}{" "}
                  <span className={matchup.delta >= 0 ? "text-blue-400" : "text-red-400"}>{formatSignedPoints(matchup.delta)}</span>
                  {" · "}
                  {formatSample(matchup.n)} games
                </span>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

/** A jungle champion page: measured numbers, hand-written tips, measured matchups. */
export function JungleChampionPage({
  championId,
  names,
  tierList,
  guide,
  builds = null,
}: {
  championId: number;
  names: ChampionNameMap;
  tierList: TierListResponse | null;
  guide: JungleGuideResponse | null;
  builds?: ChampionBuildsResponse | null;
}) {
  const name = championName(names, championId);
  const ranked = tierList?.champions ?? [];
  const index = ranked.findIndex((entry) => entry.champion_id === championId);
  const stat = index >= 0 ? ranked[index] : null;
  const tips = guide?.tips ?? null;

  return (
    <main className="mx-auto flex w-full max-w-4xl flex-1 flex-col gap-6 px-4 py-10 sm:px-6 lg:py-14">
      <SiteNav />
      <SideRailAds />

      <nav aria-label="Breadcrumb" className="text-xs text-muted-foreground">
        <Link href="/tier-list" className="underline-offset-4 hover:underline">Tier List</Link>
        <span aria-hidden="true"> / </span>
        <span>{name} · Jungle</span>
      </nav>

      <header className="flex items-center gap-4">
        <ChampionIcon championId={championId} champions={names} size={64} className="rounded-xl" />
        <div className="space-y-1">
          <p className="data-label">Jungle guide</p>
          <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">{name} Jungle</h1>
          <p className="text-sm text-muted-foreground">
            Patch {tierList?.patch ?? "not available"}
            {stat ? ` · #${index + 1} of ${ranked.length} junglers, all ranks` : ""}
          </p>
        </div>
      </header>

      <Card>
        <CardContent>
          {stat ? (
            <dl className="grid gap-4 sm:grid-cols-4">
              <div>
                <dt className="text-xs text-muted-foreground">Win rate</dt>
                <dd className="mt-1 text-xl font-semibold">{formatPercent(stat.win_rate)}</dd>
              </div>
              <div>
                <dt className="text-xs text-muted-foreground">Games</dt>
                <dd className="mt-1 text-xl font-semibold">{formatSample(stat.n)}</dd>
              </div>
              <div>
                <dt className="text-xs text-muted-foreground">95% CI</dt>
                <dd className="mt-1 text-xl font-semibold">{formatCi95(stat.ci95)}</dd>
              </div>
              <div>
                <dt className="text-xs text-muted-foreground">Patch change</dt>
                <dd className="mt-1 text-xl font-semibold">
                  {stat.delta === null ? "No prior patch" : formatSignedPoints(stat.delta)}
                </dd>
              </div>
            </dl>
          ) : (
            <p className="text-sm text-muted-foreground">
              {name} hasn&apos;t reached the jungle tier list&apos;s game minimum this patch.
            </p>
          )}
        </CardContent>
      </Card>

      {tips ? (
        <section aria-labelledby="jungle-tips-heading" className="space-y-3">
          <h2 id="jungle-tips-heading" className="text-2xl font-semibold">How {name} plays</h2>
          <div className="grid gap-4 sm:grid-cols-2">
            {TIP_SECTIONS.map(([key, label]) => (
              <Card key={key}>
                <CardHeader>
                  <h3 className="text-base font-semibold">{label}</h3>
                </CardHeader>
                <CardContent>
                  <ul className="list-disc space-y-2 pl-5 text-sm leading-6">
                    {tips[key].map((line) => (
                      <li key={line}>{line}</li>
                    ))}
                  </ul>
                </CardContent>
              </Card>
            ))}
          </div>
        </section>
      ) : null}

      <section aria-labelledby="jungle-builds-heading" className="space-y-3">
        <h2 id="jungle-builds-heading" className="text-2xl font-semibold">Measured builds and rune pages</h2>
        <Card>
          <CardContent>
            {builds && builds.builds.length > 0 ? (
              <ChampionBuildDetails data={builds} className="" />
            ) : (
              <p className="text-sm text-muted-foreground">
                Jungle builds are still being collected from Master+ games. They appear here once enough games are in.
              </p>
            )}
          </CardContent>
        </Card>
      </section>

      {guide ? (
        <section aria-labelledby="jungle-matchups-heading" className="space-y-3">
          <div>
            <h2 id="jungle-matchups-heading" className="text-2xl font-semibold">Jungle matchups</h2>
            <p className="text-sm text-muted-foreground">
              Measured on {patchRange(guide.patches)}, all ranks and servers. Only matchups with{" "}
              {formatSample(guide.minimum_games)}+ games whose result clearly differs from {name}&apos;s own{" "}
              {formatPercent(guide.win_rate)} are listed.
            </p>
          </div>
          <Card>
            <CardContent className="grid gap-6 sm:grid-cols-2">
              <MatchupList title="Hardest" matchups={guide.hardest} names={names} />
              <MatchupList title="Best" matchups={guide.best} names={names} />
            </CardContent>
          </Card>
        </section>
      ) : null}

      <div className="flex flex-wrap items-start gap-x-4 gap-y-2 text-xs text-muted-foreground">
        <Link href="/tier-list" className="underline underline-offset-4">Jungle tier list</Link>
        <Link href="/methodology" className="underline underline-offset-4">How this works</Link>
        <FeedbackButton context={`${name} jungle guide`} />
      </div>
    </main>
  );
}
