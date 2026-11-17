// Ads are off unless both values are compiled in at build time. A malformed
// value disables ads rather than loading a script for the wrong publisher.
const CLIENT = process.env.NEXT_PUBLIC_ADSENSE_CLIENT ?? "";
const SIDE_SLOT = process.env.NEXT_PUBLIC_ADSENSE_SIDE_SLOT ?? "";

export const ADSENSE_CLIENT = /^ca-pub-\d{16}$/.test(CLIENT) ? CLIENT : "";
export const ADSENSE_SIDE_SLOT = /^\d{6,20}$/.test(SIDE_SLOT) ? SIDE_SLOT : "";
export const ADS_ENABLED = Boolean(ADSENSE_CLIENT && ADSENSE_SIDE_SLOT);
/**
 * True as soon as the publisher id is set, before any ad slot exists. AdSense
 * only creates ad slots after it approves the site, and it approves the site by
 * finding the publisher id on it, so the verification tag, ads.txt and the
 * advertising disclosures follow this switch while the ads follow ADS_ENABLED.
 */
export const ADS_SITE_LINKED = Boolean(ADSENSE_CLIENT);

/** ads.txt publisher id: "ca-pub-123" -> "pub-123". */
export const ADSENSE_PUBLISHER_ID = ADSENSE_CLIENT.replace(/^ca-/, "");
