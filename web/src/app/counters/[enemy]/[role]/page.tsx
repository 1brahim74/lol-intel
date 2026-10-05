import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import { ChampionIcon } from "@/components/ChampionIcon";
import { SideRailAds } from "@/components/ads/SideRailAds";
import { SiteNav } from "@/components/SiteNav";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import type { CounterCandidate, CounterRole } from "@/lib/api";
import {
  championName,
  championSlug,
  fetchChampionNames,
  type ChampionNameMap,
} from "@/lib/champions";
import { formatCi95, formatSample, formatSignedPoints } from "@/lib/counters";
import { formatPercent, roleLabel } from "@/lib/format";
import { getServerCounters } from "@/lib/server-api";

export const dynamic = "force-dynamic";

type PageParams = Promise<{ enemy: string; role: string }>;

function parseRole(value: string): CounterRole | null {
  if (value === "top") return "TOP";
  if (value === "middle") return "MIDDLE";
  return null;
}

function findChampion(names: ChampionNameMap, slug: string) {
  return Object.entries(names).find(([, info]) => championSlug(info.name) === slug);
}

function selectedLowStat(candidate: CounterCandidate) {
  return candidate.selected_matchup ?? candidate.matchup?.wr_low ?? null;
}

function isPublishedRecommendation(candidate: CounterCandidate): boolean {
  const selected = selectedLowStat(candidate);
  if (selected === null || candidate.matchup_difficulty === "Hard") return false;
  const minimum = candidate.matchup_difficulty === "Easy" ? 0.475 : 0.51;
  return selected.win_rate >= minimum;
}

export async function generateMetadata({
  params,
}: {
  params: PageParams;
}): Promise<Metadata> {
  const { enemy: enemySlug, role: roleParam } = await params;
  const role = parseRole(roleParam);
  const names = await fetchChampionNames();
  const enemy = findChampion(names, enemySlug);
  if (!role || !enemy) return { title: "Counter page not found" };

  const [enemyIdText, info] = enemy;
  const data = await getServerCounters(Number(enemyIdText), role, "LOW");
  const patch = data?.patch ? `Patch ${data.patch}` : "Current Patch";
  const lane = `${roleLabel(role)} Lane`;
  const title = `${info.name} ${lane} Counters | ${patch}`;
  const description = `Measured League of Legends counters to ${info.name} in ${lane.toLowerCase()}, with matchup win rates, samples, confidence intervals and rank-band differences.`;
  const canonical = `/counters/${enemySlug}/${roleParam}`;

  return {
    title,
    description,
    alternates: { canonical },
    openGraph: { title, description, url: canonical, type: "website" },
    twitter: { card: "summary_large_image", title, description },
  };
}

