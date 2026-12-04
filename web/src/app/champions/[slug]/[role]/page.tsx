import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import { ChampionIcon } from "@/components/ChampionIcon";
import { ChampionTipsSection } from "@/components/ChampionTipsSection";
import { FeedbackButton } from "@/components/FeedbackButton";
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
import { JungleChampionPage } from "@/components/jungle/JungleChampionPage";
import { SupportChampionPage } from "@/components/support/SupportChampionPage";
import {
  getServerChampionBuilds,
  getServerChampionTips,
  getServerCounters,
  getServerJungleGuide,
  getServerSupportGuide,
  getServerTierList,
} from "@/lib/server-api";
import type { CountersResponse, TierListResponse } from "@/lib/api";

export const dynamic = "force-dynamic";

type PageParams = Promise<{ slug: string; role: string }>;

function parseRole(value: string): CounterRole | null {
  if (value === "top") return "TOP";
  if (value === "middle") return "MIDDLE";
  return null;
}

/**
 * One measured sentence for the top of the page (and its search snippet):
 * where the champion ranks, its rate and sample, and who beats it most.
 * Nothing here is written by hand; with no data there is no sentence.
 */
function championSummary(
  name: string,
  championId: number,
  lane: string,
  tierList: TierListResponse | null,
  counters: CountersResponse | null,
  names: ChampionNameMap
): { text: string; threats: { id: number; name: string }[] } | null {
  const ranked = tierList?.champions ?? [];
  const index = ranked.findIndex((entry) => entry.champion_id === championId);
  if (index < 0 || !tierList?.patch) return null;
  const stat = ranked[index];
  const change =
    stat.delta === null ? "" : `, ${formatSignedPoints(stat.delta)} since patch ${tierList.previous_patch}`;
  const threats = (counters?.counters ?? [])
    .filter((candidate) => candidate.selected_matchup !== null)
    .slice(0, 3)
    .map((candidate) => ({ id: candidate.champion_id, name: championName(names, candidate.champion_id) }));
  return {
    text: `${name} ranks #${index + 1} of ${ranked.length} ${lane.toLowerCase()} champions in Master+ on patch ${tierList.patch}, winning ${formatPercent(stat.win_rate)} of ${formatSample(stat.n)} games${change}.`,
    threats,
  };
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
  if (roleParam === "jungle") return jungleMetadata(slug);
  if (roleParam === "support") return supportMetadata(slug);
  const role = parseRole(roleParam);
  const names = await fetchChampionNames();
  const champion = findChampion(names, slug);
  if (!role || !champion) return { title: "Champion not found" };

  const [championIdText, info] = champion;
  const [builds, tierList, counters] = await Promise.all([
    getServerChampionBuilds(role, Number(championIdText)),
    getServerTierList(role, "HIGH", "ALL"),
    getServerCounters(Number(championIdText), role, "HIGH"),
  ]);
  const patch = builds?.patch ? `Patch ${builds.patch}` : "Current Patch";
  const lane = `${roleLabel(role)} Lane`;
  const title = `${info.name} ${lane} Build & Runes | ${patch}`;
  const summary = championSummary(info.name, Number(championIdText), lane, tierList, counters, names);
  const description = summary
    ? `${summary.text}${summary.threats.length ? ` Top counters: ${summary.threats.map((threat) => threat.name).join(", ")}.` : ""} Measured builds and runes.`
    : `Measured ${info.name} ${lane.toLowerCase()} builds, rune pages, item timings and win-rate confidence intervals from Master+ ranked games.`;
  const canonical = `/champions/${slug}/${roleParam}`;

  return {
    title,
    description,
    alternates: { canonical },
    openGraph: { title, description, url: canonical, type: "website" },
    twitter: { card: "summary_large_image", title, description },
  };
}

async function jungleMetadata(slug: string): Promise<Metadata> {
  const names = await fetchChampionNames();
  const champion = findChampion(names, slug);
  if (!champion) return { title: "Champion not found" };
  const [championIdText, info] = champion;
  const guide = await getServerJungleGuide(Number(championIdText));
  const title = `${info.name} Jungle Guide: Strengths, Weaknesses & Matchups`;
  const description = guide?.tips
    ? `${guide.tips.strengths[0]} Measured ${info.name} jungle win rate and matchups from ranked games.`
    : `Measured ${info.name} jungle win rate and matchups from ranked games.`;
  const canonical = `/champions/${slug}/jungle`;
  return {
    title,
    description,
    alternates: { canonical },
    openGraph: { title, description, url: canonical, type: "website" },
    twitter: { card: "summary_large_image", title, description },
  };
}

