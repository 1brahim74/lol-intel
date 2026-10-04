import type { Metadata } from "next";

import { SiteNav } from "@/components/SiteNav";

export const metadata: Metadata = {
  title: "LoL Statistics Methodology",
  description:
    "How Laning Lab collects ranked League of Legends games, defines skill bands, handles regions and patches, and decides when a statistic is reliable enough to show.",
  alternates: { canonical: "/methodology" },
  openGraph: {
    title: "Laning Lab statistics methodology",
    description:
      "Corpus scope, rank bands, patch handling, regional pooling and confidence intervals.",
    url: "/methodology",
  },
};

export default function MethodologyPage() {
  return (
    <main className="mx-auto flex w-full max-w-3xl flex-1 flex-col gap-8 px-4 py-10 sm:px-6 lg:py-14">
      <SiteNav />

      <header className="space-y-3">
        <p className="text-xs font-medium uppercase tracking-[0.18em] text-emerald-400">
          Transparent by design
        </p>
        <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">
          How Laning Lab makes its statistics
        </h1>
        <p className="text-base leading-7 text-muted-foreground">
          Every published rate keeps its patch, role, rank band, region, game
          count and uncertainty attached. The site withholds thin results
          instead of presenting small samples as settled facts.
        </p>
      </header>

      <article className="space-y-8 text-sm leading-7 text-muted-foreground">
        <section className="space-y-2">
          <h2 className="text-xl font-semibold text-foreground">Corpus scope</h2>
          <p>
            The corpus contains ranked Solo/Duo games discovered from players
            on the supported Riot platforms. Current lane statistics cover Top
            and Middle. A match is assigned to one lane from Riot&apos;s recorded
            team position, and viewer lookups are kept separate from the
            baseline corpus.
          </p>
        </section>

        <section className="space-y-2">
          <h2 className="text-xl font-semibold text-foreground">Skill bands</h2>
          <p>
            Low is Gold through Platinum, Mid is Emerald through Diamond, and
            High is Master and above. “All ranks” combines the underlying wins
            and games from all three bands, then recomputes the rate and
            confidence interval; it never averages three rounded percentages.
          </p>
        </section>

        <section className="space-y-2">
          <h2 className="text-xl font-semibold text-foreground">Regions</h2>
          <p>
            Named-server tier lists use only that platform&apos;s games. “All
            servers” uses EUW and Korea together when their champion results
            agree closely enough under the project&apos;s equivalence test. When
            they do not, the interface labels the regional sensitivity rather
            than hiding it.
          </p>
        </section>

        <section className="space-y-2">
          <h2 className="text-xl font-semibold text-foreground">Patch rollover</h2>
          <p>
            New-patch games begin collecting immediately, but the previous
            mature patch remains live until the new patch has at least 25,000
            EUW-and-KR corpus games in each skill band. Promotion is atomic, so
            one page never mixes a mature champion from one patch with a thin
            champion from another. The previous patch remains available for
            the change column.
          </p>
        </section>

        <section className="space-y-2">
          <h2 className="text-xl font-semibold text-foreground">Uncertainty</h2>
          <p>
            Win rates are accompanied by a 95% confidence interval and the
            number of games behind the estimate. Patch movement is marked as a
            real increase or decrease only when the interval on the difference
            excludes zero. A large-looking move from a small sample therefore
            remains explicitly uncertain.
          </p>
        </section>

        <section className="space-y-2">
          <h2 className="text-xl font-semibold text-foreground">Builds and runes</h2>
          <p>
            Builds and runes come from measured High-band games for the chosen
            champion. Purchase events are grouped into observed cores and
            timelines. The site reports the sample and does not claim one
            build is better when the observed outcomes do not separate at the
            available sample size.
          </p>
        </section>
      </article>

      <footer className="border-t pt-4 text-xs leading-5 text-muted-foreground">
        Laning Lab is an independent project and is not endorsed by or
        affiliated with Riot Games. Champion names, portraits and game data
        originate from Riot&apos;s public services and Data Dragon.
      </footer>
    </main>
  );
}
