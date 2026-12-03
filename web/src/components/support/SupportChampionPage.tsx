import Link from "next/link";

import { ChampionIcon } from "@/components/ChampionIcon";
import { FeedbackButton } from "@/components/FeedbackButton";
import { SideRailAds } from "@/components/ads/SideRailAds";
import { SiteNav } from "@/components/SiteNav";
import { MatchupList, TIP_SECTIONS, patchRange } from "@/components/jungle/JungleChampionPage";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { championName, type ChampionNameMap } from "@/lib/champions";
import { formatSample, formatSignedPoints } from "@/lib/counters";
import { formatPercent } from "@/lib/format";
import type { SupportGuideResponse, SupportPartner } from "@/lib/server-api";

function PartnerList({ partners, names }: { partners: SupportPartner[]; names: ChampionNameMap }) {
  if (partners.length === 0) {
    return <p className="text-sm text-muted-foreground">No duo clearly ahead yet.</p>;
  }
  return (
    <ul className="space-y-2">
      {partners.map((partner) => (
        <li key={partner.adc_id} className="flex items-center gap-3">
          <ChampionIcon championId={partner.adc_id} champions={names} size={28} />
          <span className="font-medium">{championName(names, partner.adc_id)}</span>
          <span className="ml-auto text-right text-xs tabular-nums text-muted-foreground">
            {formatPercent(partner.win_rate)}{" "}
            <span className="text-blue-400">{formatSignedPoints(partner.delta)}</span>
            {" · "}
            {formatSample(partner.n)} games
          </span>
        </li>
      ))}
    </ul>
  );
}

/** A support champion page: measured numbers, hand-written tips, measured lanes and partners. */
export function SupportChampionPage({
  championId,
  names,
  guide,
}: {
  championId: number;
  names: ChampionNameMap;
  guide: SupportGuideResponse | null;
}) {
  const name = championName(names, championId);
  const tips = guide?.tips ?? null;
  const patches = guide ? patchRange(guide.patches) : null;

  return (
    <main className="mx-auto flex w-full max-w-4xl flex-1 flex-col gap-6 px-4 py-10 sm:px-6 lg:py-14">
      <SiteNav />
      <SideRailAds />

      <nav aria-label="Breadcrumb" className="text-xs text-muted-foreground">
        <Link href="/bot-lane" className="underline-offset-4 hover:underline">Bot Lane</Link>
        <span aria-hidden="true"> / </span>
        <span>{name} · Support</span>
      </nav>

      <header className="flex items-center gap-4">
        <ChampionIcon championId={championId} champions={names} size={64} className="rounded-xl" />
        <div className="space-y-1">
          <p className="data-label">Support guide</p>
          <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">{name} Support</h1>
          {patches ? <p className="text-sm text-muted-foreground">{patches[0].toUpperCase() + patches.slice(1)} · all ranks</p> : null}
        </div>
      </header>

      <Card>
        <CardContent>
          {guide && guide.games > 0 ? (
            <dl className="grid gap-4 sm:grid-cols-2">
              <div>
                <dt className="text-xs text-muted-foreground">Win rate</dt>
                <dd className="mt-1 text-xl font-semibold">{formatPercent(guide.win_rate)}</dd>
              </div>
              <div>
                <dt className="text-xs text-muted-foreground">Games</dt>
                <dd className="mt-1 text-xl font-semibold">{formatSample(guide.games)}</dd>
              </div>
            </dl>
          ) : (
            <p className="text-sm text-muted-foreground">No measured support games for {name} yet.</p>
          )}
        </CardContent>
      </Card>

      {tips ? (
        <section aria-labelledby="support-tips-heading" className="space-y-3">
          <h2 id="support-tips-heading" className="text-2xl font-semibold">How {name} plays</h2>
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

      {guide ? (
        <section aria-labelledby="support-matchups-heading" className="space-y-3">
          <div>
            <h2 id="support-matchups-heading" className="text-2xl font-semibold">Lane matchups and partners</h2>
            <p className="text-sm text-muted-foreground">
              Only pairs with {formatSample(guide.minimum_games)}+ games whose result clearly differs from {name}&apos;s own{" "}
              {formatPercent(guide.win_rate)} are listed.
            </p>
          </div>
          <Card>
            <CardContent className="grid gap-6 sm:grid-cols-2">
              <MatchupList title="Hardest supports" matchups={guide.hardest} names={names} role="support" />
              <MatchupList title="Easiest supports" matchups={guide.best} names={names} role="support" />
              <div className="space-y-2 sm:col-span-2 sm:max-w-[calc(50%-0.75rem)]">
                <h3 className="text-sm font-semibold">Best ADC partners</h3>
                <PartnerList partners={guide.partners ?? []} names={names} />
              </div>
            </CardContent>
          </Card>
        </section>
      ) : null}

      <div className="flex flex-wrap items-start gap-x-4 gap-y-2 text-xs text-muted-foreground">
        <Link href="/bot-lane" className="underline underline-offset-4">Best supports for every ADC</Link>
        <Link href="/methodology" className="underline underline-offset-4">How this works</Link>
        <FeedbackButton context={`${name} support guide`} />
      </div>
    </main>
  );
}
