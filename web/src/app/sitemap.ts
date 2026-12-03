import type { MetadataRoute } from "next";

import { championName, championSlug, fetchChampionNames } from "@/lib/champions";
import {
  getServerCounterShortcuts,
  getServerPublishedCounterIds,
  getServerSupportGuideIds,
  getServerTierList,
} from "@/lib/server-api";

const SITE_URL = "https://laning.gg";
export const dynamic = "force-dynamic";

export default async function sitemap(): Promise<MetadataRoute.Sitemap> {
  const generatedAt = new Date();
  const [names, top, middle, jungle, topOpponents, middleOpponents, topPublished, middlePublished, supportIds] = await Promise.all([
    fetchChampionNames(),
    getServerTierList("TOP", "HIGH", "ALL"),
    getServerTierList("MIDDLE", "HIGH", "ALL"),
    getServerTierList("JUNGLE", "ALL", "ALL"),
    getServerCounterShortcuts("TOP", "HIGH"),
    getServerCounterShortcuts("MIDDLE", "HIGH"),
    getServerPublishedCounterIds("TOP"),
    getServerPublishedCounterIds("MIDDLE"),
    getServerSupportGuideIds(),
  ]);
  const staticPages: MetadataRoute.Sitemap = [
    {
      url: `${SITE_URL}/`,
      changeFrequency: "weekly",
      priority: 0.8,
    },
    {
      url: `${SITE_URL}/tier-list`,
      lastModified: top?.refreshed_at ?? generatedAt,
      changeFrequency: "daily",
      priority: 1,
    },
    {
      url: `${SITE_URL}/bot-lane`,
      changeFrequency: "daily",
      priority: 0.8,
    },
    {
      url: `${SITE_URL}/counters`,
      lastModified: top?.refreshed_at ?? middle?.refreshed_at ?? generatedAt,
      changeFrequency: "daily",
      priority: 0.9,
    },
    {
      url: `${SITE_URL}/methodology`,
      changeFrequency: "monthly",
      priority: 0.6,
    },
    ...["about", "contact", "privacy", "terms", "cookies", "data-rights", "licenses"].map(
      (path) => ({
        url: `${SITE_URL}/${path}`,
        changeFrequency: "monthly" as const,
        priority: 0.3,
      })
    ),
  ];

  const championPages: MetadataRoute.Sitemap = [];
  for (const [role, data] of [["top", top], ["middle", middle], ["jungle", jungle]] as const) {
    for (const entry of data?.champions ?? []) {
      championPages.push({
        url: `${SITE_URL}/champions/${championSlug(championName(names, entry.champion_id))}/${role}`,
        lastModified: data?.refreshed_at ?? generatedAt,
        changeFrequency: "daily",
        priority: 0.7,
      });
    }
  }

  for (const championId of supportIds ?? []) {
    championPages.push({
      url: `${SITE_URL}/champions/${championSlug(championName(names, championId))}/support`,
      changeFrequency: "daily",
      priority: 0.7,
    });
  }

  const counterPages: MetadataRoute.Sitemap = [];
  for (const [role, shortcuts, roleData, published] of [
    ["top", topOpponents, top, topPublished],
    ["middle", middleOpponents, middle, middlePublished],
  ] as const) {
    // A counters page with no pick to list is thin content: it stays out of the
    // sitemap (and is marked noindex) until data arrives. If the list cannot be
    // read, list none rather than guess.
    const publishable = new Set(published ?? []);
    const ids = new Set(
      [
        ...(shortcuts?.champion_ids ?? []),
        ...(shortcuts?.pair_ready_champion_ids ?? []),
      ].filter((id) => publishable.has(id))
    );
    for (const championId of ids) {
      counterPages.push({
        url: `${SITE_URL}/counters/${championSlug(championName(names, championId))}/${role}`,
        lastModified: roleData?.refreshed_at ?? generatedAt,
        changeFrequency: "daily",
        priority: 0.8,
      });
    }
  }

  return [...staticPages, ...championPages, ...counterPages];
}
