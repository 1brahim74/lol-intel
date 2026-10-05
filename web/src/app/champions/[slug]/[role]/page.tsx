import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import { ChampionIcon } from "@/components/ChampionIcon";
import { SideRailAds } from "@/components/ads/SideRailAds";
import { SiteNav } from "@/components/SiteNav";
import { ChampionBuildDetails } from "@/components/tierlist/ChampionBuildPanel";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import type { CounterRole } from "@/lib/api";
import {
  championName,
  championSlug,
  fetchChampionNames,
  type ChampionNameMap,
} from "@/lib/champions";
import { formatCi95, formatSample, formatSignedPoints } from "@/lib/counters";
import { formatPercent, roleLabel } from "@/lib/format";
import { getServerChampionBuilds, getServerTierList } from "@/lib/server-api";

export const dynamic = "force-dynamic";

type PageParams = Promise<{ slug: string; role: string }>;

function parseRole(value: string): CounterRole | null {
  if (value === "top") return "TOP";
  if (value === "middle") return "MIDDLE";
  return null;
}

function findChampion(names: ChampionNameMap, slug: string) {
  return Object.entries(names).find(([, info]) => championSlug(info.name) === slug);
}

export async function generateMetadata({
  params,
}: {
  params: PageParams;
}): Promise<Metadata> {
  const { slug, role: roleParam } = await params;
  const role = parseRole(roleParam);
  const names = await fetchChampionNames();
  const champion = findChampion(names, slug);
  if (!role || !champion) return { title: "Champion not found" };

  const [championIdText, info] = champion;
  const builds = await getServerChampionBuilds(role, Number(championIdText));
  const patch = builds?.patch ? `Patch ${builds.patch}` : "Current Patch";
  const lane = `${roleLabel(role)} Lane`;
  const title = `${info.name} ${lane} Build & Runes | ${patch}`;
  const description = `Measured ${info.name} ${lane.toLowerCase()} builds, rune pages, item timings and win-rate confidence intervals from Master+ ranked games.`;
  const canonical = `/champions/${slug}/${roleParam}`;

  return {
    title,
    description,
    alternates: { canonical },
    openGraph: { title, description, url: canonical, type: "website" },
    twitter: { card: "summary_large_image", title, description },
  };
}

export default async function ChampionPage({ params }: { params: PageParams }) {
  const { slug, role: roleParam } = await params;
  const role = parseRole(roleParam);
  if (!role) notFound();

  const names = await fetchChampionNames();
  const champion = findChampion(names, slug);
  if (!champion) notFound();
  const championId = Number(champion[0]);
  const name = championName(names, championId);

  const [tierList, builds] = await Promise.all([
    getServerTierList(role, "HIGH", "ALL"),
    getServerChampionBuilds(role, championId),
  ]);
  const stat = tierList?.champions.find(
    (entry) => entry.champion_id === championId
  );
  const lane = `${roleLabel(role)} Lane`;
  const canonical = `https://laninglab.com/champions/${slug}/${roleParam}`;
  const jsonLd = {
    "@context": "https://schema.org",
    "@type": "WebPage",
    name: `${name} ${lane} build and runes`,
    url: canonical,
    description: `Measured ${name} ${lane.toLowerCase()} statistics, builds, runes and item timings from Master+ ranked games.`,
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
          name: "LoL Tier List",
          item: "https://laninglab.com/tier-list",
        },
        {
          "@type": "ListItem",
          position: 3,
          name: `${name} ${lane} build and runes`,
          item: canonical,
        },
      ],
    },
    about: { "@type": "Thing", name: `${name} in League of Legends` },
    dateModified: builds?.refreshed_at ?? tierList?.refreshed_at ?? undefined,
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
        <Link href="/tier-list" className="underline-offset-4 hover:underline">
          Tier List
        </Link>
        <span aria-hidden="true"> / </span>
        <span>{name} · {lane}</span>
      </nav>

      <header className="flex items-center gap-4">
        <ChampionIcon
          championId={championId}
          champions={names}
          size={64}
          className="rounded-xl"
        />
        <div className="space-y-1">
          <p className="data-label">Master+ measured data</p>
          <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">
            {name} {lane} build and runes
          </h1>
          <p className="text-sm text-muted-foreground">
            Patch {builds?.patch ?? tierList?.patch ?? "not available"} · items,
            timings and uncertainty kept together
          </p>
        </div>
      </header>

      <Card>
        <CardHeader>
          <h2 className="text-lg font-semibold">Win-rate snapshot</h2>
          <p className="text-sm text-muted-foreground">
            All servers pools EUW and KR only when the regions agree closely enough.
          </p>
        </CardHeader>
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
              This champion has not cleared the published sample floor for this lane yet.
            </p>
          )}
        </CardContent>
      </Card>

      <section aria-labelledby="measured-builds-heading" className="space-y-3">
        <div>
          <h2 id="measured-builds-heading" className="text-2xl font-semibold">
            Measured builds and rune pages
          </h2>
          <p className="mt-1 text-sm text-muted-foreground">
            Routes are grouped from games that actually bought the same core.
            Rune pages belong to those same build games.
          </p>
        </div>
        <Card>
          <CardContent>
            {builds ? (
              <ChampionBuildDetails data={builds} className="" />
            ) : (
              <p className="text-sm text-muted-foreground">
                Measured build data is temporarily unavailable.
              </p>
            )}
          </CardContent>
        </Card>
      </section>

      <p className="text-xs leading-5 text-muted-foreground">
        These are observed outcomes, not guarantees. Read the{" "}
        <Link href="/methodology" className="underline underline-offset-4">
          methodology
        </Link>{" "}
        for patch promotion, regional pooling and sample-floor rules.
      </p>
    </main>
  );
}