export default async function OpponentCounterPage({
  params,
}: {
  params: PageParams;
}) {
  const { enemy: enemySlug, role: roleParam } = await params;
  const role = parseRole(roleParam);
  if (!role) notFound();

  const names = await fetchChampionNames();
  const enemy = findChampion(names, enemySlug);
  if (!enemy) notFound();
  const enemyChampionId = Number(enemy[0]);
  const enemyName = championName(names, enemyChampionId);
  const data = await getServerCounters(enemyChampionId, role, "LOW");
  const recommendations = (data?.counters ?? [])
    .filter(isPublishedRecommendation)
    .slice(0, 12);
  const lane = `${roleLabel(role)} Lane`;
  const canonical = `https://laninglab.com/counters/${enemySlug}/${roleParam}`;
  const jsonLd = {
    "@context": "https://schema.org",
    "@type": "WebPage",
    name: `${enemyName} ${lane} counters`,
    url: canonical,
    description: `Measured counter picks against ${enemyName} in ${lane}.`,
    dateModified: data?.refreshed_at ?? undefined,
    isPartOf: {
      "@type": "WebSite",
      name: "Laning Lab",
      url: "https://laninglab.com",
    },
    breadcrumb: {
      "@type": "BreadcrumbList",
      itemListElement: [
        {
          "@type": "ListItem",
          position: 1,
          name: "LoL Stats",
          item: "https://laninglab.com/",
        },
        {
          "@type": "ListItem",
          position: 2,
          name: "LoL Counter Picks",
          item: "https://laninglab.com/counters",
        },
        {
          "@type": "ListItem",
          position: 3,
          name: `${enemyName} ${lane} counters`,
          item: canonical,
        },
      ],
    },
    mainEntity: {
      "@type": "ItemList",
      itemListElement: recommendations.map((candidate, index) => ({
        "@type": "ListItem",
        position: index + 1,
        name: championName(names, candidate.champion_id),
      })),
    },
  };

  return (
    <main className="mx-auto flex w-full max-w-4xl flex-1 flex-col gap-6 px-4 py-10 sm:px-6 lg:py-14">
      <SiteNav />
      <SideRailAds />
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{
          __html: JSON.stringify(jsonLd).replace(/</g, "\\u003c"),
        }}
      />

      <nav aria-label="Breadcrumb" className="text-xs text-muted-foreground">
        <Link href="/counters" className="underline-offset-4 hover:underline">
          Counter Finder
        </Link>
        <span aria-hidden="true"> / </span>
        <span>{enemyName} · {lane}</span>
      </nav>

      <header className="flex items-center gap-4">
        <ChampionIcon
          championId={enemyChampionId}
          champions={names}
          size={64}
          className="rounded-xl"
        />
        <div className="space-y-1">
          <p className="text-xs font-medium uppercase tracking-[0.18em] text-emerald-400">
            Measured lane matchups
          </p>
          <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">
            Counters to {enemyName} in {lane}
          </h1>
          <p className="text-sm text-muted-foreground">
            Patch {data?.patch ?? "not available"} · Gold through Challenger
          </p>
        </div>
      </header>

      <Card>
        <CardHeader>
          <h2 className="text-lg font-semibold">How these picks are selected</h2>
        </CardHeader>
        <CardContent className="space-y-2 text-sm leading-6 text-muted-foreground">
          <p>
            Results use direct games against {enemyName}, not a champion&apos;s
            overall win rate. Difficult matchups and results below the published
            recommendation threshold are excluded.
          </p>
          <p>
            Low, Mid and High use their own sample windows. Confidence intervals
            and game counts stay attached so a thin result cannot look settled.
          </p>
        </CardContent>
      </Card>

      <section aria-labelledby="counter-results-heading" className="space-y-3">
        <div>
          <h2 id="counter-results-heading" className="text-2xl font-semibold">
            Published counter picks
          </h2>
          <p className="mt-1 text-sm text-muted-foreground">
            Low-rank matchup rate leads this page; full three-band data appears
            when every band clears its display floor.
          </p>
        </div>

        {data === null ? (
          <Card><CardContent className="text-sm text-muted-foreground">Counter data is temporarily unavailable.</CardContent></Card>
        ) : recommendations.length === 0 ? (
          <Card><CardContent className="text-sm text-muted-foreground">No matchup currently clears the publication rules for this lane.</CardContent></Card>
        ) : (
          <ol className="space-y-3">
            {recommendations.map((candidate, index) => {
              const selected = selectedLowStat(candidate)!;
              const name = championName(names, candidate.champion_id);
              return (
                <li key={candidate.champion_id}>
                  <Card>
                    <CardHeader className="flex-row items-center justify-between gap-3">
                      <div className="flex items-center gap-3">
                        <span className="w-5 text-right text-xs tabular-nums text-muted-foreground">{index + 1}</span>
                        <ChampionIcon championId={candidate.champion_id} champions={names} size={36} />
                        <div>
                          <Link
                            href={`/champions/${championSlug(name)}/${roleParam}`}
                            className="font-semibold underline-offset-4 hover:underline"
                          >
                            {name}
                          </Link>
                          <p className="text-xs text-muted-foreground">against {enemyName}</p>
                        </div>
                      </div>
                      <div className="flex flex-wrap justify-end gap-2">
                        {candidate.matchup_difficulty ? <Badge variant="secondary">{candidate.matchup_difficulty}</Badge> : null}
                        <Badge variant="outline">
                          {candidate.region_sensitive ? "EUW only" : candidate.baseline_source === "MAJOR" ? "EUW + KR" : "Served baseline"}
                        </Badge>
                      </div>
                    </CardHeader>
                    <CardContent>
                      <dl className="grid gap-4 sm:grid-cols-4">
                        <div><dt className="text-xs text-muted-foreground">Low win rate</dt><dd className="mt-1 text-lg font-semibold">{formatPercent(selected.win_rate)}</dd></div>
                        <div><dt className="text-xs text-muted-foreground">Games</dt><dd className="mt-1 text-lg font-semibold">{formatSample(selected.n)}</dd></div>
                        <div><dt className="text-xs text-muted-foreground">95% CI</dt><dd className="mt-1 text-lg font-semibold">{formatCi95(selected.ci95)}</dd></div>
                        <div><dt className="text-xs text-muted-foreground">High − Low</dt><dd className="mt-1 text-lg font-semibold">{candidate.matchup ? formatSignedPoints(candidate.matchup.gap) : "Filling"}</dd></div>
                      </dl>
                      {candidate.matchup ? (
                        <p className="mt-3 text-xs text-muted-foreground">
                          Mid {formatPercent(candidate.matchup.wr_mid.win_rate)} on {formatSample(candidate.matchup.wr_mid.n)} games · High {formatPercent(candidate.matchup.wr_high.win_rate)} on {formatSample(candidate.matchup.wr_high.n)} games.
                        </p>
                      ) : null}
                    </CardContent>
                  </Card>
                </li>
              );
            })}
          </ol>
        )}
      </section>

      <p className="text-xs leading-5 text-muted-foreground">
        These are observed outcomes, not guarantees. See the{" "}
        <Link href="/methodology" className="underline underline-offset-4">methodology</Link>{" "}
        for sample floors, regional pooling and patch rollover rules.
      </p>
    </main>
  );
}
