import Link from "next/link";

import { ChampionIcon } from "@/components/ChampionIcon";
import type { TierListResponse } from "@/lib/api";
import { championName, championSlug, type ChampionNameMap } from "@/lib/champions";
import { formatPercent } from "@/lib/format";

// How many champions each lane's "strongest right now" list shows.
const SHOWN = 5;

// All ranks for every lane: Master+ alone has too few games per champion for
// a short "strongest" list to be anything but noise.
const LANES = [
  { key: "top", label: "Top", path: "top" },
  { key: "middle", label: "Mid", path: "middle" },
  { key: "jungle", label: "Jungle", path: "jungle" },
] as const;

const SECTIONS = [
  {
    href: "/tier-list",
    title: "Tier list",
    text: "Every champion's win rate for Top, Mid and Jungle on the current patch, with the number of games and a confidence interval on each rate.",
  },
  {
    href: "/counters",
    title: "Counters",
    text: "Pick the champion you are laning against and see which picks have actually beaten it in ranked games, not just which ones look good on paper.",
  },
  {
    href: "/bot-lane",
    title: "Bot Lane",
    text: "ADC and support pairings ranked by how they perform together, plus guides for each support with lane matchups and best partners.",
  },
  {
    href: "/methodology",
    title: "How the numbers work",
    text: "Where the games come from, how rank bands and regions are handled, and when a result is reliable enough to show.",
  },
] as const;

/**
 * The best win rates among the lane's regular picks: only champions played at
 * least as often as the lane's median pick, so a rare off-role pick on a small,
 * lucky sample can't top the list.
 */
function strongest(data: TierListResponse | null) {
  if (!data?.champions.length) return [];
  const games = data.champions.map((entry) => entry.n).sort((a, b) => a - b);
  const median = games[Math.floor(games.length / 2)];
  return data.champions
    .filter((entry) => entry.n >= median)
    .sort((a, b) => b.win_rate - a.win_rate || a.champion_id - b.champion_id)
    .slice(0, SHOWN);
}

/** The home page's server-rendered guide: what the site is, and where to go next. */
export function HomeContent({
  names,
  top,
  middle,
  jungle,
}: {
  names: ChampionNameMap;
  top: TierListResponse | null;
  middle: TierListResponse | null;
  jungle: TierListResponse | null;
}) {
  const lists = { top, middle, jungle };
  const patch = top?.patch ?? middle?.patch ?? jungle?.patch ?? null;

  return (
    <div className="flex w-full max-w-5xl flex-col gap-10 pt-4">
      <section className="max-w-3xl space-y-3 text-sm leading-7 text-muted-foreground">
        <h2 className="text-xl font-semibold text-foreground">What Laning Lab is</h2>
        <p>
          Laning Lab is a free League of Legends stats site. Search any Riot ID above to see
          that player&apos;s ranked match history, or use the tier list, counters and champion
          pages to plan your own games. Every number comes from ranked Solo/Duo games we collect
          ourselves on EUW, Korea and Southeast Asia, and it always shows how many games it is
          based on.
        </p>
        <p>
          Champion pages pair those measured stats with short written guides: what each champion
          is strong and weak at, which team compositions they want, and which picks give them
          trouble. Guides exist for Top, Mid, Jungle and Support.
        </p>
      </section>

      <section className="space-y-4">
        <div className="space-y-1">
          <h2 className="text-xl font-semibold">
            Strongest champions{patch ? ` on patch ${patch}` : " right now"}
          </h2>
          <p className="text-sm text-muted-foreground">
            The highest win rates across all ranks among each lane&apos;s regular picks. Open a
            champion for builds, runes, matchups and tips.
          </p>
        </div>
        <div className="grid gap-4 sm:grid-cols-3">
          {LANES.map((lane) => {
            const entries = strongest(lists[lane.key]);
            return (
              <div key={lane.key} className="space-y-3 rounded-lg border border-border p-4">
                <h3 className="font-semibold">{lane.label}</h3>
                {entries.length ? (
                  <ol className="space-y-2">
                    {entries.map((entry) => {
                      const name = championName(names, entry.champion_id);
                      return (
                        <li key={entry.champion_id} className="flex items-center gap-2 text-sm">
                          <ChampionIcon championId={entry.champion_id} champions={names} size={24} />
                          <Link
                            href={`/champions/${championSlug(name)}/${lane.path}`}
                            className="font-medium underline-offset-4 hover:underline"
                          >
                            {name}
                          </Link>
                          <span className="ml-auto tabular-nums text-muted-foreground">
                            {formatPercent(entry.win_rate)}
                          </span>
                        </li>
                      );
                    })}
                  </ol>
                ) : (
                  <p className="text-sm text-muted-foreground">Still collecting games for this patch.</p>
                )}
              </div>
            );
          })}
        </div>
        <Link href="/tier-list" className="inline-block text-sm font-medium underline underline-offset-4">
          See the full tier list
        </Link>
      </section>

      <section className="space-y-4">
        <h2 className="text-xl font-semibold">Explore</h2>
        <div className="grid gap-4 sm:grid-cols-2">
          {SECTIONS.map((section) => (
            <Link
              key={section.href}
              href={section.href}
              className="space-y-1 rounded-lg border border-border p-4 transition-colors hover:bg-muted/50"
            >
              <h3 className="font-semibold">{section.title}</h3>
              <p className="text-sm leading-6 text-muted-foreground">{section.text}</p>
            </Link>
          ))}
        </div>
      </section>

      <section className="max-w-3xl space-y-3 text-sm leading-7 text-muted-foreground">
        <h2 className="text-xl font-semibold text-foreground">Why trust these numbers</h2>
        <ul className="list-disc space-y-2 pl-5">
          <li>
            Each win rate comes with a 95% confidence interval, so you can tell a real difference
            from a lucky streak.
          </li>
          <li>
            On jungle and support pages, a matchup is only called good or bad when it has at least
            500 games and its interval clears the champion&apos;s own average.
          </li>
          <li>
            A new patch only replaces the old one once it has enough games, so early, noisy results
            never show up as settled.
          </li>
        </ul>
        <p>
          Full details are on the{" "}
          <Link href="/methodology" className="font-medium text-foreground underline underline-offset-4">
            methodology page
          </Link>
          .
        </p>
      </section>
    </div>
  );
}
