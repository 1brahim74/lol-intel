import type { Metadata } from "next";

import { LegalPage, LegalSection } from "@/components/LegalPage";

export const metadata: Metadata = { title: "Licences and assets", description: "Licensing sources for fonts, software, Riot static data and images used by Laning Lab.", alternates: { canonical: "/licenses" } };

export default function LicensesPage() {
  return (
    <LegalPage title="Licences and assets" summary="A practical inventory of the fonts, images, icons and software visible in the product.">
      <LegalSection title="Game data and images"><p>Champion, item, rune, and spell identifiers and approved static game assets come from Riot Games APIs and Data Dragon under Riot&apos;s developer policies. Riot Games retains ownership of its intellectual property.</p></LegalSection>
      <LegalSection title="Typography"><p>The interface uses Geist, bundled with the application rather than loaded from a third-party font server. Geist is distributed under the SIL Open Font License.</p></LegalSection>
      <LegalSection title="Interface software"><p>The application uses Next.js, React, Tailwind CSS, Base UI, Recharts, and limited Lucide icons under their respective open-source licences. Icons are used only where they communicate a function or state.</p></LegalSection>
      <LegalSection title="Original material"><p>Laning Lab&apos;s layout, explanatory copy, statistical methodology, and generated charts are original project material except where a source is expressly identified.</p></LegalSection>
    </LegalPage>
  );
}
