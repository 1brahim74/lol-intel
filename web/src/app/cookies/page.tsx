import type { Metadata } from "next";

import { LegalPage, LegalSection } from "@/components/LegalPage";

export const metadata: Metadata = { title: "Cookie policy", description: "Laning Lab's necessary browser storage and optional anonymous performance measurement.", alternates: { canonical: "/cookies" } };

export default function CookiesPage() {
  return (
    <LegalPage title="Cookie and local storage policy" summary="The site does not use advertising cookies. Optional performance measurement is off until you allow it.">
      <LegalSection title="Necessary storage"><p>The browser stores your privacy choice so the banner does not ask on every page. If you explicitly select “Remember this Riot ID,” that Riot ID is also stored in your browser. These values are not transmitted merely because they exist in local storage.</p></LegalSection>
      <LegalSection title="Optional performance data"><p>When allowed, the browser sends Core Web Vitals and the page path to Laning Lab&apos;s own API. The service does not use Google Analytics, advertising pixels, cross-site identifiers, or third-party behavioural analytics.</p></LegalSection>
      <LegalSection title="Change or clear your choice"><p>Use Privacy choices in the footer to change performance consent. You can also clear this site&apos;s local storage in browser settings. Necessary-only and allow buttons have equal prominence, and optional measurement is never preselected.</p></LegalSection>
    </LegalPage>
  );
}
