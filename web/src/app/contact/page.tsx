import type { Metadata } from "next";
import Link from "next/link";

import { LegalPage, LegalSection } from "@/components/LegalPage";
import { OPERATOR } from "@/lib/operator";

export const metadata: Metadata = { title: "Contact", description: "How to contact Laning Lab about the site, data corrections, privacy requests, or matchup suggestions.", alternates: { canonical: "/contact" } };

const LINK = "text-foreground underline underline-offset-4";

export default function ContactPage() {
  return (
    <LegalPage title="Contact" summary="Laning Lab is run by one person. Email is the fastest way to reach me." effective={null}>
      <LegalSection title="Email">
        <p><a href={`mailto:${OPERATOR.email}`} className={LINK}>{OPERATOR.email}</a></p>
        <p>Use it for bug reports, wrong or missing data, matchup suggestions, privacy and data requests, and business enquiries. I aim to reply within a few days.</p>
      </LegalSection>
      <LegalSection title="Operator">
        <p>{OPERATOR.name}, {OPERATOR.location}. Laning Lab is an individual project, not a registered company.</p>
      </LegalSection>
      <LegalSection title="Privacy requests">
        <p>For access or deletion requests, include the Riot ID involved. See the <Link href="/data-rights" className={LINK}>data rights page</Link> for what can be deleted today and how ownership is checked.</p>
      </LegalSection>
    </LegalPage>
  );
}
