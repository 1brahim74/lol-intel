import { ADS_SITE_LINKED, ADSENSE_PUBLISHER_ID } from "@/lib/ads";

export const dynamic = "force-static";

// Google's fixed certification authority id for AdSense sellers.
const GOOGLE_TAG_ID = "f08c47fec0942fa0";

export function GET() {
  if (!ADS_SITE_LINKED) return new Response("Not found", { status: 404 });
  return new Response(`google.com, ${ADSENSE_PUBLISHER_ID}, DIRECT, ${GOOGLE_TAG_ID}\n`, {
    headers: { "Content-Type": "text/plain; charset=utf-8" },
  });
}
