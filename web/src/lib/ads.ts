// Ads are off unless both values are compiled in at build time. A malformed
// value disables ads rather than loading a script for the wrong publisher.
const CLIENT = process.env.NEXT_PUBLIC_ADSENSE_CLIENT ?? "";
const SIDE_SLOT = process.env.NEXT_PUBLIC_ADSENSE_SIDE_SLOT ?? "";

export const ADSENSE_CLIENT = /^ca-pub-\d{16}$/.test(CLIENT) ? CLIENT : "";
export const ADSENSE_SIDE_SLOT = /^\d{6,20}$/.test(SIDE_SLOT) ? SIDE_SLOT : "";
export const ADS_ENABLED = Boolean(ADSENSE_CLIENT && ADSENSE_SIDE_SLOT);

/** ads.txt publisher id: "ca-pub-123" -> "pub-123". */
export const ADSENSE_PUBLISHER_ID = ADSENSE_CLIENT.replace(/^ca-/, "");
