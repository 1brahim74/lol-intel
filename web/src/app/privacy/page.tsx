import type { Metadata } from "next";
import Link from "next/link";

import { LegalPage, LegalSection } from "@/components/LegalPage";
import { ADS_SITE_LINKED } from "@/lib/ads";
import { OPERATOR } from "@/lib/operator";

export const metadata: Metadata = { title: "Privacy policy", description: "How Laning Lab collects, uses, retains and deletes player lookup and performance data.", alternates: { canonical: "/privacy" } };

export default function PrivacyPage() {
  return (
    <LegalPage title="Privacy policy" summary="This policy describes the current public lookup service. Riot account linking is not live and will receive a separate review before release.">
      <LegalSection title="Who operates the service">
        <p>Laning Lab is operated by {OPERATOR.name}, an individual based in {OPERATOR.location}, who is responsible for the personal data described here under Singapore&apos;s Personal Data Protection Act. Contact for privacy questions and requests: <a href={`mailto:${OPERATOR.email}`} className="text-foreground underline underline-offset-4">{OPERATOR.email}</a>.</p>
      </LegalSection>
      <LegalSection title="Data used for a player report">
        <p>When you submit a Riot ID, Laning Lab resolves it through Riot to a PUUID and regional route. For matches in any game mode Riot provides (ranked, normal, ARAM, Arena, and others) it stores the match identifier, platform, queue, champion, role, result, start time, duration, KDA, CS, vision score, gold, level, final item identifiers, summoner spell identifiers, and rune identifiers. It does not store chat, friends, passwords, payment details, precise location, or the identities of teammates for the player report.</p>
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
        <p>New player collection keeps only the requested player&apos;s row, not all ten participants. Public lookup data is limited to fields used in the visible report. Completed or failed lookup jobs are deleted after 90 days, player match details after 365 days, and optional performance samples after 30 days. Rank tracking, which is optional and starts only when someone presses the button, checks that player&apos;s rank with Riot about every 10 minutes and when the page opens, keeps the snapshots for up to 90 days, and switches off after 30 days without a visit from the browser that started it. The optional “Wrong? Tell me” form stores the message you write, the page it came from and a contact only if you add one, for 180 days, and is used only to fix mistakes; please do not include personal details. Encrypted backups of the database are kept for about 14 days (daily), 6 weeks (weekly) and 13 months (monthly), so data removed from the live service can remain in a backup for that long; backups are used only to recover from a failure.</p>
      </LegalSection>
      <LegalSection title="Service providers and transfers">
        <p>The service uses AWS Lightsail and Amazon S3 in Singapore for hosting and encrypted backups, Riot Games APIs and Data Dragon for game data and static assets, and the domain&apos;s DNS provider. {ADS_SITE_LINKED ? "On wide screens, statistics pages also load Google AdSense, described below. The browser does not load behavioural analytics, payment, review, chat, or social-login SDKs." : "The browser does not load advertising, behavioural analytics, payment, review, chat, or social-login SDKs."}</p>
      </LegalSection>
      {ADS_SITE_LINKED ? (
        <LegalSection title="Advertising">
          <p>Ads appear only at the sides of statistics pages on wide screens, never on player lookups. They are served by Google AdSense. Third-party vendors, including Google, use cookies to serve ads based on your prior visits to this website and other websites. Google&apos;s use of advertising cookies enables it and its partners to serve ads based on visits to this site and other sites on the internet.</p>
          <p>You can opt out of personalised advertising in <a href="https://www.google.com/settings/ads" className="text-foreground underline underline-offset-4">Google Ads Settings</a>, and opt out of some third-party vendors&apos; use of cookies at <a href="https://www.aboutads.info/choices/" className="text-foreground underline underline-offset-4">aboutads.info</a>. Where the law requires consent, such as in the EEA, the UK, and Switzerland, Google asks for it through a separate consent message before personalised ads are shown. Your Riot ID, PUUID, and match history are never shared with advertisers.</p>
        </LegalSection>
      ) : null}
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
