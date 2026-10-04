import type { Metadata } from "next";

import { TierListClient } from "@/app/tier-list/TierListClient";
import { fetchChampionNames } from "@/lib/champions";
import { getServerTierList } from "@/lib/server-api";

// Fetch at request time rather than during `next build`, when the production
// API is deliberately unavailable inside the build container. The API result
// itself is cached for five minutes in server-api.ts.
export const dynamic = "force-dynamic";

export async function generateMetadata(): Promise<Metadata> {
  const data = await getServerTierList("TOP", "HIGH", "ALL");
  const patch = data?.patch ? `Patch ${data.patch}` : "Current Patch";
  const title = `LoL Top Lane Tier List – ${patch}, Master+`;
  const description =
    "League of Legends top-lane champion win rates for Master and above, with sample sizes, 95% confidence intervals, builds, runes and patch movement.";

  return {
    title,
    description,
    alternates: { canonical: "/tier-list" },
    openGraph: {
      title,
      description,
      url: "/tier-list",
      type: "website",
    },
    twitter: { card: "summary_large_image", title, description },
  };
}

export default async function TierListPage() {
  const [initialData, initialNames] = await Promise.all([
    getServerTierList("TOP", "HIGH", "ALL"),
    fetchChampionNames(),
  ]);

  return (
    <TierListClient
      initialData={initialData}
      initialNames={initialNames}
    />
  );
}
