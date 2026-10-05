import type { Metadata } from "next";

import { LegalPage, LegalSection } from "@/components/LegalPage";

export const metadata: Metadata = { title: "Refund policy", description: "Laning Lab is currently free and does not take payments.", alternates: { canonical: "/refunds" } };

export default function RefundsPage() {
  return (
    <LegalPage title="Refund policy" summary="Laning Lab does not currently sell anything or collect payment details.">
      <LegalSection title="Current service"><p>There are no charges, subscriptions, in-app purchases, trials that convert to paid plans, or hidden fees. Because no payment is collected, there is currently nothing to refund.</p></LegalSection>
      <LegalSection title="Before any paid feature launches"><p>This page will be replaced with the full price, billing interval, cancellation method, refund eligibility, processing time, and business contact before a checkout is enabled. Paid access will not begin through a preselected option or an unclear renewal flow.</p></LegalSection>
    </LegalPage>
  );
}
