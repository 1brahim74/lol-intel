import type { Metadata } from "next";

import { LegalPage, LegalSection } from "@/components/LegalPage";
import { ADS_SITE_LINKED } from "@/lib/ads";
import { OPERATOR } from "@/lib/operator";

export const metadata: Metadata = { title: "Terms of service", description: "Terms for using Laning Lab's free League of Legends statistics service.", alternates: { canonical: "/terms" } };

export default function TermsPage() {
  return (
    <LegalPage title="Terms of service" summary="Plain terms for the current free statistics service. There is no paid plan or account system today.">
      <LegalSection title="Who you are dealing with"><p>Laning Lab is provided by {OPERATOR.name}, an individual in {OPERATOR.location}. Contact: <a href={`mailto:${OPERATOR.email}`} className="text-foreground underline underline-offset-4">{OPERATOR.email}</a>. These terms are governed by the laws of Singapore.</p></LegalSection>
      <LegalSection title="Using Laning Lab"><p>You may use the site for lawful personal analysis. Do not overload, scrape around technical limits, probe for secrets, interfere with other users, impersonate another person, or use the service to harass players.</p></LegalSection>
      <LegalSection title="Statistics are descriptive"><p>Results describe observed games and are not promises, professional advice, or guarantees of future performance. Samples, confidence intervals, patch, rank band, lane, and region are part of the result.</p></LegalSection>
      <LegalSection title="Riot services and intellectual property"><p>Laning Lab depends on Riot services that may change or become unavailable. Riot Games owns its trademarks, game data, and associated properties. Use of Riot static assets follows Riot&apos;s developer policies and does not imply endorsement.</p></LegalSection>
      <LegalSection title="Availability"><p>The service may be changed, suspended, or discontinued. Reasonable care is taken with backups and operations, but uninterrupted availability is not guaranteed.</p></LegalSection>
      <LegalSection title="Accounts and age"><p>Accounts and Riot Sign On are not currently available. If introduced, users must be at least 13 and must have parent or guardian permission where the law requires it. Separate account and session terms will be presented before creation.</p></LegalSection>
      <LegalSection title="No hidden commercial terms"><p>The current service is free. There are no subscriptions, trials, checkout fees, affiliate placements, paid rankings, or sponsored recommendations.{ADS_SITE_LINKED ? " Ads, where shown, are labelled and never influence statistics or rankings." : ""} Any future paid feature will show its complete price and renewal terms before purchase.</p></LegalSection>
      <LegalSection title="Changes"><p>Material changes will be dated and published here. Continued use after a non-consent-based operational change means the current terms apply; a new privacy purpose will request a separate choice where required.</p></LegalSection>
    </LegalPage>
  );
}
