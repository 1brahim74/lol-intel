import type { Metadata } from "next";
import Link from "next/link";

import { ChampionIcon } from "@/components/ChampionIcon";
import { FeedbackButton } from "@/components/FeedbackButton";
import { SideRailAds } from "@/components/ads/SideRailAds";
import { SiteNav } from "@/components/SiteNav";
import { championName, championSlug, fetchChampionNames } from "@/lib/champions";
import { formatSample, formatSignedPoints } from "@/lib/counters";
import { formatPercent } from "@/lib/format";
import { getServerBotDuos, getServerSupportGuideIds, type BotDuosResponse } from "@/lib/server-api";

// Read at request time; the API answer itself is cached for five minutes.
export const dynamic = "force-dynamic";

function patchRange(data: BotDuosResponse | null): string {
  const patches = data?.patches ?? [];
  if (patches.length === 0) return "Current patches";
  const sorted = [...patches].sort((a, b) => a.localeCompare(b, undefined, { numeric: true }));
  return sorted.length === 1 ? `Patch ${sorted[0]}` : `Patches ${sorted[0]}–${sorted[sorted.length - 1]}`;
}

export async function generateMetadata(): Promise<Metadata> {
  const data = await getServerBotDuos();
  const title = `Best Supports for Every ADC | ${patchRange(data)}`;
  const description =
    "Which support wins most with each League of Legends ADC, from ranked bot-lane games, ranked by what the sample can support.";
  return {
    title,
    description,
    alternates: { canonical: "/bot-lane" },
    openGraph: { title, description, url: "/bot-lane", type: "website" },
    twitter: { card: "summary_large_image", title, description },
  };
}

export default async function BotLanePage() {
  const [data, names, supportIds] = await Promise.all([
    getServerBotDuos(),
    fetchChampionNames(),
    getServerSupportGuideIds(),
  ]);
  const guided = new Set(supportIds ?? []);
  const guideList = [...guided].sort((a, b) => championName(names, a).localeCompare(championName(names, b)));

  return (
    <main className="mx-auto flex w-full max-w-4xl flex-1 flex-col gap-6 px-4 py-10 sm:px-6 lg:py-14">
      <SiteNav />
      <SideRailAds />

      <header className="space-y-1">
        <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">Bot Lane</h1>
        <p className="text-sm text-muted-foreground">
          Best supports for each ADC · {patchRange(data)} · {data?.minimum_games ?? 500}+ games per duo
        </p>
      </header>

      {!data ? (
        <p className="data-panel px-4 py-6 text-sm text-muted-foreground">
          Bot-lane data is unavailable right now. Try again in a moment.
        </p>
      ) : data.adcs.length === 0 ? (
        <p className="data-panel px-4 py-6 text-sm text-muted-foreground">
          No duo has enough games on these patches yet.
        </p>
      ) : (
        <ol className="space-y-3">
          {data.adcs.map((adc) => (
            <li key={adc.adc_id} className="data-panel grid gap-3 px-4 py-3 sm:grid-cols-[13rem_minmax(0,1fr)] sm:items-center">
              <div className="flex items-center gap-3">
                <ChampionIcon championId={adc.adc_id} champions={names} size={40} />
                <div>
                  <h2 className="font-semibold">{championName(names, adc.adc_id)}</h2>
                  <p className="text-xs tabular-nums text-muted-foreground">
                    {formatPercent(adc.win_rate)} · {formatSample(adc.games)} games
                  </p>
                </div>
              </div>
              <ul className="grid grid-cols-[repeat(auto-fill,minmax(9rem,1fr))] gap-2">
                {adc.supports.map((support) => (
                  <li
                    key={support.support_id}
                    className="flex min-w-0 items-center gap-2 rounded-sm border border-border bg-muted/20 px-2 py-1.5"
                    title={`${formatSample(support.n)} games together`}
                  >
                    <ChampionIcon championId={support.support_id} champions={names} size={28} />
                    <div className="min-w-0 leading-tight">
                      {guided.has(support.support_id) ? (
                        <Link
                          href={`/champions/${championSlug(championName(names, support.support_id))}/support`}
                          className="block truncate text-sm font-medium underline-offset-4 hover:underline"
                        >
                          {championName(names, support.support_id)}
                        </Link>
                      ) : (
                        <p className="truncate text-sm font-medium">{championName(names, support.support_id)}</p>
                      )}
                      <p className="text-xs tabular-nums text-muted-foreground">
                        {formatPercent(support.win_rate)}{" "}
                        <span className={support.delta >= 0 ? "text-blue-400" : "text-red-400"}>
                          {formatSignedPoints(support.delta)}
                        </span>
                      </p>
                    </div>
                  </li>
                ))}
              </ul>
            </li>
          ))}
        </ol>
      )}

      {guideList.length > 0 ? (
        <section aria-labelledby="support-guides-heading" className="space-y-2">
          <h2 id="support-guides-heading" className="text-lg font-semibold">Support guides</h2>
          <ul className="flex flex-wrap gap-1.5">
            {guideList.map((id) => (
              <li key={id}>
                <Link
                  href={`/champions/${championSlug(championName(names, id))}/support`}
                  title={championName(names, id)}
                  aria-label={`${championName(names, id)} support guide`}
                  className="block rounded-sm ring-offset-background hover:ring-2 hover:ring-ring"
                >
                  <ChampionIcon championId={id} champions={names} size={36} />
                </Link>
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      <p className="text-xs text-muted-foreground">
        Ranked by the low end of each duo&apos;s 95% interval, so a small lucky sample cannot top the list. The
        change is against the ADC&apos;s win rate with every support.
      </p>
      <FeedbackButton context="Bot lane duos" />
    </main>
  );
}
