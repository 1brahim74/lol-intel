import type { Metadata } from "next";
import Link from "next/link";

import { LegalPage, LegalSection } from "@/components/LegalPage";
import { ADS_SITE_LINKED } from "@/lib/ads";

export const metadata: Metadata = { title: "Cookie policy", description: "Laning Lab's necessary browser storage and optional anonymous performance measurement.", alternates: { canonical: "/cookies" } };

export default function CookiesPage() {
  return (
    <LegalPage title="Cookie and local storage policy" summary={ADS_SITE_LINKED ? "Google AdSense sets advertising cookies on statistics pages viewed on wide screens. Optional performance measurement is off until you allow it." : "The site does not use advertising cookies. Optional performance measurement is off until you allow it."}>
      <LegalSection title="Necessary storage"><p>The browser stores your privacy choice so the banner does not ask on every page. If you explicitly select “Remember this Riot ID,” that Riot ID is also stored in your browser. These values are not transmitted merely because they exist in local storage.</p></LegalSection>
      <LegalSection title="Optional performance data"><p>When allowed, the browser sends Core Web Vitals and the page path to Laning Lab&apos;s own API. The service does not use Google Analytics or third-party behavioural analytics.</p></LegalSection>
      {ADS_SITE_LINKED ? <LegalSection title="Advertising cookies"><p>Google AdSense and its partners may set cookies or use similar identifiers to show and measure ads, including personalised ads based on visits to this and other sites. Where the law requires consent, Google&apos;s consent message asks first. Manage personalisation in <a href="https://www.google.com/settings/ads" className="text-foreground underline underline-offset-4">Google Ads Settings</a>; the full details are in the <Link href="/privacy" className="text-foreground underline underline-offset-4">privacy policy</Link>.</p></LegalSection> : null}
      <LegalSection title="Change or clear your choice"><p>Use Privacy choices in the footer to change performance consent. You can also clear this site&apos;s local storage in browser settings. Necessary-only and allow buttons have equal prominence, and optional measurement is never preselected.</p></LegalSection>
    </LegalPage>
  );
}
