import type { Metadata } from "next";
import Link from "next/link";

import { LegalPage, LegalSection } from "@/components/LegalPage";
import { ADS_ENABLED } from "@/lib/ads";

export const metadata: Metadata = { title: "About Laning Lab", description: "Who builds Laning Lab and why: one place for League of Legends lane matchup knowledge, built on real ranked games.", alternates: { canonical: "/about" } };

const LINK = "text-foreground underline underline-offset-4";

export default function AboutPage() {
  return (
    <LegalPage title="About Laning Lab" summary="One place for lane matchup knowledge, built on real ranked games." effective={null}>
      <LegalSection title="Why it exists">
        <p>There is a huge amount of information about how to play League of Legends matchups, spread across videos, guides, forum threads, and stat sites. There was no single place that collected it and handed you what matters for the lane you are about to play. Laning Lab is built to be that place.</p>
      </LegalSection>
      <LegalSection title="What it does">
        <p>The <Link href="/tier-list" className={LINK}>tier list</Link> ranks champions by lane and skill band. The <Link href="/counters" className={LINK}>Counter Finder</Link> compares lane matchups with win rates, builds, and matchup notes. <Link href="/" className={LINK}>Deep History</Link> turns one player&apos;s recent Ranked, ARAM, ARAM Mayhem, and Arena games into a report you can filter by game mode. The tier list and counters use only ranked games collected through Riot&apos;s official API, and the <Link href="/methodology" className={LINK}>methodology</Link> explains how each figure is produced and when a sample is too small to trust.</p>
      </LegalSection>
      <LegalSection title="Who builds it">
        <p>Laning Lab is built and run by Ibrahim Mammadov, an independent developer in Singapore who plays on the SEA server at Platinum. It is a solo project, not a company, and it is not affiliated with Riot Games.</p>
      </LegalSection>
      <LegalSection title="How it is funded">
        <p>{ADS_ENABLED
          ? "The site is free. A small number of ads at the sides of wide screens help pay for servers; they never cover content and never appear on player lookups."
          : "The site is free and currently paid for out of pocket."} Player data is never sold.</p>
      </LegalSection>
      <LegalSection title="Get in touch">
        <p>Questions, corrections, and matchup suggestions are welcome on the <Link href="/contact" className={LINK}>contact page</Link>.</p>
      </LegalSection>
    </LegalPage>
  );
}