async function supportMetadata(slug: string): Promise<Metadata> {
  const names = await fetchChampionNames();
  const champion = findChampion(names, slug);
  if (!champion) return { title: "Champion not found" };
  const [championIdText, info] = champion;
  const guide = await getServerSupportGuide(Number(championIdText));
  const title = `${info.name} Support Guide: Strengths, Weaknesses & Best ADCs`;
  const description = guide?.tips
    ? `${guide.tips.strengths[0]} Measured ${info.name} support win rate, lane matchups and ADC partners from ranked games.`
    : `Measured ${info.name} support win rate, lane matchups and ADC partners from ranked games.`;
  const canonical = `/champions/${slug}/support`;
  return {
    title,
    description,
    alternates: { canonical },
    openGraph: { title, description, url: canonical, type: "website" },
    twitter: { card: "summary_large_image", title, description },
  };
}

// A support page without tips needs this many measured support games.
const SUPPORT_PAGE_MIN_GAMES = 1000;

export default async function ChampionPage({ params }: { params: PageParams }) {
  const { slug, role: roleParam } = await params;
  if (roleParam === "jungle") {
    const names = await fetchChampionNames();
    const champion = findChampion(names, slug);
    if (!champion) notFound();
    const championId = Number(champion[0]);
    const [tierList, guide, builds] = await Promise.all([
      getServerTierList("JUNGLE", "ALL", "ALL"),
      getServerJungleGuide(championId),
      getServerChampionBuilds("JUNGLE", championId),
    ]);
    // A champion nobody plays in the jungle has no page there.
    if (!guide?.tips && !tierList?.champions.some((entry) => entry.champion_id === championId)) notFound();
    return <JungleChampionPage championId={championId} names={names} tierList={tierList} guide={guide} builds={builds} />;
  }
  if (roleParam === "support") {
    const names = await fetchChampionNames();
    const champion = findChampion(names, slug);
    if (!champion) notFound();
    const championId = Number(champion[0]);
    const guide = await getServerSupportGuide(championId);
    // A champion nobody plays as support has no page there.
    if (guide && !guide.tips && guide.games < SUPPORT_PAGE_MIN_GAMES) notFound();
    return <SupportChampionPage championId={championId} names={names} guide={guide} />;
  }
  const role = parseRole(roleParam);
  if (!role) notFound();

  const names = await fetchChampionNames();
  const champion = findChampion(names, slug);
  if (!champion) notFound();
  const championId = Number(champion[0]);
  const name = championName(names, championId);

  const [tierList, builds, counters, tipsResponse] = await Promise.all([
    getServerTierList(role, "HIGH", "ALL"),
    getServerChampionBuilds(role, championId),
    getServerCounters(championId, role, "HIGH"),
    getServerChampionTips(role, championId),
  ]);
  const tips = tipsResponse?.tips ?? null;
  const summary = championSummary(name, championId, `${roleLabel(role)} Lane`, tierList, counters, names);
  const stat = tierList?.champions.find(
    (entry) => entry.champion_id === championId
  );
  const lane = `${roleLabel(role)} Lane`;
  const canonical = `https://laning.gg/champions/${slug}/${roleParam}`;
  const jsonLd = {
    "@context": "https://schema.org",
    "@type": "WebPage",
    name: `${name} ${lane} build and runes`,
    url: canonical,
    description: `Measured ${name} ${lane.toLowerCase()} statistics, builds, runes and item timings from Master+ ranked games.`,
    isPartOf: {
      "@type": "WebSite",
      name: "Laning Lab",
      url: "https://laning.gg",
    },
    breadcrumb: {
      "@type": "BreadcrumbList",
      itemListElement: [
        {
          "@type": "ListItem",
          position: 1,
          name: "LoL Stats",
          item: "https://laning.gg/",
        },
        {
          "@type": "ListItem",
          position: 2,
          name: "LoL Tier List",
          item: "https://laning.gg/tier-list",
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

      {summary ? (
        <p className="max-w-3xl text-sm leading-6 text-muted-foreground">
          {summary.text}
          {summary.threats.length > 0 ? (
            <>
              {" "}Top counters:{" "}
              {summary.threats.map((threat, index) => (
                <span key={threat.id}>
                  {index > 0 ? ", " : ""}
                  <Link
                    href={`/champions/${championSlug(threat.name)}/${roleParam}`}
                    className="text-foreground underline-offset-4 hover:underline"
                  >
                    {threat.name}
                  </Link>
                </span>
              ))}
              . <Link href={`/counters/${slug}/${roleParam}`} className="text-foreground underline-offset-4 hover:underline">All {name} counters</Link>.
            </>
          ) : null}
        </p>
      ) : null}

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

      {tips ? <ChampionTipsSection name={name} tips={tips} /> : null}

      <section aria-labelledby="measured-builds-heading" className="space-y-3">
        <div>
          <h2 id="measured-builds-heading" className="text-2xl font-semibold">
            Measured builds and rune pages
          </h2>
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

      <div className="flex flex-wrap items-start gap-x-4 gap-y-2 text-xs text-muted-foreground">
        <Link href="/methodology" className="underline underline-offset-4">
          How this works
        </Link>
        <FeedbackButton context={`${name} ${lane.toLowerCase()} build`} />
      </div>
    </main>
  );
}
