import type { Metadata } from "next";

import { LegalPage, LegalSection } from "@/components/LegalPage";
import { LocalDataControls } from "@/components/LocalDataControls";
import { OPERATOR } from "@/lib/operator";

export const metadata: Metadata = { title: "Data rights and deletion", description: "Manage local Laning Lab data and learn how player-history deletion requests are handled.", alternates: { canonical: "/data-rights" } };

export default function DataRightsPage() {
  return (
    <LegalPage title="Data rights and deletion" summary="Browser data can be deleted immediately. Server-side player deletion requires identity verification so one player cannot erase another player's report.">
      <LegalSection title="Browser data"><LocalDataControls /></LegalSection>
      <LegalSection title="Server-side player data"><p>Account creation is not live, so Laning Lab cannot yet verify ownership of a Riot account. An unverified deletion button would let anyone repeatedly erase another player&apos;s cached report. A verified access, correction, export, withdrawal, and deletion request flow is therefore a release blocker for Riot Sign On.</p></LegalSection>
      <LegalSection title="What the verified flow will do"><p>After Riot Sign On confirms control of the account, the player will be able to revoke the connection, invalidate all sessions, remove encrypted Riot tokens and rank snapshots, delete viewer match details and lookup jobs, and request an export. Shared anonymous corpus aggregates cannot be separated back into an individual profile.</p></LegalSection>
      <LegalSection title="Requests by email"><p>Until verified self-service deletion exists, email <a href={`mailto:${OPERATOR.email}`} className="text-foreground underline underline-offset-4">{OPERATOR.email}</a> with the Riot ID involved. Before deleting server-side data, you may be asked to prove control of the account, for example by temporarily changing your in-game profile icon, so that one player cannot erase another player&apos;s report.</p></LegalSection>
    </LegalPage>
  );
}
