import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { MatchHistoryPage } from "@/components/deep-history/MatchHistoryPage";
import { rankLabel } from "@/lib/format";
import { riotIdFromPathSegment } from "@/lib/riotId";
import { getServerPlayerCard } from "@/lib/server-api";

type PageParams = Promise<{ id: string }>;

export async function generateMetadata({ params }: { params: PageParams }): Promise<Metadata> {
  const riotId = riotIdFromPathSegment((await params).id);
  if (!riotId) return { title: "Player not found" };
  const card = await getServerPlayerCard(riotId);
  const title = `${riotId} – Match history`;
  const description = card && card.games > 0
    ? `${card.wins}W ${card.losses}L in the last ${card.games} games${card.solo_rank ? ` · ${rankLabel(card.solo_rank)}` : ""}`
    : `League of Legends match history for ${riotId}.`;
  return {
    title,
    description,
    // Player pages are for sharing, not for search: thousands of near-identical
    // pages would only dilute the champion and counter pages.
    robots: { index: false, follow: true },
    openGraph: { title, description, type: "profile" },
    twitter: { card: "summary_large_image", title, description },
  };
}

export default async function PlayerPage({ params }: { params: PageParams }) {
  const riotId = riotIdFromPathSegment((await params).id);
  if (!riotId) notFound();
  return <MatchHistoryPage initialRiotId={riotId} />;
}
