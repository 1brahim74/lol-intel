import type { Metadata } from "next";

import { LegalPage, LegalSection } from "@/components/LegalPage";
import { LocalDataControls } from "@/components/LocalDataControls";

export const metadata: Metadata = { title: "Data rights and deletion", description: "Manage local Laning Lab data and learn how player-history deletion requests are handled.", alternates: { canonical: "/data-rights" } };

export default function DataRightsPage() {
  return (
    <LegalPage title="Data rights and deletion" summary="Browser data can be deleted immediately. Server-side player deletion requires identity verification so one player cannot erase another player's report.">
      <LegalSection title="Browser data"><LocalDataControls /></LegalSection>
      <LegalSection title="Server-side player data"><p>Account creation is not live, so Laning Lab cannot yet verify ownership of a Riot account. An unverified deletion button would let anyone repeatedly erase another player&apos;s cached report. A verified access, correction, export, withdrawal, and deletion request flow is therefore a release blocker for Riot Sign On.</p></LegalSection>
      <LegalSection title="What the verified flow will do"><p>After Riot Sign On confirms control of the account, the player will be able to revoke the connection, invalidate all sessions, remove encrypted Riot tokens and rank snapshots, delete viewer match details and lookup jobs, and request an export. Shared anonymous corpus aggregates cannot be separated back into an individual profile.</p></LegalSection>
      <LegalSection title="Business contact required"><p>A working privacy email, legal operator name, and service address have not yet been supplied. Account signup and the server-side deletion form must remain disabled until those details are configured and tested.</p></LegalSection>
    </LegalPage>
  );
}
