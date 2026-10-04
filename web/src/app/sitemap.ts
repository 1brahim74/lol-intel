import type { MetadataRoute } from "next";

const SITE_URL = "https://laninglab.com";
const deployedAt = new Date();

export default function sitemap(): MetadataRoute.Sitemap {
  return [
    {
      url: `${SITE_URL}/`,
      lastModified: deployedAt,
      changeFrequency: "weekly",
      priority: 0.8,
    },
    {
      url: `${SITE_URL}/tier-list`,
      lastModified: deployedAt,
      changeFrequency: "daily",
      priority: 1,
    },
    {
      url: `${SITE_URL}/counters`,
      lastModified: deployedAt,
      changeFrequency: "daily",
      priority: 0.9,
    },
    {
      url: `${SITE_URL}/methodology`,
      lastModified: deployedAt,
      changeFrequency: "monthly",
      priority: 0.6,
    },
  ];
}
