import type { Metadata } from "next";
import Link from "next/link";

import { LegalPage, LegalSection } from "@/components/LegalPage";

export const metadata: Metadata = { title: "Privacy policy", description: "How Laning Lab collects, uses, retains and deletes player lookup and performance data.", alternates: { canonical: "/privacy" } };

export default function PrivacyPage() {
  return (
    <LegalPage title="Privacy policy" summary="This policy describes the current public lookup service. Riot account linking is not live and will receive a separate review before release.">
      <LegalSection title="Who operates the service">
        <p>Laning Lab is an independently operated service based in Singapore. The legal operator name, service address, and working privacy contact must be published before account creation or Riot Sign On is enabled.</p>
      </LegalSection>
      <LegalSection title="Data used for a player report">
        <p>When you submit a Riot ID, Laning Lab resolves it through Riot to a PUUID and regional route. For Ranked Solo/Duo matches it stores the match identifier, platform, champion, role, result, start time, duration, KDA, CS, vision score, gold, level, final item identifiers, summoner spell identifiers, and rune identifiers. It does not store chat, friends, passwords, payment details, precise location, or the identities of teammates for the player report.</p>
        <p>Lookup jobs store the PUUID, route, tag line, progress, completion state, and whether extended history was requested. The Riot ID-to-PUUID and route caches expire after 30 days.</p>
        <p>When you expand a recent match, the service fetches the ten-player scoreboard from Riot on demand. It is returned to the browser and may remain in an in-process cache for up to 30 seconds, but other players&apos; details are not written to player-history storage.</p>
      </LegalSection>
      <LegalSection title="Purpose and source">
        <p>The data is used only to build the report requested by the visitor, operate and secure the service, diagnose failures, and produce clearly labelled aggregate statistics. Match and account data comes from Riot&apos;s official APIs. Laning Lab does not sell player data or use it for advertising.</p>
      </LegalSection>
      <LegalSection title="Optional performance measurement">
        <p>If you allow performance data, the browser sends LCP, INP, CLS, rating, and the current path to Laning Lab. The application does not attach a Riot ID, PUUID, account identifier, or advertising identifier. Samples are deleted after 30 days. No measurement is sent before opt-in.</p>
      </LegalSection>
      <LegalSection title="Retention and minimisation">
        <p>New player collection keeps only the requested player&apos;s row, not all ten participants. Public lookup data is limited to fields used in the visible report. Completed or failed lookup jobs are deleted after 90 days, player match details after 365 days, and optional performance samples after 30 days.</p>
      </LegalSection>
      <LegalSection title="Service providers and transfers">
        <p>The service uses AWS Lightsail and Amazon S3 in Singapore for hosting and encrypted backups, Riot Games APIs and Data Dragon for game data and static assets, and the domain&apos;s DNS provider. The browser does not load advertising, behavioural analytics, payment, review, chat, or social-login SDKs.</p>
      </LegalSection>
      <LegalSection title="Your choices and rights">
        <p>You may refuse optional performance measurement and reopen Privacy choices from the footer. You may also ask for access, correction, withdrawal, or deletion as described on the <Link href="/data-rights" className="text-foreground underline underline-offset-4">data rights page</Link>. Some public match data may later be collected again if another visitor requests a fresh report.</p>
      </LegalSection>
      <LegalSection title="Children">
        <p>The service is for a general audience and account creation will not be offered to children under 13. No age, parent contact, or child profile is collected today. Before accounts launch, the age screen and any required parent or guardian consent must be implemented and reviewed for each supported jurisdiction.</p>
      </LegalSection>
      <LegalSection title="Security and changes">
        <p>HTTPS is enforced. Application secrets remain server-side, backups are encrypted and restore-tested, and public API requests are rate-limited. No internet service can promise absolute security. Material policy changes will update the effective date and, where required, request a new choice.</p>
      </LegalSection>
    </LegalPage>
  );
}
